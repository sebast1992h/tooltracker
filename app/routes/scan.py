"""Scanner: mehrere Etiketten erfassen und gemeinsam bearbeiten."""
from fastapi import APIRouter, HTTPException, Request

from .. import locations, search, supplies, toolsets
from ..db import get_db
from ..web import page

router = APIRouter()


@router.get("/scan")
def scanner(request: Request):
    with get_db() as conn:
        return page(request, "scan.html", paths=sorted(locations.paths(conn).values(), key=locations.natural))


@router.get("/scan/item")
def scanned(kind: str, id: int):
    """Was steckt hinter einem Etikett? t = Werkzeug, o = Ort, s = Set, v = Verbrauchsmaterial."""
    with get_db() as conn:
        if kind == "o":
            path = locations.paths(conn).get(id)
            if path:
                return {"kind": "o", "id": id, "path": path}
        elif kind == "v":
            item = next((i for i in supplies.all_items(conn) if i["id"] == id), None)
            if item:
                return {"kind": "v", "id": id, "name": item["name"], "text": f"{item['amount']} da", "url": f"/supplies/{id}"}
        elif kind in ("t", "s"):
            whole = toolsets.get(conn, id) if kind == "s" else None
            tools = whole["tools"] if whole else [t for t in search.tools(conn) if kind == "t" and t["id"] == id]
            if tools or whole:
                return {"kind": kind, "name": whole["name"] if whole else "", "tools": [{
                    "id": t["id"], "name": t["name"], "away": t["away"], "defect": bool(t["defect"]),
                    "text": f"Bei {t['loan']['contact_name']}" if t["away"] else "Defekt" if t["defect"]
                            else t["path"] or "Ohne Lagerort"} for t in tools]}
    raise HTTPException(404, "Dieses Etikett gehört zu nichts mehr im Bestand.")
