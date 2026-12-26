"""Werkzeugbestand: Liste, Suche, Detailseite, Bearbeiten, Archiv, Import und Export."""
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from .. import borrowed, csvio, defects, loans, locations, photos, search, supplies, toolsets, waiting
from ..db import get_db
from ..errors import RuleError
from ..web import go, page, safe_path

router = APIRouter()
VIEW = "tt_view"
SORTS = {
    "name": lambda t: locations.natural(t["name"]),
    "category": lambda t: (not t["category"], t["category"].casefold(), locations.natural(t["name"])),
    "place": lambda t: (not t["path"], locations.natural(t["path"]), locations.natural(t["name"])),
    "status": lambda t: (not t["defect"], not t["away"], t["loan"]["due_date"] if t["loan"] else "9", locations.natural(t["name"])),
}


def categories(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT category FROM tools WHERE category != '' ORDER BY category COLLATE NOCASE")]


def same_spelling(conn, value: str) -> str:
    """Vorhandene Schreibweise übernehmen, damit nicht „Garten“ und „garten“ entstehen."""
    value = " ".join(value.split())
    return next((c for c in categories(conn) if c.casefold() == value.casefold()), value)


@router.get("/tools")
def tool_list(request: Request, q: str = "", category: str = "", place: str = "", status: str = "",
              sort: str = "", view: str = ""):
    view = view if view in ("list", "table") else request.cookies.get(VIEW, "list")
    with get_db() as conn:
        tools = search.tools(conn, q, archived=status == "archived")
        total = conn.execute("SELECT COUNT(*) FROM tools WHERE archived_at IS "
                             + ("NOT NULL" if status == "archived" else "NULL")).fetchone()[0]
        if category:
            tools = [t for t in tools if t["category"] == category]
        if place == "none":
            tools = [t for t in tools if not t["location_id"]]
        elif place.isdigit():
            inside = locations.subtree(conn, int(place))
            tools = [t for t in tools if t["location_id"] in inside]
        if status == "available":
            tools = [t for t in tools if t["usable"]]
        elif status == "loaned":
            tools = [t for t in tools if t["away"]]
        elif status == "defect":
            tools = [t for t in tools if t["defect"]]
        context = {"categories": categories(conn), "places": locations.tree(conn),
                   "paths": sorted(locations.paths(conn).values(), key=locations.natural)}
    column = sort.lstrip("-")
    if column in SORTS:
        tools.sort(key=SORTS[column], reverse=sort.startswith("-"))
    filters = {"q": q, "category": category, "place": place, "status": status}
    keep = urlencode({k: v for k, v in filters.items() if v})
    response = page(request, "tools.html", tools=tools, total=total, filters=filters, sort=sort,
                    keep=keep, view="table" if view == "table" else "list", **context)
    if request.query_params.get("view"):
        response.set_cookie(VIEW, view, max_age=31536000, samesite="lax", httponly=True)
    return response


@router.get("/search")
def quick_search(request: Request, q: str = ""):
    """Sofortsuche: Wo ist es, oder bei wem?"""
    with get_db() as conn:
        terms = search.words(q)
        tools = search.tools(conn, q) if terms else []
        lent_to_us = [b for b in borrowed.open_items(conn)
                      if terms and search.score(terms, [(5, b["name"]), (3, b["contact_name"])]) >= 14 * len(terms)]
        def matches(*fields):
            return bool(terms) and search.score(terms, [(5, f) for f in fields]) >= 14 * len(terms)
        found_sets = [s for s in toolsets.all_sets(conn) if matches(s["name"])]
        material = [s for s in supplies.all_items(conn) if matches(s["name"], s["path"])]
        contacts = [c for c in conn.execute("SELECT * FROM contacts ORDER BY name COLLATE NOCASE")
                    if terms and search.score(terms, [(1, c["name"])]) >= 7 * len(terms)]
        places = [{"id": i, "path": p} for i, p in locations.paths(conn).items()
                  if terms and search.score(terms, [(1, p.split(locations.SEPARATOR)[-1])]) >= 7 * len(terms)]
    return page(request, "search_results.html", q=q, tools=tools[:8], more=max(0, len(tools) - 8),
                contacts=contacts[:3], places=places[:3], borrowed=lent_to_us[:3],
                sets=found_sets[:3], supplies=material[:5])


def _form(request: Request, tool, values: dict, status_code: int = 200, **context):
    with get_db() as conn:
        return page(request, "tool_form.html", status_code, tool=tool, values=values, categories=categories(conn),
                    paths=sorted(locations.paths(conn).values(), key=locations.natural), **context)


@router.get("/tools/new")
def new_tool(request: Request, series: int = 0, location: str = "", category: str = "", name: str = ""):
    return _form(request, None, {"location": location, "category": category, "name": name}, series=series)


async def _save(request: Request, tool, name, category, location, notes, photo, remove_photo=False, series=0,
                accessories=""):
    """Anlegen oder ändern. Bei Fehlern kommt das ausgefüllte Formular zurück."""
    try:
        if not name.strip():
            raise RuleError("Das Werkzeug braucht einen Namen.")
        new_photo = await photos.store(photo)
        old_photo = tool["photo_filename"] if tool else ""
        with get_db(write=True) as conn:
            values = (name.strip(), same_spelling(conn, category), locations.resolve(conn, location),
                      notes.strip(), "\n".join(loans.lines(accessories)),
                      new_photo or ("" if remove_photo else old_photo))
            if tool:
                tool_id = tool["id"]
                conn.execute("UPDATE tools SET name=?, category=?, location_id=?, notes=?, accessories=?, photo_filename=? "
                             "WHERE id=?", (*values, tool_id))
            else:
                tool_id = conn.execute("INSERT INTO tools (name, category, location_id, notes, accessories, "
                                       "photo_filename) VALUES (?,?,?,?,?,?)", values).lastrowid
        if old_photo and (new_photo or remove_photo):
            photos.delete(old_photo)
    except RuleError as exc:
        return _form(request, tool, {"name": name, "category": category, "location": location, "notes": notes,
                                     "accessories": accessories},
                     422, error=str(exc), series=series)
    if series:
        query = urlencode({"series": series + 1, "location": location, "category": category})
        return go(f"/tools/new?{query}", f"{name.strip()} angelegt.", undo=f"/tools/{tool_id}/archive")
    return go(f"/tools/{tool_id}", "Änderungen gespeichert." if tool else f"{name.strip()} angelegt.")


@router.post("/tools")
async def create_tool(request: Request, name: str = Form(""), category: str = Form(""), location: str = Form(""),
                      notes: str = Form(""), photo: UploadFile | None = File(None), series: int = Form(0),
                      accessories: str = Form("")):
    return await _save(request, None, name, category, location, notes, photo, series=series, accessories=accessories)


@router.post("/tools/bulk")
def bulk(ids: list[int] = Form([]), action: str = Form(""), location: str = Form(""), category: str = Form(""),
         set_name: str = Form(""), next: str = Form("/tools?view=table")):
    target = safe_path(next)
    if not ids:
        raise RuleError("Wähle zuerst mindestens ein Werkzeug aus.")
    marks = ",".join("?" * len(ids))
    with get_db(write=True) as conn:
        if action == "move":
            place = locations.resolve(conn, location)
            if not place:
                raise RuleError("Gib den neuen Lagerort an.")
            count = conn.execute(f"UPDATE tools SET location_id = ? WHERE id IN ({marks})", (place, *ids)).rowcount
            text = f"{count} Werkzeuge liegen jetzt in: {locations.paths(conn)[place]}."
        elif action == "category":
            if not category.strip():
                raise RuleError("Gib die neue Kategorie an.")
            count = conn.execute(f"UPDATE tools SET category = ? WHERE id IN ({marks})",
                                 (same_spelling(conn, category), *ids)).rowcount
            text = f"Kategorie von {count} Werkzeugen geändert."
        elif action == "set":
            existing = toolsets.by_name(conn, set_name)
            if existing:
                toolsets.add_tools(conn, existing["id"], ids)
            set_id = existing["id"] if existing else toolsets.create(conn, set_name, ids)
            target, text = f"/sets/{set_id}", "Set gespeichert."
        elif action == "archive":
            busy = loans.find(conn, f"{loans.OPEN} AND l.tool_id IN ({marks})", ids)
            if busy:
                raise RuleError("Noch verliehen oder reserviert: "
                                + ", ".join(sorted({l["tool_name"] for l in busy})) + ".")
            count = conn.execute(f"UPDATE tools SET archived_at = CURRENT_TIMESTAMP WHERE id IN ({marks})",
                                 ids).rowcount
            text = f"{count} Werkzeuge liegen jetzt im Archiv."
        else:
            raise RuleError("Diese Aktion gibt es nicht.")
    return go(target, text)


def _tool(tool_id: int) -> dict:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM tools WHERE id = ?", (tool_id,)).fetchone()
        if not row:
            raise HTTPException(404)
        return dict(row, path=locations.paths(conn).get(row["location_id"], ""))


@router.get("/tools/{tool_id:int}")
def tool_detail(request: Request, tool_id: int):
    tool = _tool(tool_id)
    with get_db() as conn:
        items = loans.find(conn, "l.tool_id = ?", (tool_id,), "l.start_date DESC, l.id DESC")
        damage = defects.history(conn, tool_id)
        queue = waiting.entries(conn, tool_id)
        contacts = conn.execute("SELECT name FROM contacts ORDER BY name COLLATE NOCASE").fetchall()
        in_sets = conn.execute("SELECT s.* FROM toolsets s JOIN toolset_tools m ON m.toolset_id = s.id "
                               "WHERE m.tool_id = ? ORDER BY s.name", (tool_id,)).fetchall()
    done = ("returned", "canceled")
    return page(request, "tool.html", tool=tool, queue=queue, contacts=contacts, in_sets=in_sets,
                defect=next((d for d in damage if not d["fixed_at"]), None),
                repairs=[d for d in damage if d["fixed_at"]],
                current=[l for l in items if l["state"] not in (*done, "planned")],
                planned=[l for l in reversed(items) if l["state"] == "planned"],
                history=[l for l in items if l["state"] in done])


@router.get("/tools/{tool_id:int}/edit")
def edit_tool(request: Request, tool_id: int):
    tool = _tool(tool_id)
    return _form(request, tool, dict(tool, location=tool["path"]))


@router.post("/tools/{tool_id:int}")
async def save_tool(request: Request, tool_id: int, name: str = Form(""), category: str = Form(""),
                    location: str = Form(""), notes: str = Form(""),
                    photo: UploadFile | None = File(None), remove_photo: bool = Form(False),
                    accessories: str = Form("")):
    return await _save(request, _tool(tool_id), name, category, location, notes, photo, remove_photo,
                       accessories=accessories)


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
        pictures = [r[0] for r in conn.execute("SELECT filename FROM loan_photos p JOIN loans l ON l.id = p.loan_id "
                                               "WHERE l.tool_id = ?", (tool_id,))]
        pictures += [r[0] for r in conn.execute("SELECT photo_filename FROM defects WHERE tool_id = ?", (tool_id,))]
        conn.execute("DELETE FROM tools WHERE id = ?", (tool_id,))
    for name in (tool["photo_filename"], *pictures):
        photos.delete(name)
    return go("/tools?status=archived", f"{tool['name']} endgültig gelöscht.")


@router.post("/tools/{tool_id:int}/defect")
async def report_defect(request: Request, tool_id: int, note: str = Form(""), photo: UploadFile | None = File(None),
                        next: str = Form("")):
    picture = await photos.store(photo)
    with get_db(write=True) as conn:
        tool = defects.report(conn, tool_id, note, picture, request.state.user["id"])
        planned = defects.reserved(conn, tool_id)
    text = f"{tool['name']} ist bis zur Reparatur gesperrt."
    if planned:
        text += f" Achtung: für {planned[0]['contact_name']} reserviert."
    return go(safe_path(next, f"/tools/{tool_id}"), text, undo=f"/tools/{tool_id}/fixed")


@router.post("/tools/{tool_id:int}/fixed")
async def repaired(tool_id: int, note: str = Form("")):
    with get_db(write=True) as conn:
        tool = defects.fix(conn, tool_id, note)
    return go(f"/tools/{tool_id}", f"{tool['name']} ist wieder verleihbar.{await waiting.announce([tool_id])}")


@router.post("/tools/{tool_id:int}/wait")
def join_waitlist(request: Request, tool_id: int, contact_name: str = Form(""), notes: str = Form("")):
    with get_db(write=True) as conn:
        entry = waiting.add(conn, tool_id, contact_name, notes, request.state.user["id"])
    return go(f"/tools/{tool_id}", f"{entry['contact_name']} steht auf der Warteliste.", undo=f"/waitlist/{entry['id']}/remove")


@router.post("/waitlist/{entry_id:int}/remove")
def leave_waitlist(entry_id: int, next: str = Form("/")):
    with get_db(write=True) as conn:
        waiting.finish(conn, entry_id)
    return go(safe_path(next), "Von der Warteliste genommen.")


@router.get("/export.csv")
def export_csv():
    with get_db() as conn:
        data = csvio.export(search.tools(conn))
    name = f"werkzeuge-{date.today().isoformat()}.csv"
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/import")
def import_page(request: Request):
    return page(request, "import.html", rows=None)


@router.post("/import")
async def import_preview(request: Request, file: UploadFile | None = File(None)):
    try:
        text = csvio.decode(await file.read() if file else b"")
        with get_db() as conn:
            rows = csvio.plan(conn, text)
    except RuleError as exc:
        return page(request, "import.html", 422, rows=None, error=str(exc))
    counts = {a: sum(r["action"] == a for r in rows) for a in ("new", "update", "same", "error")}
    return page(request, "import.html", rows=rows, counts=counts, text=text)


@router.post("/import/apply")
def import_apply(text: str = Form(...)):
    with get_db(write=True) as conn:
        created, updated = csvio.apply(conn, csvio.plan(conn, text), same_spelling)
    return go("/tools", f"Import fertig: {created} neu, {updated} geändert.")
