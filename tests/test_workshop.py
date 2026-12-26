import asyncio
import re

import pytest

from app import calendar_feed, db, reminders, supplies
from app.errors import RuleError
from tests.conftest import in_days
from tests.test_telegram import chat, loan_rows  # noqa: F401


def rows(conn, sql):
    return [tuple(r) for r in conn.execute(sql)]


# --- Defekt ---------------------------------------------------------------------------

def test_defect_blocks_lending_until_fixed(client, add_tool, lend, conn):
    tool = add_tool("Bohrhammer")
    assert "gesperrt" in client.post(f"/tools/{tool}/defect", data={"note": "Kabel <b>ab</b>"}).text
    client.post(f"/tools/{tool}/defect", data={"note": "Akku auch"})
    page = client.get(f"/tools/{tool}").text
    assert "Kabel &lt;b&gt;ab&lt;/b&gt;" in page and "Akku auch" in page and "Repariert" in page
    lend(tool, expect=422)
    assert "Bohrhammer" not in client.get("/tools?status=available").text.split('class="tools"')[-1].split("</ul>")[0] \
        or "Kein Werkzeug" in client.get("/tools?status=available").text
    assert "Bohrhammer" in client.get("/tools?status=defect").text
    client.post(f"/tools/{tool}/fixed")
    lend(tool)
    assert "Reparaturen" in client.get(f"/tools/{tool}").text
    assert conn.execute("SELECT COUNT(*) FROM defects").fetchone()[0] == 1


def test_damage_on_return(client, add_tool, lend):
    tool = add_tool()
    loan = lend(tool)
    client.post("/loans/return", data={"ids": loan, "checked": 1, f"damage_{loan}": "Griff gebrochen"})
    assert "Griff gebrochen" in client.get(f"/tools/{tool}").text


def test_defect_does_not_block_running_loan(client, add_tool, lend, conn):
    tool = add_tool()
    loan = lend(tool)
    client.post(f"/tools/{tool}/defect", data={"note": "x"})
    assert client.post(f"/loans/{loan}/extend", data={"days": 3}).status_code == 200
    assert client.post(f"/loans/{loan}/return").status_code == 200
    assert client.post(f"/loans/{loan}/reopen").status_code == 200


# --- Sets -------------------------------------------------------------------------------

def test_set_lends_what_is_there(client, add_tool, lend, conn):
    a, b, c, d = add_tool("Rolle"), add_tool("Pinsel"), add_tool("Leiter"), add_tool("Plane")
    client.post("/tools/bulk", data={"ids": [a, b, c], "action": "set", "set_name": "Streichen"})
    client.post("/sets/1/add", data={"add": "plane"})
    lend(b, "Anna")
    client.post(f"/tools/{c}/defect", data={"note": "wackelt"})
    assert "2 von 4 da" in client.get("/sets").text
    page = client.get("/loans/new?set=1").text
    assert page.count('name="tool_id"') == 2 and "Pinsel (bei Anna)" in page and "Leiter (defekt)" in page
    page = client.post("/loans/form", data={"add": "streichen"}).text
    assert page.count('name="tool_id"') == 2
    client.post("/sets/1/remove", data={"tool_id": d})
    client.post("/sets/1/delete")
    assert conn.execute("SELECT COUNT(*) FROM tools").fetchone()[0] == 4


def test_set_names_are_unique(client, add_tool, conn):
    a, b = add_tool("A"), add_tool("B")
    client.post("/tools/bulk", data={"ids": [a], "action": "set", "set_name": "Garten"})
    client.post("/tools/bulk", data={"ids": [b], "action": "set", "set_name": "garten"})  # ergänzt
    assert rows(conn, "SELECT COUNT(*) FROM toolset_tools") == [(2,)]
    assert client.post("/sets", data={"name": "GARTEN"}).status_code == 422


# --- Weitergeben ---------------------------------------------------------------------------

def test_pass_on_and_undo(client, add_tool, lend, conn):
    loan = lend(add_tool("Säge", accessories="Koffer\nBlatt"), "Thomas", start=-5)
    page = client.post(f"/loans/{loan}/pass", data={"contact_name": "Anna", "due_date": in_days(7), "there": "Koffer"})
    assert "ist jetzt bei Anna statt bei Thomas" in page.text
    sql = ("SELECT c.name, l.returned_at IS NOT NULL, l.missing, l.accessories FROM loans l "
           "JOIN contacts c ON c.id = l.contact_id ORDER BY l.id")
    assert rows(conn, sql) == [("Thomas", 1, "Blatt", "Koffer\nBlatt"), ("Anna", 0, "", "Koffer")]
    client.post("/loans/2/unpass")
    state = rows(conn, "SELECT returned_at, canceled_at IS NOT NULL, passed_to FROM loans ORDER BY id")
    assert state == [(None, 0, None), (None, 1, None)]


def test_pass_on_respects_reservations(client, add_tool, lend, conn):
    tool = add_tool()
    loan = lend(tool, "Thomas", start=0, due=3)
    lend(tool, "Peter", start=5, due=9)
    response = client.post(f"/loans/{loan}/pass", data={"contact_name": "Anna", "due_date": in_days(6)})
    assert response.status_code == 422 and "Peter" in response.text
    assert conn.execute("SELECT returned_at FROM loans WHERE id = ?", (loan,)).fetchone()[0] is None  # nichts halb gespeichert
    assert client.post(f"/loans/{loan}/pass", data={"contact_name": "thomas", "due_date": in_days(2)}).status_code == 422


# --- Warteliste --------------------------------------------------------------------------------

def test_waiting_list(client, add_tool, lend, conn, telegram):
    with db.get_db(write=True) as c:
        c.execute("UPDATE users SET telegram_chat_id = '7'")
    db.save_settings({"telegram_bot_token": "1:x"})
    tool = add_tool("Säge")
    loan = lend(tool, "Thomas")
    client.post(f"/tools/{tool}/wait", data={"contact_name": "Anna", "notes": "eilt"})
    assert client.post(f"/tools/{tool}/wait", data={"contact_name": "anna"}).status_code == 422
    assert client.post(f"/tools/{tool}/wait", data={"contact_name": "Thomas"}).status_code == 422
    client.post(f"/tools/{tool}/wait", data={"contact_name": "Jens"})
    assert "Wartet darauf: Anna, Jens" in client.get("/").text
    telegram.calls.clear()
    assert "Anna wartet auf Säge" in client.post(f"/loans/{loan}/return").text
    assert "<b>Anna</b> wartet darauf" in telegram.texts()[-1] and "eilt" in telegram.texts()[-1]
    assert "jetzt da" in client.get("/").text
    lend(tool, "Anna")
    assert rows(conn, "SELECT c.name FROM waitlist w JOIN contacts c ON c.id = contact_id WHERE done_at IS NULL") == [("Jens",)]


def test_no_message_while_defect(client, add_tool, lend):
    tool = add_tool("Säge")
    loan = lend(tool)
    client.post(f"/tools/{tool}/wait", data={"contact_name": "Anna"})
    page = client.post("/loans/return", data={"ids": loan, "checked": 1, f"damage_{loan}": "ab"}).text
    assert "Anna wartet auf" not in page
    assert "Anna wartet auf Säge" in client.post(f"/tools/{tool}/fixed").text


# --- Verbrauchsmaterial ----------------------------------------------------------------------------

@pytest.mark.parametrize("text,value", [("20", 20), ("2,5", 2.5), ("1.000", 1000), ("1.000,5", 1000.5), ("0", 0), (" 3 ", 3)])
def test_amounts(text, value):
    assert supplies.parse_amount(text) == value


@pytest.mark.parametrize("text", ["", "-3", "viel", "1e9", "nan", "99999999"])
def test_bad_amounts(text):
    with pytest.raises(RuleError):
        supplies.parse_amount(text)


def test_supplies_warn_once(client, telegram, conn):
    with db.get_db(write=True) as c:
        c.execute("UPDATE users SET telegram_chat_id = '7'")
    db.save_settings({"telegram_bot_token": "1:x"})
    client.post("/supplies", data={"name": "Dübel 8 mm", "quantity": "12", "unit": "Stück", "minimum": "10", "location": "Keller"})
    telegram.calls.clear()
    assert asyncio.run(reminders.check_all())["due"] == 0
    assert "9 Stück da. Das wird knapp" in client.post("/supplies/1/change", data={"amount": "3", "direction": "take"}).text
    assert client.post("/supplies/1/change", data={"amount": "99", "direction": "take"}).status_code == 422
    assert asyncio.run(reminders.check_all())["sent"] == 1
    assert "Dübel 8 mm" in telegram.texts()[-1] and "noch 9 Stück" in telegram.texts()[-1]
    assert asyncio.run(reminders.check_all())["sent"] == 0
    client.post("/supplies/1/change", data={"amount": "50", "direction": "add"})
    client.post("/supplies/1/change", data={"amount": "55", "direction": "take"})
    assert asyncio.run(reminders.check_all())["sent"] == 1  # nach dem Auffüllen wieder scharf
    assert "Dübel" in client.get("/locations/1").text
    client.post("/locations/1/delete")
    assert conn.execute("SELECT location_id FROM supplies").fetchone()[0] is None


# --- Kalender-Abo --------------------------------------------------------------------------------------

def test_calendar_feed(client, add_tool, lend, conn):
    lend(add_tool("Säge; groß, neu", accessories="Koffer"), "Anna", start=0, due=5)
    lend(add_tool("Leiter mit einem sehr langen Namen für die Überprüfung der Zeilenlänge"), "Jens", start=10, due=12)
    link = re.search(r'data-copy="http://testserver(/calendar/[\w-]+\.ics)"', client.post("/account/calendar").text)[1]
    client.cookies.clear()
    answer = client.get(link)
    assert answer.headers["content-type"].startswith("text/calendar")
    text = answer.text
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    plain = text.replace("\r\n ", "")
    assert "SUMMARY:Rückgabe: Säge\\; groß\\, neu von Anna" in plain and "SUMMARY:Reserviert: Leiter" in plain
    assert f"DTSTART;VALUE=DATE:{in_days(10).replace('-', '')}" in plain and f"DTEND;VALUE=DATE:{in_days(13).replace('-', '')}" in plain
    assert plain.count("BEGIN:VEVENT") == plain.count("END:VEVENT") == 2
    assert client.get("/calendar/falsch.ics").status_code == 404
    assert client.get("/calendar/.ics", follow_redirects=False).status_code in (303, 404)
    with db.get_db(write=True) as c:
        c.execute("UPDATE users SET disabled_at = 'x'")
    assert client.get(link).status_code == 404


def test_fold_keeps_umlauts():
    line = "SUMMARY:" + "ü" * 100
    assert calendar_feed._fold(line).replace("\r\n ", "") == line


# --- Scanner ----------------------------------------------------------------------------------------------

def test_scan_lookup_and_actions(client, add_tool, lend, conn):
    a, b = add_tool("Säge", location="Garage > Kiste 1"), add_tool("Feile")
    lend(b, "Anna")
    client.post("/tools/bulk", data={"ids": [a, b], "action": "set", "set_name": "Holz"})
    assert client.get(f"/scan/item?kind=t&id={a}").json()["tools"][0]["text"] == "Garage › Kiste 1"
    assert len(client.get("/scan/item?kind=s&id=1").json()["tools"]) == 2
    assert client.get("/scan/item?kind=o&id=1").json()["path"] == "Garage"
    missing = client.get("/scan/item?kind=t&id=99")
    assert missing.status_code == 404 and "Etikett" in missing.json()["message"]
    page = client.get(f"/loans/return?ids={a}&ids={b}").text
    assert page.count('name="ids"') == 1 and "Zurück von Anna" in page
    client.post("/tools/bulk", data={"ids": [a, b], "action": "move", "location": "Garage", "next": "/scan"})
    assert rows(conn, "SELECT DISTINCT location_id FROM tools") == [(1,)]
    client.cookies.clear()
    assert client.get(f"/scan/item?kind=t&id={a}").status_code == 401


# --- Telegram ---------------------------------------------------------------------------------------------------

def test_telegram_defect(chat, add_tool, conn):
    add_tool("Bohrhammer")
    assert "gesperrt" in chat.write("Bohrhammer defekt: Kabel gebrochen")
    assert "Kabel gebrochen" in chat.write("Bohrhammer")
    assert "wieder verleihbar" in chat.press("Repariert")
    assert "An wen" in chat.write("Bohrhammer")


def test_telegram_set(chat, add_tool, lend, client, conn):
    ids = [add_tool("Rolle"), add_tool("Pinsel"), add_tool("Plane")]
    client.post("/tools/bulk", data={"ids": ids, "action": "set", "set_name": "Streichen"})
    lend(ids[2], "Anna")
    text = chat.write("streichen")
    assert "Pinsel, Rolle" in text and "Plane (bei Anna)" in text
    chat.write("Anna")
    done = chat.press("1 Woche")
    assert "✅ Set <b>Streichen</b>" in done and "Nicht dabei: Plane" in done
    assert len(loan_rows(conn)) == 3
    assert "2 Werkzeuge" in chat.press("Rückgängig")
    assert [r[4] for r in loan_rows(conn)] == [0, 1, 1]


def test_telegram_pass_on(chat, add_tool, lend, client, conn):
    lend(add_tool("Säge"), "Thomas", start=-3)
    client.post("/contacts", data={"name": "Anna"})
    chat.write("Säge")
    assert "weitergeben" in chat.press("Weitergeben")
    assert not any("Thomas" in b["text"] for row in chat.buttons for b in row)  # hat es ja schon
    chat.press("Anna")
    assert "bei <b>Anna</b>" in chat.press("1 Woche")
    assert [(r[1], r[3]) for r in loan_rows(conn)] == [("Thomas", 1), ("Anna", 0)]
    assert "wieder bei Thomas" in chat.press("Rückgängig")
    assert [(r[1], r[3], r[4]) for r in loan_rows(conn)] == [("Thomas", 0, 0), ("Anna", 0, 1)]


def test_telegram_waiting_and_shopping(chat, add_tool, lend, client, conn):
    tool = add_tool("Säge")
    lend(tool, "Thomas")
    client.post(f"/tools/{tool}/wait", data={"contact_name": "Anna"})
    assert "Anna</b> wartet darauf" in chat.write("Säge zurück")
    assert "Bis wann" in chat.press("An Anna verleihen")
    chat.press("1 Woche")
    assert loan_rows(conn)[-1][1] == "Anna"
    assert "genug" in chat.write("/einkaufen")
    client.post("/supplies", data={"name": "Schrauben", "quantity": "0", "minimum": "1"})
    assert "Schrauben</b>: leer" in chat.write("/einkaufen")
