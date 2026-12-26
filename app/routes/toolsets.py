"""Feste Sets anlegen und bearbeiten."""
from fastapi import APIRouter, Form, HTTPException, Request

from .. import search, toolsets
from ..db import get_db
from ..errors import RuleError
from ..web import go, page

router = APIRouter()


@router.get("/sets")
def set_list(request: Request):
    with get_db() as conn:
        return page(request, "sets.html", sets=toolsets.all_sets(conn))


@router.post("/sets")
def create_set(name: str = Form("")):
    with get_db(write=True) as conn:
        set_id = toolsets.create(conn, name, [])
    return go(f"/sets/{set_id}", "Set angelegt. Füge jetzt Werkzeuge hinzu.")


def _set(conn, set_id: int) -> dict:
    found = toolsets.get(conn, set_id)
    if not found:
        raise HTTPException(404)
    return found


@router.get("/sets/{set_id:int}")
def set_detail(request: Request, set_id: int):
    with get_db() as conn:
        found = _set(conn, set_id)
        inside = {t["id"] for t in found["tools"]}
        return page(request, "set.html", set=found, pick=[t for t in search.tools(conn) if t["id"] not in inside])


@router.post("/sets/{set_id:int}")
def save_set(set_id: int, name: str = Form(""), notes: str = Form("")):
    with get_db(write=True) as conn:
        _set(conn, set_id)
        conn.execute("UPDATE toolsets SET name = ?, notes = ? WHERE id = ?",
                     (toolsets.clean_name(conn, name, set_id), notes.strip(), set_id))
    return go(f"/sets/{set_id}", "Set geändert.")


@router.post("/sets/{set_id:int}/add")
def add_to_set(set_id: int, add: str = Form("")):
    with get_db(write=True) as conn:
        inside = {t["id"] for t in _set(conn, set_id)["tools"]}
        found = [t for t in search.tools(conn, add) if t["id"] not in inside] if add.strip() else []
        same = [t for t in found if t["name"].casefold() == add.strip().casefold()]
        if not same and len(found) > 1:
            raise RuleError("Welches genau? " + ", ".join(t["name"] for t in found[:6]))
        if not found:
            raise RuleError(f"„{add.strip()}“ finde ich nicht im Bestand, oder es gehört schon zum Set.")
        tool = (same or found)[0]
        toolsets.add_tools(conn, set_id, [tool["id"]])
    return go(f"/sets/{set_id}", f"{tool['name']} gehört jetzt zum Set.")


@router.post("/sets/{set_id:int}/remove")
def remove_from_set(set_id: int, tool_id: int = Form(...)):
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM toolset_tools WHERE toolset_id = ? AND tool_id = ?", (set_id, tool_id))
    return go(f"/sets/{set_id}", "Aus dem Set genommen.")


@router.post("/sets/{set_id:int}/delete")
def delete_set(set_id: int):
    with get_db(write=True) as conn:
        found = _set(conn, set_id)
        conn.execute("DELETE FROM toolsets WHERE id = ?", (set_id,))
    return go("/sets", f"Set {found['name']} aufgelöst. Die Werkzeuge bleiben im Bestand.")
