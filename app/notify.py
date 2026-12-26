"""Nachrichten nach draußen: Telegram und Webhook."""
import logging
from datetime import datetime
from typing import Optional

import httpx

from . import config
from .db import get_db, get_settings

log = logging.getLogger("tooltracker")


async def telegram_call(method: str, payload: dict, token: str = "", timeout: float = 10) -> dict:
    token = token or get_settings()["telegram_bot_token"]
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(f"{config.TELEGRAM_API}/bot{token}/{method}", json=payload)
    return resp.json()


async def send_telegram(text: str, buttons: Optional[list] = None, chat_id: str = "") -> tuple[bool, str]:
    cfg = get_settings()
    chat_id = str(chat_id or cfg["telegram_chat_id"])
    if not cfg["telegram_bot_token"] or not chat_id:
        return False, "Telegram ist noch nicht eingerichtet."
    payload: dict = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    try:
        answer = await telegram_call("sendMessage", payload)
    except Exception as exc:  # Token darf nicht in Meldungen landen, daher nur der Fehlertyp
        return False, f"Telegram ist nicht erreichbar ({type(exc).__name__})."
    if answer.get("ok"):
        return True, "Nachricht gesendet."
    return False, f"Telegram lehnt ab: {answer.get('description', 'unbekannter Fehler')}"


async def send_webhook(event: str, loan: dict) -> tuple[bool, str]:
    url = get_settings()["webhook_url"]
    if not url:
        return False, "Es ist kein Webhook eingerichtet."
    payload = {"event": event, "timestamp": datetime.now().isoformat(), "loan": loan}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=payload)
    except Exception as exc:
        return False, f"Webhook ist nicht erreichbar ({type(exc).__name__})."
    if resp.is_success:
        return True, "Webhook gesendet."
    return False, f"Webhook antwortet mit HTTP {resp.status_code}."


def recipients(entry: dict) -> list[str]:
    """Wer den Eintrag angelegt hat, bekommt die Nachricht. Sonst alle, die erreichbar sind."""
    with get_db() as conn:
        linked = {r["id"]: r["telegram_chat_id"] for r in conn.execute(
            "SELECT id, telegram_chat_id FROM users WHERE telegram_chat_id IS NOT NULL AND disabled_at IS NULL")}
    shared = get_settings()["telegram_chat_id"]
    if entry.get("created_by") in linked:
        return [linked[entry["created_by"]]]
    return [shared] if shared else list(linked.values())


def loan_buttons(loan_id: int) -> list:
    return [[
        {"text": "✅ Zurückgegeben", "callback_data": f"return:{loan_id}"},
        {"text": "⏳ +7 Tage", "callback_data": f"extend:{loan_id}:7"},
        {"text": "⏳ +14 Tage", "callback_data": f"extend:{loan_id}:14"},
    ], [{"text": "➡️ Weitergeben", "callback_data": f"p:{loan_id}"}]]
