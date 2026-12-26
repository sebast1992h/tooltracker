"""Täglicher Erinnerungslauf und nächtliche Sicherung."""
import html
import logging
from datetime import date, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from . import backup, borrowed, dates, loans, notify, supplies
from .db import get_db, get_settings
from .notify import recipients

log = logging.getLogger("tooltracker")
scheduler = AsyncIOScheduler()
MAX_RETRIES = 6


def reminder_text(loan: dict) -> str:
    e = html.escape
    if loan.get("reminder") == "start":
        return (f"📦 Heute übergeben: <b>{e(loan['tool_name'])}</b> an <b>{e(loan['contact_name'])}</b>, "
                f"bis {dates.spoken(loan['due_date'])}."
                + (f"\nLiegt hier: {e(loan['tool_location'])}" if loan["tool_location"] else ""))
    text = (
        f"🔧 <b>{e(loan['tool_name'])}</b> ist {dates.since(loan['start_date'])} "
        f"bei <b>{e(loan['contact_name'])}</b>.\n{loan['status_label']} ({dates.spoken(loan['due_date'])})."
    )
    if loan["notes"]:
        text += f"\nNotiz: <i>{e(loan['notes'])}</i>"
    return text


def number(cfg: dict, key: str, default: int) -> int:
    value = cfg.get(key, "")
    return int(value) if value.isdigit() else default


def reminder_key(loan: dict, lead: int, repeat: int) -> str:
    """Welche Erinnerung ist heute dran? Leer = keine.

    Der Schlüssel wird nach der Zustellung gespeichert. Fällt ein Tag aus, holt der nächste Lauf
    sie nach. Ändert sich das Datum, beginnt die Reihe von vorn.
    """
    if loan["state"] == "planned":
        return ""
    left = loan["days_until_due"]
    if left <= 0:
        return f"due:{loan['due_date']}:{-left // repeat}"
    if left <= lead and loan["days_elapsed"] > 0:
        return f"soon:{loan['due_date']}"
    if loan["days_elapsed"] == 0 and loan["created_at"] and loan["created_at"][:10] < loan["start_date"]:
        return f"start:{loan['start_date']}"
    return ""


async def send_reminder(loan: dict) -> tuple[bool, str]:
    results = [await notify.send_telegram(reminder_text(loan), notify.loan_buttons(loan["id"]), chat)
               for chat in recipients(loan)]
    return next((r for r in results if r[0]), results[0])


async def check_reminders(force: bool = False) -> dict:
    """Erinnert vor, an und nach der Fälligkeit. Abgehakt wird nur, was wirklich ankam.

    force schickt alles Fällige sofort, auch wenn es heute schon dran war.
    """
    cfg = get_settings()
    lead, repeat = number(cfg, "reminder_lead_days", 2), max(1, number(cfg, "reminder_repeat_days", 7))
    use_webhook = bool(cfg["webhook_url"])
    today = date.today().isoformat()
    due = []
    with get_db() as conn:
        for loan in loans.open_loans(conn):
            key = reminder_key(loan, lead, repeat)
            if (key and key != loan["last_reminder_key"]) if not force else key.startswith("due:"):
                due.append({**loan, "reminder": key.partition(":")[0], "new_key": key})
    use_telegram = bool(cfg["telegram_bot_token"]) and any(recipients(l) for l in due)
    result = {"due": len(due), "sent": 0, "failed": 0, "errors": []}
    if due and not (use_telegram or use_webhook):
        result["errors"].append("Weder Telegram noch Webhook ist eingerichtet.")
        result["failed"] = len(due)
        return result

    for loan in due:
        outcomes = []
        if use_telegram:
            outcomes.append(await send_reminder(loan) if recipients(loan)
                            else (False, "Für einen Verleih ist kein Telegram-Chat verbunden."))
        # Webhook erst nach erfolgreichem Telegram, sonst käme er bei jedem neuen Versuch doppelt.
        if use_webhook and (not outcomes or outcomes[0][0]):
            outcomes.append(await notify.send_webhook("reminder_due", {k: v for k, v in loan.items() if k != "new_key"}))
        if outcomes[0][0]:
            result["sent"] += 1
            with get_db(write=True) as conn:
                conn.execute("UPDATE loans SET last_reminded_date = ?, last_reminder_key = ? WHERE id = ?",
                             (today, loan["new_key"], loan["id"]))
        else:
            result["failed"] += 1
        for ok, message in outcomes:
            if not ok and message not in result["errors"]:
                result["errors"].append(message)
    return result


async def check_borrowed(force: bool = False) -> dict:
    """Erinnert daran, selbst Geliehenes zurückzugeben. Nur per Telegram."""
    cfg = get_settings()
    result = {"due": 0, "sent": 0, "failed": 0, "errors": []}
    if not cfg["telegram_bot_token"]:
        return result
    lead, repeat = number(cfg, "reminder_lead_days", 2), max(1, number(cfg, "reminder_repeat_days", 7))
    with get_db() as conn:
        items = borrowed.open_items(conn)
    for item in items:
        key = reminder_key(item, lead, repeat)
        wanted = key.startswith("due:") if force else key and key != item["last_reminder_key"]
        chats = recipients(item)
        if not wanted or not chats:
            continue
        result["due"] += 1
        e = html.escape
        text = (f"↩️ Zurückgeben: <b>{e(item['name'])}</b> an <b>{e(item['contact_name'])}</b>.\n"
                f"{item['status_label']} ({dates.spoken(item['due_date'])}).")
        buttons = [[{"text": "✅ Zurückgegeben", "callback_data": f"handed:{item['id']}"}]]
        answers = [await notify.send_telegram(text, buttons, chat) for chat in chats]
        if any(ok for ok, _ in answers):
            result["sent"] += 1
            with get_db(write=True) as conn:
                conn.execute("UPDATE borrowed SET last_reminder_key = ? WHERE id = ?", (key, item["id"]))
        else:
            result["failed"] += 1
            result["errors"].append(answers[0][1])
    return result


async def check_supplies(force: bool = False) -> dict:
    """Einmal Bescheid geben, wenn Material knapp wird. Nach dem Auffüllen beginnt es von vorn."""
    result = {"due": 0, "sent": 0, "failed": 0, "errors": []}
    with get_db() as conn:
        low = [i for i in supplies.all_items(conn) if i["low"] and (force or not i["warned"])]
    chats = recipients({}) if get_settings()["telegram_bot_token"] else []
    if not low or not chats:
        return result
    result["due"] = 1
    lines = [f"<b>{html.escape(i['name'])}</b>: {'leer' if i['empty'] else 'noch ' + html.escape(i['amount'])}" for i in low]
    answers = [await notify.send_telegram("🛒 Wird knapp:\n" + "\n".join(lines[:40]), chat_id=chat) for chat in chats]
    if any(ok for ok, _ in answers):
        result["sent"] = 1
        with get_db(write=True) as conn:
            conn.executemany("UPDATE supplies SET warned = 1 WHERE id = ?", [(i["id"],) for i in low])
    else:
        result.update(failed=1, errors=[answers[0][1]])
    return result


async def check_all(force: bool = False) -> dict:
    parts = [await check_reminders(force), await check_borrowed(force), await check_supplies(force)]
    total = {key: sum(p[key] for p in parts) for key in ("due", "sent", "failed")}
    return {**total, "errors": list(dict.fromkeys(e for p in parts for e in p["errors"]))}


async def daily_job(attempt: int = 1) -> None:
    result = await check_all()
    if result["failed"]:
        log.warning("Erinnerungen nicht zugestellt: %s", "; ".join(result["errors"]))
        if attempt < MAX_RETRIES:
            scheduler.add_job(daily_job, "date", run_date=datetime.now() + timedelta(minutes=30),
                              args=[attempt + 1], id="reminder_retry", replace_existing=True)


def reminder_time() -> tuple[int, int]:
    cfg = get_settings()
    try:
        return max(0, min(23, int(cfg["reminder_hour"]))), max(0, min(59, int(cfg["reminder_minute"])))
    except (KeyError, ValueError):
        return 18, 0


def schedule_jobs() -> None:
    hour, minute = reminder_time()
    scheduler.add_job(daily_job, "cron", id="daily_reminder", replace_existing=True,
                      hour=hour, minute=minute, misfire_grace_time=3600)
    scheduler.add_job(backup.create, "cron", id="nightly_backup", replace_existing=True,
                      hour=3, minute=10, misfire_grace_time=3600)


async def catch_up() -> None:
    """Nach einem Neustart nachholen, was inzwischen fällig war."""
    now = datetime.now()
    if (now.hour, now.minute) >= reminder_time():
        await daily_job()
    if not backup.latest() or backup.latest()["date"] < now.date():
        backup.create()
