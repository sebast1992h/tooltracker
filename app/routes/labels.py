"""QR-Etiketten zum Ausdrucken und die kurzen Adressen dahinter."""
import segno
from fastapi import APIRouter, Request

from .. import locations, supplies
from ..db import get_db
from ..web import base_url, go, page

router = APIRouter()
PER_SHEET = 24  # 3 x 8 Etiketten mit 70 x 37 mm


# Diese Adressen stehen auf gedruckten Etiketten und dürfen sich nie ändern.
@router.get("/t/{tool_id:int}")
def scan_tool(tool_id: int):
    return go(f"/tools/{tool_id}")


@router.get("/o/{location_id:int}")
def scan_location(location_id: int):
    return go(f"/locations/{location_id}")


@router.get("/s/{set_id:int}")
def scan_set(set_id: int):
    return go(f"/sets/{set_id}")


@router.get("/v/{item_id:int}")
def scan_supply(item_id: int):
    return go(f"/supplies/{item_id}")


@router.get("/labels")
def labels(request: Request, places: str = "", inside: int = 0, skip: int = 0, set: int = 0, supply: str = ""):
    ids = [int(i) for i in request.query_params.getlist("ids") if i.isdigit()]
    base = base_url(request)
    items = []
    with get_db() as conn:
        paths = locations.paths(conn)
        if places == "all":
            wanted = [p["id"] for p in locations.tree(conn)]
        else:
            wanted = [int(p) for p in places.split(",") if p.isdigit() and int(p) in paths]
        for i in wanted:
            parent, _, name = paths[i].rpartition(locations.SEPARATOR)
            items.append({"title": name, "sub": parent, "url": f"{base}/o/{i}"})
        if inside in paths:
            ids += [r[0] for r in conn.execute(
                "SELECT id FROM tools WHERE archived_at IS NULL AND location_id IN (%s) ORDER BY name COLLATE NOCASE"
                % ",".join(str(i) for i in locations.subtree(conn, inside)))]
        for i in dict.fromkeys(ids):
            tool = conn.execute("SELECT * FROM tools WHERE id = ?", (i,)).fetchone()
            if tool:
                items.append({"title": tool["name"], "sub": paths.get(tool["location_id"], ""), "url": f"{base}/t/{i}"})
        row = conn.execute("SELECT * FROM toolsets WHERE id = ?", (set,)).fetchone()
        if row:
            items.append({"title": row["name"], "sub": "Set", "url": f"{base}/s/{set}"})
        for material in supplies.all_items(conn):
            if supply == "all" or supply == str(material["id"]):
                items.append({"title": material["name"], "sub": material["path"], "url": f"{base}/v/{material['id']}"})
    for item in items:
        item["qr"] = segno.make(item["url"], error="m", micro=False).svg_data_uri(border=0, scale=4)
    skip = max(0, min(PER_SHEET - 1, skip))
    cells = [None] * skip + items
    sheets = [cells[i:i + PER_SHEET] for i in range(0, len(cells), PER_SHEET)] if items else []
    return page(request, "labels.html", sheets=sheets, count=len(items), base=base, skip=skip,
                params=[(k, v) for k, v in request.query_params.multi_items() if k in ("ids", "places", "inside", "set", "supply")])
