"""Selbst Geliehenes: anlegen, ändern, zurückgeben."""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from .. import borrowed, loans, locations, photos
from ..db import get_db
from ..errors import RuleError
from ..web import go, page

router = APIRouter()


def _form(request: Request, item, values: dict, status: int = 200, **context):
    with get_db() as conn:
        return page(request, "borrowed_form.html", status, item=item, values=values,
                    contacts=conn.execute("SELECT name FROM contacts ORDER BY name COLLATE NOCASE").fetchall(),
                    paths=sorted(locations.paths(conn).values(), key=locations.natural), **context)


def _item(item_id: int) -> dict:
    with get_db() as conn:
        try:
            return borrowed.get(conn, item_id)
        except RuleError:
            raise HTTPException(404) from None


@router.get("/borrowed/new")
def new(request: Request, contact: str = ""):
    return _form(request, None, {"contact_name": contact, "start": date.today().isoformat(),
                                 "due": (date.today() + timedelta(days=14)).isoformat()})


@router.get("/borrowed/{item_id:int}/edit")
def edit(request: Request, item_id: int):
    item = _item(item_id)
    return _form(request, item, {**item, "start": item["start_date"], "due": item["due_date"], "location": item["path"]})


async def _save(request: Request, item, name, contact_name, start, due, location, notes, photo):
    try:
        if not name.strip():
            raise RuleError("Was hast du geliehen?")
        if not contact_name.strip():
            raise RuleError("Bitte gib an, wem es gehört.")
        first, last = loans.parse_range(start, due)
        picture = await photos.store(photo)
        with get_db(write=True) as conn:
            values = (name.strip(), loans.contact_id_for(conn, contact_name), locations.resolve(conn, location),
                      first.isoformat(), last.isoformat(), notes.strip(),
                      picture or (item["photo_filename"] if item else ""))
            if item:
                conn.execute("UPDATE borrowed SET name=?, contact_id=?, location_id=?, start_date=?, due_date=?, "
                             "notes=?, photo_filename=? WHERE id=?", (*values, item["id"]))
            else:
                conn.execute("INSERT INTO borrowed (name, contact_id, location_id, start_date, due_date, notes, "
                             "photo_filename, created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?)",
                             (*values, datetime.now().isoformat(timespec="seconds"), request.state.user["id"]))
        if picture and item:
            photos.delete(item["photo_filename"])
    except RuleError as exc:
        return _form(request, item, {"name": name, "contact_name": contact_name, "start": start, "due": due,
                                     "location": location, "notes": notes}, 422, error=str(exc))
    return go("/", f"{name.strip()} von {contact_name.strip()} gespeichert.")


@router.post("/borrowed")
async def create(request: Request, name: str = Form(""), contact_name: str = Form(""), start_date: str = Form(""),
                 due_date: str = Form(""), location: str = Form(""), notes: str = Form(""),
                 photo: UploadFile | None = File(None)):
    return await _save(request, None, name, contact_name, start_date, due_date, location, notes, photo)


@router.post("/borrowed/{item_id:int}")
async def save(request: Request, item_id: int, name: str = Form(""), contact_name: str = Form(""),
               start_date: str = Form(""), due_date: str = Form(""), location: str = Form(""),
               notes: str = Form(""), photo: UploadFile | None = File(None)):
    return await _save(request, _item(item_id), name, contact_name, start_date, due_date, location, notes, photo)


@router.post("/borrowed/{item_id:int}/return")
def give_back(item_id: int):
    with get_db(write=True) as conn:
        item = borrowed.give_back(conn, item_id)
    return go("/", f"{item['name']} ist wieder bei {item['contact_name']}.", undo=f"/borrowed/{item_id}/reopen")


@router.post("/borrowed/{item_id:int}/reopen")
def reopen(item_id: int):
    with get_db(write=True) as conn:
        conn.execute("UPDATE borrowed SET returned_at = NULL WHERE id = ?", (item_id,))
    return go("/", "Rückgängig gemacht.")


@router.post("/borrowed/{item_id:int}/delete")
def delete(item_id: int):
    item = _item(item_id)
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM borrowed WHERE id = ?", (item_id,))
    photos.delete(item["photo_filename"])
    return go("/", f"{item['name']} gelöscht.")
