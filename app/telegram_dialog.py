"""Verleihen per Telegram-Chat: feste Regeln und Rückfragen, keine KI.

Ein Verleih braucht Werkzeug, Person und Rückgabedatum. `advance` fragt immer
nach dem ersten, was noch fehlt, und speichert, sobald alles da ist.
"""
import html
import json
import re
import time
from datetime import date, timedelta
from typing import Optional

from . import dates, loans, notify, search
from .db import get_db
from .errors import RuleError

STATE_SECONDS = 30 * 60
NUMBERS = {"ein": 1, "eine": 1, "einen": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6}
WEEKDAYS = ["montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag"]
UNIT = r"(?:tage?n?|wochen?|monate?n?)"
DURATION = rf"(?:für\s+)?(?:\d+|{'|'.join(NUMBERS)})\s+{UNIT}|bis\s+.+|morgen|übermorgen"
SHORT = re.compile(rf"^(?:verleihe?\s+)?(?P<tool>.+)\s+an\s+(?P<who>.+?)(?:\s*,\s*|\s+)(?P<due>{DURATION})\.?$", re.I)
SHORT_OPEN = re.compile(r"^(?:verleihe?\s+)?(?P<tool>.+)\s+an\s+(?P<who>.+)$", re.I)
RETURN = re.compile(r"^(?:zurück|rückgabe)[:\s]+(.+)$|^(.+?)\s+(?:ist\s+)?(?:wieder\s+)?(?:zurück|da)[.!]?$", re.I)
LIST = re.compile(r"^(?:/verliehen|(?:was|wer)\b.*(?:verliehen|hat|geliehen).*|verliehen\??|liste)$", re.I)

HELP = ("Schreib einfach den Namen eines Werkzeugs, zum Beispiel <b>Bohrhammer</b>. "
        "Ich sage dir, wo es ist, und du kannst es gleich verleihen.\n\n"
        "Kurzform: <b>Bohrhammer an Thomas, 14 Tage</b>\n"
        "Rückgabe: <b>Bohrhammer zurück</b>\n"
        "Übersicht: /verliehen\nAbbrechen: /abbrechen")


def add_months(start: date, count: int) -> date:
    month = start.month - 1 + count
    year, month = start.year + month // 12, month % 12 + 1
    for day in range(start.day, 27, -1):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return date(year, month, min(start.day, 28))


def parse_due(text: str, today: Optional[date] = None) -> Optional[date]:
    """„14 Tage“, „zwei Wochen“, „bis 5.1.“, „bis Freitag“, „morgen“."""
    today = today or date.today()
    text = " ".join(text.lower().replace(",", " ").split()).rstrip("!")
    text = re.sub(r"^(?:für|bis(?:\s+zum)?)\s+", "", text)
    simple = {"heute": 0, "morgen": 1, "übermorgen": 2}
    if text.rstrip(".") in simple:
        return today + timedelta(days=simple[text.rstrip(".")])
    if text.rstrip(".") in WEEKDAYS:
        return today + timedelta(days=(WEEKDAYS.index(text.rstrip(".")) - today.weekday() - 1) % 7 + 1)
    match = re.fullmatch(rf"(\d{{1,4}}|{'|'.join(NUMBERS)})\s*({UNIT})\.?", text)
    if match:
        count = NUMBERS.get(match[1]) or int(match[1])
        try:
            if match[2].startswith("monat"):
                return add_months(today, count)
            return today + timedelta(days=count * (7 if match[2].startswith("woche") else 1))
        except (ValueError, OverflowError):
            return None
    match = re.fullmatch(r"(\d{1,2})\.\s*(?:(\d{1,2})\.?|([a-zäöü]+))\s*(\d{4}|\d{2})?", text)
    if match:
        month = int(match[2]) if match[2] else next(
            (i for i, m in enumerate(dates.MONTHS, 1) if len(match[3]) >= 3 and m.lower().startswith(match[3])), 0)
        year = int(match[4]) if match[4] else today.year
        year += 2000 if year < 100 else 0
        try:
            found = date(year, month, int(match[1]))
            return found.replace(year=year + 1) if found < today and not match[4] else found
        except ValueError:
            return None
    return None


# --- Merken, wo wir im Gespräch stehen ------------------------------------------

def load(chat_id) -> dict:
    with get_db() as conn:
        row = conn.execute("SELECT state FROM telegram_dialogs WHERE chat_id = ? AND updated_at > ?",
                           (str(chat_id), time.time() - STATE_SECONDS)).fetchone()
    return json.loads(row["state"]) if row else {}


def store(chat_id, state: Optional[dict]) -> None:
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM telegram_dialogs WHERE chat_id = ?", (str(chat_id),))
        if state:
            conn.execute("INSERT INTO telegram_dialogs (chat_id, state, updated_at) VALUES (?, ?, ?)",
                         (str(chat_id), json.dumps(state), time.time()))


async def say(chat_id, text: str, buttons: Optional[list] = None, edit: int = 0) -> None:
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    if edit:
        payload["message_id"] = edit
    await notify.telegram_call("editMessageText" if edit else "sendMessage", payload)


def button(text: str, data: str) -> dict:
    return {"text": text[:60], "callback_data": data}


def rows(items: list[dict], width: int = 2) -> list[list[dict]]:
    return [items[i:i + width] for i in range(0, len(items), width)]


CANCEL = [button("Abbrechen", "x")]
e = html.escape


# --- Antworten ---------------------------------------------------------------------

async def on_message(chat_id, user: dict, text: str) -> None:
    text = " ".join(text.split())[:300]
    state = load(chat_id)
    if text in ("/start", "/hilfe", "/help") or not text:
        await say(chat_id, HELP)
    elif text.lower() in ("/abbrechen", "abbrechen", "stopp"):
        store(chat_id, None)
        await say(chat_id, "Abgebrochen. Es wurde nichts gespeichert.")
    elif LIST.match(text):
        await show_loans(chat_id)
    elif match := SHORT.match(text):
        due = parse_due(match["due"])
        fresh = {"query": match["tool"], "who": match["who"].strip(" ,")}
        if due:
            fresh["due"] = due.isoformat()
        await advance(chat_id, user, fresh)
    elif match := RETURN.match(text):
        await give_back(chat_id, user, match[1] or match[2])
    elif match := SHORT_OPEN.match(text):
        await advance(chat_id, user, {"query": match["tool"], "who": match["who"]})
    elif state.get("ask") == "who":
        await advance(chat_id, user, {**state, "who": text})
    elif state.get("ask") == "due":
        due = parse_due(text)
        if due:
            await advance(chat_id, user, {**state, "due": due.isoformat()})
        else:
            await say(chat_id, "Das Datum habe ich nicht verstanden. Schreib zum Beispiel "
                               "<b>10 Tage</b> oder <b>bis 5.1.</b>")
    else:
        await advance(chat_id, user, {"query": text, "look": True})


async def show_loans(chat_id) -> None:
    with get_db() as conn:
        items = [l for l in loans.open_loans(conn) if l["state"] != "planned"]
    if not items:
        await say(chat_id, "Gerade ist nichts verliehen.")
        return
    lines = [f"<b>{e(l['tool_name'])}</b> bei {e(l['contact_name'])}. {l['status_label']}." for l in items[:30]]
    await say(chat_id, "\n".join(lines), rows([button(l["tool_name"], f"t:{l['tool_id']}") for l in items[:20]]))


async def show_away(chat_id, loan: dict, edit: int = 0) -> None:
    await say(chat_id, f"<b>{e(loan['tool_name'])}</b> ist {dates.since(loan['start_date'])} bei "
                       f"<b>{e(loan['contact_name'])}</b>. {loan['status_label']}.", notify.loan_buttons(loan["id"]), edit)


async def give_back(chat_id, user: dict, query: str) -> None:
    store(chat_id, None)
    with get_db() as conn:
        away = [t for t in search.tools(conn, query) if t["away"]]
    if not away:
        await say(chat_id, f"Unter „{e(query)}“ ist gerade nichts verliehen.")
    elif len(away) > 1:
        await say(chat_id, "Welches Werkzeug ist zurück?",
                  rows([button(t["name"], f"return:{t['loan']['id']}") for t in away[:10]], 1))
    else:
        with get_db(write=True) as conn:
            loan = loans.give_back(conn, away[0]["loan"]["id"], user["id"])
        await say(chat_id, returned_text(loan), [[button("Rückgängig", f"reopen:{loan['id']}")]])
        await notify.send_webhook("loan_returned", loan)


def returned_text(loan: dict) -> str:
    place = f"\nGehört nach: {e(loan['tool_location'])}" if loan["tool_location"] else ""
    parts = f"\nBitte prüfen: {e(', '.join(loan['accessory_list']))}" if loan["accessory_list"] else ""
    return f"✅ <b>{e(loan['tool_name'])}</b> ist zurück von {e(loan['contact_name'])}.{place}{parts}"


async def on_choice(chat_id, user: dict, data: str, message_id: int) -> None:
    """Knöpfe aus dem Gespräch: x = Abbruch, t = Werkzeug, c = Person, n = neue Person, d = Tage."""
    kind, _, value = data.partition(":")
    state = load(chat_id)
    if kind == "x":
        store(chat_id, None)
        await say(chat_id, "Abgebrochen. Es wurde nichts gespeichert.", edit=message_id)
        return
    if kind == "t":
        state = {k: v for k, v in state.items() if k in ("who", "who_ok", "due")} | {"tool": int(value)}
    elif not state.get("tool"):
        await say(chat_id, "Diese Auswahl ist abgelaufen. Schreib den Werkzeugnamen noch einmal.", edit=message_id)
        return
    elif kind == "c":
        with get_db() as conn:
            row = conn.execute("SELECT name FROM contacts WHERE id = ?", (int(value),)).fetchone()
        state.update(who=row["name"] if row else "", who_ok=bool(row))
    elif kind == "n":
        state["who_ok"] = True
    elif kind == "d":
        state["due"] = (date.today() + timedelta(days=int(value))).isoformat()
    await advance(chat_id, user, state, message_id)


async def advance(chat_id, user: dict, state: dict, edit: int = 0) -> None:
    look = state.pop("look", False)
    state.pop("ask", None)

    # 1. Welches Werkzeug?
    with get_db() as conn:
        tools = search.tools(conn, state.get("query", ""))
        contacts = conn.execute(
            "SELECT c.id, c.name FROM contacts c LEFT JOIN loans l ON l.contact_id = c.id "
            "GROUP BY c.id ORDER BY MAX(l.id) DESC").fetchall()
    if not state.get("tool"):
        query = state.pop("query", "")
        exact = [t for t in tools if search.normalize(t["name"]) == search.normalize(query)]
        if not tools:
            store(chat_id, None)
            await say(chat_id, f"„{e(query)}“ finde ich nicht im Bestand.", edit=edit)
            return
        if len(tools) > 1 and len(exact) != 1:
            store(chat_id, state)
            more = f" ({len(tools)} Treffer, das sind die ersten 10)" if len(tools) > 10 else ""
            await say(chat_id, f"Welches Werkzeug meinst du?{more}",
                      rows([button(("⛔ " if t["away"] else "") + t["name"], f"t:{t['id']}") for t in tools[:10]], 1)
                      + [CANCEL], edit)
            return
        state["tool"] = (exact or tools)[0]["id"]
    state.pop("query", None)
    with get_db() as conn:
        tool = next((t for t in search.tools(conn) if t["id"] == state["tool"]), None)
    if not tool:
        store(chat_id, None)
        await say(chat_id, "Dieses Werkzeug gibt es nicht mehr im Bestand.", edit=edit)
        return
    if tool["away"]:
        store(chat_id, None)
        await show_away(chat_id, tool["loan"], edit)
        return

    # 2. An wen?
    title = f"<b>{e(tool['name'])}</b>"
    if state.get("who") and not state.get("who_ok"):
        wanted = state["who"].casefold()
        same = [c for c in contacts if c["name"].casefold() == wanted]
        close = same or [c for c in contacts if wanted in c["name"].casefold().split()]
        if len(close) == 1:
            state.update(who=close[0]["name"], who_ok=True)
        else:
            store(chat_id, state)
            choice = rows([button(c["name"], f"c:{c['id']}") for c in close[:8]])
            await say(chat_id, f"{title}: Welche Person meinst du?" if close else
                      f"{title}: „{e(state['who'])}“ ist noch kein Kontakt.",
                      choice + [[button(f"Neu anlegen: {state['who']}", "n")], CANCEL], edit)
            return
    if not state.get("who"):
        store(chat_id, {**state, "ask": "who"})
        place = f" liegt hier: {e(tool['path'])}." if tool["path"] else " ist da."
        intro = f"{title}{place}\n" if look or edit else f"{title}: "
        await say(chat_id, f"{intro}An wen verleihen? Wähle aus oder schreib den Namen.",
                  rows([button(c["name"], f"c:{c['id']}") for c in contacts[:6]]) + [CANCEL], edit)
        return

    # 3. Bis wann?
    if not state.get("due"):
        store(chat_id, {**state, "ask": "due"})
        await say(chat_id, f"{title} an <b>{e(state['who'])}</b>. Bis wann? Wähle aus oder schreib zum Beispiel "
                           "„10 Tage“ oder „bis 5.1.“",
                  [[button("2 Tage", "d:2"), button("1 Woche", "d:7")],
                   [button("2 Wochen", "d:14"), button("1 Monat", "d:30")], CANCEL], edit)
        return

    # 4. Speichern
    store(chat_id, None)
    try:
        with get_db(write=True) as conn:
            loan = loans.create(conn, tool["id"], state["who"], date.today(), state["due"], user_id=user["id"])
    except RuleError as exc:
        await say(chat_id, e(str(exc)), edit=edit)
        return
    await say(chat_id, f"✅ {title} ist bis {dates.spoken(loan['due_date'])} bei <b>{e(loan['contact_name'])}</b>."
              + (f"\nMitgeben: {e(', '.join(loan['accessory_list']))}" if loan["accessory_list"] else ""),
              [[button("Rückgängig", f"cancel:{loan['id']}")]], edit)
    await notify.send_webhook("loan_created", loan)
