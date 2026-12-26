"""Empfängt Nachrichten und Knopfdrücke aus Telegram per Long-Polling."""
import asyncio
import html
import logging
import time
from typing import Optional

from . import auth, borrowed, dates, defects, loans, notify, telegram_dialog, waiting
from .db import get_db, get_settings
from .errors import RuleError

log = logging.getLogger("tooltracker")
DIALOG = {"x", "t", "c", "n", "d", "p", "w"}


def user_for_chat(chat_id) -> Optional[dict]:
    if not chat_id:
        return None
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE telegram_chat_id = ? AND disabled_at IS NULL",
                           (str(chat_id),)).fetchone()
    return dict(row) if row else None


def link_chat(chat_id, code: str) -> Optional[str]:
    """Verknüpft den Chat über den Einmalcode aus „Mein Konto“. Liefert den Namen."""
    with get_db(write=True) as conn:
        row = conn.execute(
            "SELECT t.*, u.name FROM telegram_codes t JOIN users u ON u.id = t.user_id "
            "WHERE t.code_hash = ? AND t.expires_at > ? AND u.disabled_at IS NULL",
            (auth.digest(code), time.time())).fetchone()
        if not row:
            return None
        conn.execute("UPDATE users SET telegram_chat_id = NULL WHERE telegram_chat_id = ?", (str(chat_id),))
        conn.execute("UPDATE users SET telegram_chat_id = ? WHERE id = ?", (str(chat_id), row["user_id"]))
        conn.execute("DELETE FROM telegram_codes WHERE user_id = ?", (row["user_id"],))
    return row["name"]


async def handle_message(message: dict) -> None:
    chat, text = message.get("chat", {}), (message.get("text") or "").strip()
    if chat.get("type") != "private":
        return
    user = user_for_chat(chat["id"])
    if text.startswith("/start"):
        code = text[6:].strip()
        name = link_chat(chat["id"], code) if code else None
        if name:
            await telegram_dialog.say(chat["id"], f"Hallo {html.escape(name)}, dieser Chat ist jetzt verbunden.\n\n"
                                                  f"{telegram_dialog.HELP}")
        elif not user:
            await telegram_dialog.say(chat["id"], "Dieser Chat ist noch nicht verbunden. Öffne ToolTracker und tippe "
                                                  "unter „Mehr“, „Mein Konto“ auf „Telegram verbinden“.")
        else:
            await telegram_dialog.on_message(chat["id"], user, "/hilfe")
        return
    if user:  # Fremde Chats bekommen keine Antwort
        await telegram_dialog.on_message(chat["id"], user, text)


async def handle_callback(cb: dict) -> None:
    message = cb.get("message") or {}
    chat_id, data = message.get("chat", {}).get("id"), cb.get("data", "")
    user = user_for_chat(cb.get("from", {}).get("id"))
    # Im gemeinsamen Erinnerungs-Chat dürfen die Knöpfe auch ohne verknüpftes Konto benutzt werden.
    shared = bool(chat_id) and str(chat_id) == get_settings()["telegram_chat_id"]
    if not user and not shared:
        await notify.telegram_call("answerCallbackQuery", {"callback_query_id": cb["id"], "text": "Kein Zugriff."})
        return
    if data.partition(":")[0] in DIALOG:
        await notify.telegram_call("answerCallbackQuery", {"callback_query_id": cb["id"]})
        if user:
            await telegram_dialog.on_choice(chat_id, user, data, message["message_id"])
        return
    text, buttons, event, loan = run_loan_action(data, user["id"] if user else None)
    if not loan:
        await notify.telegram_call("answerCallbackQuery", {
            "callback_query_id": cb["id"], "text": text[:190], "show_alert": True})
        return  # Knöpfe stehen lassen, damit man etwas anderes wählen kann
    await notify.telegram_call("answerCallbackQuery", {"callback_query_id": cb["id"]})
    await telegram_dialog.say(chat_id, text, buttons, message["message_id"])
    if event:
        for item in loan if isinstance(loan, list) else [loan]:
            await notify.send_webhook(event, item)
    if data.startswith("return:"):
        await waiting.announce([loan["tool_id"]])
    elif data.startswith("fixed:"):
        await waiting.announce([loan["id"]])


def run_loan_action(data: str, user_id: Optional[int]) -> tuple[str, list, str, dict]:
    """Führt einen Knopf aus. Liefert Text, neue Knöpfe, Webhook-Ereignis und Verleih."""
    action, *args = data.split(":")
    e = html.escape
    try:
        if action == "cancel" and "," in args[0]:  # ein ganzes Set auf einmal
            with get_db(write=True) as conn:
                done = [loans.cancel(conn, int(i)) for i in args[0].split(",")]
            return (f"{len(done)} Werkzeuge für {e(done[0]['contact_name'])} storniert.", [], "loan_canceled", done)
        loan_id = int(args[0])
        if action == "fixed":
            with get_db(write=True) as conn:
                tool = defects.fix(conn, loan_id)
            return f"✅ <b>{e(tool['name'])}</b> ist repariert und wieder verleihbar.", [], "", tool
        if action == "unpass":
            with get_db(write=True) as conn:
                loan = loans.undo_pass_on(conn, loan_id)
            return (f"Rückgängig gemacht: <b>{e(loan['tool_name'])}</b> ist wieder bei {e(loan['contact_name'])}.",
                    notify.loan_buttons(loan["id"]), "loan_created", loan)
        if action == "handed":
            with get_db(write=True) as conn:
                item = borrowed.give_back(conn, loan_id)
            return f"✅ <b>{e(item['name'])}</b> ist wieder bei {e(item['contact_name'])}.", [], "", item
        undo = [[telegram_dialog.button("Rückgängig", f"reopen:{loan_id}")]]
        with get_db(write=True) as conn:
            if action == "return":
                loan = loans.give_back(conn, loan_id, user_id)
                return telegram_dialog.returned_text(loan), undo, "loan_returned", loan
            if action == "cancel":
                loan = loans.cancel(conn, loan_id)
                return f"{e(loan['tool_name'])} für {e(loan['contact_name'])} ist storniert.", undo, "loan_canceled", loan
            if action in ("reopen", "extend"):
                loan = loans.reopen(conn, loan_id) if action == "reopen" else loans.extend(conn, loan_id, int(args[1]))
                word = "Rückgängig gemacht" if action == "reopen" else "Verlängert"
                return (f"{word}: <b>{e(loan['tool_name'])}</b> ist bis {dates.spoken(loan['due_date'])} bei "
                        f"{e(loan['contact_name'])}.", notify.loan_buttons(loan_id),
                        "loan_created" if action == "reopen" else "", loan)
    except RuleError as exc:
        return str(exc), [], "", {}
    except (ValueError, IndexError):
        pass
    return "Diese Aktion kenne ich nicht.", [], "", {}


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
                "getUpdates", {"timeout": 25, "offset": offset, "allowed_updates": ["message", "callback_query"]},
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
                    elif "message" in update:
                        await handle_message(update["message"])
                except Exception:
                    log.exception("Telegram-Aktion fehlgeschlagen")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Telegram nicht erreichbar (%s)", type(exc).__name__)
            await asyncio.sleep(5)
