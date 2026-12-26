"""Kalender-Abo im iCalendar-Format (RFC 5545) für Apple, Google und Outlook."""
from datetime import datetime, timedelta, timezone

from . import borrowed, dates, loans


def _escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,") \
        .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "")


def _fold(line: str) -> str:
    """Zeilen dürfen höchstens 75 Byte lang sein, ohne Umlaute zu zerteilen."""
    parts, current = [], ""
    for char in line:
        if len((current + char).encode()) > (75 if not parts else 74):
            parts.append(current)
            current = ""
        current += char
    return "\r\n ".join([*parts, current])


def build(conn, base: str) -> str:
    """Reservierungen als Zeitraum, Rückgaben als einzelner Tag."""
    events = []
    for loan in loans.open_loans(conn):
        url = f"{base}/loans/{loan['id']}"
        note = "\n".join(p for p in (loan["notes"], f"Zubehör: {', '.join(loan['accessory_list'])}"
                                     if loan["accessory_list"] else "") if p)
        if loan["state"] == "planned":
            events.append((f"loan-{loan['id']}", f"Reserviert: {loan['tool_name']} für {loan['contact_name']}",
                           loan["start_date"], loan["due_date"], note, url))
        else:
            events.append((f"loan-{loan['id']}", f"Rückgabe: {loan['tool_name']} von {loan['contact_name']}",
                           loan["due_date"], loan["due_date"], note, url))
    for item in borrowed.open_items(conn):
        events.append((f"borrowed-{item['id']}", f"Zurückgeben: {item['name']} an {item['contact_name']}",
                       item["due_date"], item["due_date"], item["notes"], f"{base}/borrowed/{item['id']}/edit"))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ToolTracker//DE", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             "X-WR-CALNAME:ToolTracker", "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"]
    for uid, title, first, last, note, url in events:
        end = dates.parse(last) + timedelta(days=1)  # das Ende zählt nicht mehr mit
        lines += ["BEGIN:VEVENT", f"UID:{uid}@tooltracker", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{dates.parse(first):%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}",
                  f"SUMMARY:{_escape(title)}"]
        if note:
            lines.append(f"DESCRIPTION:{_escape(note)}")
        lines += [f"URL:{url}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
