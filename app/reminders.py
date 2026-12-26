"""Täglicher Erinnerungslauf und nächtliche Sicherung."""
import html
import logging
from datetime import date, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from . import backup, dates, loans, notify
from .db import get_db, get_settings

log = logging.getLogger("tooltracker")
scheduler = AsyncIOScheduler()
MAX_RETRIES = 6


def reminder_text(loan: dict) -> str:
    e = html.escape
    text = (
        f"🔧 <b>{e(loan['tool_name'])}</b> ist {dates.since(loan['start_date'])} "
        f"bei <b>{e(loan['contact_name'])}</b>.\n{loan['status_label']} ({dates.spoken(loan['due_date'])})."
    )
    if loan["notes"]:
        text += f"\nNotiz: <i>{e(loan['notes'])}</i>"
    return text


async def check_reminders(force: bool = False) -> dict:
    """Erinnert an fällige Verleihe. Abgehakt wird nur, was wirklich ankam."""
    cfg = get_settings()
    use_telegram = bool(cfg["telegram_bot_token"] and cfg["telegram_chat_id"])
    use_webhook = bool(cfg["webhook_url"])
    today = date.today().isoformat()
    with get_db() as conn:
        due = [l for l in loans.open_loans(conn)
               if l["state"] != "planned" and l["days_until_due"] <= 0
               and (force or l["last_reminded_date"] != today)]
    result = {"due": len(due), "sent": 0, "failed": 0, "errors": []}
    if due and not (use_telegram or use_webhook):
        result["errors"].append("Weder Telegram noch Webhook ist eingerichtet.")
        result["failed"] = len(due)
        return result

    for loan in due:
        outcomes = []
        if use_telegram:
            outcomes.append(await notify.send_telegram(reminder_text(loan), notify.loan_buttons(loan["id"])))
        # Webhook erst nach erfolgreichem Telegram, sonst käme er bei jedem neuen Versuch doppelt.
        if use_webhook and (not outcomes or outcomes[0][0]):
            outcomes.append(await notify.send_webhook("reminder_due", loan))
        if outcomes[0][0]:
            result["sent"] += 1
            with get_db(write=True) as conn:
                conn.execute("UPDATE loans SET last_reminded_date = ? WHERE id = ?", (today, loan["id"]))
        else:
            result["failed"] += 1
        for ok, message in outcomes:
            if not ok and message not in result["errors"]:
                result["errors"].append(message)
    return result


async def daily_job(attempt: int = 1) -> None:
    result = await check_reminders()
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
