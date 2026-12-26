import os
import tempfile

# Vor dem Import der App setzen, damit Tests nie echte Daten anfassen.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="tooltracker-test-")
for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "WEBHOOK_URL"):
    os.environ.pop(name, None)

import pytest
from fastapi.testclient import TestClient

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app import auth, config, db, notify, reminders, telegram_bot
from app.main import app


class FakeTelegram:
    """Merkt sich, was an Telegram ginge, statt es zu senden."""
    def __init__(self):
        self.calls, self.fail = [], False

    async def __call__(self, method, payload, token="", timeout=10):
        if self.fail:
            raise ConnectionError("offline")
        self.calls.append((method, payload))
        return {"ok": True, "result": {"username": "werkzeug_bot"}}

    def texts(self):
        return [p.get("text", "") for m, p in self.calls if m in ("sendMessage", "editMessageText")]


def wipe():
    for suffix in ("", "-wal", "-shm"):
        (config.DATA_DIR / f"tools.db{suffix}").unlink(missing_ok=True)
    for folder in (config.BACKUP_DIR, config.THUMB_DIR, config.UPLOAD_DIR):
        for item in folder.iterdir():
            if item.is_file():
                item.unlink()


@pytest.fixture
def telegram(monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setattr(notify, "telegram_call", fake)
    monkeypatch.setattr(reminders, "scheduler", AsyncIOScheduler())  # je Test eine eigene Ereignisschleife

    async def no_polling():
        return None
    monkeypatch.setattr(telegram_bot, "polling_loop", no_polling)
    return fake


ORIGIN = {"origin": "http://testserver"}


def sign_in(client, name="Sebastian", chat=None):
    """Konto direkt anlegen und anmelden, ohne den Weg über die Anmeldeseiten."""
    with db.get_db(write=True) as c:
        user_id = c.execute("INSERT INTO users (name, password_hash, totp_secret, totp_confirmed, telegram_chat_id) "
                            "VALUES (?, 'x', ?, 1, ?)", (name, auth.new_totp_secret(), chat)).lastrowid
    client.cookies.set(auth.COOKIE, auth.start_session(user_id, "full", "Test"))
    client.headers.update(ORIGIN)
    return user_id


@pytest.fixture
def visitor(telegram):
    """Nicht angemeldet, noch kein Konto."""
    wipe()
    with TestClient(app, headers=ORIGIN) as c:
        yield c


@pytest.fixture
def client(visitor):
    sign_in(visitor)
    return visitor


@pytest.fixture
def conn(client):
    with db.get_db() as c:
        yield c


def in_days(count):
    from datetime import date, timedelta
    return (date.today() + timedelta(days=count)).isoformat()


@pytest.fixture
def add_tool(client):
    def add(name="Bohrhammer", **data):
        response = client.post("/tools", data={"name": name, **data}, follow_redirects=False)
        assert response.status_code == 303, response.text
        with db.get_db() as c:
            return c.execute("SELECT MAX(id) FROM tools").fetchone()[0]
    return add


@pytest.fixture
def lend(client):
    def go(tool_id, name="Thomas", start=0, due=14, expect=303):
        response = client.post("/loans", data={
            "tool_id": tool_id, "contact_name": name,
            "start_date": in_days(start), "due_date": in_days(due)}, follow_redirects=False)
        assert response.status_code == expect, response.text
        with db.get_db() as c:
            return c.execute("SELECT MAX(id) FROM loans").fetchone()[0]
    return go
