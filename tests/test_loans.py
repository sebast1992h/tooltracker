import asyncio
import io

import pytest
from PIL import Image

from app import backup, config, db, reminders, telegram_bot
from tests.conftest import in_days


def test_name_with_apostrophe_can_be_lent(client, add_tool, lend):
    tool = add_tool("Zimmermann's <b>Hammer</b>")
    html = client.get("/tools").text
    assert f"/loans/new?tool={tool}" in html and "<b>Hammer" not in html
    lend(tool)
    assert "Thomas" in client.get("/").text


def test_no_double_loan(add_tool, lend):
    tool = add_tool()
    lend(tool)
    lend(tool, "Jens", expect=422)


def test_reservation_blocks_only_its_period(add_tool, lend):
    tool = add_tool()
    lend(tool, "Peter", start=60, due=67)
    lend(tool, "Anna", start=0, due=10)
    lend(tool, "Jens", start=65, due=70, expect=422)
    lend(tool, "Jens", start=68, due=70)


def test_overdue_tool_cannot_be_reserved(add_tool, lend):
    tool = add_tool()
    lend(tool, start=-20, due=-5)
    lend(tool, "Jens", start=5, due=6, expect=422)


def test_return_and_undo(client, add_tool, lend, conn):
    loan = lend(add_tool())
    page = client.post(f"/loans/{loan}/return")
    assert "ist zurück von Thomas" in page.text and f"/loans/{loan}/reopen" in page.text
    client.post(f"/loans/{loan}/reopen")
    assert conn.execute("SELECT returned_at FROM loans").fetchone()[0] is None


def test_second_return_does_not_change_date(client, add_tool, lend):
    loan = lend(add_tool())
    client.post(f"/loans/{loan}/return")
    assert client.post(f"/loans/{loan}/return").status_code == 422


def test_cancel_is_not_a_return(client, add_tool, lend, conn):
    loan = lend(add_tool(), start=10, due=20)
    assert client.post(f"/loans/{loan}/return").status_code == 422
    client.post(f"/loans/{loan}/cancel")
    row = conn.execute("SELECT * FROM loans").fetchone()
    assert row["canceled_at"] and not row["returned_at"]


def test_extend_overdue_counts_from_today(client, add_tool, lend, conn):
    loan = lend(add_tool(), start=-40, due=-10)
    client.post(f"/loans/{loan}/extend", data={"days": 7})
    assert conn.execute("SELECT due_date FROM loans").fetchone()[0] == in_days(7)


@pytest.mark.parametrize("start,due", [("kaputt", in_days(3)), (in_days(5), in_days(1)), ("", "")])
def test_bad_dates_show_form_again(client, add_tool, start, due):
    response = client.post("/loans", data={"tool_id": add_tool(), "contact_name": "Jens",
                                           "start_date": start, "due_date": due})
    assert response.status_code == 422 and "Jens" in response.text


def test_edit_loan(client, add_tool, lend, conn):
    loan = lend(add_tool())
    client.post(f"/loans/{loan}", data={"contact_name": "Anna", "start_date": in_days(0),
                                        "due_date": in_days(3), "notes": "mit Koffer"})
    row = conn.execute("SELECT l.*, c.name FROM loans l JOIN contacts c ON c.id = contact_id").fetchone()
    assert (row["name"], row["due_date"], row["notes"], row["reminder_days"]) == ("Anna", in_days(3), "mit Koffer", 3)


def test_contacts_ignore_case(add_tool, lend, conn):
    lend(add_tool("A"), "Thomas")
    lend(add_tool("B"), " thomas ")
    assert conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0] == 1


def test_archive_instead_of_delete(client, add_tool, lend, conn):
    tool = add_tool()
    loan = lend(tool)
    assert client.post(f"/tools/{tool}/archive").status_code == 422
    assert client.post(f"/tools/{tool}/delete").status_code == 422
    client.post(f"/loans/{loan}/return")
    client.post(f"/tools/{tool}/archive")
    assert conn.execute("SELECT COUNT(*) FROM loans").fetchone()[0] == 1
    assert "Bohrhammer" not in client.get("/tools").text
    assert "Bohrhammer" in client.get("/tools?status=archived").text
    client.post(f"/tools/{tool}/restore")
    assert "Bohrhammer" in client.get("/tools").text


def test_edit_tool_keeps_photo(client, add_tool, conn):
    tool = add_tool()
    picture = io.BytesIO()
    Image.new("RGB", (2400, 1200), "red").save(picture, "PNG")
    client.post(f"/tools/{tool}", data={"name": "Neu"}, files={"photo": ("a.png", picture.getvalue())})
    name = conn.execute("SELECT photo_filename FROM tools").fetchone()[0]
    assert Image.open(config.UPLOAD_DIR / name).size == (1600, 800)
    assert client.get(f"/uploads/thumbs/{name}").headers["content-type"] == "image/jpeg"
    client.post(f"/tools/{tool}", data={"name": "Neuer"})
    assert conn.execute("SELECT photo_filename FROM tools").fetchone()[0] == name
    client.post(f"/tools/{tool}", data={"name": "Neuer", "remove_photo": "true"})
    assert not (config.UPLOAD_DIR / name).exists()


def test_only_images_are_stored_and_served(client):
    response = client.post("/tools", data={"name": "X"}, files={"photo": ("x.jpg", b"<script>1</script>")})
    assert response.status_code == 422 and "kein lesbares Foto" in response.text
    (config.UPLOAD_DIR / "alt.html").write_text("<script>1</script>")
    assert client.get("/uploads/alt.html").status_code == 404
    assert client.get("/uploads/..%2ftools.db").status_code == 404


def test_same_category_spelling(add_tool, conn):
    add_tool("A", category="Garten")
    add_tool("B", category="garten ")
    assert [r[0] for r in conn.execute("SELECT DISTINCT category FROM tools")] == ["Garten"]


def test_redirect_stays_inside(client, add_tool, lend):
    loan = lend(add_tool())
    response = client.post(f"/loans/{loan}/extend", data={"next": "//boese.example"}, follow_redirects=False)
    assert response.headers["location"] == "/"


def setup_telegram():
    db.save_settings({"telegram_bot_token": "123:geheim", "telegram_chat_id": "42"})


def test_token_is_never_shown(client):
    setup_telegram()
    page = client.get("/settings").text
    assert "123:geheim" not in page and "heim" in page
    client.post("/settings", data={"telegram_chat_id": "42", "reminder_time": "07:30"})
    assert db.get_settings()["telegram_bot_token"] == "123:geheim"
    assert db.get_settings()["reminder_hour"] == "7"


def test_reminder_is_only_ticked_off_when_delivered(client, add_tool, lend, telegram, conn):
    lend(add_tool("A < B & C"), start=-10, due=-1)
    result = client.post("/reminders/test").json()
    assert not result["ok"] and result["sent_reminders"] == 0 and "eingerichtet" in result["message"]
    setup_telegram()
    telegram.fail = True
    assert asyncio.run(reminders.check_reminders())["failed"] == 1
    assert conn.execute("SELECT last_reminded_date FROM loans").fetchone()[0] is None
    telegram.fail = False
    assert asyncio.run(reminders.check_reminders())["sent"] == 1
    assert "A &lt; B &amp; C" in telegram.texts()[-1]
    assert asyncio.run(reminders.check_reminders())["due"] == 0


def press(data, chat=42):
    asyncio.run(telegram_bot.handle_callback({
        "id": "1", "data": data, "from": {"id": chat},
        "message": {"message_id": 5, "chat": {"id": chat}, "text": "Alt"}}))


def test_telegram_return_sends_webhook(add_tool, lend, conn, client, monkeypatch):
    setup_telegram()
    events = []

    async def fake(event, loan):
        events.append((event, loan["tool_name"]))
        return True, ""
    monkeypatch.setattr("app.notify.send_webhook", fake)
    loan = lend(add_tool())
    events.clear()
    press(f"return:{loan}", chat=666)
    assert conn.execute("SELECT returned_at FROM loans").fetchone()[0] is None
    press(f"return:{loan}")
    press(f"return:{loan}")
    assert events == [("loan_returned", "Bohrhammer")]


def test_summary_keeps_its_fields(client, add_tool, lend):
    lend(add_tool(), start=-10, due=-1)
    data = client.get("/api/summary").json()
    assert (data["total_tools"], data["loaned_count"], data["overdue_count"], data["planned_count"]) == (1, 1, 1, 0)
    assert {"tool_name", "contact_name", "start_date", "reminder_days", "due_date", "state",
            "days_elapsed", "days_until_due", "status_label"} <= data["active_loans"][0].keys()


def test_backup(client, add_tool):
    add_tool()
    assert backup.create().exists() and backup.latest()["count"] == 1
    assert client.get("/backup.zip").content[:2] == b"PK"


def test_all_pages_load(client, add_tool, lend):
    tool = add_tool(category="Garten", location="Schuppen > Regal")
    loan = lend(tool)
    lend(tool, "Anna", start=30, due=40)
    for url in ["/", "/tools", "/tools?q=thom", "/tools/new", f"/tools/{tool}", f"/tools/{tool}/edit", "/contacts",
                "/contacts/1", f"/loans/new?tool={tool}", f"/loans/{loan}/edit", "/settings", "/healthz"]:
        assert client.get(url).status_code == 200, url
    assert client.get("/tools/999").status_code == 404
    assert client.get("/gibtsnicht").status_code == 404
