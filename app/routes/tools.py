"""Werkzeugbestand: Liste, Detailseite, Bearbeiten, Archiv."""
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from .. import loans, photos
from ..db import get_db
from ..loans import RuleError
from ..web import go, page

router = APIRouter()


def known_values(conn, column: str) -> list[str]:
    assert column in ("category", "location")
    return [r[0] for r in conn.execute(
        f"SELECT DISTINCT {column} FROM tools WHERE {column} != '' AND archived_at IS NULL "
        f"ORDER BY {column} COLLATE NOCASE")]


def same_spelling(conn, column: str, value: str) -> str:
    """Vorhandene Schreibweise übernehmen, damit nicht „Garten“ und „garten“ entstehen."""
    value = " ".join(value.split())
    return next((v for v in known_values(conn, column) if v.casefold() == value.casefold()), value)


@router.get("/tools")
def tool_list(request: Request, q: str = "", category: str = "", location: str = "", status: str = ""):
    with get_db() as conn:
        archived = "NOT NULL" if status == "archived" else "NULL"
        rows = conn.execute(
            f"SELECT * FROM tools WHERE archived_at IS {archived} ORDER BY name COLLATE NOCASE").fetchall()
        by_tool: dict[int, dict] = {}
        for loan in loans.open_loans(conn):
            best = by_tool.get(loan["tool_id"])
            if not best or (best["state"] == "planned" and loan["state"] != "planned"):
                by_tool[loan["tool_id"]] = loan
        tools = []
        for row in rows:
            tool = dict(row, loan=by_tool.get(row["id"]))
            away = bool(tool["loan"]) and tool["loan"]["state"] != "planned"
            text = " ".join([tool["name"], tool["notes"], tool["category"], tool["location"],
                             tool["loan"]["contact_name"] if tool["loan"] else ""]).casefold()
            if all(word in text for word in q.casefold().split()) \
                    and (not category or tool["category"] == category) \
                    and (not location or tool["location"] == location) \
                    and not (status == "available" and away) and not (status == "loaned" and not away):
                tools.append(tool)
        context = {"categories": known_values(conn, "category"), "locations": known_values(conn, "location")}
    return page(request, "tools.html", tools=tools, total=len(rows),
                filters={"q": q, "category": category, "location": location, "status": status}, **context)


@router.get("/tools/new")
def new_tool(request: Request):
    with get_db() as conn:
        return page(request, "tool_form.html", tool=None, values={},
                    categories=known_values(conn, "category"), locations=known_values(conn, "location"))


async def _save(request: Request, tool, name, category, location, notes, photo, remove_photo=False):
    """Anlegen oder ändern. Bei Fehlern kommt das ausgefüllte Formular zurück."""
    new_photo = ""
    try:
        if not name.strip():
            raise RuleError("Das Werkzeug braucht einen Namen.")
        new_photo = await photos.store(photo)
        old_photo = tool["photo_filename"] if tool else ""
        with get_db(write=True) as conn:
            values = (name.strip(), same_spelling(conn, "category", category),
                      same_spelling(conn, "location", location), notes.strip(),
                      new_photo or ("" if remove_photo else old_photo))
            if tool:
                tool_id = tool["id"]
                conn.execute("UPDATE tools SET name=?, category=?, location=?, notes=?, photo_filename=? "
                             "WHERE id=?", (*values, tool_id))
            else:
                tool_id = conn.execute("INSERT INTO tools (name, category, location, notes, photo_filename) "
                                       "VALUES (?,?,?,?,?)", values).lastrowid
        if old_photo and (new_photo or remove_photo):
            photos.delete(old_photo)
        return go(f"/tools/{tool_id}", "Änderungen gespeichert." if tool else f"{name.strip()} angelegt.")
    except RuleError as exc:
        with get_db() as conn:
            return page(request, "tool_form.html", 422, tool=tool, error=str(exc),
                        values={"name": name, "category": category, "location": location, "notes": notes},
                        categories=known_values(conn, "category"), locations=known_values(conn, "location"))


@router.post("/tools")
async def create_tool(request: Request, name: str = Form(""), category: str = Form(""),
                      location: str = Form(""), notes: str = Form(""), photo: UploadFile | None = File(None)):
    return await _save(request, None, name, category, location, notes, photo)


def _tool(tool_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM tools WHERE id = ?", (tool_id,)).fetchone()
    if not row:
        raise HTTPException(404)
    return row


@router.get("/tools/{tool_id:int}")
def tool_detail(request: Request, tool_id: int):
    tool = _tool(tool_id)
    with get_db() as conn:
        items = loans.find(conn, "l.tool_id = ?", (tool_id,), "l.start_date DESC, l.id DESC")
    done = ("returned", "canceled")
    return page(request, "tool.html", tool=tool,
                current=[l for l in items if l["state"] not in (*done, "planned")],
                planned=[l for l in reversed(items) if l["state"] == "planned"],
                history=[l for l in items if l["state"] in done])


@router.get("/tools/{tool_id:int}/edit")
def edit_tool(request: Request, tool_id: int):
    tool = _tool(tool_id)
    with get_db() as conn:
        return page(request, "tool_form.html", tool=tool, values=dict(tool),
                    categories=known_values(conn, "category"), locations=known_values(conn, "location"))


@router.post("/tools/{tool_id:int}")
async def save_tool(request: Request, tool_id: int, name: str = Form(""), category: str = Form(""),
                    location: str = Form(""), notes: str = Form(""),
                    photo: UploadFile | None = File(None), remove_photo: bool = Form(False)):
    return await _save(request, _tool(tool_id), name, category, location, notes, photo, remove_photo)


@router.post("/tools/{tool_id:int}/archive")
def archive_tool(tool_id: int):
    with get_db(write=True) as conn:
        open_items = loans.find(conn, f"{loans.OPEN} AND l.tool_id = ?", (tool_id,))
        if open_items:
            raise RuleError(f"„{open_items[0]['tool_name']}“ ist noch verliehen oder reserviert "
                            f"({open_items[0]['contact_name']}). Schließe das zuerst ab.")
        conn.execute("UPDATE tools SET archived_at = CURRENT_TIMESTAMP WHERE id = ?", (tool_id,))
    return go("/tools", f"{_tool(tool_id)['name']} liegt jetzt im Archiv.", undo=f"/tools/{tool_id}/restore")


@router.post("/tools/{tool_id:int}/restore")
def restore_tool(tool_id: int):
    with get_db(write=True) as conn:
        conn.execute("UPDATE tools SET archived_at = NULL WHERE id = ?", (tool_id,))
    return go(f"/tools/{tool_id}", f"{_tool(tool_id)['name']} ist wieder im Bestand.")


@router.post("/tools/{tool_id:int}/delete")
def delete_tool(tool_id: int):
    tool = _tool(tool_id)
    if not tool["archived_at"]:
        raise RuleError("Endgültig löschen geht nur aus dem Archiv.")
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM tools WHERE id = ?", (tool_id,))
    photos.delete(tool["photo_filename"])
    return go("/tools?status=archived", f"{tool['name']} endgültig gelöscht.")
