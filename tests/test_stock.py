import pytest

from app import csvio, db, locations, search
from app.errors import RuleError
from tests.conftest import sign_in
from tests.test_migration import make_old_database


def names(html):
    import re
    return re.findall(r'class="cover" href="/tools/\d+">([^<]+)<', html)


def test_locations_are_created_from_path(add_tool, conn):
    add_tool("A", location="Garage > Regal B > Kiste 3")
    add_tool("B", location="garage › regal b")
    add_tool("C", location="Kiste 3")  # eindeutig, also dieselbe Kiste
    assert set(locations.paths(conn).values()) == {"Garage", "Garage › Regal B", "Garage › Regal B › Kiste 3"}


def test_move_box_with_content(client, add_tool, conn):
    add_tool("Säge", location="Garage > Kiste 1")
    box = {p: i for i, p in locations.paths(conn).items()}["Garage › Kiste 1"]
    client.post(f"/locations/{box}", data={"name": "Kiste 1", "parent": "Keller > Regal A", "notes": ""})
    assert "Keller › Regal A › Kiste 1" in client.get("/tools").text


def test_location_cannot_contain_itself(client, add_tool, conn):
    add_tool("Säge", location="Garage > Regal")
    ids = {p: i for i, p in locations.paths(conn).items()}
    response = client.post(f"/locations/{ids['Garage']}", data={"name": "Garage", "parent": "Garage > Regal"})
    assert response.status_code == 422


def test_delete_location_keeps_tools(client, add_tool, conn):
    add_tool("Säge", location="Garage > Regal")
    ids = {p: i for i, p in locations.paths(conn).items()}
    client.post(f"/locations/{ids['Garage › Regal']}/delete")
    assert conn.execute("SELECT location_id FROM tools").fetchone()[0] == ids["Garage"]


@pytest.mark.parametrize("query,expected", [
    ("stichsage", ["Stichsäge"]), ("Stichsaege", ["Stichsäge"]), ("sticksäge", ["Stichsäge"]),
    ("bohrhamer", ["Bosch Bohrhammer"]), ("garten", ["Heckenschere"]), ("regal bosch", ["Bosch Bohrhammer"]),
    ("thomas", ["Heckenschere"]), ("xyz", []), ("hammer", ["Bosch Bohrhammer"]),
])
def test_search(client, add_tool, lend, query, expected):
    add_tool("Stichsäge", category="Elektro", location="Garage")
    add_tool("Bosch Bohrhammer", category="Elektro", location="Werkstatt > Regal B")
    lend(add_tool("Heckenschere", category="Garten"), "Thomas")
    assert names(client.get("/tools", params={"q": query}).text) == expected


def test_quick_search_says_where(client, add_tool, lend):
    add_tool("Stichsäge", location="Garage > Kiste 3")
    lend(add_tool("Bohrhammer"), "Thomas", start=-21)
    assert "Garage › Kiste 3" in client.get("/search?q=stich").text
    assert "Bei Thomas, seit 21 Tagen" in client.get("/search?q=bohr").text


def test_filter_by_room_includes_boxes(client, add_tool, conn):
    add_tool("Säge", location="Garage > Kiste 1")
    add_tool("Harke", location="Schuppen")
    add_tool("Leiter")
    garage = {p: i for i, p in locations.paths(conn).items()}["Garage"]
    assert names(client.get(f"/tools?place={garage}").text) == ["Säge"]
    assert names(client.get("/tools?place=none").text) == ["Leiter"]


def test_series_keeps_place(client):
    response = client.post("/tools", data={"name": "Säge", "location": "Garage", "category": "Holz", "series": 1})
    assert 'value="Garage"' in response.text and 'value="Holz"' in response.text and "Werkzeug 2" in response.text
    assert "Rückgängig" in response.text


def test_bulk(client, add_tool, lend, conn):
    a, b, c = add_tool("A"), add_tool("B"), add_tool("C")
    client.post("/tools/bulk", data={"ids": [a, b], "action": "move", "location": "Keller > Kiste"})
    client.post("/tools/bulk", data={"ids": [a, c], "action": "category", "category": "Holz"})
    rows = conn.execute("SELECT location_id, category FROM tools ORDER BY id").fetchall()
    assert rows[0]["location_id"] == rows[1]["location_id"] and rows[2]["location_id"] is None
    assert [r["category"] for r in rows] == ["Holz", "", "Holz"]
    lend(a)
    assert client.post("/tools/bulk", data={"ids": [a, b], "action": "archive"}).status_code == 422
    assert conn.execute("SELECT COUNT(*) FROM tools WHERE archived_at IS NULL").fetchone()[0] == 3


def test_table_view_is_remembered(client, add_tool):
    add_tool()
    assert "<table>" in client.get("/tools?view=table&sort=-name").text
    assert "<table>" in client.get("/tools").text
    assert "<table>" not in client.get("/tools?view=list").text


def upload(client, data):
    return client.post("/import", files={"file": ("a.csv", data, "text/csv")})


def test_import_preview_changes_nothing_then_applies(client, conn):
    text = 'Name;Lagerort;Kategorie\r\nSäge;Garage > Kiste 1;Holz\r\n"Bohrer; groß";;holz\r\n;Keller;\r\nSäge;Garage › Kiste 1;Holz\r\n'
    preview = upload(client, text.encode("cp1252", "replace"))
    assert "<b>2 neu</b>" in preview.text
    preview = upload(client, text.encode("utf-8"))
    assert "<b>2 neu</b>" in preview.text and "1 schon vorhanden" in preview.text and "1 fehlerhaft" in preview.text
    assert conn.execute("SELECT COUNT(*) FROM tools").fetchone()[0] == 0
    client.post("/import/apply", data={"text": text})
    rows = conn.execute("SELECT name, category FROM tools ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("Säge", "Holz"), ("Bohrer; groß", "Holz")]


def test_export_can_be_imported_again(client, add_tool, conn):
    add_tool("=1+1", location="Garage > Kiste 1", notes="Zeile 1\nZeile 2")
    data = client.get("/export.csv").content
    assert data.startswith(b"\xef\xbb\xbf") and b"'=1+1" in data
    rows = csvio.plan(conn, csvio.decode(data))
    assert [r["action"] for r in rows] == ["same"]
    rows = csvio.plan(conn, csvio.decode(data.replace(b"Kiste 1", b"Kiste 2")))
    assert [r["action"] for r in rows] == ["update"]


@pytest.mark.parametrize("data", [b"", b"Foo;Bar\n1;2", b"\0\0PK", b"\xff\xfe\x00"])
def test_bad_import_files(client, data):
    assert upload(client, data).status_code == 422


def test_locations_from_old_database(telegram):
    from fastapi.testclient import TestClient
    from app.main import app
    make_old_database()
    with TestClient(app) as client, db.get_db() as conn:
        sign_in(client)
        assert sorted(locations.paths(conn).values()) == ["Schuppen", "Werkstatt Regal B"]
        assert [t["path"] for t in search.tools(conn, "harke")] == ["Schuppen"]
        assert {r[0] for r in conn.execute("SELECT category FROM tools")} == {"Elektro", "Garten", ""}
        assert client.get("/locations").status_code == 200


def test_depth_limit(conn):
    with pytest.raises(RuleError):
        locations.resolve(conn, " > ".join("abcdefgh"))


def test_new_pages_load(client, add_tool, conn):
    add_tool(location="Garage > Regal")
    for url in ["/locations", "/locations/1", "/locations/2", "/import", "/search?q=", "/search?q=gar", "/tools/new?series=1"]:
        assert client.get(url).status_code == 200, url
    assert client.get("/locations/99").status_code == 404
