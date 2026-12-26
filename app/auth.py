"""Zugänge: Passwort, zweiter Faktor, Sitzungen, Einladungen, Schutz vor Durchprobieren."""
import base64
import hashlib
import hmac
import logging
import os
import secrets
import struct
import time
from typing import Optional

from . import config
from .db import get_db, get_settings
from .errors import RuleError

log = logging.getLogger("tooltracker")

COOKIE = "tt_session"
SESSION_DAYS = 90
PENDING_SECONDS = 15 * 60       # zwischen Passwort und Code
WINDOW = 15 * 60                # Zeitfenster für Fehlversuche
INVITE_DAYS = 7
# OWASP-Empfehlung für scrypt: N=2^15, r=8, p=3
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 3, "maxmem": 64 * 1024 * 1024}

setup_code = ""


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# --- Passwort -----------------------------------------------------------------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, key = stored.split("$")
        test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                              maxmem=SCRYPT["maxmem"])
        return hmac.compare_digest(test.hex(), key)
    except ValueError:
        return False


_DUMMY = hash_password(secrets.token_hex(8))  # gleiche Rechenzeit, auch wenn es den Namen nicht gibt


def check_new_password(password: str, name: str) -> None:
    if len(password) < 10:
        raise RuleError("Das Passwort braucht mindestens 10 Zeichen. Gut geeignet sind vier zufällige Wörter.")
    if len(password) > 200:
        raise RuleError("Das Passwort darf höchstens 200 Zeichen haben.")
    if len(set(password)) < 5 or password.casefold() == name.casefold():
        raise RuleError("Dieses Passwort ist zu leicht zu erraten.")


# --- Zweiter Faktor (TOTP nach RFC 6238) ---------------------------------------

def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp(secret: str, step: int) -> str:
    mac = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def totp_uri(secret: str, name: str) -> str:
    from urllib.parse import quote
    return f"otpauth://totp/ToolTracker:{quote(name)}?secret={secret}&issuer=ToolTracker"


def _matching_step(user, code: str) -> int:
    """Passender Zeitschritt oder 0. Jeder Code gilt nur einmal."""
    code = "".join(code.split())
    now = int(time.time() // 30)
    for step in (now - 1, now, now + 1):
        if step > user["totp_last_step"] and hmac.compare_digest(totp(user["totp_secret"], step), code):
            return step
    return 0


def check_code(user_id: int, code: str) -> bool:
    """Prüft einen Code aus der App oder einen Notfallcode. Notfallcodes gelten einmal."""
    check_limit(f"code:{user_id}", 8)
    if not code.isascii():
        code = ""
    with get_db(write=True) as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        step = _matching_step(user, code)
        if step:
            conn.execute("UPDATE users SET totp_last_step = ?, totp_confirmed = 1 WHERE id = ?", (step, user_id))
            return True
        plain = code.replace("-", "").replace(" ", "").lower()
        if user["totp_confirmed"] and conn.execute(
                "DELETE FROM recovery_codes WHERE user_id = ? AND code_hash = ?",
                (user_id, digest(f"{user_id}:{plain}"))).rowcount:
            return True
    note_failure(f"code:{user_id}")
    return False


def new_recovery_codes(user_id: int) -> list[str]:
    codes = [secrets.token_hex(5) for _ in range(8)]
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
        conn.executemany("INSERT INTO recovery_codes (code_hash, user_id) VALUES (?, ?)",
                         [(digest(f"{user_id}:{c}"), user_id) for c in codes])
    return [f"{c[:5]}-{c[5:]}" for c in codes]


# --- Fehlversuche ----------------------------------------------------------------

def check_limit(key: str, allowed: int) -> None:
    with get_db() as conn:
        count = conn.execute("SELECT COUNT(*) FROM failures WHERE key = ? AND at > ?",
                             (key, time.time() - WINDOW)).fetchone()[0]
    if count >= allowed:
        raise RuleError("Zu viele Fehlversuche. Warte 15 Minuten und versuche es dann noch einmal.")


def note_failure(*keys: str) -> None:
    now = time.time()
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM failures WHERE at < ?", (now - WINDOW,))
        conn.executemany("INSERT INTO failures (key, at) VALUES (?, ?)", [(k, now) for k in keys])


# --- Sitzungen ---------------------------------------------------------------------

def start_session(user_id: int, stage: str, user_agent: str) -> str:
    """stage: full = angemeldet, code = Code fehlt noch, enroll = zweiter Faktor wird eingerichtet"""
    token = secrets.token_urlsafe(32)
    now = time.time()
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM sessions WHERE last_seen < ? OR (stage != 'full' AND created_at < ?)",
                     (now - SESSION_DAYS * 86400, now - PENDING_SECONDS))
        conn.execute("INSERT INTO sessions (token_hash, user_id, stage, user_agent, created_at, last_seen) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (digest(token), user_id, stage, user_agent[:200], now, now))
    return token


def session_user(token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    now = time.time()
    with get_db() as conn:
        row = conn.execute(
            "SELECT u.*, s.stage, s.token_hash AS session, s.last_seen, s.created_at AS session_start "
            "FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND u.disabled_at IS NULL", (digest(token),)).fetchone()
        if not row or row["last_seen"] < now - SESSION_DAYS * 86400:
            return None
        if row["stage"] != "full" and row["session_start"] < now - PENDING_SECONDS:
            return None
        if row["last_seen"] < now - 3600:
            conn.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, row["session"]))
    return dict(row)


def end_session(token: Optional[str]) -> None:
    if token:
        with get_db(write=True) as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (digest(token),))


def next_stage(user) -> str:
    if user["totp_confirmed"]:
        return "code"
    return "enroll" if config.REQUIRE_2FA else "full"


def login(name: str, password: str, ip: str) -> dict:
    name = " ".join(name.split())[:100]
    keys = {f"ip:{ip}": 20, f"login:{name.casefold()}:{ip}": 5, f"login:{name.casefold()}": 30}
    for key, allowed in keys.items():
        check_limit(key, allowed)
    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE name = ? AND disabled_at IS NULL", (name,)).fetchone()
    if verify_password(password[:200], user["password_hash"] if user else _DUMMY) and user:
        return dict(user)
    note_failure(*keys)
    raise RuleError("Name oder Passwort stimmt nicht.")


# --- Erste Einrichtung und Einladungen ------------------------------------------------

def has_users() -> bool:
    with get_db() as conn:
        return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def prepare_setup() -> None:
    """Ohne Konto darf nur jemand mit Zugriff auf das Server-Log das erste anlegen."""
    global setup_code
    if has_users():
        setup_code = ""
        return
    setup_code = os.getenv("SETUP_CODE", "").strip() or f"{secrets.token_hex(3)}-{secrets.token_hex(3)}"
    log.warning("Einrichtungscode für das erste Konto: %s", setup_code)


def create_user(conn, name: str, password: str) -> int:
    name = " ".join(name.split())
    if not 2 <= len(name) <= 50:
        raise RuleError("Der Name braucht 2 bis 50 Zeichen.")
    check_new_password(password, name)
    if conn.execute("SELECT 1 FROM users WHERE name = ?", (name,)).fetchone():
        raise RuleError("Diesen Namen gibt es schon.")
    return conn.execute("INSERT INTO users (name, password_hash, totp_secret) VALUES (?, ?, ?)",
                        (name, hash_password(password), new_totp_secret())).lastrowid


def create_invite(user_id: Optional[int] = None, days: float = INVITE_DAYS) -> str:
    token = secrets.token_urlsafe(24)
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM invites WHERE expires_at < ? OR (user_id IS NOT NULL AND user_id = ?)",
                     (time.time(), user_id))
        conn.execute("INSERT INTO invites (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                     (digest(token), user_id, time.time() + days * 86400))
    return token


def find_invite(conn, token: str):
    return conn.execute(
        "SELECT i.token_hash, i.user_id, u.name FROM invites i LEFT JOIN users u ON u.id = i.user_id "
        "WHERE i.token_hash = ? AND i.expires_at > ?", (digest(token), time.time())).fetchone()


def redeem_invite(token: str, name: str, password: str) -> int:
    with get_db(write=True) as conn:
        invite = find_invite(conn, token)
        if not invite:
            raise RuleError("Dieser Link ist abgelaufen oder wurde schon benutzt. Lass dir einen neuen geben.")
        if invite["user_id"]:
            user_id = invite["user_id"]
            check_new_password(password, invite["name"])
            conn.execute("UPDATE users SET password_hash = ?, totp_secret = ?, totp_confirmed = 0, "
                         "totp_last_step = 0, disabled_at = NULL WHERE id = ?",
                         (hash_password(password), new_totp_secret(), user_id))
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM failures WHERE key = ?", (f"code:{user_id}",))
        else:
            user_id = create_user(conn, name, password)
        conn.execute("DELETE FROM invites WHERE token_hash = ?", (invite["token_hash"],))
    return user_id


# --- Schlüssel für andere Systeme ----------------------------------------------------------

def valid_api_key(header: str) -> bool:
    kind, _, key = (header or "").partition(" ")
    stored = get_settings().get("api_key_hash", "")
    return bool(stored) and kind.lower() == "bearer" and hmac.compare_digest(digest(key.strip()), stored)
