"""Einstellungen, Tests, Sicherung und die Schnittstelle für andere Systeme."""
import secrets
from datetime import date

from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask

from .. import auth, backup, config, defects, loans, notify, reminders, supplies
from ..db import get_db, get_settings, save_settings
from ..errors import RuleError
from ..web import go, page

router = APIRouter()


def _settings_page(request: Request, **context):
    cfg = get_settings()
    token = cfg.pop("telegram_bot_token")
    with get_db() as conn:
        archived = conn.execute("SELECT COUNT(*) FROM tools WHERE archived_at IS NOT NULL").fetchone()[0]
    return page(request, "settings.html", cfg=cfg, token_hint=token[-4:] if token else "",
                reminder_time="%02d:%02d" % reminders.reminder_time(), backup=backup.latest(), archived=archived,
                public_url_env=config.PUBLIC_URL, has_key=bool(cfg.get("api_key_hash")), **context)


@router.get("/settings")
def settings_page(request: Request):
    return _settings_page(request)


@router.post("/settings/api-key")
def new_api_key(request: Request):
    key = secrets.token_urlsafe(32)
    save_settings({"api_key_hash": auth.digest(key)})
    return _settings_page(request, api_key=key)


@router.post("/settings/api-key/remove")
def remove_api_key():
    save_settings({"api_key_hash": ""})
    return go("/settings", "Der Zugriffsschlüssel gilt nicht mehr.")


@router.post("/settings")
def store_settings(
    telegram_bot_token: str = Form(""), remove_token: bool = Form(False), telegram_chat_id: str = Form(""),
    webhook_url: str = Form(""), reminder_time: str = Form("18:00"),
    reminder_lead_days: int = Form(2, ge=0, le=60), reminder_repeat_days: int = Form(7, ge=1, le=60),
    public_url: str = Form(""),
):
    try:
        hour, minute = (int(part) for part in reminder_time.split(":")[:2])
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except ValueError:
        raise RuleError("Die Uhrzeit ist ungültig.") from None
    if webhook_url.strip() and not webhook_url.strip().startswith(("http://", "https://")):
        raise RuleError("Die Webhook-Adresse muss mit http:// oder https:// beginnen.")
    public_url = public_url.strip().rstrip("/")
    if public_url and not public_url.startswith(("http://", "https://")):
        raise RuleError("Die öffentliche Adresse muss mit http:// oder https:// beginnen.")
    values = {"reminder_lead_days": str(reminder_lead_days), "reminder_repeat_days": str(reminder_repeat_days),
              "public_url": public_url, "telegram_chat_id": telegram_chat_id.strip(), "webhook_url": webhook_url.strip(),
              "reminder_hour": str(hour), "reminder_minute": str(minute)}
    if remove_token:
        values["telegram_bot_token"] = ""
    elif telegram_bot_token.strip():
        values["telegram_bot_token"] = telegram_bot_token.strip()
    save_settings(values)
    reminders.schedule_jobs()
    return go("/settings", "Einstellungen gespeichert.")


@router.post("/settings/test-telegram")
async def test_telegram():
    ok, message = await notify.send_telegram("🔧 <b>ToolTracker</b>\nDie Verbindung zu Telegram steht.")
    return JSONResponse({"ok": ok, "message": message})


@router.post("/settings/test-webhook")
async def test_webhook():
    ok, message = await notify.send_webhook("test_event", {
        "tool_name": "Test-Werkzeug", "contact_name": "Test-Kontakt", "days_elapsed": 30})
    return JSONResponse({"ok": ok, "message": message})


@router.post("/reminders/test")
async def run_reminders():
    result = await reminders.check_all(force=True)
    if not result["due"]:
        message = "Gerade ist nichts fällig."
    elif result["failed"]:
        message = f"{result['sent']} von {result['due']} zugestellt. " + " ".join(result["errors"])
    else:
        message = f"{result['sent']} Erinnerung(en) zugestellt. " + " ".join(result["errors"])
    return JSONResponse({"ok": not result["errors"], "message": message.strip(),
                         "sent_reminders": result["sent"], "due": result["due"]})


@router.get("/backup.zip")
def download_backup():
    path = backup.full_zip()
    return FileResponse(path, media_type="application/zip",
                        filename=f"tooltracker-{date.today().isoformat()}.zip",
                        background=BackgroundTask(path.unlink, missing_ok=True))


@router.get("/api/summary")
def api_summary():
    with get_db() as conn:
        items = loans.open_loans(conn)
        total = conn.execute("SELECT COUNT(*) FROM tools WHERE archived_at IS NULL").fetchone()[0]
        broken = len(defects.open_defects(conn))
        low = [{"name": i["name"], "amount": i["amount"]} for i in supplies.all_items(conn) if i["low"]]
    states = [l["state"] for l in items]
    return {
        "total_tools": total,
        "loaned_count": len(states) - states.count("planned"),
        "overdue_count": states.count("overdue"),
        "planned_count": states.count("planned"),
        "defect_count": broken,
        "low_supplies": low,
        "active_loans": items,
    }
