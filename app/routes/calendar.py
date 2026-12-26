"""Monatsansicht: was ist wann unterwegs."""
import calendar
import re
from datetime import date, timedelta

from fastapi import APIRouter, Request

from .. import borrowed, dates, loans
from ..db import get_db
from ..web import page

router = APIRouter()


@router.get("/calendar")
def month_view(request: Request, month: str = ""):
    today = date.today()
    first = today.replace(day=1)
    if re.fullmatch(r"(19|20|21)\d\d-(0[1-9]|1[0-2])", month):
        first = date.fromisoformat(month + "-01")
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    start, end = first - timedelta(days=first.weekday()), last + timedelta(days=6 - last.weekday())

    with get_db() as conn:
        entries = [{"title": l["tool_name"], "who": l["contact_name"], "state": l["state"], "item": l,
                    "url": f"/loans/{l['id']}"} for l in loans.find(conn, "l.canceled_at IS NULL")]
        entries += [{"title": b["name"], "who": f"von {b['contact_name']}", "state": "borrowed", "item": b,
                     "url": f"/borrowed/{b['id']}/edit"} for b in borrowed.find(conn, "1=1")]
    shown = []
    for entry in entries:
        item = entry["item"]
        entry["from"] = dates.parse(item["start_date"])
        if item["returned_at"]:
            entry["to"], entry["state"] = max(dates.parse(item["returned_at"]), entry["from"]), "returned"
        else:  # Überfälliges läuft bis heute weiter
            entry["to"] = max(dates.parse(item["due_date"]), today if entry["from"] <= today else entry["from"])
        if entry["from"] <= end and entry["to"] >= start:
            shown.append(entry)
    shown.sort(key=lambda x: (x["from"], x["title"]))

    days = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        entries = []
        for x in shown:
            if x["from"] <= day <= x["to"]:
                # Rot erst ab dem Tag nach der Fälligkeit
                late = x["state"] == "overdue" and day.isoformat() > x["item"]["due_date"]
                entries.append({**x, "state": "active" if x["state"] == "overdue" and not late else x["state"]})
        days.append({"date": day, "inside": day.month == first.month, "today": day == today, "entries": entries})
    return page(request, "calendar.html", weeks=[days[i:i + 7] for i in range(0, len(days), 7)],
                title=f"{dates.MONTHS[first.month - 1]} {first.year}",
                before=(first - timedelta(days=1)).strftime("%Y-%m"), after=(last + timedelta(days=1)).strftime("%Y-%m"),
                listed=[x for x in shown if x["from"] <= last and x["to"] >= first])
