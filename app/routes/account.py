"""Anmelden, erste Einrichtung, Einladungen, eigenes Konto und Personen."""
import secrets
import time

import segno
from fastapi import APIRouter, Form, HTTPException, Request

from .. import auth, config, notify
from ..db import get_db, get_settings
from ..errors import RuleError
from ..web import base_url, go, page, safe_path

router = APIRouter()


def _signed_in(request: Request, user_id: int, stage: str, target: str):
    """Neue Sitzung mit neuem Schlüssel, die alte endet."""
    auth.end_session(request.cookies.get(auth.COOKIE))
    token = auth.start_session(user_id, stage, request.headers.get("user-agent", ""))
    response = go(target)
    response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=request.url.scheme == "https")
    return response


def _continue(request: Request, user_id: int, target: str = "/"):
    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    stage = auth.next_stage(user)
    if stage == "full":
        return _signed_in(request, user_id, stage, safe_path(target))
    path = "/login/code" if stage == "code" else "/login/enroll"
    from urllib.parse import quote
    return _signed_in(request, user_id, stage, f"{path}?next={quote(safe_path(target))}")


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


@router.get("/setup")
def setup_page(request: Request):
    if auth.has_users():
        return go("/login")
    return page(request, "login.html", mode="setup")


@router.post("/setup")
def setup(request: Request, code: str = Form(""), name: str = Form(""), password: str = Form("")):
    if auth.has_users():
        return go("/login")
    try:
        auth.check_limit("setup", 10)
        if not auth.setup_code or not secrets.compare_digest(code.strip().encode(), auth.setup_code.encode()):
            auth.note_failure("setup")
            raise RuleError("Der Einrichtungscode stimmt nicht. Er steht im Server-Log.")
        with get_db(write=True) as conn:
            if conn.execute("SELECT 1 FROM users").fetchone():
                raise RuleError("Das erste Konto gibt es schon.")
            user_id = auth.create_user(conn, name, password)
    except RuleError as exc:
        return page(request, "login.html", 422, mode="setup", error=str(exc), name=name)
    auth.setup_code = ""
    return _continue(request, user_id)


@router.get("/login")
def login_page(request: Request, next: str = "/"):
    if request.state.user:
        return go(safe_path(next))
    return page(request, "login.html", mode="login", next=safe_path(next))


@router.post("/login")
def login(request: Request, name: str = Form(""), password: str = Form(""), next: str = Form("/")):
    try:
        user = auth.login(name, password, _ip(request))
    except RuleError as exc:
        return page(request, "login.html", 422, mode="login", error=str(exc), name=name, next=safe_path(next))
    return _continue(request, user["id"], next)


def _pending(request: Request, stage: str) -> dict:
    user = auth.session_user(request.cookies.get(auth.COOKIE))
    if not user or user["stage"] != stage:
        raise HTTPException(303, headers={"Location": "/login"})
    return user


@router.get("/login/code")
def code_page(request: Request, next: str = "/"):
    _pending(request, "code")
    return page(request, "login.html", mode="code", next=safe_path(next))


@router.post("/login/code")
def enter_code(request: Request, code: str = Form(""), next: str = Form("/")):
    user = _pending(request, "code")
    try:
        if not auth.check_code(user["id"], code):
            raise RuleError("Der Code stimmt nicht. Codes gelten nur 30 Sekunden und nur einmal.")
    except RuleError as exc:
        return page(request, "login.html", 422, mode="code", error=str(exc), next=safe_path(next))
    return _signed_in(request, user["id"], "full", safe_path(next))


def _enroll_page(request: Request, user: dict, next: str, status: int = 200, **context):
    uri = auth.totp_uri(user["totp_secret"], user["name"])
    return page(request, "login.html", status, mode="enroll", secret=user["totp_secret"], uri=uri,
                qr=segno.make(uri, error="m").svg_data_uri(scale=5, border=3, light="white"),
                next=safe_path(next), **context)


@router.get("/login/enroll")
def enroll_page(request: Request, next: str = "/"):
    return _enroll_page(request, _pending(request, "enroll"), next)


@router.post("/login/enroll")
def enroll(request: Request, code: str = Form(""), next: str = Form("/")):
    user = _pending(request, "enroll")
    try:
        if not auth.check_code(user["id"], code):
            raise RuleError("Der Code stimmt nicht. Prüfe, ob die Uhr deines Handys automatisch gestellt wird.")
    except RuleError as exc:
        return _enroll_page(request, user, next, 422, error=str(exc))
    codes = auth.new_recovery_codes(user["id"])
    shown = page(request, "login.html", mode="codes", codes=codes, next=safe_path(next))
    for header in _signed_in(request, user["id"], "full", "/").headers.getlist("set-cookie"):
        shown.headers.append("set-cookie", header)
    return shown


@router.post("/logout")
def logout(request: Request):
    auth.end_session(request.cookies.get(auth.COOKIE))
    response = go("/login")
    response.delete_cookie(auth.COOKIE)
    return response


@router.get("/invite/{token}")
def invite_page(request: Request, token: str):
    with get_db() as conn:
        invite = auth.find_invite(conn, token)
    if not invite:
        return page(request, "error.html", 404, title="Link abgelaufen",
                    message="Dieser Link ist abgelaufen oder wurde schon benutzt. Lass dir einen neuen geben.")
    return page(request, "login.html", mode="invite", token=token, fixed_name=invite["name"])


@router.post("/invite/{token}")
def accept_invite(request: Request, token: str, name: str = Form(""), password: str = Form("")):
    try:
        user_id = auth.redeem_invite(token, name, password)
    except RuleError as exc:
        with get_db() as conn:
            invite = auth.find_invite(conn, token)
        return page(request, "login.html", 422, mode="invite", token=token, error=str(exc), name=name,
                    fixed_name=invite["name"] if invite else None)
    return _continue(request, user_id)


# --- Mein Konto ---------------------------------------------------------------------

def _account_page(request: Request, status: int = 200, **context):
    user = request.state.user
    with get_db() as conn:
        sessions = conn.execute("SELECT * FROM sessions WHERE user_id = ? AND stage = 'full' "
                                "ORDER BY last_seen DESC", (user["id"],)).fetchall()
        left = conn.execute("SELECT COUNT(*) FROM recovery_codes WHERE user_id = ?", (user["id"],)).fetchone()[0]
        me = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
    return page(request, "account.html", status, me=me, sessions=sessions, codes_left=left, now=time.time(),
                has_bot=bool(get_settings()["telegram_bot_token"]), **context)


@router.get("/account")
def account(request: Request):
    return _account_page(request)


@router.post("/account/password")
def change_password(request: Request, current: str = Form(""), password: str = Form("")):
    user = request.state.user
    auth.check_limit(f"password:{user['id']}", 8)
    if not auth.verify_password(current[:200], user["password_hash"]):
        auth.note_failure(f"password:{user['id']}")
        raise RuleError("Das bisherige Passwort stimmt nicht.")
    auth.check_new_password(password, user["name"])
    with get_db(write=True) as conn:
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (auth.hash_password(password), user["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user["id"], user["session"]))
    return go("/account", "Passwort geändert. Alle anderen Geräte sind abgemeldet.")


@router.post("/account/sessions")
def end_other_sessions(request: Request):
    user = request.state.user
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user["id"], user["session"]))
    return go("/account", "Alle anderen Geräte sind abgemeldet.")


@router.post("/account/codes")
def renew_codes(request: Request, code: str = Form("")):
    user = request.state.user
    if not user["totp_confirmed"]:
        raise RuleError("Der zweite Faktor ist noch nicht eingerichtet.")
    if not auth.check_code(user["id"], code):
        raise RuleError("Der Code stimmt nicht.")
    return _account_page(request, codes=auth.new_recovery_codes(user["id"]))


@router.post("/account/2fa")
def enable_second_factor(request: Request):
    """Nur ohne Pflicht nötig: zweiten Faktor freiwillig einrichten."""
    user = request.state.user
    if user["totp_confirmed"]:
        return go("/account")
    return _signed_in(request, user["id"], "enroll", "/login/enroll?next=/account")


@router.post("/account/telegram")
async def link_telegram(request: Request):
    if not get_settings()["telegram_bot_token"]:
        raise RuleError("Hinterlege zuerst unter „Mehr“ den Token eures Telegram-Bots.")
    code = secrets.token_hex(8)
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM telegram_codes WHERE user_id = ? OR expires_at < ?",
                     (request.state.user["id"], time.time()))
        conn.execute("INSERT INTO telegram_codes (code_hash, user_id, expires_at) VALUES (?, ?, ?)",
                     (auth.digest(code), request.state.user["id"], time.time() + 600))
    try:
        bot = (await notify.telegram_call("getMe", {}))["result"]["username"]
    except Exception:
        raise RuleError("Telegram ist nicht erreichbar, oder der Token stimmt nicht.") from None
    return _account_page(request, telegram_link=f"https://t.me/{bot}?start={code}", telegram_code=code, bot=bot)


@router.post("/account/telegram/remove")
def unlink_telegram(request: Request):
    with get_db(write=True) as conn:
        conn.execute("UPDATE users SET telegram_chat_id = NULL WHERE id = ?", (request.state.user["id"],))
    return go("/account", "Telegram ist nicht mehr verbunden.")


@router.post("/account/calendar")
def new_calendar_link(request: Request):
    token = secrets.token_urlsafe(24)
    with get_db(write=True) as conn:
        conn.execute("UPDATE users SET calendar_hash = ? WHERE id = ?", (auth.digest(token), request.state.user["id"]))
    return _account_page(request, calendar_link=f"{base_url(request)}/calendar/{token}.ics")


@router.post("/account/calendar/remove")
def remove_calendar_link(request: Request):
    with get_db(write=True) as conn:
        conn.execute("UPDATE users SET calendar_hash = '' WHERE id = ?", (request.state.user["id"],))
    return go("/account", "Das Kalender-Abo ist beendet. Der alte Link gilt nicht mehr.")


# --- Personen mit Zugang (alle haben die gleichen Rechte) --------------------------------

def _people_page(request: Request, **context):
    with get_db() as conn:
        people = conn.execute("SELECT * FROM users ORDER BY name").fetchall()
    return page(request, "people.html", people=people, **context)


@router.get("/people")
def people(request: Request):
    return _people_page(request)


@router.post("/people/invite")
def invite_person(request: Request):
    return _people_page(request, link=f"{base_url(request)}/invite/{auth.create_invite()}", link_for="")


def _person(conn, user_id: int):
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(404)
    return row


@router.post("/people/{user_id:int}/renew")
def renew_access(request: Request, user_id: int):
    with get_db() as conn:
        person = _person(conn, user_id)
    return _people_page(request, link=f"{base_url(request)}/invite/{auth.create_invite(user_id, days=1)}",
                        link_for=person["name"])


@router.post("/people/{user_id:int}/disable")
def disable_person(request: Request, user_id: int):
    if user_id == request.state.user["id"]:
        raise RuleError("Dich selbst kannst du nicht sperren.")
    with get_db(write=True) as conn:
        person = _person(conn, user_id)
        conn.execute("UPDATE users SET disabled_at = CURRENT_TIMESTAMP, telegram_chat_id = NULL WHERE id = ?", (user_id,))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM invites WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM telegram_codes WHERE user_id = ?", (user_id,))
    return go("/people", f"{person['name']} hat keinen Zugang mehr.", undo=f"/people/{user_id}/enable")


@router.post("/people/{user_id:int}/enable")
def enable_person(user_id: int):
    with get_db(write=True) as conn:
        person = _person(conn, user_id)
        conn.execute("UPDATE users SET disabled_at = NULL WHERE id = ?", (user_id,))
    return go("/people", f"{person['name']} hat wieder Zugang.")
