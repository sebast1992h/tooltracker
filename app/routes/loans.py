"""Startseite und alle Verleih-Aktionen."""
from datetime import date, timedelta

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from .. import borrowed, dates, defects, loans, notify, phone, photos, search, toolsets, waiting
from ..db import get_db
from ..errors import RuleError
from ..web import go, page, safe_path

router = APIRouter()


@router.get("/")
def overview(request: Request):
    with get_db() as conn:
        items = loans.open_loans(conn)
        tool_count = conn.execute("SELECT COUNT(*) FROM tools WHERE archived_at IS NULL").fetchone()[0]
        ours = borrowed.open_items(conn)
        ready = waiting.ready(conn)
        queued: dict[int, list[str]] = {}
        for entry in waiting.entries(conn):
            queued.setdefault(entry["tool_id"], []).append(entry["contact_name"])
    current = [l for l in items if l["state"] != "planned"]
    for loan in current:
        loan["queue"] = queued.get(loan["tool_id"], [])
        loan["together"] = [o["tool_name"] for o in current
                            if loan["batch"] and o["batch"] == loan["batch"] and o["id"] != loan["id"]]
    return page(request, "loans.html", tool_count=tool_count, current=current, borrowed=ours, ready=ready,
                planned=sorted((l for l in items if l["state"] == "planned"), key=lambda l: l["start_date"]))


# --- Verleihen ---------------------------------------------------------------------

def _numbers(values) -> list[int]:
    return list(dict.fromkeys(int(v) for v in values if str(v).isdigit()))


def _loan_form(request: Request, tool_ids: list[int], values: dict, status: int = 200, loan=None, **context):
    with get_db() as conn:
        everything = search.tools(conn)
        chosen = [t for i in tool_ids for t in everything if t["id"] == i]
        for tool in chosen:
            tool["accessory_list"] = loans.lines(tool["accessories"])
            tool["busy"] = [] if loan else loans.find(conn, f"{loans.OPEN} AND l.tool_id = ?", (tool["id"],),
                                                      "l.start_date")
        sets = [s for s in toolsets.all_sets(conn) if s["ready"]]
        recent = conn.execute("SELECT c.name FROM contacts c JOIN loans l ON l.contact_id = c.id "
                              "GROUP BY c.id ORDER BY MAX(l.id) DESC LIMIT 6").fetchall()
        contacts = conn.execute("SELECT * FROM contacts ORDER BY name COLLATE NOCASE").fetchall()
        pictures = conn.execute("SELECT * FROM loan_photos WHERE loan_id = ? AND kind = 'out'",
                                (loan["id"],)).fetchall() if loan else []
    return page(request, "loan_form.html", status, tools=chosen, loan=loan, values=values, contacts=contacts,
                recent=[r["name"] for r in recent], pictures=pictures,
                pick=[t for t in everything if t["id"] not in tool_ids and t["usable"]], sets=sets, **context)


@router.get("/loans/new")
def new_loan(request: Request, tool: int = 0, contact: str = "", next: str = "", set: int = 0):
    ids = _numbers([tool, *request.query_params.getlist("ids")])
    ids = [i for i in ids if i]
    context = {}
    with get_db() as conn:
        if set:
            whole = toolsets.get(conn, set)
            if not whole:
                raise HTTPException(404)
            ids += [t["id"] for t in whole["ready"] if t["id"] not in ids]
            if whole["blocked"]:
                context["hint"] = "Gerade nicht dabei: " + ", ".join(toolsets.why_blocked(t) for t in whole["blocked"])
        for i in ids:
            if not conn.execute("SELECT 1 FROM tools WHERE id = ? AND archived_at IS NULL", (i,)).fetchone():
                raise HTTPException(404)
    return _loan_form(request, ids, {
        "contact_name": contact, "start": date.today().isoformat(),
        "due": (date.today() + timedelta(days=14)).isoformat()}, next=safe_path(next), **context)


def _values(form) -> dict:
    return {"contact_name": form.get("contact_name", ""), "contact_info": form.get("contact_info", ""),
            "start": form.get("start_date", ""), "due": form.get("due_date", ""), "notes": form.get("notes", "")}


@router.post("/loans/form")
async def change_selection(request: Request):
    """Werkzeug hinzufügen oder herausnehmen, ohne die übrigen Eingaben zu verlieren."""
    form = await request.form()
    ids = _numbers(form.getlist("tool_id"))
    context = {}
    if form.get("remove", "").isdigit():
        ids = [i for i in ids if i != int(form["remove"])]
    elif form.get("add", "").strip():
        with get_db() as conn:
            found = [t for t in search.tools(conn, form["add"]) if t["id"] not in ids and t["usable"]]
            whole = toolsets.by_name(conn, form["add"])
        same = [t for t in found if t["name"].casefold() == form["add"].strip().casefold()]
        if whole:
            ids += [t["id"] for t in whole["ready"] if t["id"] not in ids]
            if whole["blocked"]:
                context["hint"] = "Gerade nicht dabei: " + ", ".join(toolsets.why_blocked(t) for t in whole["blocked"])
        elif same or len(found) == 1:
            ids.append((same or found)[0]["id"])
        elif found:
            context["error"] = "Welches genau? " + ", ".join(t["name"] for t in found[:5])
        else:
            context["error"] = f"„{form['add']}“ ist nicht im Bestand, verliehen oder defekt."
    return _loan_form(request, ids, _values(form), next=safe_path(form.get("next")), **context)


@router.post("/loans")
async def create_loan(request: Request):
    form = await request.form()
    values, ids = _values(form), _numbers(form.getlist("tool_id"))
    start = values["start"] or date.today().isoformat()
    due = values["due"]
    try:
        if not due and form.get("reminder_days", "").isdigit():  # ältere Aufrufe mit Frist in Tagen
            due = (dates.parse(start) + timedelta(days=int(form["reminder_days"]))).isoformat()
        picked = {}
        for i in ids:
            if form.get(f"has_accessories_{i}"):
                picked[i] = [a for a in form.getlist(f"accessory_{i}") if a.strip()]
        with get_db(write=True) as conn:
            created = loans.create_many(
                conn, ids, picked, contact_name=values["contact_name"], start=start, due=due,
                contact_info=values["contact_info"], notes=values["notes"], user_id=request.state.user["id"])
    except (RuleError, ValueError, OverflowError) as exc:
        message = str(exc) if isinstance(exc, RuleError) else "Das Datum ist ungültig."
        return _loan_form(request, ids, {**values, "start": start}, 422, error=message, next=safe_path(form.get("next")))
    for loan in created:
        await notify.send_webhook("loan_created", loan)
    first = created[0]
    what = first["tool_name"] if len(created) == 1 else f"{len(created)} Werkzeuge"
    verb = "reserviert für" if first["state"] == "planned" else "ist jetzt bei" if len(created) == 1 else "sind jetzt bei"
    return go(safe_path(form.get("next")), f"{what} {verb} {first['contact_name']}.",
              undo="/loans/cancel?ids=" + ",".join(str(l["id"]) for l in created))


# --- Ansehen und ändern ----------------------------------------------------------------

@router.get("/loans/{loan_id:int}")
def loan_detail(request: Request, loan_id: int):
    with get_db() as conn:
        loan = loans.get(conn, loan_id)
        if not loan:
            raise HTTPException(404)
        pictures = conn.execute("SELECT * FROM loan_photos WHERE loan_id = ? ORDER BY id", (loan_id,)).fetchall()
    return page(request, "loan.html", loan=loan, missing=loans.lines(loan["missing"]),
                before=[p for p in pictures if p["kind"] == "out"], after=[p for p in pictures if p["kind"] == "in"])


@router.get("/loans/{loan_id:int}/edit")
def edit_loan(request: Request, loan_id: int, next: str = ""):
    with get_db() as conn:
        loan = loans.get(conn, loan_id)
    if not loan:
        raise HTTPException(404)
    if loan["state"] in ("returned", "canceled"):
        return go(f"/loans/{loan_id}")
    return _loan_form(request, [loan["tool_id"]], {
        "contact_name": loan["contact_name"], "start": loan["start_date"], "due": loan["due_date"],
        "notes": loan["notes"]}, loan=loan, next=safe_path(next))


@router.post("/loans/{loan_id:int}")
def save_loan(
    request: Request, loan_id: int, contact_name: str = Form(""), start_date: str = Form(""),
    due_date: str = Form(""), notes: str = Form(""), next: str = Form("/"),
):
    try:
        with get_db(write=True) as conn:
            loan = loans.update(conn, loan_id, contact_name, start_date, due_date, notes)
    except RuleError as exc:
        with get_db() as conn:
            loan = loans.get(conn, loan_id)
        if not loan:
            raise HTTPException(404) from None
        return _loan_form(request, [loan["tool_id"]], {"contact_name": contact_name, "start": start_date, "due": due_date,
                                                       "notes": notes}, 422, loan=loan, error=str(exc), next=safe_path(next))
    return go(safe_path(next), f"Verleih von {loan['tool_name']} geändert.")


@router.post("/loans/{loan_id:int}/photo")
async def add_photo(loan_id: int, photo: UploadFile | None = File(None), next: str = Form("/")):
    """Zustand bei der Übergabe festhalten."""
    with get_db() as conn:
        if not loans.get(conn, loan_id):
            raise HTTPException(404)
    name = await photos.store(photo)
    if not name:
        raise RuleError("Wähle zuerst ein Foto aus.")
    with get_db(write=True) as conn:
        conn.execute("INSERT INTO loan_photos (loan_id, kind, filename) VALUES (?, 'out', ?)", (loan_id, name))
    return go(safe_path(next), "Foto gespeichert.")


@router.post("/loans/{loan_id:int}/extend")
def extend_loan(loan_id: int, days: int = Form(7, ge=1, le=365), next: str = Form("/")):
    with get_db(write=True) as conn:
        loan = loans.extend(conn, loan_id, days)
    return go(safe_path(next), f"{loan['tool_name']} verlängert bis {dates.spoken(loan['due_date'])}.")


# --- Zurücknehmen ------------------------------------------------------------------------

@router.get("/loans/{loan_id:int}/return")
def return_page(request: Request, loan_id: int, together: int = 0, next: str = ""):
    """Checkliste für Zubehör und Zustand, auf Wunsch für alles gemeinsam Verliehene."""
    with get_db() as conn:
        loan = loans.get(conn, loan_id)
        if not loan:
            raise HTTPException(404)
        items = [loan]
        if together and loan["batch"]:
            items = [l for l in loans.find(conn, f"{loans.OPEN} AND l.batch = ?", (loan["batch"],))
                     if l["state"] != "planned"]
        for item in items:
            item["before"] = conn.execute("SELECT filename FROM loan_photos WHERE loan_id = ? AND kind = 'out'",
                                          (item["id"],)).fetchall()
    return page(request, "return.html", items=items, next=safe_path(next))


@router.get("/loans/return")
def return_scanned(request: Request, next: str = ""):
    """Mehrere Werkzeuge zurücknehmen, z. B. nach dem Scannen. Erwartet Werkzeug-IDs."""
    wanted = _numbers(request.query_params.getlist("ids"))
    with get_db() as conn:
        items = [l for l in loans.open_loans(conn) if l["tool_id"] in wanted and l["state"] != "planned"]
        for item in items:
            item["before"] = []
    return page(request, "return.html", items=items, next=safe_path(next))


@router.post("/loans/{loan_id:int}/return")
async def return_loan(request: Request, loan_id: int):
    form = await request.form()
    return await _give_back(request, form, [loan_id])


@router.post("/loans/return")
async def return_several(request: Request):
    form = await request.form()
    return await _give_back(request, form, _numbers(form.getlist("ids")))


async def _give_back(request: Request, form, ids: list[int]):
    if not ids:
        raise RuleError("Wähle mindestens ein Werkzeug aus.")
    pictures = {i: await photos.store(form.get(f"photo_{i}")) for i in ids if form.get(f"photo_{i}")}
    done = []
    with get_db(write=True) as conn:
        for i in ids:
            before = loans.get(conn, i)
            missing = []
            if before and form.get("checked"):
                there = form.getlist(f"there_{i}")
                missing = [a for a in before["accessory_list"] if a not in there]
            done.append(loans.give_back(conn, i, request.state.user["id"], missing))
            damage = form.get(f"damage_{i}", "").strip()
            if damage:
                defects.report(conn, done[-1]["tool_id"], damage, "", request.state.user["id"])
            if pictures.get(i):
                conn.execute("INSERT INTO loan_photos (loan_id, kind, filename) VALUES (?, 'in', ?)", (i, pictures[i]))
    for loan in done:
        await notify.send_webhook("loan_returned", loan)
    first = done[0]
    if len(done) == 1:
        text = f"{first['tool_name']} ist zurück von {first['contact_name']}."
        if first["tool_location"]:
            text += f" Gehört nach: {first['tool_location']}."
    else:
        text = f"{len(done)} Werkzeuge sind zurück."
    missing = [a for loan in done for a in loans.lines(loan["missing"])]
    if missing:
        text += f" Es fehlt: {', '.join(missing)}."
    text += await waiting.announce([loan["tool_id"] for loan in done])
    return go(safe_path(form.get("next")), text, undo="/loans/reopen?ids=" + ",".join(str(i) for i in ids))


# --- Direkt weitergeben ------------------------------------------------------------------

@router.get("/loans/{loan_id:int}/pass")
def pass_page(request: Request, loan_id: int, next: str = "", contact: str = ""):
    with get_db() as conn:
        loan = loans.get(conn, loan_id)
        if not loan:
            raise HTTPException(404)
        queue = waiting.entries(conn, loan["tool_id"])
    first = contact or (queue[0]["contact_name"] if queue else "")
    return _pass_form(request, loan, {"contact_name": first, "due": (date.today() + timedelta(days=14)).isoformat()},
                      next=safe_path(next))


def _pass_form(request: Request, loan: dict, values: dict, status: int = 200, **context):
    with get_db() as conn:
        contacts = conn.execute("SELECT name FROM contacts WHERE id != ? ORDER BY name COLLATE NOCASE",
                                (loan["contact_id"],)).fetchall()
        recent = [r["name"] for r in conn.execute(
            "SELECT c.name FROM contacts c JOIN loans l ON l.contact_id = c.id WHERE c.id != ? "
            "GROUP BY c.id ORDER BY MAX(l.id) DESC LIMIT 5", (loan["contact_id"],))]
        queue = [w["contact_name"] for w in waiting.entries(conn, loan["tool_id"])]
    return page(request, "pass.html", status, loan=loan, values=values, contacts=contacts,
                recent=list(dict.fromkeys(queue + recent)), queue=queue, **context)


@router.post("/loans/{loan_id:int}/pass")
async def pass_on(request: Request, loan_id: int):
    form = await request.form()
    target = safe_path(form.get("next"))
    with get_db() as conn:
        loan = loans.get(conn, loan_id)
    if not loan:
        raise HTTPException(404)
    missing = [a for a in loan["accessory_list"] if a not in form.getlist("there")]
    try:
        with get_db(write=True) as conn:
            old, new = loans.pass_on(conn, loan_id, form.get("contact_name", ""), form.get("due_date", ""),
                                     request.state.user["id"], missing, form.get("contact_info", ""))
    except RuleError as exc:
        return _pass_form(request, loan, {"contact_name": form.get("contact_name", ""), "due": form.get("due_date", "")},
                          422, error=str(exc), next=target)
    await notify.send_webhook("loan_returned", old)
    await notify.send_webhook("loan_created", new)
    return go(target, f"{new['tool_name']} ist jetzt bei {new['contact_name']} statt bei {old['contact_name']}.",
              undo=f"/loans/{new['id']}/unpass")


@router.post("/loans/{loan_id:int}/unpass")
async def undo_pass_on(loan_id: int, next: str = Form("/")):
    with get_db(write=True) as conn:
        loan = loans.undo_pass_on(conn, loan_id)
    await notify.send_webhook("loan_created", loan)
    return go(safe_path(next), f"Rückgängig gemacht: {loan['tool_name']} ist wieder bei {loan['contact_name']}.")


@router.post("/loans/cancel")
async def cancel_several(ids: str = "", next: str = Form("/")):
    with get_db(write=True) as conn:
        done = [loans.cancel(conn, i) for i in _numbers(ids.split(","))]
    if not done:
        raise HTTPException(404)
    for loan in done:
        await notify.send_webhook("loan_canceled", loan)
    what = done[0]["tool_name"] if len(done) == 1 else f"{len(done)} Werkzeuge"
    return go(safe_path(next), f"{what} für {done[0]['contact_name']} storniert.", undo=f"/loans/reopen?ids={ids}")


@router.post("/loans/{loan_id:int}/cancel")
async def cancel_loan(loan_id: int, next: str = Form("/")):
    return await cancel_several(str(loan_id), next)


@router.post("/loans/reopen")
async def reopen_several(ids: str = "", next: str = Form("/")):
    with get_db(write=True) as conn:
        done = [loans.reopen(conn, i) for i in _numbers(ids.split(","))]
    if not done:
        raise HTTPException(404)
    for loan in done:
        await notify.send_webhook("loan_created", loan)
    what = done[0]["tool_name"] if len(done) == 1 else f"{len(done)} Werkzeuge"
    return go(safe_path(next), f"Rückgängig gemacht: {what} bei {done[0]['contact_name']}.")


@router.post("/loans/{loan_id:int}/reopen")
async def reopen_loan(loan_id: int, next: str = Form("/")):
    return await reopen_several(str(loan_id), next)


@router.get("/loans/{loan_id:int}/ask")
def ask_for_return(request: Request, loan_id: int, next: str = ""):
    """Freundliche Nachricht an die Person, die das Werkzeug hat."""
    with get_db() as conn:
        loan = loans.get(conn, loan_id)
    if not loan:
        raise HTTPException(404)
    if loan["days_until_due"] < 0:
        middle = f"brauchst du „{loan['tool_name']}“ noch? Ich könnte es wieder gebrauchen."
    else:
        middle = (f"denkst du an „{loan['tool_name']}“? Ausgemacht war der {dates.spoken(loan['due_date'])}. "
                  "Sag einfach Bescheid, falls du es länger brauchst.")
    text = f"Hallo {loan['contact_name']}, {middle} Viele Grüße, {request.state.user['name']}"
    return page(request, "ask.html", loan=loan, text=text, next=safe_path(next),
                number=phone.international(loan["contact_phone"]))
