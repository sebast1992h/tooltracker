"""Verleih-Regeln. Web und Telegram benutzen dieselben Funktionen."""
import sqlite3
from datetime import date, datetime, timedelta
import uuid
from typing import Optional

from . import dates, defects, locations
from .phone import split_phone
from .errors import RuleError

OPEN = "l.returned_at IS NULL AND l.canceled_at IS NULL"

SELECT = """
    SELECT l.*, t.name AS tool_name, t.category AS tool_category,
           t.location_id AS tool_location_id, t.photo_filename AS tool_photo,
           c.name AS contact_name, c.phone AS contact_phone,
           COALESCE(NULLIF(c.info, ''), c.phone) AS contact_info,
           uc.name AS created_by_name, ur.name AS returned_by_name
    FROM loans l
    JOIN tools t ON t.id = l.tool_id
    JOIN contacts c ON c.id = l.contact_id
    LEFT JOIN users uc ON uc.id = l.created_by
    LEFT JOIN users ur ON ur.id = l.returned_by
"""


def lines(text: Optional[str]) -> list[str]:
    """Zubehör steht zeilenweise in der Datenbank."""
    return [part.strip() for part in (text or "").splitlines() if part.strip()]


def enrich(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["accessory_list"] = lines(item.get("accessories"))
    today = date.today()
    start, due = dates.parse(item["start_date"]), dates.parse(item["due_date"])
    item["reminder_days"] = (due - start).days
    item["days_elapsed"] = (today - start).days
    item["days_until_due"] = (due - today).days
    if item["canceled_at"]:
        item["state"], item["status_label"] = "canceled", "Storniert"
    elif item["returned_at"]:
        item["state"] = "returned"
        item["status_label"] = f"Zurück am {dates.spoken(item['returned_at'])}"
    elif start > today:
        item["state"], item["status_label"] = "planned", f"Reserviert ab {dates.spoken(start)}"
    else:
        left = item["days_until_due"]
        item["state"] = "overdue" if left < 0 else "due_soon" if left <= 3 else "active"
        item["status_label"] = dates.due_text(due)
    total = max(1, item["reminder_days"])
    item["progress"] = max(0, min(100, round(100 * item["days_elapsed"] / total)))
    return item


def find(conn, where: str = "1=1", params=(), order: str = "l.due_date, l.id") -> list[dict]:
    items = [enrich(r) for r in conn.execute(f"{SELECT} WHERE {where} ORDER BY {order}", params)]
    paths = locations.paths(conn) if items else {}
    for item in items:
        item["tool_location"] = paths.get(item["tool_location_id"], "")
    return items


def get(conn, loan_id: int) -> Optional[dict]:
    found = find(conn, "l.id = ?", (loan_id,))
    return found[0] if found else None


def open_loans(conn) -> list[dict]:
    return find(conn, OPEN)


def parse_range(start, due) -> tuple[date, date]:
    try:
        start, due = dates.parse(start), dates.parse(due)
    except ValueError:
        raise RuleError("Das Datum ist ungültig. Bitte wähle es im Kalender aus.") from None
    if due < start:
        raise RuleError("Das Rückgabedatum liegt vor dem Beginn.")
    if (due - start).days > 3650:
        raise RuleError("Der Zeitraum darf höchstens zehn Jahre lang sein.")
    return start, due


def check_free(conn, tool_id: int, start: date, due: date, ignore: int = 0) -> None:
    """Wirft RuleError, wenn das Werkzeug im Zeitraum schon vergeben ist."""
    today = date.today()
    for other in find(conn, f"{OPEN} AND l.tool_id = ? AND l.id != ?", (tool_id, ignore)):
        o_start, o_due = dates.parse(other["start_date"]), dates.parse(other["due_date"])
        # Überfällig heißt: Niemand weiß, wann es zurückkommt.
        o_end = date.max if o_due < today and o_start <= today else o_due
        if start <= o_end and o_start <= due:
            if o_start > today:
                raise RuleError(
                    f"„{other['tool_name']}“ ist vom {dates.spoken(o_start)} bis "
                    f"{dates.spoken(o_due)} für {other['contact_name']} reserviert."
                )
            raise RuleError(
                f"„{other['tool_name']}“ ist gerade bei {other['contact_name']} "
                f"({other['status_label'].lower()})."
            )


def contact_id_for(conn, name: str, info: str = "") -> int:
    """Vorhandenen Kontakt finden (Groß-/Kleinschreibung egal) oder anlegen."""
    name = " ".join(name.split())
    if not name:
        raise RuleError("Bitte gib an, wer das Werkzeug bekommt.")
    phone, info = split_phone(info)
    for row in conn.execute("SELECT id, name FROM contacts").fetchall():
        if row["name"].casefold() == name.casefold():
            for column, value in (("phone", phone), ("info", info)):
                if value:
                    conn.execute(f"UPDATE contacts SET {column} = ? WHERE id = ?", (value, row["id"]))
            return row["id"]
    return conn.execute("INSERT INTO contacts (name, phone, info) VALUES (?, ?, ?)", (name, phone, info)).lastrowid


def create(conn, tool_id: int, contact_name: str, start, due,
           contact_info: str = "", notes: str = "", user_id: Optional[int] = None,
           accessories: Optional[list[str]] = None, batch: Optional[str] = None) -> dict:
    start, due = parse_range(start, due)
    tool = conn.execute("SELECT * FROM tools WHERE id = ?", (tool_id,)).fetchone()
    if not tool or tool["archived_at"]:
        raise RuleError("Dieses Werkzeug gibt es nicht mehr im Bestand.")
    defects.require_usable(conn, tool_id, tool["name"])
    check_free(conn, tool_id, start, due)
    contact_id = contact_id_for(conn, contact_name, contact_info)
    if start <= date.today():  # Wer es jetzt bekommt, wartet nicht mehr
        conn.execute("UPDATE waitlist SET done_at = ? WHERE tool_id = ? AND contact_id = ? AND done_at IS NULL",
                     (date.today().isoformat(), tool_id, contact_id))
    loan_id = conn.execute(
        "INSERT INTO loans (tool_id, contact_id, start_date, due_date, reminder_days, notes, "
        "created_at, created_by, accessories, batch) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tool_id, contact_id, start.isoformat(), due.isoformat(), (due - start).days, notes.strip(),
         datetime.now().isoformat(timespec="seconds"), user_id,
         "\n".join(lines(tool["accessories"]) if accessories is None else accessories), batch),
    ).lastrowid
    return get(conn, loan_id)


def create_many(conn, tool_ids: list[int], accessories: Optional[dict] = None, **details) -> list[dict]:
    """Mehrere Werkzeuge in einem Rutsch, alle oder keins."""
    tool_ids = list(dict.fromkeys(tool_ids))
    if not tool_ids:
        raise RuleError("Wähle mindestens ein Werkzeug aus.")
    batch = uuid.uuid4().hex if len(tool_ids) > 1 else None
    return [create(conn, i, batch=batch, accessories=(accessories or {}).get(i), **details) for i in tool_ids]


def update(conn, loan_id: int, contact_name: str, start, due, notes: str) -> dict:
    loan = _require_open(conn, loan_id)
    start, due = parse_range(start, due)
    check_free(conn, loan["tool_id"], start, due, ignore=loan_id)
    conn.execute(
        "UPDATE loans SET contact_id = ?, start_date = ?, due_date = ?, reminder_days = ?, notes = ? "
        "WHERE id = ?",
        (contact_id_for(conn, contact_name), start.isoformat(), due.isoformat(),
         (due - start).days, notes.strip(), loan_id),
    )
    return get(conn, loan_id)


def _require_open(conn, loan_id: int) -> dict:
    loan = get(conn, loan_id)
    if not loan:
        raise RuleError("Diesen Verleih gibt es nicht mehr.")
    if loan["state"] in ("returned", "canceled"):
        raise RuleError(f"Dieser Verleih ist schon abgeschlossen ({loan['status_label'].lower()}).")
    return loan


def give_back(conn, loan_id: int, user_id: Optional[int] = None, missing: Optional[list[str]] = None) -> dict:
    loan = _require_open(conn, loan_id)
    if loan["state"] == "planned":
        raise RuleError("Das Werkzeug wurde noch nicht übergeben. Storniere stattdessen die Reservierung.")
    conn.execute("UPDATE loans SET returned_at = ?, returned_by = ?, missing = ? WHERE id = ?",
                 (date.today().isoformat(), user_id, "\n".join(missing or []), loan_id))
    return get(conn, loan_id)


def pass_on(conn, loan_id: int, contact_name: str, due, user_id: Optional[int] = None,
            missing: Optional[list[str]] = None, contact_info: str = "") -> tuple[dict, dict]:
    """Direkt an die nächste Person weitergeben: alter Verleih endet, neuer beginnt."""
    old = _require_open(conn, loan_id)
    if " ".join(contact_name.split()).casefold() == old["contact_name"].casefold():
        raise RuleError(f"{old['contact_name']} hat es schon. Ändere stattdessen das Rückgabedatum.")
    old = give_back(conn, loan_id, user_id, missing)
    there = [a for a in old["accessory_list"] if a not in (missing or [])]
    new = create(conn, old["tool_id"], contact_name, date.today(), due, contact_info, "", user_id, there)
    conn.execute("UPDATE loans SET passed_to = ? WHERE id = ?", (new["id"], loan_id))
    return get(conn, loan_id), new


def undo_pass_on(conn, new_id: int) -> dict:
    old = conn.execute("SELECT id FROM loans WHERE passed_to = ?", (new_id,)).fetchone()
    if not old:
        raise RuleError("Diese Weitergabe lässt sich nicht mehr rückgängig machen.")
    cancel(conn, new_id)
    conn.execute("UPDATE loans SET passed_to = NULL WHERE id = ?", (old["id"],))
    return reopen(conn, old["id"])


def cancel(conn, loan_id: int) -> dict:
    _require_open(conn, loan_id)
    conn.execute("UPDATE loans SET canceled_at = ? WHERE id = ?", (date.today().isoformat(), loan_id))
    return get(conn, loan_id)


def reopen(conn, loan_id: int) -> dict:
    """Rückgabe oder Stornierung rückgängig machen."""
    loan = get(conn, loan_id)
    if not loan:
        raise RuleError("Diesen Verleih gibt es nicht mehr.")
    check_free(conn, loan["tool_id"], dates.parse(loan["start_date"]),
               max(dates.parse(loan["due_date"]), date.today()), ignore=loan_id)
    conn.execute("UPDATE loans SET returned_at = NULL, returned_by = NULL, missing = '', canceled_at = NULL WHERE id = ?", (loan_id,))
    return get(conn, loan_id)


def extend(conn, loan_id: int, days: int) -> dict:
    """Verlängert ab Fälligkeit, bei überfälligen Verleihen ab heute."""
    loan = _require_open(conn, loan_id)
    start = dates.parse(loan["start_date"])
    due = max(dates.parse(loan["due_date"]), date.today()) + timedelta(days=days)
    check_free(conn, loan["tool_id"], start, due, ignore=loan_id)
    conn.execute("UPDATE loans SET due_date = ?, reminder_days = ? WHERE id = ?",
                 (due.isoformat(), (due - start).days, loan_id))
    return get(conn, loan_id)
