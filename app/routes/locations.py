"""Lagerorte ansehen, umbenennen, verschieben."""
from fastapi import APIRouter, Form, HTTPException, Request

from .. import locations, search, supplies
from ..db import get_db
from ..errors import RuleError
from ..web import go, page

router = APIRouter()


@router.get("/locations")
def location_list(request: Request):
    with get_db() as conn:
        homeless = conn.execute(
            "SELECT COUNT(*) FROM tools WHERE location_id IS NULL AND archived_at IS NULL").fetchone()[0]
        return page(request, "locations.html", places=locations.tree(conn), homeless=homeless,
                    paths=sorted(locations.paths(conn).values(), key=locations.natural))


@router.post("/locations")
def create_location(path: str = Form("")):
    with get_db(write=True) as conn:
        location_id = locations.resolve(conn, path)
        if not location_id:
            raise RuleError("Der Lagerort braucht einen Namen.")
        full = locations.paths(conn)[location_id]
    return go("/locations", f"{full} ist angelegt.")


@router.get("/locations/{location_id:int}")
def location_detail(request: Request, location_id: int):
    with get_db() as conn:
        place = conn.execute("SELECT * FROM locations WHERE id = ?", (location_id,)).fetchone()
        if not place:
            raise HTTPException(404)
        paths = locations.paths(conn)
        inside = locations.subtree(conn, location_id)
        tools = [t for t in search.tools(conn) if t["location_id"] in inside]
        material = [s for s in supplies.all_items(conn) if s["location_id"] in inside]
        children = [p for p in locations.tree(conn) if p["parent_id"] == location_id]
    own = paths[location_id] + locations.SEPARATOR
    for tool in tools:  # nur zeigen, wo genau darin
        tool["path"] = tool["path"][len(own):] if tool["path"].startswith(own) else ""
    return page(request, "location.html", place=place, full_path=paths[location_id],
                parent_path=paths.get(place["parent_id"], ""), tools=tools, children=children, supplies=material,
                paths=sorted((p for i, p in paths.items() if i not in inside), key=locations.natural))


@router.post("/locations/{location_id:int}")
def save_location(location_id: int, name: str = Form(""), parent: str = Form(""), notes: str = Form("")):
    with get_db(write=True) as conn:
        if not conn.execute("SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone():
            raise HTTPException(404)
        locations.save(conn, location_id, name, parent, notes)
    return go(f"/locations/{location_id}", "Lagerort geändert.")


@router.post("/locations/{location_id:int}/delete")
def delete_location(location_id: int):
    with get_db(write=True) as conn:
        row = conn.execute("SELECT name FROM locations WHERE id = ?", (location_id,)).fetchone()
        if not row:
            raise HTTPException(404)
        locations.delete(conn, location_id)
    return go("/locations", f"{row['name']} gelöscht. Der Inhalt liegt jetzt eine Ebene höher.")
