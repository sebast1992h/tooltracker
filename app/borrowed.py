"""Was wir selbst von anderen geliehen haben."""
from datetime import date

from . import loans, locations
from .errors import RuleError

SELECT = """SELECT b.*, c.name AS contact_name, c.phone AS contact_phone, NULL AS canceled_at, 0 AS reminder_days
            FROM borrowed b JOIN contacts c ON c.id = b.contact_id"""


def find(conn, where: str, params=()) -> list[dict]:
    paths = locations.paths(conn)
    items = [loans.enrich(r) for r in conn.execute(f"{SELECT} WHERE {where} ORDER BY b.due_date, b.id", params)]
    for item in items:
        item["path"] = paths.get(item["location_id"], "")
    return items


def open_items(conn) -> list[dict]:
    return find(conn, "b.returned_at IS NULL")


def get(conn, item_id: int) -> dict:
    found = find(conn, "b.id = ?", (item_id,))
    if not found:
        raise RuleError("Diesen Eintrag gibt es nicht mehr.")
    return found[0]


def give_back(conn, item_id: int) -> dict:
    if get(conn, item_id)["returned_at"]:
        raise RuleError("Das ist schon zurückgegeben.")
    conn.execute("UPDATE borrowed SET returned_at = ? WHERE id = ?", (date.today().isoformat(), item_id))
    return get(conn, item_id)
