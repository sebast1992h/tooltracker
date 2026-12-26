"""Lagerorte als Baum: Raum, Regal, Kiste."""
import re
from typing import Optional

from .errors import RuleError

SEPARATOR = " › "
MAX_DEPTH = 6


def _rows(conn) -> dict[int, dict]:
    return {r["id"]: dict(r) for r in conn.execute("SELECT * FROM locations")}


def paths(conn) -> dict[int, str]:
    """ID zu vollem Pfad, z. B. „Garage › Regal B › Kiste 3“."""
    rows = _rows(conn)

    def path(row) -> str:
        parent = rows.get(row["parent_id"])
        return f"{path(parent)}{SEPARATOR}{row['name']}" if parent else row["name"]
    return {i: path(r) for i, r in rows.items()}


def subtree(conn, location_id: int) -> set[int]:
    """Der Ort selbst und alles darin."""
    children: dict[Optional[int], list[int]] = {}
    for row in conn.execute("SELECT id, parent_id FROM locations"):
        children.setdefault(row["parent_id"], []).append(row["id"])
    found, todo = set(), [location_id]
    while todo:
        current = todo.pop()
        if current not in found:
            found.add(current)
            todo += children.get(current, [])
    return found


def tree(conn) -> list[dict]:
    """Alle Orte in Anzeigereihenfolge mit Tiefe und Anzahl der Werkzeuge."""
    rows = _rows(conn)
    counts = dict(conn.execute("SELECT location_id, COUNT(*) FROM tools WHERE archived_at IS NULL "
                               "AND location_id IS NOT NULL GROUP BY location_id").fetchall())
    children: dict[Optional[int], list[dict]] = {}
    for row in sorted(rows.values(), key=lambda r: natural(r["name"])):
        children.setdefault(row["parent_id"], []).append(row)
    result: list[dict] = []

    def walk(parent, depth) -> int:
        total = 0
        for row in children.get(parent, []):
            row["depth"] = depth
            result.append(row)
            row["total"] = counts.get(row["id"], 0) + walk(row["id"], depth + 1)
            total += row["total"]
        return total
    walk(None, 0)
    return result


def natural(text: str) -> list:
    """Sortiert „Kiste 2“ vor „Kiste 10“."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", text.casefold()) if p]


def resolve(conn, text: str) -> Optional[int]:
    """Findet einen Ort über seinen Pfad und legt fehlende Teile an."""
    parts = [" ".join(p.split()) for p in re.split(r"[›>]", text or "")]
    parts = [p for p in parts if p]
    if not parts:
        return None
    if len(parts) > MAX_DEPTH:
        raise RuleError(f"Lagerorte dürfen höchstens {MAX_DEPTH} Ebenen tief sein.")
    rows = _rows(conn).values()
    if len(parts) == 1:
        same = [r["id"] for r in rows if r["name"].casefold() == parts[0].casefold()]
        top = [r["id"] for r in rows if r["parent_id"] is None and r["id"] in same]
        if top or len(same) == 1:
            return (top or same)[0]
    parent = None
    for part in parts:
        match = next((r["id"] for r in rows if r["parent_id"] == parent
                      and r["name"].casefold() == part.casefold()), None)
        parent = match or conn.execute(
            "INSERT INTO locations (parent_id, name) VALUES (?, ?)", (parent, part)).lastrowid
    return parent


def save(conn, location_id: int, name: str, parent_path: str, notes: str) -> None:
    name = " ".join(name.split())
    if not name or re.search(r"[›>]", name):
        raise RuleError("Der Lagerort braucht einen Namen ohne „>“.")
    parent = resolve(conn, parent_path)
    if parent in subtree(conn, location_id):
        raise RuleError("Ein Lagerort kann nicht in sich selbst liegen.")
    for row in _rows(conn).values():
        if row["id"] != location_id and row["parent_id"] == parent and row["name"].casefold() == name.casefold():
            raise RuleError(f"„{row['name']}“ gibt es dort schon.")
    conn.execute("UPDATE locations SET name = ?, parent_id = ?, notes = ? WHERE id = ?",
                 (name, parent, notes.strip(), location_id))


def delete(conn, location_id: int) -> int:
    """Löscht den Ort. Der Inhalt rutscht eine Ebene nach oben."""
    parent = conn.execute("SELECT parent_id FROM locations WHERE id = ?", (location_id,)).fetchone()[0]
    names = {r["name"].casefold() for r in _rows(conn).values() if r["parent_id"] == parent and r["id"] != location_id}
    for child in conn.execute("SELECT name FROM locations WHERE parent_id = ?", (location_id,)):
        if child["name"].casefold() in names:
            raise RuleError(f"„{child['name']}“ gibt es eine Ebene höher schon. Benenne es vorher um.")
    conn.execute("UPDATE locations SET parent_id = ? WHERE parent_id = ?", (parent, location_id))
    moved = conn.execute("UPDATE tools SET location_id = ? WHERE location_id = ?", (parent, location_id)).rowcount
    conn.execute("UPDATE supplies SET location_id = ? WHERE location_id = ?", (parent, location_id))
    conn.execute("UPDATE borrowed SET location_id = ? WHERE location_id = ?", (parent, location_id))
    conn.execute("DELETE FROM locations WHERE id = ?", (location_id,))
    return moved
