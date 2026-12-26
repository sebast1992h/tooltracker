"""Suche über Name, Notiz, Kategorie, Lagerort und Person, tolerant bei Tippfehlern."""
import re
import unicodedata

from . import defects, loans, locations


def normalize(text: str) -> str:
    """Klein, ohne Akzente; ä, ae und a gelten als gleich."""
    text = (text or "").casefold().replace("ß", "ss")
    for pair, single in (("ä", "a"), ("ae", "a"), ("ö", "o"), ("oe", "o"), ("ü", "u"), ("ue", "u")):
        text = text.replace(pair, single)
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalize(text))


def _distance(a: str, b: str, limit: int) -> int:
    """Tippfehler zwischen zwei Wörtern (auch vertauschte Buchstaben), höchstens limit + 1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before, last = [], list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        row = [i]
        for j, cb in enumerate(b, 1):
            cost = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
        if min(row) > limit:
            return limit + 1
        before, last = last, row
    return last[-1]


def score(query: list[str], fields: list[tuple[int, str]]) -> int:
    """0 = kein Treffer. Jedes Suchwort muss irgendwo vorkommen."""
    prepared = [(weight, normalize(text), words(text)) for weight, text in fields if text]
    total = 0
    for term in query:
        best = 0
        limit = 0 if len(term) < 4 else 1 if len(term) < 7 else 2
        for weight, text, parts in prepared:
            if any(p.startswith(term) for p in parts):
                points = 10
            elif term in text:
                points = 7
            elif limit and any(_distance(term, p[:len(term) + limit] if len(p) > len(term) + limit else p, limit) <= limit
                               for p in parts):
                points = 1
            else:
                continue
            best = max(best, points * weight)
        if not best:
            return 0
        total += best
    return total


def tools(conn, query: str = "", archived: bool = False) -> list[dict]:
    """Werkzeuge mit Pfad und aktuellem Verleih, bei einer Suche die besten Treffer zuerst."""
    paths = locations.paths(conn)
    by_tool: dict[int, dict] = {}
    for loan in loans.open_loans(conn):
        best = by_tool.get(loan["tool_id"])
        if not best or (best["state"] == "planned" and
                        (loan["state"] != "planned" or loan["start_date"] < best["start_date"])):
            by_tool[loan["tool_id"]] = loan
    broken = defects.open_defects(conn)
    waiting = dict(conn.execute("SELECT tool_id, COUNT(*) FROM waitlist WHERE done_at IS NULL GROUP BY tool_id").fetchall())
    terms = words(query)
    found = []
    for row in conn.execute(f"SELECT * FROM tools WHERE archived_at IS {'NOT ' if archived else ''}NULL"):
        tool = dict(row, loan=by_tool.get(row["id"]), path=paths.get(row["location_id"], ""))
        tool["away"] = bool(tool["loan"]) and tool["loan"]["state"] != "planned"
        tool["defect"] = broken.get(row["id"])
        tool["waiting"] = waiting.get(row["id"], 0)
        tool["usable"] = not tool["away"] and not tool["defect"] and not tool["archived_at"]
        tool["score"] = score(terms, [
            (5, tool["name"]), (3, tool["category"]), (3, tool["path"]),
            (3, tool["loan"]["contact_name"] if tool["loan"] else ""), (2, tool["notes"]),
        ]) if terms else 1
        if tool["score"]:
            found.append(tool)
    found.sort(key=lambda t: (-t["score"], locations.natural(t["name"])))
    # Genaue Treffer schlagen Vermutungen: Tippfehler-Treffer nur zeigen, wenn es nichts Besseres gibt.
    if terms and found and found[0]["score"] >= 14 * len(terms):
        found = [t for t in found if t["score"] >= 14 * len(terms)] or found
    return found
