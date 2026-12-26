"""Feste Sets: Werkzeuge, die meistens zusammen gebraucht werden."""
from . import search
from .errors import RuleError


def clean_name(conn, name: str, ignore: int = 0) -> str:
    name = " ".join(name.split())[:80]
    if not name:
        raise RuleError("Das Set braucht einen Namen.")
    for row in conn.execute("SELECT id, name FROM toolsets WHERE id != ?", (ignore,)):
        if row["name"].casefold() == name.casefold():
            raise RuleError(f"Ein Set namens „{row['name']}“ gibt es schon.")
    return name


def add_tools(conn, set_id: int, tool_ids: list[int]) -> None:
    for tool_id in tool_ids:
        if conn.execute("SELECT 1 FROM tools WHERE id = ? AND archived_at IS NULL", (tool_id,)).fetchone():
            conn.execute("INSERT OR IGNORE INTO toolset_tools (toolset_id, tool_id) VALUES (?, ?)", (set_id, tool_id))


def create(conn, name: str, tool_ids: list[int]) -> int:
    set_id = conn.execute("INSERT INTO toolsets (name) VALUES (?)", (clean_name(conn, name),)).lastrowid
    add_tools(conn, set_id, tool_ids)
    return set_id


def all_sets(conn) -> list[dict]:
    """Alle Sets mit ihren Werkzeugen und deren Zustand."""
    tools = {t["id"]: t for t in search.tools(conn)}
    members: dict[int, list[dict]] = {}
    for row in conn.execute("SELECT * FROM toolset_tools"):
        if row["tool_id"] in tools:
            members.setdefault(row["toolset_id"], []).append(tools[row["tool_id"]])
    result = []
    for row in conn.execute("SELECT * FROM toolsets ORDER BY name COLLATE NOCASE"):
        own = sorted(members.get(row["id"], []), key=lambda t: t["name"].casefold())
        result.append({**dict(row), "tools": own, "ready": [t for t in own if t["usable"]],
                       "blocked": [t for t in own if not t["usable"]]})
    return result


def get(conn, set_id: int) -> dict | None:
    return next((s for s in all_sets(conn) if s["id"] == set_id), None)


def by_name(conn, name: str) -> dict | None:
    wanted = search.normalize(" ".join(name.split()))
    return next((s for s in all_sets(conn) if search.normalize(s["name"]) == wanted), None) if wanted else None


def why_blocked(tool: dict) -> str:
    if tool["away"]:
        return f"{tool['name']} (bei {tool['loan']['contact_name']})"
    return f"{tool['name']} (defekt)"
