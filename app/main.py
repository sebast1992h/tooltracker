import asyncio
import os
import shutil
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

DATA_DIR = Path("/app/data")
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "tools.db"

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

scheduler = AsyncIOScheduler()


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tools (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT DEFAULT '',
                location TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                photo_filename TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                info TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_id INTEGER NOT NULL,
                contact_id INTEGER NOT NULL,
                start_date TEXT NOT NULL,
                reminder_days INTEGER NOT NULL DEFAULT 30,
                notes TEXT DEFAULT '',
                returned_at TEXT DEFAULT NULL,
                last_reminded_date TEXT DEFAULT NULL,
                FOREIGN KEY (tool_id) REFERENCES tools(id) ON DELETE CASCADE,
                FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            """
        )

        # Standardwerte (übernehmen vorhandene ENV-Variablen als Initialwert, falls gesetzt)
        defaults = {
            "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            "webhook_url": os.getenv("WEBHOOK_URL", "").strip(),
            "reminder_hour": os.getenv("REMINDER_HOUR", "18").strip(),
            "reminder_minute": os.getenv("REMINDER_MINUTE", "0").strip(),
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (k, v),
            )


def get_settings() -> dict[str, str]:
    with get_db() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        data = {r["key"]: r["value"] for r in rows}
    return {
        "telegram_bot_token": data.get("telegram_bot_token", ""),
        "telegram_chat_id": data.get("telegram_chat_id", ""),
        "webhook_url": data.get("webhook_url", ""),
        "reminder_hour": data.get("reminder_hour", "18"),
        "reminder_minute": data.get("reminder_minute", "0"),
    }


def reschedule_reminder_job() -> None:
    cfg = get_settings()
    try:
        hour = max(0, min(23, int(cfg.get("reminder_hour", 18))))
        minute = max(0, min(59, int(cfg.get("reminder_minute", 0))))
    except ValueError:
        hour, minute = 18, 0

    scheduler.add_job(
        check_reminders,
        "cron",
        id="daily_reminder_check",
        replace_existing=True,
        hour=hour,
        minute=minute,
    )


def enrich_loan_row(row: sqlite3.Row) -> dict:
    item = dict(row)
    today = date.today()
    start = date.fromisoformat(item["start_date"])
    due = start + timedelta(days=int(item["reminder_days"]))
    days_elapsed = (today - start).days
    days_until_due = (due - today).days

    if start > today:
        state = "planned"
        status_label = f"Geplant ab {start.strftime('%d.%m.%Y')}"
    elif days_until_due < 0:
        state = "overdue"
        status_label = f"Überfällig seit {abs(days_until_due)} Tag(en) ({days_elapsed} Tage verliehen)"
    elif days_until_due <= 3:
        state = "due_soon"
        status_label = f"Fällig in {days_until_due} Tag(en) ({days_elapsed} Tage verliehen)"
    else:
        state = "active"
        status_label = f"Seit {days_elapsed} Tag(en) verliehen (noch {days_until_due} Tage)"

    item["due_date"] = due.isoformat()
    item["days_elapsed"] = days_elapsed
    item["days_until_due"] = days_until_due
    item["state"] = state
    item["status_label"] = status_label
    return item


async def send_telegram_message(text: str, loan_id: Optional[int] = None) -> tuple[bool, str]:
    cfg = get_settings()
    token = cfg["telegram_bot_token"].strip()
    chat_id = cfg["telegram_chat_id"].strip()

    if not token or not chat_id:
        return False, "Telegram Token oder Chat-ID nicht konfiguriert."

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
    }
    if loan_id is not None:
        payload["reply_markup"] = {
            "inline_keyboard": [
                [
                    {"text": "✅ Zurückgegeben", "callback_data": f"return:{loan_id}"},
                    {"text": "⏳ +7 Tage", "callback_data": f"extend:{loan_id}:7"},
                    {"text": "⏳ +14 Tage", "callback_data": f"extend:{loan_id}:14"},
                ]
            ]
        }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                return True, "Nachricht gesendet."
            return False, f"Telegram API Fehler ({resp.status_code}): {resp.text}"
    except Exception as exc:
        return False, f"Verbindungsfehler: {exc}"


async def send_webhook_event(event: str, loan_data: dict) -> tuple[bool, str]:
    cfg = get_settings()
    webhook_url = cfg["webhook_url"].strip()
    if not webhook_url:
        return False, "Keine Webhook-URL konfiguriert."

    payload = {
        "event": event,
        "timestamp": datetime.now().isoformat(),
        "loan": loan_data,
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(webhook_url, json=payload)
            if 200 <= resp.status_code < 300:
                return True, "Webhook erfolgreich gesendet."
            return False, f"Webhook HTTP {resp.status_code}"
    except Exception as exc:
        return False, f"Webhook Fehler: {exc}"


async def check_reminders(force_all_due: bool = False) -> int:
    today_str = date.today().isoformat()
    sent_count = 0

    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT l.*, t.name AS tool_name, t.location AS tool_location,
                   c.name AS contact_name, c.info AS contact_info
            FROM loans l
            JOIN tools t ON t.id = l.tool_id
            JOIN contacts c ON c.id = l.contact_id
            WHERE l.returned_at IS NULL
            """
        ).fetchall()

        for row in rows:
            loan = enrich_loan_row(row)
            if loan["days_until_due"] > 0:
                continue
            if not force_all_due and loan.get("last_reminded_date") == today_str:
                continue

            msg = (
                f"🔧 <b>Werkzeug-Erinnerung</b>\n"
                f"<b>{loan['tool_name']}</b> ist seit <b>{loan['days_elapsed']} Tagen</b> "
                f"bei <b>{loan['contact_name']}</b>.\n"
                f"Frist: {loan['reminder_days']} Tage (fällig seit {loan['due_date']})"
            )
            if loan.get("notes"):
                msg += f"\nNotiz: <i>{loan['notes']}</i>"

            await send_telegram_message(msg, loan_id=loan["id"])
            await send_webhook_event("reminder_due", loan)

            conn.execute(
                "UPDATE loans SET last_reminded_date = ? WHERE id = ?",
                (today_str, loan["id"]),
            )
            sent_count += 1

    return sent_count


async def telegram_polling_loop() -> None:
    """Liest den aktuellen Token dynamisch aus der DB, damit UI-Änderungen ohne Neustart wirken."""
    offset = 0
    active_token = ""

    async with httpx.AsyncClient(timeout=35) as client:
        while True:
            try:
                token = get_settings()["telegram_bot_token"].strip()
                if not token:
                    active_token = ""
                    await asyncio.sleep(5)
                    continue

                if token != active_token:
                    active_token = token
                    offset = 0

                base_url = f"https://api.telegram.org/bot{token}"
                resp = await client.get(
                    f"{base_url}/getUpdates",
                    params={"timeout": 25, "offset": offset, "allowed_updates": ["callback_query"]},
                )
                data = resp.json()
                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    cb = update.get("callback_query")
                    if not cb:
                        continue
                    cb_id = cb["id"]
                    cb_data = cb.get("data", "")
                    parts = cb_data.split(":")

                    reply_text = "Aktion ausgeführt."
                    with get_db() as conn:
                        if parts[0] == "return" and len(parts) == 2:
                            loan_id = int(parts[1])
                            conn.execute(
                                "UPDATE loans SET returned_at = ? WHERE id = ? AND returned_at IS NULL",
                                (date.today().isoformat(), loan_id),
                            )
                            reply_text = "✅ Als zurückgegeben markiert!"
                        elif parts[0] == "extend" and len(parts) == 3:
                            loan_id = int(parts[1])
                            extra_days = int(parts[2])
                            conn.execute(
                                "UPDATE loans SET reminder_days = reminder_days + ? WHERE id = ?",
                                (extra_days, loan_id),
                            )
                            reply_text = f"⏳ Frist um {extra_days} Tage verlängert."

                    await client.post(
                        f"{base_url}/answerCallbackQuery",
                        json={"callback_query_id": cb_id, "text": reply_text},
                    )
                    if cb.get("message"):
                        chat_id = cb["message"]["chat"]["id"]
                        msg_id = cb["message"]["message_id"]
                        orig = cb["message"].get("text", "")
                        await client.post(
                            f"{base_url}/editMessageText",
                            json={
                                "chat_id": chat_id,
                                "message_id": msg_id,
                                "text": f"{orig}\n\n{reply_text}",
                            },
                        )
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    reschedule_reminder_job()
    scheduler.start()
    poll_task = asyncio.create_task(telegram_polling_loop())
    yield
    poll_task.cancel()
    scheduler.shutdown(wait=False)


app = FastAPI(title="ToolTracker", lifespan=lifespan)
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")
templates = Jinja2Templates(directory="/app/app/templates")


@app.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request,
    q: str = "",
    category: str = "",
    location: str = "",
    status: str = "",
    msg: str = "",
):
    with get_db() as conn:
        active_rows = conn.execute(
            """
            SELECT l.*, t.name AS tool_name, t.category AS tool_category,
                   t.location AS tool_location, t.photo_filename AS tool_photo,
                   c.name AS contact_name, c.info AS contact_info
            FROM loans l
            JOIN tools t ON t.id = l.tool_id
            JOIN contacts c ON c.id = l.contact_id
            WHERE l.returned_at IS NULL
            ORDER BY l.start_date ASC
            """
        ).fetchall()

        enriched_loans = [enrich_loan_row(r) for r in active_rows]
        current_loans = [l for l in enriched_loans if l["state"] != "planned"]
        planned_loans = [l for l in enriched_loans if l["state"] == "planned"]

        busy_tool_ids = {l["tool_id"] for l in enriched_loans}

        tool_rows = conn.execute("SELECT * FROM tools ORDER BY name COLLATE NOCASE ASC").fetchall()
        tools = []
        categories = set()
        locations = set()

        for tr in tool_rows:
            t = dict(tr)
            if t["category"]:
                categories.add(t["category"])
            if t["location"]:
                locations.add(t["location"])

            active_loan = next((l for l in enriched_loans if l["tool_id"] == t["id"]), None)
            t["active_loan"] = active_loan
            t["is_available"] = t["id"] not in busy_tool_ids

            if q and q.lower() not in t["name"].lower() and q.lower() not in t["notes"].lower():
                continue
            if category and t["category"] != category:
                continue
            if location and t["location"] != location:
                continue
            if status == "available" and not t["is_available"]:
                continue
            if status == "loaned" and t["is_available"]:
                continue

            tools.append(t)

        contacts = conn.execute("SELECT * FROM contacts ORDER BY name COLLATE NOCASE ASC").fetchall()

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "current_loans": current_loans,
            "planned_loans": planned_loans,
            "tools": tools,
            "contacts": [dict(c) for c in contacts],
            "categories": sorted(categories),
            "locations": sorted(locations),
            "filters": {"q": q, "category": category, "location": location, "status": status},
            "settings": get_settings(),
            "today": date.today().isoformat(),
            "flash_msg": msg,
        },
    )


@app.post("/settings")
def save_settings(
    telegram_bot_token: str = Form(""),
    telegram_chat_id: str = Form(""),
    webhook_url: str = Form(""),
    reminder_hour: int = Form(18),
    reminder_minute: int = Form(0),
):
    hour = max(0, min(23, int(reminder_hour)))
    minute = max(0, min(59, int(reminder_minute)))

    updates = {
        "telegram_bot_token": telegram_bot_token.strip(),
        "telegram_chat_id": telegram_chat_id.strip(),
        "webhook_url": webhook_url.strip(),
        "reminder_hour": str(hour),
        "reminder_minute": str(minute),
    }
    with get_db() as conn:
        for k, v in updates.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, v),
            )

    reschedule_reminder_job()
    return RedirectResponse("/?msg=Einstellungen+gespeichert", status_code=303)


@app.post("/settings/test-telegram")
async def test_telegram():
    ok, detail = await send_telegram_message(
        "🔧 <b>ToolTracker Test</b>\nDie Telegram-Verbindung funktioniert einwandfrei!"
    )
    return JSONResponse({"ok": ok, "message": detail})


@app.post("/settings/test-webhook")
async def test_webhook():
    ok, detail = await send_webhook_event(
        "test_event",
        {"tool_name": "Test-Werkzeug", "contact_name": "Test-Kontakt", "days_elapsed": 30},
    )
    return JSONResponse({"ok": ok, "message": detail})


@app.post("/tools")
async def create_tool(
    name: str = Form(...),
    category: str = Form(""),
    location: str = Form(""),
    notes: str = Form(""),
    photo: Optional[UploadFile] = File(None),
):
    photo_filename = ""
    if photo and photo.filename:
        ext = Path(photo.filename).suffix.lower() or ".jpg"
        photo_filename = f"{uuid.uuid4().hex}{ext}"
        dest = UPLOAD_DIR / photo_filename
        with dest.open("wb") as buffer:
            shutil.copyfileobj(photo.file, buffer)

    with get_db() as conn:
        conn.execute(
            "INSERT INTO tools (name, category, location, notes, photo_filename) VALUES (?, ?, ?, ?, ?)",
            (name.strip(), category.strip(), location.strip(), notes.strip(), photo_filename),
        )
    return RedirectResponse("/", status_code=303)


@app.post("/tools/{tool_id}/delete")
def delete_tool(tool_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT photo_filename FROM tools WHERE id = ?", (tool_id,)).fetchone()
        if row and row["photo_filename"]:
            img_path = UPLOAD_DIR / row["photo_filename"]
            if img_path.exists():
                img_path.unlink()
        conn.execute("DELETE FROM tools WHERE id = ?", (tool_id,))
    return RedirectResponse("/", status_code=303)


@app.post("/contacts")
def create_contact(name: str = Form(...), info: str = Form("")):
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO contacts (name, info) VALUES (?, ?)",
            (name.strip(), info.strip()),
        )
    return RedirectResponse("/", status_code=303)


@app.post("/loans")
async def create_loan(
    tool_id: int = Form(...),
    contact_name: str = Form(...),
    contact_info: str = Form(""),
    start_date: str = Form(...),
    reminder_days: int = Form(30),
    notes: str = Form(""),
):
    clean_contact = contact_name.strip()
    if not clean_contact:
        raise HTTPException(status_code=400, detail="Kontaktname fehlt")

    with get_db() as conn:
        existing_contact = conn.execute(
            "SELECT id FROM contacts WHERE name = ? COLLATE NOCASE", (clean_contact,)
        ).fetchone()

        if existing_contact:
            contact_id = existing_contact["id"]
            if contact_info.strip():
                conn.execute("UPDATE contacts SET info = ? WHERE id = ?", (contact_info.strip(), contact_id))
        else:
            cur = conn.execute(
                "INSERT INTO contacts (name, info) VALUES (?, ?)",
                (clean_contact, contact_info.strip()),
            )
            contact_id = cur.lastrowid

        cur = conn.execute(
            """
            INSERT INTO loans (tool_id, contact_id, start_date, reminder_days, notes)
            VALUES (?, ?, ?, ?, ?)
            """,
            (tool_id, contact_id, start_date, max(1, int(reminder_days)), notes.strip()),
        )
        loan_id = cur.lastrowid

        row = conn.execute(
            """
            SELECT l.*, t.name AS tool_name, t.location AS tool_location,
                   c.name AS contact_name, c.info AS contact_info
            FROM loans l
            JOIN tools t ON t.id = l.tool_id
            JOIN contacts c ON c.id = l.contact_id
            WHERE l.id = ?
            """,
            (loan_id,),
        ).fetchone()
        loan_data = enrich_loan_row(row)

    await send_webhook_event("loan_created", loan_data)
    return RedirectResponse("/", status_code=303)


@app.post("/loans/{loan_id}/return")
async def return_loan(loan_id: int):
    with get_db() as conn:
        conn.execute(
            "UPDATE loans SET returned_at = ? WHERE id = ?",
            (date.today().isoformat(), loan_id),
        )
        row = conn.execute(
            """
            SELECT l.*, t.name AS tool_name, c.name AS contact_name
            FROM loans l
            JOIN tools t ON t.id = l.tool_id
            JOIN contacts c ON c.id = l.contact_id
            WHERE l.id = ?
            """,
            (loan_id,),
        ).fetchone()
        loan_data = dict(row) if row else {"id": loan_id}

    await send_webhook_event("loan_returned", loan_data)
    return RedirectResponse("/", status_code=303)


@app.post("/reminders/test")
async def trigger_reminders():
    count = await check_reminders(force_all_due=True)
    return JSONResponse({"sent_reminders": count})


@app.get("/api/summary")
def api_summary():
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT l.*, t.name AS tool_name, t.category AS tool_category,
                   t.location AS tool_location, c.name AS contact_name
            FROM loans l
            JOIN tools t ON t.id = l.tool_id
            JOIN contacts c ON c.id = l.contact_id
            WHERE l.returned_at IS NULL
            ORDER BY l.start_date ASC
            """
        ).fetchall()
        loans = [enrich_loan_row(r) for r in rows]
        total_tools = conn.execute("SELECT COUNT(*) FROM tools").fetchone()[0]

    return {
        "total_tools": total_tools,
        "loaned_count": len([l for l in loans if l["state"] != "planned"]),
        "overdue_count": len([l for l in loans if l["state"] == "overdue"]),
        "planned_count": len([l for l in loans if l["state"] == "planned"]),
        "active_loans": loans,
    }
