"""Bestand als CSV ausgeben und einlesen (Excel, Numbers, LibreOffice)."""
import csv
import io

from . import locations
from .errors import RuleError

COLUMNS = ["ID", "Name", "Kategorie", "Lagerort", "Notiz", "Status", "Person", "Bis"]
ALIASES = {
    "id": "id", "nr": "id",
    "name": "name", "werkzeug": "name", "bezeichnung": "name", "gerät": "name", "artikel": "name",
    "kategorie": "category", "category": "category", "gruppe": "category",
    "lagerort": "location", "ort": "location", "location": "location", "standort": "location",
    "notiz": "notes", "notizen": "notes", "notes": "notes", "bemerkung": "notes", "beschreibung": "notes",
}
MAX_ROWS = 5000


def _safe(value) -> str:
    """Verhindert, dass Excel einen Text als Formel ausführt."""
    text = str(value or "")
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _plain(value: str) -> str:
    value = (value or "").strip()
    return value[1:] if value[:1] == "'" and value[1:2] in ("=", "+", "-", "@") else value


def export(tools: list[dict]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for t in tools:
        loan = t["loan"]
        status = "Defekt" if t["defect"] else "Verfügbar" if not loan else "Reserviert" if loan["state"] == "planned" else "Verliehen"
        writer.writerow([t["id"], *(_safe(v) for v in (t["name"], t["category"], t["path"], t["notes"])), status,
                         _safe(loan["contact_name"]) if loan else "", loan["due_date"] if loan else ""])
    return out.getvalue().encode("utf-8-sig")  # Excel erkennt Umlaute nur mit BOM


def decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise RuleError("Die Datei ist keine lesbare CSV-Datei.")


def plan(conn, text: str) -> list[dict]:
    """Was würde der Import tun? Ändert nichts."""
    if "\0" in text:
        raise RuleError("Das ist keine CSV-Datei. Speichere die Tabelle in Excel als „CSV UTF-8“.")
    head = text.lstrip().splitlines()[0] if text.strip() else ""
    if not head:
        raise RuleError("Die Datei ist leer.")
    delimiter = max(";\t,", key=head.count)
    reader = csv.reader(io.StringIO(text.lstrip()), delimiter=delimiter)
    try:
        lines = [line for line in reader if any(c.strip() for c in line)]
    except csv.Error:
        raise RuleError("Die Datei ist keine gültige CSV-Datei.") from None
    header = [ALIASES.get(c.strip().casefold(), "") for c in lines[0]]
    if "name" not in header:
        raise RuleError("In der ersten Zeile fehlt eine Spalte „Name“.")
    if len(lines) > MAX_ROWS:
        raise RuleError(f"Höchstens {MAX_ROWS} Zeilen auf einmal.")

    paths = locations.paths(conn)
    existing = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM tools")}

    def key(name, path):
        return " ".join(name.split()).casefold(), " ".join(path.replace(">", "›").split()).casefold()
    seen = {key(t["name"], paths.get(t["location_id"], "")) for t in existing.values() if not t["archived_at"]}
    result = []
    for number, line in enumerate(lines[1:], start=2):
        row = {field: _plain(value) for field, value in zip(header, line) if field}
        row.update(line=number, action="new", why="")
        for field in ("name", "category", "location", "notes"):
            row.setdefault(field, None)
        old = existing.get(int(row["id"])) if (row.get("id") or "").isdigit() else None
        if not row["name"]:
            row.update(action="error", why="Name fehlt")
        elif row["location"] and len([p for p in row["location"].replace(">", "›").split("›") if p.strip()]) > locations.MAX_DEPTH:
            row.update(action="error", why="Zu viele Ebenen im Lagerort")
        elif old:
            current = {"name": old["name"], "category": old["category"], "notes": old["notes"],
                       "location": paths.get(old["location_id"], "")}
            changed = [f for f, v in current.items() if row[f] is not None and row[f] != v]
            row.update(action="update" if changed else "same", why="" if changed else "Unverändert")
        elif key(row["name"], row["location"] or "") in seen:
            row.update(action="same", why="Gibt es schon")
        else:
            seen.add(key(row["name"], row["location"] or ""))
        result.append(row)
    return result


def apply(conn, rows: list[dict], spelling) -> tuple[int, int]:
    created = updated = 0
    for row in rows:
        if row["action"] not in ("new", "update"):
            continue
        values = {f: row[f] for f in ("name", "notes") if row[f] is not None}
        if row["category"] is not None:
            values["category"] = spelling(conn, row["category"])
        if row["location"] is not None:
            values["location_id"] = locations.resolve(conn, row["location"])
        if row["action"] == "new":
            conn.execute(f"INSERT INTO tools ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                         tuple(values.values()))
            created += 1
        else:
            conn.execute(f"UPDATE tools SET {', '.join(f'{c} = ?' for c in values)} WHERE id = ?",
                         (*values.values(), int(row["id"])))
            updated += 1
    return created, updated
