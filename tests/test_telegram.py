import asyncio
import re
from datetime import date, timedelta

import pytest

from app import db, reminders, telegram_bot, telegram_dialog
from tests.conftest import in_days, sign_in

ME = 100


@pytest.fixture
def chat(client, telegram, conn):
    with db.get_db(write=True) as c:
        c.execute("UPDATE users SET telegram_chat_id = ?", (str(ME),))
    db.save_settings({"telegram_bot_token": "1:x"})

    class Chat:
        def write(self, text, sender=ME, kind="private"):
            telegram.calls.clear()
            asyncio.run(telegram_bot.handle_message({"chat": {"id": sender, "type": kind}, "text": text}))
            return self.last()

        def press(self, label, sender=ME):
            data = next(b["callback_data"] for row in self.buttons for b in row if label in b["text"])
            telegram.calls.clear()
            asyncio.run(telegram_bot.handle_callback({
                "id": "1", "data": data, "from": {"id": sender},
                "message": {"message_id": 7, "chat": {"id": sender}}}))
            return self.last()

        def last(self):
            sent = [p for m, p in telegram.calls if m in ("sendMessage", "editMessageText")]
            if not sent:
                return ""
            self.buttons = sent[-1].get("reply_markup", {}).get("inline_keyboard", [])
            assert all(len(b["callback_data"].encode()) <= 64 for row in self.buttons for b in row)
            return sent[-1]["text"]
    return Chat()


def loan_rows(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT t.name, c.name, l.due_date, l.returned_at IS NOT NULL, l.canceled_at IS NOT NULL, l.created_by "
        "FROM loans l JOIN tools t ON t.id = tool_id JOIN contacts c ON c.id = contact_id ORDER BY l.id")]


def test_step_by_step(chat, add_tool, lend, client, conn):
    add_tool("Bosch Bohrhammer", location="Werkstatt > Regal B")
    client.post("/contacts", data={"name": "Thomas"})
    text = chat.write("Bohrhammer")
    assert "Werkstatt › Regal B" in text and "An wen" in text
    assert "Bis wann" in chat.press("Thomas")
    assert "ist bis" in chat.press("2 Wochen")
    assert loan_rows(conn) == [("Bosch Bohrhammer", "Thomas", in_days(14), 0, 0, 1)]
    assert "storniert" in chat.press("Rückgängig")
    assert loan_rows(conn)[0][4] == 1


def test_short_form(chat, add_tool, client, conn):
    add_tool("Bohrhammer")
    client.post("/contacts", data={"name": "Thomas Müller"})
    assert "✅" in chat.write("Bohrhammer an Thomas, 14 Tage")
    assert loan_rows(conn) == [("Bohrhammer", "Thomas Müller", in_days(14), 0, 0, 1)]


def test_several_tools_and_new_person(chat, add_tool, conn):
    add_tool("Leiter 3 m")
    add_tool("Leiter 5 m")
    assert "Welches Werkzeug" in chat.write("leiter an Jens bis morgen")
    assert "noch kein Kontakt" in chat.press("5 m")
    assert "✅" in chat.press("Neu anlegen: Jens")
    assert loan_rows(conn) == [("Leiter 5 m", "Jens", in_days(1), 0, 0, 1)]


def test_typed_answers(chat, add_tool, conn):
    add_tool("Säge")
    chat.write("Säge")
    chat.write("Anna")
    assert "Bis wann" in chat.press("Neu anlegen")
    assert "nicht verstanden" in chat.write("irgendwann")
    assert "✅" in chat.write("10 Tage")
    assert loan_rows(conn)[0][:3] == ("Säge", "Anna", in_days(10))


def test_two_people_with_same_first_name(chat, add_tool, client, conn):
    add_tool("Säge")
    client.post("/contacts", data={"name": "Thomas Müller"})
    client.post("/contacts", data={"name": "Thomas Bauer"})
    assert "Welche Person" in chat.write("Säge an Thomas, 1 Woche")
    chat.press("Thomas Bauer")
    assert loan_rows(conn)[0][1] == "Thomas Bauer"


def test_lent_tool_shows_where_and_returns(chat, add_tool, lend, conn):
    lend(add_tool("Bohrhammer", location="Garage"), "Thomas", start=-5)
    assert "seit 5 Tagen bei <b>Thomas</b>" in chat.write("bohrhammer")
    assert "Gehört nach: Garage" in chat.write("Bohrhammer zurück")
    assert loan_rows(conn)[0][3] == 1
    assert "Rückgängig gemacht" in chat.press("Rückgängig")
    assert loan_rows(conn)[0][3] == 0
    assert "Thomas" in chat.write("Was ist verliehen?")


def test_reserved_tool_is_protected(chat, add_tool, lend, client, conn):
    lend(add_tool("Säge"), "Peter", start=5, due=10)
    assert "reserviert" in chat.write("Säge an Peter, 2 Wochen")
    assert len(loan_rows(conn)) == 1


def test_strangers_get_nothing(chat, add_tool, lend, conn):
    lend(add_tool("Säge"), "Peter")
    assert chat.write("Säge", sender=666) == ""
    assert chat.write("Säge", kind="group") == ""
    chat.write("Säge")
    assert chat.press("Zurückgegeben", sender=666) == ""
    assert loan_rows(conn)[0][3] == 0


def test_link_chat_with_one_time_code(chat, client, conn):
    page = client.post("/account/telegram").text
    code = re.search(r"start=([0-9a-f]+)", page)[1]
    assert "Hallo Sebastian" in chat.write(f"/start {code}", sender=555)
    assert conn.execute("SELECT telegram_chat_id FROM users").fetchone()[0] == "555"
    assert "nicht verbunden" in chat.write(f"/start {code}", sender=666)


def test_html_is_escaped(chat, add_tool):
    add_tool("A <b> & B")
    assert "A &lt;b&gt; &amp; B" in chat.write("A b B")
    assert "&lt;i&gt;" in chat.write("<i>")


def test_cancel(chat, add_tool, conn):
    add_tool("Säge")
    chat.write("Säge an Neu, 3 Tage")
    assert "Abgebrochen" in chat.press("Abbrechen")
    assert "abgelaufen" in chat.press("Neu") if any("Neu" in b["text"] for r in chat.buttons for b in r) else True
    assert loan_rows(conn) == []


@pytest.mark.parametrize("text,expected", [
    ("14 Tage", date(2027, 1, 9)), ("für eine Woche", date(2027, 1, 2)), ("zwei wochen", date(2027, 1, 9)),
    ("1 Monat", date(2027, 1, 26)), ("morgen", date(2026, 12, 27)), ("bis 5.1.", date(2027, 1, 5)),
    ("bis zum 28.12.", date(2026, 12, 28)), ("5. Januar", date(2027, 1, 5)), ("bis 05.02.27", date(2027, 2, 5)),
    ("bis Freitag", date(2027, 1, 1)), ("bis Samstag", date(2027, 1, 2)), ("31.2.", None), ("Quatsch", None),
    ("5.1.2020", date(2020, 1, 5)),
])
def test_parse_due(text, expected):
    assert telegram_dialog.parse_due(text, date(2026, 12, 26)) == expected  # ein Samstag


def test_month_end():
    assert telegram_dialog.add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)


# --- Gestufte Erinnerungen --------------------------------------------------------

def loan_at(days_since_start, length, created_before=False):
    start = date.today() - timedelta(days=days_since_start)
    due = start + timedelta(days=length)
    return {"state": "x", "days_until_due": (due - date.today()).days, "days_elapsed": days_since_start,
            "due_date": due.isoformat(), "start_date": start.isoformat(),
            "created_at": (start - timedelta(days=5 if created_before else 0)).isoformat() + "T10:00:00"}


def test_reminder_steps():
    kinds = [reminders.reminder_key(loan_at(day, 10), 2, 7).split(":")[0] for day in range(12)]
    assert kinds == [""] * 8 + ["soon", "soon", "due", "due"]
    keys = [reminders.reminder_key(loan_at(day, 0), 2, 7) for day in range(16)]
    assert len({k.split(":")[2] for k in keys}) == 3  # am Tag selbst, nach 7 und nach 14 Tagen
    assert reminders.reminder_key(loan_at(0, 2), 2, 7) == ""  # frisch verliehen: noch keine Vorwarnung
    assert reminders.reminder_key(loan_at(0, 9, created_before=True), 2, 7).startswith("start:")


def test_reminder_goes_to_the_lender(chat, telegram, add_tool, lend, client, conn):
    lend(add_tool("Säge"), start=-10, due=0)
    with db.get_db(write=True) as c:
        c.execute("INSERT INTO users (name, password_hash, telegram_chat_id) VALUES ('Anna', 'x', '200')")
    telegram.calls.clear()
    assert asyncio.run(reminders.check_reminders())["sent"] == 1
    assert [p["chat_id"] for m, p in telegram.calls] == [str(ME)]
    assert asyncio.run(reminders.check_reminders())["due"] == 0
    with db.get_db(write=True) as c:
        c.execute("UPDATE loans SET created_by = NULL, last_reminder_key = ''")
    telegram.calls.clear()
    asyncio.run(reminders.check_reminders())
    assert {p["chat_id"] for m, p in telegram.calls} == {str(ME), "200"}


def test_ask_page(client, add_tool, lend):
    loan = lend(add_tool("Säge & Co"), "Thomas", start=-10, due=-1)
    assert "Nummer ergänzen" in client.get(f"/loans/{loan}/ask").text
    client.post("/contacts/1", data={"name": "Thomas", "phone": "0171 / 23 45 678"})
    page = client.get(f"/loans/{loan}/ask").text
    assert "https://wa.me/491712345678?text=Hallo%20Thomas" in page and "S%C3%A4ge%20%26%20Co" in page


@pytest.mark.parametrize("text,expected", [
    ("0171 2345678", ("0171 2345678", "")), ("0171/2345678, Nachbar", ("0171/2345678", "Nachbar")),
    ("Nachbar Hausnr. 12", ("", "Nachbar Hausnr. 12")), ("", ("", "")),
])
def test_split_phone(text, expected):
    from app.phone import split_phone
    assert split_phone(text) == expected
