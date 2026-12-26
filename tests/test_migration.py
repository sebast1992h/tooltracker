"""Eine Datenbank aus der ersten Version muss ohne Datenverlust weiterlaufen."""
import sqlite3

from fastapi.testclient import TestClient

from app import config, db
from app.main import app
from tests.conftest import in_days, sign_in, wipe


def make_old_database():
    wipe()
    old = sqlite3.connect(config.DB_PATH)
    for statement in db.BASE_SCHEMA:
        old.execute(statement)
    old.execute("INSERT INTO settings VALUES ('telegram_bot_token', '1:alt')")
    old.executemany("INSERT INTO tools (name, category, location) VALUES (?,?,?)", [
        ("Bohrhammer", "Elektro", "Werkstatt Regal B"), ("Schere", "Garten", "Schuppen"),
        ("Harke", "garten", "schuppen"), ("Leiter", "", "")])
    old.execute("INSERT INTO contacts (name, info) VALUES ('Thomas', '0171 2345678')")
    old.executemany("INSERT INTO loans (tool_id, contact_id, start_date, reminder_days, returned_at) VALUES (?,1,?,?,?)", [
        (1, in_days(-46), 30, None), (2, in_days(-90), 14, in_days(-80)), (2, in_days(20), 7, in_days(-1))])
    old.commit()
    old.close()


def test_old_database_is_upgraded(telegram):
    make_old_database()
    with TestClient(app) as client:
        assert client.get("/", follow_redirects=False).headers["location"] == "/setup"
        sign_in(client)
        assert "überfällig" in client.get("/").text
        assert client.get("/tools").status_code == 200
        with db.get_db() as conn:
            rows = conn.execute("SELECT * FROM loans ORDER BY id").fetchall()
            assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
            assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
            contact = conn.execute("SELECT * FROM contacts").fetchone()
        assert rows[0]["due_date"] == in_days(-16)
        assert rows[1]["returned_at"] and not rows[1]["canceled_at"]
        assert rows[2]["canceled_at"] and not rows[2]["returned_at"]  # war eine Stornierung
        assert (contact["phone"], contact["info"]) == ("0171 2345678", "")
        assert db.get_settings()["telegram_bot_token"] == "1:alt"
    copies = list(config.BACKUP_DIR.glob("vor-update-0-*.db"))
    assert len(copies) == 1
    assert sqlite3.connect(copies[0]).execute("SELECT COUNT(*) FROM tools").fetchone()[0] == 4
