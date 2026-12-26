"""Warteliste: Wer möchte ein Werkzeug als Nächstes?"""
import html
from datetime import date

from . import loans, notify, search
from .db import get_db
from .errors import RuleError

SELECT = """SELECT w.*, t.name AS tool_name, c.name AS contact_name
            FROM waitlist w JOIN tools t ON t.id = w.tool_id JOIN contacts c ON c.id = w.contact_id
            WHERE w.done_at IS NULL AND t.archived_at IS NULL"""


def entries(conn, tool_id: int = 0) -> list[dict]:
    where, params = (" AND w.tool_id = ?", (tool_id,)) if tool_id else ("", ())
    return [dict(r) for r in conn.execute(f"{SELECT}{where} ORDER BY w.id", params)]


def add(conn, tool_id: int, contact_name: str, notes: str = "", user_id=None) -> dict:
    tool = conn.execute("SELECT * FROM tools WHERE id = ? AND archived_at IS NULL", (tool_id,)).fetchone()
    if not tool:
        raise RuleError("Dieses Werkzeug gibt es nicht mehr im Bestand.")
    contact_id = loans.contact_id_for(conn, contact_name)
    for entry in entries(conn, tool_id):
        if entry["contact_id"] == contact_id:
            raise RuleError(f"{entry['contact_name']} steht schon auf der Warteliste.")
    if loans.find(conn, f"{loans.OPEN} AND l.tool_id = ? AND l.contact_id = ? AND l.start_date <= date('now', 'localtime')",
                  (tool_id, contact_id)):
        raise RuleError(f"{contact_name.strip()} hat das Werkzeug gerade selbst.")
    conn.execute("INSERT INTO waitlist (tool_id, contact_id, notes, created_at, created_by) VALUES (?, ?, ?, ?, ?)",
                 (tool_id, contact_id, notes.strip(), date.today().isoformat(), user_id))
    return entries(conn, tool_id)[-1]


def finish(conn, entry_id: int) -> None:
    conn.execute("UPDATE waitlist SET done_at = ? WHERE id = ?", (date.today().isoformat(), entry_id))


def ready(conn) -> list[dict]:
    """Je Werkzeug die erste wartende Person, wenn es jetzt verliehen werden kann."""
    usable = {t["id"] for t in search.tools(conn) if t["usable"]}
    first: dict[int, dict] = {}
    for entry in entries(conn):
        if entry["tool_id"] in usable:
            first.setdefault(entry["tool_id"], entry)
    return list(first.values())


async def announce(tool_ids: list[int]) -> str:
    """Nach Rückgabe oder Reparatur Bescheid geben. Liefert einen Satz für die Rückmeldung in der App."""
    with get_db() as conn:
        next_up = [e for e in ready(conn) if e["tool_id"] in tool_ids]
    e = html.escape
    for entry in next_up:
        text = f"🔔 <b>{e(entry['tool_name'])}</b> ist wieder da. <b>{e(entry['contact_name'])}</b> wartet darauf."
        if entry["notes"]:
            text += f"\nNotiz: <i>{e(entry['notes'])}</i>"
        buttons = [[{"text": f"An {entry['contact_name']} verleihen"[:60], "callback_data": f"w:{entry['id']}"}]]
        for chat in notify.recipients(entry):
            await notify.send_telegram(text, buttons, chat)
    return "".join(f" {entry['contact_name']} wartet auf {entry['tool_name']}." for entry in next_up)
