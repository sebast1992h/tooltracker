"""Defekte Werkzeuge: gesperrt, bis sie repariert sind."""
from datetime import date

from .errors import RuleError


def open_defects(conn) -> dict[int, dict]:
    return {r["tool_id"]: dict(r) for r in conn.execute("SELECT * FROM defects WHERE fixed_at IS NULL")}


def history(conn, tool_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT d.*, u.name AS reported_by_name FROM defects d LEFT JOIN users u ON u.id = d.reported_by "
        "WHERE d.tool_id = ? ORDER BY d.id DESC", (tool_id,))]


def require_usable(conn, tool_id: int, name: str) -> None:
    row = conn.execute("SELECT note FROM defects WHERE tool_id = ? AND fixed_at IS NULL", (tool_id,)).fetchone()
    if row:
        raise RuleError(f"„{name}“ ist als defekt gemeldet" + (f": {row['note']}" if row["note"] else "")
                        + ". Melde es zuerst als repariert.")


def report(conn, tool_id: int, note: str, photo: str = "", user_id=None) -> dict:
    """Meldet einen Schaden. Gibt es schon einen offenen, wird die Beschreibung ergänzt."""
    tool = conn.execute("SELECT * FROM tools WHERE id = ? AND archived_at IS NULL", (tool_id,)).fetchone()
    if not tool:
        raise RuleError("Dieses Werkzeug gibt es nicht mehr im Bestand.")
    note = note.strip()[:1000]
    old = conn.execute("SELECT * FROM defects WHERE tool_id = ? AND fixed_at IS NULL", (tool_id,)).fetchone()
    if old:
        joined = "\n".join(part for part in (old["note"], note) if part)
        conn.execute("UPDATE defects SET note = ?, photo_filename = COALESCE(NULLIF(photo_filename, ''), ?) WHERE id = ?",
                     (joined, photo, old["id"]))
    else:
        conn.execute("INSERT INTO defects (tool_id, note, photo_filename, reported_at, reported_by) VALUES (?, ?, ?, ?, ?)",
                     (tool_id, note, photo, date.today().isoformat(), user_id))
    return dict(tool)


def fix(conn, tool_id: int, note: str = "") -> dict:
    tool = conn.execute("SELECT * FROM tools WHERE id = ?", (tool_id,)).fetchone()
    changed = conn.execute("UPDATE defects SET fixed_at = ?, fixed_note = ? WHERE tool_id = ? AND fixed_at IS NULL",
                           (date.today().isoformat(), note.strip()[:1000], tool_id)).rowcount
    if not tool or not changed:
        raise RuleError("Für dieses Werkzeug ist kein Schaden gemeldet.")
    return dict(tool)


def reserved(conn, tool_id: int) -> list[dict]:
    """Reservierungen, die durch den Schaden in Gefahr sind."""
    from . import loans
    return [l for l in loans.find(conn, f"{loans.OPEN} AND l.tool_id = ?", (tool_id,)) if l["state"] == "planned"]
