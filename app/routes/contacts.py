"""Kontakte mit offenen und früheren Verleihen."""
from fastapi import APIRouter, Form, HTTPException, Request

from .. import borrowed, loans
from ..db import get_db
from ..errors import RuleError
from ..web import go, page

router = APIRouter()


@router.get("/contacts")
def contact_list(request: Request):
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT c.*, COUNT(l.id) AS total, "
            f"COALESCE(SUM({loans.OPEN} AND l.id IS NOT NULL), 0) AS open_count "
            f"FROM contacts c LEFT JOIN loans l ON l.contact_id = c.id "
            f"GROUP BY c.id ORDER BY c.name COLLATE NOCASE").fetchall()
    return page(request, "contacts.html", contacts=rows)


@router.post("/contacts")
def create_contact(name: str = Form(""), info: str = Form(""), phone: str = Form("")):
    with get_db(write=True) as conn:
        contact_id = loans.contact_id_for(conn, name, f"{phone} {info}")
    return go(f"/contacts/{contact_id}", "Kontakt gespeichert.")


def _contact(conn, contact_id: int):
    row = conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    if not row:
        raise HTTPException(404)
    return row


@router.get("/contacts/{contact_id:int}")
def contact_detail(request: Request, contact_id: int):
    with get_db() as conn:
        contact = _contact(conn, contact_id)
        items = loans.find(conn, "l.contact_id = ?", (contact_id,), "l.start_date DESC, l.id DESC")
        theirs = borrowed.find(conn, "b.contact_id = ?", (contact_id,))
    done = ("returned", "canceled")
    return page(request, "contact.html", contact=contact, borrowed=theirs,
                open_loans=[l for l in items if l["state"] not in done],
                history=[l for l in items if l["state"] in done])


@router.post("/contacts/{contact_id:int}")
def save_contact(contact_id: int, name: str = Form(""), info: str = Form(""), phone: str = Form("")):
    name = " ".join(name.split())
    if not name:
        raise RuleError("Der Kontakt braucht einen Namen.")
    with get_db(write=True) as conn:
        _contact(conn, contact_id)
        for row in conn.execute("SELECT id, name FROM contacts WHERE id != ?", (contact_id,)):
            if row["name"].casefold() == name.casefold():
                raise RuleError(f"Einen Kontakt namens „{row['name']}“ gibt es schon.")
        conn.execute("UPDATE contacts SET name = ?, info = ?, phone = ? WHERE id = ?",
                     (name, info.strip(), phone.strip(), contact_id))
    return go(f"/contacts/{contact_id}", "Kontakt geändert.")


@router.post("/contacts/{contact_id:int}/delete")
def delete_contact(contact_id: int):
    with get_db(write=True) as conn:
        contact = _contact(conn, contact_id)
        if conn.execute("SELECT 1 FROM loans WHERE contact_id = ?1 UNION SELECT 1 FROM borrowed WHERE contact_id = ?1",
                        (contact_id,)).fetchone():
            raise RuleError(f"{contact['name']} steht noch in der Verleih-Historie und kann nicht gelöscht werden.")
        conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
    return go("/contacts", f"{contact['name']} gelöscht.")
