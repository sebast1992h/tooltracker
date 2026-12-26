"""Verbrauchsmaterial mit Menge und Warnschwelle."""
import re

from . import locations
from .errors import RuleError


def parse_amount(text: str, optional: bool = False) -> float | None:
    """„2,5“ und „1.000“ verstehen, wie man es in Deutschland schreibt."""
    text = (text or "").strip().replace(" ", "")
    if not text and optional:
        return None
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", text):
        text = text.replace(".", "")
    text = text.replace(",", ".")
    if not re.fullmatch(r"\d{1,7}(\.\d{1,3})?", text):
        raise RuleError("Gib eine Menge als Zahl ein, zum Beispiel 20 oder 2,5.")
    return float(text)


def amount(value) -> str:
    if value is None:
        return ""
    return f"{value:.3f}".rstrip("0").rstrip(".").replace(".", ",")


def all_items(conn) -> list[dict]:
    paths = locations.paths(conn)
    items = []
    for row in conn.execute("SELECT * FROM supplies ORDER BY name COLLATE NOCASE"):
        item = dict(row, path=paths.get(row["location_id"], ""))
        item["low"] = row["minimum"] is not None and row["quantity"] <= row["minimum"]
        item["empty"] = row["quantity"] <= 0
        item["amount"] = f"{amount(row['quantity'])} {row['unit']}".strip()
        items.append(item)
    return items


def get(conn, item_id: int) -> dict:
    item = next((i for i in all_items(conn) if i["id"] == item_id), None)
    if not item:
        raise RuleError("Dieses Material gibt es nicht mehr.")
    return item


def change(conn, item_id: int, delta: float) -> dict:
    """Entnehmen (negativ) oder auffüllen. Unter null geht es nicht."""
    before = get(conn, item_id)
    if before["quantity"] + delta < 0:
        raise RuleError(f"Von {before['name']} sind nur noch {before['amount']} da.")
    set_quantity(conn, item_id, round(before["quantity"] + delta, 3))
    return get(conn, item_id)


def set_quantity(conn, item_id: int, quantity: float) -> None:
    conn.execute("UPDATE supplies SET quantity = ?, "
                 "warned = CASE WHEN minimum IS NOT NULL AND ? <= minimum THEN warned ELSE 0 END WHERE id = ?",
                 (quantity, quantity, item_id))
