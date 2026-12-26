"""Verbrauchsmaterial: Mengen, Warnschwelle, Einkaufsliste."""
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from .. import locations, photos, supplies
from ..db import get_db
from ..errors import RuleError
from ..web import go, page

router = APIRouter()


@router.get("/supplies")
def supply_list(request: Request):
    with get_db() as conn:
        items = supplies.all_items(conn)
    low = [i for i in items if i["low"]]
    text = "\n".join(f"- {i['name']} ({'leer' if i['empty'] else 'noch ' + i['amount']})" for i in low)
    return page(request, "supplies.html", items=items, low=low, shopping=text)


def _item(item_id: int) -> dict:
    with get_db() as conn:
        try:
            return supplies.get(conn, item_id)
        except RuleError:
            raise HTTPException(404) from None


def _form(request: Request, item, values: dict, status: int = 200, **context):
    with get_db() as conn:
        units = [r[0] for r in conn.execute("SELECT DISTINCT unit FROM supplies WHERE unit != '' ORDER BY unit")]
        return page(request, "supply_form.html", status, item=item, values=values, units=units or ["Stück", "Packung", "m"],
                    paths=sorted(locations.paths(conn).values(), key=locations.natural), **context)


@router.get("/supplies/new")
def new_supply(request: Request):
    return _form(request, None, {"unit": "Stück"})


@router.get("/supplies/{item_id:int}")
def supply_detail(request: Request, item_id: int):
    return page(request, "supply.html", item=_item(item_id))


@router.get("/supplies/{item_id:int}/edit")
def edit_supply(request: Request, item_id: int):
    item = _item(item_id)
    return _form(request, item, {**item, "quantity": supplies.amount(item["quantity"]),
                                 "minimum": supplies.amount(item["minimum"]), "location": item["path"]})


async def _save(request: Request, item, name, quantity, unit, minimum, location, notes, photo):
    values = {"name": name, "quantity": quantity, "unit": unit, "minimum": minimum, "location": location, "notes": notes}
    try:
        if not name.strip():
            raise RuleError("Das Material braucht einen Namen.")
        count, floor = supplies.parse_amount(quantity), supplies.parse_amount(minimum, optional=True)
        picture = await photos.store(photo)
        with get_db(write=True) as conn:
            row = (name.strip()[:120], unit.strip()[:20], floor, locations.resolve(conn, location), notes.strip(),
                   picture or (item["photo_filename"] if item else ""))
            if item:
                item_id = item["id"]
                conn.execute("UPDATE supplies SET name=?, unit=?, minimum=?, location_id=?, notes=?, photo_filename=? "
                             "WHERE id=?", (*row, item_id))
            else:
                item_id = conn.execute("INSERT INTO supplies (name, unit, minimum, location_id, notes, photo_filename) "
                                       "VALUES (?,?,?,?,?,?)", row).lastrowid
            supplies.set_quantity(conn, item_id, count)
        if picture and item:
            photos.delete(item["photo_filename"])
    except RuleError as exc:
        return _form(request, item, values, 422, error=str(exc))
    return go(f"/supplies/{item_id}", f"{name.strip()} gespeichert.")


@router.post("/supplies")
async def create_supply(request: Request, name: str = Form(""), quantity: str = Form(""), unit: str = Form(""),
                        minimum: str = Form(""), location: str = Form(""), notes: str = Form(""),
                        photo: UploadFile | None = File(None)):
    return await _save(request, None, name, quantity, unit, minimum, location, notes, photo)


@router.post("/supplies/{item_id:int}")
async def save_supply(request: Request, item_id: int, name: str = Form(""), quantity: str = Form(""),
                      unit: str = Form(""), minimum: str = Form(""), location: str = Form(""), notes: str = Form(""),
                      photo: UploadFile | None = File(None)):
    return await _save(request, _item(item_id), name, quantity, unit, minimum, location, notes, photo)


@router.post("/supplies/{item_id:int}/change")
def change_supply(item_id: int, amount: str = Form("1"), direction: str = Form("take")):
    _item(item_id)
    value = supplies.parse_amount(amount)
    delta = value if direction == "add" else -value
    with get_db(write=True) as conn:
        item = supplies.change(conn, item_id, delta)
    text = f"{item['name']}: {item['amount']} da."
    if item["low"] and delta < 0:
        text += " Das wird knapp."
    return go(f"/supplies/{item_id}", text)


@router.post("/supplies/{item_id:int}/delete")
def delete_supply(item_id: int):
    item = _item(item_id)
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM supplies WHERE id = ?", (item_id,))
    photos.delete(item["photo_filename"])
    return go("/supplies", f"{item['name']} gelöscht.")
