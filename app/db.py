"""Datenbankzugriff und Migrationen.

Neue Felder kommen ausschließlich über eine neue Funktion in MIGRATIONS dazu.
Die Versionsnummer steht in `PRAGMA user_version`. Vor jeder Migration einer
bestehenden Datenbank wird automatisch eine Kopie in data/backups abgelegt.
"""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator

from . import config

BASE_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS tools (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        category TEXT DEFAULT '',
        location TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        photo_filename TEXT DEFAULT '',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS contacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        info TEXT DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS loans (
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
    )""",
    """CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL DEFAULT ''
    )""",
]


def _m1_history(conn: sqlite3.Connection) -> None:
    """Archiv, echte Fälligkeit und eigener Status für Stornierungen."""
    conn.execute("ALTER TABLE tools ADD COLUMN archived_at TEXT DEFAULT NULL")
    conn.execute("ALTER TABLE loans ADD COLUMN due_date TEXT NOT NULL DEFAULT ''")
    conn.execute("ALTER TABLE loans ADD COLUMN canceled_at TEXT DEFAULT NULL")
    conn.execute("UPDATE loans SET due_date = date(start_date, '+' || reminder_days || ' days')")
    # Früher wurde eine Stornierung als Rückgabe vor dem Startdatum gespeichert.
    conn.execute(
        "UPDATE loans SET canceled_at = returned_at, returned_at = NULL "
        "WHERE returned_at IS NOT NULL AND returned_at < start_date"
    )
    conn.execute("CREATE INDEX idx_loans_tool ON loans(tool_id)")
    conn.execute("CREATE INDEX idx_loans_contact ON loans(contact_id)")


def _m2_locations(conn: sqlite3.Connection) -> None:
    """Lagerorte als Baum, einheitliche Schreibweise der Kategorien."""
    conn.execute(
        """CREATE TABLE locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            parent_id INTEGER DEFAULT NULL REFERENCES locations(id) ON DELETE RESTRICT,
            name TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT ''
        )""")
    conn.execute("ALTER TABLE tools ADD COLUMN location_id INTEGER DEFAULT NULL REFERENCES locations(id)")
    # Die alte Textspalte `location` bleibt unverändert stehen, wird aber nicht mehr benutzt.
    known: dict[str, int] = {}
    for tool in conn.execute("SELECT id, location FROM tools WHERE TRIM(location) != '' ORDER BY id").fetchall():
        name = " ".join(tool["location"].split())
        key = name.casefold()
        if key not in known:
            known[key] = conn.execute("INSERT INTO locations (name) VALUES (?)", (name,)).lastrowid
        conn.execute("UPDATE tools SET location_id = ? WHERE id = ?", (known[key], tool["id"]))

    spellings: dict[str, str] = {}
    for row in conn.execute(
            "SELECT category, COUNT(*) FROM tools WHERE category != '' GROUP BY category ORDER BY 2 DESC, 1").fetchall():
        spellings.setdefault(" ".join(row[0].split()).casefold(), " ".join(row[0].split()))
        conn.execute("UPDATE tools SET category = ? WHERE category = ?",
                     (spellings[" ".join(row[0].split()).casefold()], row[0]))


def _m3_people(conn: sqlite3.Connection) -> None:
    """Zugänge je Person, Telegram-Verknüpfung, Telefonnummern, gestufte Erinnerungen."""
    for statement in (
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            totp_secret TEXT NOT NULL DEFAULT '',
            totp_confirmed INTEGER NOT NULL DEFAULT 0,
            totp_last_step INTEGER NOT NULL DEFAULT 0,
            telegram_chat_id TEXT DEFAULT NULL UNIQUE,
            disabled_at TEXT DEFAULT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            stage TEXT NOT NULL,
            user_agent TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            last_seen REAL NOT NULL
        )""",
        """CREATE TABLE recovery_codes (
            code_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
        )""",
        # user_id gesetzt: Zugang dieser Person erneuern. Leer: neue Person einladen.
        """CREATE TABLE invites (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER DEFAULT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at REAL NOT NULL
        )""",
        "CREATE TABLE failures (key TEXT NOT NULL, at REAL NOT NULL)",
        "CREATE INDEX idx_failures ON failures(key, at)",
        """CREATE TABLE telegram_codes (
            code_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at REAL NOT NULL
        )""",
        "CREATE TABLE telegram_dialogs (chat_id TEXT PRIMARY KEY, state TEXT NOT NULL, updated_at REAL NOT NULL)",
        "ALTER TABLE loans ADD COLUMN created_at TEXT DEFAULT NULL",
        "ALTER TABLE loans ADD COLUMN created_by INTEGER DEFAULT NULL REFERENCES users(id) ON DELETE SET NULL",
        "ALTER TABLE loans ADD COLUMN returned_by INTEGER DEFAULT NULL REFERENCES users(id) ON DELETE SET NULL",
        "ALTER TABLE loans ADD COLUMN last_reminder_key TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE contacts ADD COLUMN phone TEXT NOT NULL DEFAULT ''",
    ):
        conn.execute(statement)
    from .phone import split_phone
    for row in conn.execute("SELECT id, info FROM contacts WHERE info != ''").fetchall():
        phone, rest = split_phone(row["info"])
        if phone:
            conn.execute("UPDATE contacts SET phone = ?, info = ? WHERE id = ?", (phone, rest, row["id"]))


def _m4_more(conn: sqlite3.Connection) -> None:
    """Zubehör, gemeinsame Verleihe, Übergabefotos und selbst Geliehenes."""
    for statement in (
        "ALTER TABLE tools ADD COLUMN accessories TEXT NOT NULL DEFAULT ''",       # eine Zeile je Teil
        "ALTER TABLE loans ADD COLUMN accessories TEXT NOT NULL DEFAULT ''",       # was mitgegeben wurde
        "ALTER TABLE loans ADD COLUMN missing TEXT NOT NULL DEFAULT ''",           # was bei der Rückgabe fehlte
        "ALTER TABLE loans ADD COLUMN batch TEXT DEFAULT NULL",                    # zusammen verliehen
        """CREATE TABLE loan_photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_id INTEGER NOT NULL REFERENCES loans(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('out', 'in')),
            filename TEXT NOT NULL
        )""",
        """CREATE TABLE borrowed (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE RESTRICT,
            location_id INTEGER DEFAULT NULL REFERENCES locations(id),
            start_date TEXT NOT NULL,
            due_date TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            photo_filename TEXT NOT NULL DEFAULT '',
            returned_at TEXT DEFAULT NULL,
            created_at TEXT DEFAULT NULL,
            created_by INTEGER DEFAULT NULL REFERENCES users(id) ON DELETE SET NULL,
            last_reminder_key TEXT NOT NULL DEFAULT ''
        )""",
    ):
        conn.execute(statement)


def _m5_workshop(conn: sqlite3.Connection) -> None:
    """Defekte, Sets, Weitergabe, Verbrauchsmaterial, Warteliste und Kalender-Abo."""
    for statement in (
        """CREATE TABLE defects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tool_id INTEGER NOT NULL REFERENCES tools(id) ON DELETE CASCADE,
            note TEXT NOT NULL DEFAULT '',
            photo_filename TEXT NOT NULL DEFAULT '',
            reported_at TEXT NOT NULL,
            reported_by INTEGER DEFAULT NULL REFERENCES users(id) ON DELETE SET NULL,
            fixed_at TEXT DEFAULT NULL,
            fixed_note TEXT NOT NULL DEFAULT ''
        )""",
        "CREATE UNIQUE INDEX idx_defects_open ON defects(tool_id) WHERE fixed_at IS NULL",
        "CREATE TABLE toolsets (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '')",
        """CREATE TABLE toolset_tools (
            toolset_id INTEGER NOT NULL REFERENCES toolsets(id) ON DELETE CASCADE,
            tool_id INTEGER NOT NULL REFERENCES tools(id) ON DELETE CASCADE,
            PRIMARY KEY (toolset_id, tool_id)
        )""",
        """CREATE TABLE supplies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            quantity REAL NOT NULL DEFAULT 0,
            unit TEXT NOT NULL DEFAULT '',
            minimum REAL DEFAULT NULL,
            location_id INTEGER DEFAULT NULL REFERENCES locations(id),
            notes TEXT NOT NULL DEFAULT '',
            photo_filename TEXT NOT NULL DEFAULT '',
            warned INTEGER NOT NULL DEFAULT 0
        )""",
        """CREATE TABLE waitlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tool_id INTEGER NOT NULL REFERENCES tools(id) ON DELETE CASCADE,
            contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            created_by INTEGER DEFAULT NULL REFERENCES users(id) ON DELETE SET NULL,
            done_at TEXT DEFAULT NULL
        )""",
        "ALTER TABLE loans ADD COLUMN passed_to INTEGER DEFAULT NULL",  # Folge-Verleih nach dem Weitergeben
        "ALTER TABLE users ADD COLUMN calendar_hash TEXT NOT NULL DEFAULT ''",
    ):
        conn.execute(statement)


MIGRATIONS = [_m1_history, _m2_locations, _m3_people, _m4_more, _m5_workshop]


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_db(write: bool = False) -> Iterator[sqlite3.Connection]:
    """Verbindung mit Commit bei Erfolg und Rollback bei Fehlern.

    write=True sperrt sofort zum Schreiben. Das ist nötig, wenn erst geprüft und
    dann gespeichert wird, damit niemand dazwischenkommt.
    """
    conn = connect()
    try:
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def copy_database(target) -> None:
    """Konsistente Kopie, auch während die App läuft."""
    source, dest = connect(), sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()


def init_db() -> None:
    conn = connect()
    conn.isolation_level = None  # Transaktionen von Hand, damit auch ALTER TABLE zurückrollt
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        existing = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'tools'").fetchone()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError(
                f"Die Datenbank (Version {version}) ist neuer als dieses Programm "
                f"(Version {len(MIGRATIONS)}). Bitte die neuere Programmversion starten."
            )
        if existing and version < len(MIGRATIONS):
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            copy_database(config.BACKUP_DIR / f"vor-update-{version}-auf-{len(MIGRATIONS)}_{stamp}.db")

        for statement in BASE_SCHEMA:
            conn.execute(statement)
        for number, migration in enumerate(MIGRATIONS, start=1):
            if number <= version:
                continue
            conn.execute("BEGIN IMMEDIATE")
            try:
                migration(conn)
                conn.execute(f"PRAGMA user_version = {number}")
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

        defaults = {
            "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            "webhook_url": os.getenv("WEBHOOK_URL", "").strip(),
            "reminder_hour": os.getenv("REMINDER_HOUR", "18").strip(),
            "reminder_minute": os.getenv("REMINDER_MINUTE", "0").strip(),
            "reminder_lead_days": "2",
            "reminder_repeat_days": "7",
            "api_key_hash": "",
        }
        for key, value in defaults.items():
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
    finally:
        conn.close()


def get_settings() -> dict[str, str]:
    with get_db() as conn:
        return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}


def save_settings(values: dict[str, str]) -> None:
    with get_db(write=True) as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
