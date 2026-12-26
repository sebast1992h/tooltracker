import asyncio
import io
import re

from PIL import Image

from app import config, db, reminders, telegram_bot
from tests.conftest import in_days


def png():
    out = io.BytesIO()
    Image.new("RGB", (50, 50), "blue").save(out, "PNG")
    return out.getvalue()


def test_lend_several_at_once(client, add_tool, conn):
    a, b, c = add_tool("Bohrhammer", accessories="Koffer\nBohrer"), add_tool("Säge"), add_tool("Leiter")
    page = client.get(f"/loans/new?ids={a}&ids={b}").text
    assert page.count('name="tool_id"') == 2 and "Koffer" in page
    page = client.post("/loans/form", data={"tool_id": [a, b], "add": "leiter", "contact_name": "Thomas"}).text
    assert page.count('name="tool_id"') == 3 and 'value="Thomas"' in page
    page = client.post("/loans/form", data={"tool_id": [a, b, c], "remove": c}).text
    assert page.count('name="tool_id"') == 2
    page = client.post("/loans", data={"tool_id": [a, b], "contact_name": "Thomas", "start_date": in_days(0),
                                       "due_date": in_days(7), f"has_accessories_{a}": 1, f"accessory_{a}": ["Koffer"]})
    assert "2 Werkzeuge sind jetzt bei Thomas" in page.text and "Zusammen mit" in page.text
    rows = conn.execute("SELECT batch, accessories FROM loans ORDER BY id").fetchall()
    assert rows[0]["batch"] == rows[1]["batch"] and rows[0]["accessories"] == "Koffer"
    client.post("/loans/cancel?ids=1,2")
    assert conn.execute("SELECT COUNT(*) FROM loans WHERE canceled_at IS NULL").fetchone()[0] == 0


def test_all_or_nothing(client, add_tool, lend, conn):
    a, b = add_tool("A"), add_tool("B")
    lend(b)
    response = client.post("/loans", data={"tool_id": [a, b], "contact_name": "Jens", "due_date": in_days(7)})
    assert response.status_code == 422 and conn.execute("SELECT COUNT(*) FROM loans").fetchone()[0] == 1


def test_start_without_tool(client):
    assert "Welches Werkzeug" in client.get("/loans/new?contact=Thomas").text
    assert client.post("/loans", data={"contact_name": "Thomas", "due_date": in_days(1)}).status_code == 422


def test_checklist_on_return(client, add_tool, lend, conn):
    loan = lend(add_tool("Bohrhammer", accessories="Koffer\nBohrer, 8 mm"))
    assert f'href="/loans/{loan}/return' in client.get("/").text
    client.post(f"/loans/{loan}/photo", files={"photo": ("a.png", png())})
    page = client.get(f"/loans/{loan}/return").text
    assert "Bohrer, 8 mm" in page and "Zustand bei der Übergabe" in page
    page = client.post("/loans/return", data={"ids": loan, "checked": 1, f"there_{loan}": "Koffer"},
                       files={f"photo_{loan}": ("b.png", png())})
    assert "Es fehlt: Bohrer, 8 mm" in page.text
    assert conn.execute("SELECT missing FROM loans").fetchone()[0] == "Bohrer, 8 mm"
    detail = client.get(f"/loans/{loan}").text
    assert "Bei der Rückgabe" in detail and "Bei der Übergabe" in detail and "Es fehlte" in detail
    client.post(f"/loans/reopen?ids={loan}")
    assert conn.execute("SELECT missing FROM loans").fetchone()[0] == ""


def test_return_all_together(client, add_tool, conn):
    ids = [add_tool("A", accessories="Koffer"), add_tool("B")]
    client.post("/loans", data={"tool_id": ids, "contact_name": "Jens", "due_date": in_days(7)})
    assert client.get("/loans/1/return?together=1").text.count('name="ids"') == 2
    client.post("/loans/return", data={"ids": [1, 2], "checked": 1, "there_1": "Koffer"})
    assert conn.execute("SELECT COUNT(*) FROM loans WHERE returned_at IS NOT NULL AND missing = ''").fetchone()[0] == 2


def test_deleting_tool_removes_handover_photos(client, add_tool, lend):
    tool = add_tool()
    loan = lend(tool)
    client.post(f"/loans/{loan}/photo", files={"photo": ("a.png", png())})
    client.post(f"/loans/{loan}/return")
    client.post(f"/tools/{tool}/archive")
    client.post(f"/tools/{tool}/delete")
    assert not [p for p in config.UPLOAD_DIR.iterdir() if p.is_file()]


def borrow(client, **data):
    return client.post("/borrowed", data={"name": "Rüttelplatte", "contact_name": "Meier", "location": "Garage",
                                          "start_date": in_days(-10), "due_date": in_days(0), **data})


def test_borrowed(client, conn):
    assert "Von anderen geliehen" in borrow(client).text
    assert "Geliehen von Meier, liegt hier: Garage" in client.get("/search?q=ruttel").text
    assert "Rüttelplatte" in client.get("/contacts/1").text
    assert client.post("/contacts/1/delete").status_code == 422
    client.post("/borrowed/1", data={"name": "Rüttler", "contact_name": "Meier", "start_date": in_days(-10),
                                     "due_date": in_days(5)})
    page = client.post("/borrowed/1/return").text
    assert "wieder bei Meier" in page and "Rückgängig" in page
    assert "Von anderen geliehen" not in client.get("/").text
    client.post("/borrowed/1/reopen")
    assert "Rüttler" in client.get("/").text
    assert borrow(client, due_date=in_days(-20)).status_code == 422
    client.post("/borrowed/1/delete")
    assert conn.execute("SELECT COUNT(*) FROM borrowed").fetchone()[0] == 0


def test_borrowed_reminder(client, telegram, conn):
    with db.get_db(write=True) as c:
        c.execute("UPDATE users SET telegram_chat_id = '7'")
    db.save_settings({"telegram_bot_token": "1:x"})
    borrow(client)
    telegram.calls.clear()
    assert asyncio.run(reminders.check_all())["sent"] == 1
    assert "Zurückgeben: <b>Rüttelplatte</b> an <b>Meier</b>" in telegram.texts()[0]
    assert asyncio.run(reminders.check_all())["sent"] == 0
    asyncio.run(telegram_bot.handle_callback({"id": "1", "data": "handed:1", "from": {"id": 7},
                                              "message": {"message_id": 1, "chat": {"id": 7}}}))
    assert conn.execute("SELECT returned_at FROM borrowed").fetchone()[0]


def test_calendar(client, add_tool, lend):
    lend(add_tool("Säge"), "Anna", start=-3, due=-1)
    lend(add_tool("Leiter"), "Jens", start=40, due=45)
    page = client.get("/calendar").text
    assert "Säge" in page and "Überfällig" in page
    month = in_days(40)[:7]
    assert "Leiter" in client.get(f"/calendar?month={month}").text
    for odd in ("2027-13", "abc", "1900-01", "2199-12"):
        assert client.get(f"/calendar?month={odd}").status_code == 200


def test_delete_location_with_borrowed_item(client, conn):
    borrow(client)
    assert client.post("/locations/1/delete").status_code == 200
    assert conn.execute("SELECT location_id FROM borrowed").fetchone()[0] is None


def test_pages_load(client, add_tool, lend):
    loan = lend(add_tool())
    borrow(client)
    for url in ["/calendar", "/borrowed/new?contact=Meier", "/borrowed/1/edit", f"/loans/{loan}", f"/loans/{loan}/edit",
                f"/loans/{loan}/return", "/loans/new"]:
        assert client.get(url).status_code == 200, url
    assert client.get("/borrowed/99/edit").status_code == 404
    assert client.get("/loans/99").status_code == 404


def test_every_form_target_exists(client, add_tool, lend):
    """Jeder Knopf auf jeder Seite muss auf eine vorhandene Adresse zeigen."""
    from app.main import app
    from starlette.routing import Match
    tool = add_tool("Säge", location="Garage > Regal", accessories="Koffer")
    loan = lend(tool)
    lend(tool, "Anna", start=30, due=35)
    borrow(client)
    client.post("/tools/bulk", data={"ids": [tool], "action": "set", "set_name": "Streichen"})
    client.post("/supplies", data={"name": "Dübel", "quantity": "5", "minimum": "10", "location": "Garage"})
    client.post(f"/tools/{tool}/wait", data={"contact_name": "Jens"})
    client.post(f"/tools/{tool}/defect", data={"note": "Kabel"})
    urls = ["/sets", "/sets/1", "/supplies", "/supplies/1", "/supplies/1/edit", "/scan", f"/loans/{loan}/pass",
            f"/loans/return?ids={tool}", "/search?q=streichen", "/search?q=dubel", "/", "/tools", "/tools?view=table", f"/tools/{tool}", f"/tools/{tool}/edit", "/contacts", "/contacts/1",
            "/locations", "/locations/1", f"/loans/{loan}", f"/loans/{loan}/edit", f"/loans/{loan}/return",
            "/loans/new", "/calendar", "/settings", "/account", "/people", "/import", "/borrowed/1/edit"]
    for url in urls:
        text = client.get(url).text
        found = [("POST" if "post" in f else "GET", re.search(r'action="([^"]+)"', f)[1])
                 for f in re.findall(r"<form[^>]+>", text)]
        found += [("GET", href) for href in re.findall(r'<a[^>]+href="(/[^"]*)"', text)]
        for method, target in found:
            path = re.split(r"[?#]", target)[0]
            scope = {"type": "http", "path": path, "method": method, "root_path": "", "headers": []}
            assert any(r.matches(scope)[0] == Match.FULL for r in app.routes), (url, method, target)


def test_too_large_pictures_are_refused(client, monkeypatch):
    monkeypatch.setattr("app.photos.MAX_PIXELS", 100)
    assert client.post("/tools", data={"name": "X"}, files={"photo": ("a.png", png())}).status_code == 422


def test_heic_from_iphone(client, conn):
    out = io.BytesIO()
    Image.new("RGB", (64, 64), "green").save(out, "HEIF")
    client.post("/tools", data={"name": "X"}, files={"photo": ("a.heic", out.getvalue())})
    assert conn.execute("SELECT photo_filename FROM tools").fetchone()[0].endswith(".jpg")
