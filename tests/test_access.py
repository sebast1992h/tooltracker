import re
import time

import pytest

from app import auth, config, db, manage
from tests.conftest import sign_in

PASSWORD = "vier zufällige Wörter hier"


def code_for(name="Sebastian", ahead=0):
    with db.get_db() as conn:
        secret = conn.execute("SELECT totp_secret FROM users WHERE name = ?", (name,)).fetchone()[0]
    return auth.totp(secret, int(time.time() // 30) + ahead)


def set_up(client):
    client.post("/setup", data={"code": auth.setup_code, "name": "Sebastian", "password": PASSWORD})
    page = client.post("/login/enroll", data={"code": code_for()})
    return re.findall(r"<code>([0-9a-f]{5}-[0-9a-f]{5})</code>", page.text)


def test_totp_matches_the_standard():
    # Testwerte aus RFC 6238
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert auth.totp(secret, 59 // 30) == "287082"
    assert auth.totp(secret, 1111111109 // 30) == "081804"


def test_everything_is_closed_without_login(visitor):
    sign_in(visitor)
    visitor.cookies.clear()
    from app.main import PUBLIC_PAGES, app
    for route in app.routes:
        path = re.sub(r"\{[^}]+\}", "1", route.path)
        if path in PUBLIC_PAGES or path.startswith(("/static", "/invite")):
            continue
        for method in getattr(route, "methods", None) or ["GET"]:
            response = visitor.request(method, path, follow_redirects=False)
            if path == "/calendar/1.ics":  # eigener Schutz über den geheimen Link
                assert response.status_code in (404, 405)
                continue
            closed = response.status_code == 401 or \
                (response.status_code == 303 and response.headers["location"].startswith("/login"))
            assert closed, (method, path, response.status_code)


def test_first_account_needs_code_from_log(visitor):
    assert visitor.get("/", follow_redirects=False).headers["location"] == "/setup"
    bad = visitor.post("/setup", data={"code": "falsch", "name": "Fremd", "password": PASSWORD})
    assert bad.status_code == 422 and not auth.has_users()
    assert len(set_up(visitor)) == 8
    assert "Verliehen" in visitor.get("/").text
    # Danach ist die Einrichtung geschlossen
    visitor.post("/setup", data={"code": "", "name": "Fremd", "password": PASSWORD})
    with db.get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_login_needs_password_and_code(visitor):
    codes = set_up(visitor)
    visitor.post("/logout")
    assert visitor.get("/tools", follow_redirects=False).status_code == 303
    assert visitor.post("/login", data={"name": "Sebastian", "password": "falsch"}).status_code == 422
    page = visitor.post("/login", data={"name": "sebastian", "password": PASSWORD, "next": "/t/5"})
    assert "Code eingeben" in page.text
    assert visitor.get("/tools", follow_redirects=False).status_code == 303  # Passwort allein reicht nicht
    assert visitor.post("/login/code", data={"code": "000000"}).status_code == 422
    # Der Code von der Einrichtung ist verbraucht
    assert visitor.post("/login/code", data={"code": code_for()}).status_code == 422
    done = visitor.post("/login/code", data={"code": code_for(ahead=1), "next": "/tools"}, follow_redirects=False)
    assert done.headers["location"] == "/tools"
    assert visitor.get("/tools").status_code == 200
    # Notfallcode gilt genau einmal
    for expected in (303, 422):
        visitor.cookies.clear()
        visitor.post("/login", data={"name": "Sebastian", "password": PASSWORD})
        assert visitor.post("/login/code", data={"code": codes[0]}, follow_redirects=False).status_code == expected


def test_guessing_is_stopped(visitor):
    set_up(visitor)
    visitor.post("/logout")
    for _ in range(5):
        visitor.post("/login", data={"name": "Sebastian", "password": "falsch"})
    page = visitor.post("/login", data={"name": "Sebastian", "password": PASSWORD})
    assert page.status_code == 422 and "Zu viele Fehlversuche" in page.text


def test_forms_from_other_sites_are_refused(client, conn):
    for origin in ({"origin": "https://boese.example"}, {"origin": "null"}, {"origin": ""}):
        assert client.post("/tools", data={"name": "X"}, headers=origin).status_code == 403
    assert conn.execute("SELECT COUNT(*) FROM tools").fetchone()[0] == 0


def test_invite_and_disable(client):
    page = client.post("/people/invite").text
    path = re.search(r"http://testserver(/invite/[\w-]+)", page)[1]
    mine = client.cookies.get(auth.COOKIE)
    client.cookies.clear()
    assert client.post(path, data={"name": "Sebastian", "password": PASSWORD}).status_code == 422
    assert client.post(path, data={"name": "Anna", "password": "kurz"}).status_code == 422
    assert "Zweiten Faktor" in client.post(path, data={"name": "Anna", "password": PASSWORD}).text
    client.post("/login/enroll", data={"code": code_for("Anna")})
    assert client.get("/").status_code == 200
    assert client.get(path).status_code == 404  # gilt nur einmal
    hers = client.cookies.get(auth.COOKIE)
    client.cookies.clear()
    client.cookies.set(auth.COOKIE, mine)
    with db.get_db() as conn:
        anna = conn.execute("SELECT id FROM users WHERE name = 'Anna'").fetchone()[0]
    client.post(f"/people/{anna}/disable")
    assert auth.session_user(hers) is None
    assert client.post("/people/1/disable").status_code == 422  # nicht sich selbst


def test_change_password_signs_out_others(client, conn):
    with db.get_db(write=True) as c:
        c.execute("UPDATE users SET password_hash = ?", (auth.hash_password(PASSWORD),))
    other = auth.start_session(1, "full", "Altes Handy")
    assert client.post("/account/password", data={"current": "falsch", "password": "ganz neues Passwort"}).status_code == 422
    client.post("/account/password", data={"current": PASSWORD, "password": "ganz neues Passwort"})
    assert auth.session_user(other) is None and client.get("/account").status_code == 200


def test_api_key(client, add_tool):
    add_tool()
    key = re.search(r'<code class="code">([\w-]{40,})</code>', client.post("/settings/api-key").text)[1]
    client.cookies.clear()
    assert client.get("/api/summary").status_code == 401
    assert client.get("/api/summary", headers={"Authorization": "Bearer falsch"}).status_code == 401
    assert client.get("/api/summary", headers={"Authorization": f"Bearer {key}"}).json()["total_tools"] == 1
    assert client.get("/tools", headers={"Authorization": f"Bearer {key}"}, follow_redirects=False).status_code == 303


def test_secrets_are_not_in_pages(client):
    db.save_settings({"telegram_bot_token": "1:geheim", "api_key_hash": "abcdef123456"})
    page = client.get("/settings").text
    assert "1:geheim" not in page and "abcdef123456" not in page


def test_secure_cookie_and_headers_behind_https(visitor):
    visitor.base_url = "https://testserver"
    visitor.headers.update({"origin": "https://testserver"})
    response = visitor.post("/setup", data={"code": auth.setup_code, "name": "Sebastian", "password": PASSWORD},
                            follow_redirects=False)
    cookie = response.headers["set-cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Strict-Transport-Security" in response.headers and "script-src" not in response.headers["Content-Security-Policy"]


def test_emergency_access(client, capsys):
    assert manage.main(["zugang", "Sebastian"]) == 0
    path = re.search(r"/invite/[\w-]+", capsys.readouterr().out)[0]
    client.cookies.clear()
    assert "Zweiten Faktor" in client.post(path, data={"password": PASSWORD}).text
    assert manage.main(["zugang", "Niemand"]) == 1


def test_second_factor_can_be_optional(visitor, monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_2FA", False)
    visitor.post("/setup", data={"code": auth.setup_code, "name": "Sebastian", "password": PASSWORD})
    assert visitor.get("/", follow_redirects=False).status_code == 200


@pytest.mark.parametrize("target", ["//boese.example", "https://boese.example", "/\\boese.example"])
def test_login_does_not_redirect_elsewhere(client, target):
    response = client.get("/login", params={"next": target}, follow_redirects=False)
    assert response.headers["location"] == "/"


def test_labels(client, add_tool, conn):
    a, b = add_tool("Säge", location="Garage > Kiste 1"), add_tool("Feile", location="Garage")
    db.save_settings({"public_url": "https://werkzeug.example.de"})
    page = client.get(f"/labels?ids={a}&ids={b}&skip=3").text
    assert page.count("data:image/svg") == 2 and "https://werkzeug.example.de" in page
    assert client.get("/labels?places=all").text.count("data:image/svg") == 2
    assert client.get("/labels?inside=1").text.count("data:image/svg") == 2
    assert client.get(f"/t/{a}", follow_redirects=False).headers["location"] == f"/tools/{a}"
    assert client.get("/o/1", follow_redirects=False).headers["location"] == "/locations/1"
    assert client.get("/labels").status_code == 200


def test_pages_load(client):
    for url in ["/account", "/people", "/login/code", "/static/manifest.webmanifest"]:
        assert client.get(url).status_code == 200, url
