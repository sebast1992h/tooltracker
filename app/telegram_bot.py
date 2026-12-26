"""Empfängt Knopfdrücke aus Telegram per Long-Polling."""
import asyncio
import html
import logging

from . import loans, notify
from .db import get_db, get_settings

log = logging.getLogger("tooltracker")


def is_known_chat(chat_id) -> bool:
    return bool(chat_id) and str(chat_id) == get_settings()["telegram_chat_id"]


async def handle_callback(cb: dict) -> None:
    message = cb.get("message") or {}
    chat_id = message.get("chat", {}).get("id")
    if not is_known_chat(chat_id):
        await notify.telegram_call("answerCallbackQuery",
                                   {"callback_query_id": cb["id"], "text": "Kein Zugriff."})
        return
    reply, event, loan = run_loan_action(cb.get("data", ""))
    await notify.telegram_call("answerCallbackQuery", {
        "callback_query_id": cb["id"], "text": reply[:190], "show_alert": not loan})
    if not loan:
        return  # Knöpfe stehen lassen, damit man etwas anderes wählen kann
    await notify.telegram_call("editMessageText", {
        "chat_id": chat_id, "message_id": message["message_id"], "parse_mode": "HTML",
        "text": f"{html.escape(message.get('text', ''))}\n\n<b>{html.escape(reply)}</b>",
    })
    if event:
        await notify.send_webhook(event, loan)


def run_loan_action(data: str) -> tuple[str, str, dict]:
    """Rückgabe oder Verlängerung aus einem Knopf. Liefert Antwort, Webhook-Ereignis, Verleih."""
    action, *args = data.split(":")
    try:
        with get_db(write=True) as conn:
            if action == "return":
                loan = loans.give_back(conn, int(args[0]))
                return f"✅ {loan['tool_name']} ist zurück.", "loan_returned", loan
            if action == "extend":
                loan = loans.extend(conn, int(args[0]), int(args[1]))
                return f"⏳ Verlängert. {loan['status_label']}.", "", loan
    except loans.RuleError as exc:
        return str(exc), "", {}
    except (ValueError, IndexError):
        pass
    return "Diese Aktion kenne ich nicht.", "", {}


async def polling_loop() -> None:
    """Liest den Token immer frisch, damit Änderungen ohne Neustart wirken."""
    offset, active_token = 0, ""
    while True:
        try:
            token = get_settings()["telegram_bot_token"]
            if not token:
                active_token = ""
                await asyncio.sleep(5)
                continue
            if token != active_token:
                active_token, offset = token, 0
            answer = await notify.telegram_call(
                "getUpdates", {"timeout": 25, "offset": offset, "allowed_updates": ["callback_query"]},
                token=token, timeout=35)
            if not answer.get("ok"):
                log.warning("Telegram: %s", answer.get("description"))
                await asyncio.sleep(15)
                continue
            for update in answer["result"]:
                offset = update["update_id"] + 1
                try:
                    if "callback_query" in update:
                        await handle_callback(update["callback_query"])
                except Exception:
                    log.exception("Telegram-Aktion fehlgeschlagen")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Telegram nicht erreichbar (%s)", type(exc).__name__)
            await asyncio.sleep(5)
