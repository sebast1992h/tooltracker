"""Startseite und alle Verleih-Aktionen."""
from datetime import date, timedelta

from fastapi import APIRouter, Form, HTTPException, Request

from .. import dates, loans, notify, phone
from ..db import get_db
from ..errors import RuleError
from ..web import go, page, safe_path

router = APIRouter()


@router.get("/")
def overview(request: Request):
    with get_db() as conn:
        items = loans.open_loans(conn)
        tool_count = conn.execute("SELECT COUNT(*) FROM tools WHERE archived_at IS NULL").fetchone()[0]
    return page(request, "loans.html", tool_count=tool_count,
                current=[l for l in items if l["state"] != "planned"],
                planned=sorted((l for l in items if l["state"] == "planned"), key=lambda l: l["start_date"]))


def _form_context(conn, **values) -> dict:
    recent = conn.execute(
        "SELECT c.name FROM contacts c JOIN loans l ON l.contact_id = c.id "
        "GROUP BY c.id ORDER BY MAX(l.id) DESC LIMIT 6").fetchall()
    return {
        "recent": [r["name"] for r in recent],
        "contacts": conn.execute("SELECT * FROM contacts ORDER BY name COLLATE NOCASE").fetchall(),
        "values": values,
    }


@router.get("/loans/new")
def new_loan(request: Request, tool: int, contact: str = "", next: str = ""):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM tools WHERE id = ? AND archived_at IS NULL", (tool,)).fetchone()
        if not row:
            raise HTTPException(404)
        context = _form_context(conn, contact_name=contact, start=date.today().isoformat(),
                                due=(date.today() + timedelta(days=14)).isoformat())
        busy = loans.find(conn, f"{loans.OPEN} AND l.tool_id = ?", (tool,), "l.start_date")
    return page(request, "loan_form.html", tool=row, loan=None, busy=busy,
                next=safe_path(next, "/"), **context)


@router.post("/loans")
async def create_loan(
    request: Request, tool_id: int = Form(...), contact_name: str = Form(""),
    contact_info: str = Form(""), start_date: str = Form(""), due_date: str = Form(""),
    reminder_days: str = Form(""), notes: str = Form(""), next: str = Form("/"),
):
    start_date = start_date or date.today().isoformat()
    try:
        if not due_date and reminder_days.isdigit():  # ältere Aufrufe mit Frist in Tagen
            due_date = (dates.parse(start_date) + timedelta(days=int(reminder_days))).isoformat()
        with get_db(write=True) as conn:
            loan = loans.create(conn, tool_id, contact_name, start_date, due_date, contact_info, notes,
                                request.state.user["id"])
    except (RuleError, ValueError) as exc:
        message = str(exc) if isinstance(exc, RuleError) else "Das Datum ist ungültig."
        with get_db() as conn:
            row = conn.execute("SELECT * FROM tools WHERE id = ?", (tool_id,)).fetchone()
            if not row:
                raise HTTPException(404) from None
            context = _form_context(conn, contact_name=contact_name, contact_info=contact_info,
                                    start=start_date, due=due_date, notes=notes)
            busy = loans.find(conn, f"{loans.OPEN} AND l.tool_id = ?", (tool_id,), "l.start_date")
        return page(request, "loan_form.html", 422, tool=row, loan=None, busy=busy, error=message,
                    next=safe_path(next), **context)
    await notify.send_webhook("loan_created", loan)
    verb = "reserviert für" if loan["state"] == "planned" else "ist jetzt bei"
    return go(safe_path(next), f"{loan['tool_name']} {verb} {loan['contact_name']}.",
              undo=f"/loans/{loan['id']}/cancel")


@router.get("/loans/{loan_id:int}/edit")
def edit_loan(request: Request, loan_id: int, next: str = ""):
    with get_db() as conn:
        loan = loans.get(conn, loan_id)
        if not loan:
            raise HTTPException(404)
        context = _form_context(conn, contact_name=loan["contact_name"], start=loan["start_date"],
                                due=loan["due_date"], notes=loan["notes"])
        tool = conn.execute("SELECT * FROM tools WHERE id = ?", (loan["tool_id"],)).fetchone()
    return page(request, "loan_form.html", tool=tool, loan=loan, busy=[], next=safe_path(next), **context)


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
            context = _form_context(conn, contact_name=contact_name, start=start_date, due=due_date, notes=notes)
            tool = conn.execute("SELECT * FROM tools WHERE id = ?", (loan["tool_id"],)).fetchone()
        return page(request, "loan_form.html", 422, tool=tool, loan=loan, busy=[], error=str(exc),
                    next=safe_path(next), **context)
    return go(safe_path(next), f"Verleih von {loan['tool_name']} geändert.")


@router.post("/loans/{loan_id:int}/return")
async def return_loan(request: Request, loan_id: int, next: str = Form("/")):
    with get_db(write=True) as conn:
        loan = loans.give_back(conn, loan_id, request.state.user["id"])
    await notify.send_webhook("loan_returned", loan)
    place = f" Gehört nach: {loan['tool_location']}." if loan["tool_location"] else ""
    return go(safe_path(next), f"{loan['tool_name']} ist zurück von {loan['contact_name']}.{place}",
              undo=f"/loans/{loan_id}/reopen")


@router.post("/loans/{loan_id:int}/cancel")
async def cancel_loan(loan_id: int, next: str = Form("/")):
    with get_db(write=True) as conn:
        loan = loans.cancel(conn, loan_id)
    await notify.send_webhook("loan_canceled", loan)
    return go(safe_path(next), f"{loan['tool_name']} für {loan['contact_name']} storniert.",
              undo=f"/loans/{loan_id}/reopen")


@router.post("/loans/{loan_id:int}/reopen")
async def reopen_loan(loan_id: int, next: str = Form("/")):
    with get_db(write=True) as conn:
        loan = loans.reopen(conn, loan_id)
    await notify.send_webhook("loan_created", loan)
    return go(safe_path(next), f"Rückgängig gemacht: {loan['tool_name']} bei {loan['contact_name']}.")


@router.post("/loans/{loan_id:int}/extend")
def extend_loan(loan_id: int, days: int = Form(7, ge=1, le=365), next: str = Form("/")):
    with get_db(write=True) as conn:
        loan = loans.extend(conn, loan_id, days)
    return go(safe_path(next), f"{loan['tool_name']} verlängert bis {dates.spoken(loan['due_date'])}.")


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
