"""ToolTracker: Werkzeugbestand und Verleih für den eigenen Haushalt."""
import asyncio
import logging
from contextlib import asynccontextmanager
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import auth, config, photos, reminders, telegram_bot
from .db import get_db, get_settings, init_db
from .errors import RuleError
from .routes import (account, borrowed, calendar, contacts, labels, loans, locations, scan, settings, supplies, tools,
                     toolsets)
from .web import page

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # sonst stünde der Bot-Token im Log
logging.getLogger("apscheduler").setLevel(logging.WARNING)

CSP = ("default-src 'self'; img-src 'self' data: blob:; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    auth.prepare_setup()
    reminders.schedule_jobs()
    reminders.scheduler.start()
    tasks = [asyncio.create_task(telegram_bot.polling_loop()),
             asyncio.create_task(reminders.catch_up())]
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    reminders.scheduler.shutdown(wait=False)


app = FastAPI(title="ToolTracker", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(config.APP_DIR / "static")), name="static")
for module in (account, borrowed, calendar, loans, tools, locations, contacts, labels, scan, supplies, toolsets, settings):
    app.include_router(module.router)


PUBLIC = ("/static/", "/invite/", "/calendar/")  # Kalender-Apps weisen sich über den geheimen Link aus
PUBLIC_PAGES = {"/login", "/login/code", "/login/enroll", "/setup", "/healthz"}
KEY_PATHS = {"/api/summary", "/reminders/test"}


def _same_origin(request: Request) -> bool:
    """Formulare nur von der eigenen Seite annehmen (Schutz vor CSRF)."""
    source = request.headers.get("origin") or request.headers.get("referer") or ""
    host = urlsplit(source).netloc
    public = get_settings().get("public_url") or config.PUBLIC_URL
    return bool(host) and host in {request.headers.get("host"), urlsplit(public).netloc}


def _check_access(request: Request):
    """None = darf durch. Sonst die Antwort, die statt der Seite kommt."""
    path = request.url.path
    request.state.user = None
    if path in KEY_PATHS and auth.valid_api_key(request.headers.get("authorization", "")):
        return None
    if request.method not in ("GET", "HEAD", "OPTIONS") and not _same_origin(request):
        return JSONResponse({"ok": False, "message": "Die Anfrage kam nicht von dieser Seite."}, status_code=403)
    user = auth.session_user(request.cookies.get(auth.COOKIE))
    if user and user["stage"] == "full":
        request.state.user = user
        return None
    if path.startswith(PUBLIC) or path in PUBLIC_PAGES:
        return None
    if _wants_json(request) or path == "/search":
        return JSONResponse({"ok": False, "message": "Bitte zuerst anmelden."}, status_code=401)
    if not auth.has_users():
        return RedirectResponse("/setup", status_code=303)
    target = path + (f"?{request.url.query}" if request.url.query else "") if request.method == "GET" else "/"
    return RedirectResponse(f"/login?next={quote(target)}", status_code=303)


@app.middleware("http")
async def guard(request: Request, call_next):
    length = request.headers.get("content-length", "0")
    if "chunked" in request.headers.get("transfer-encoding", "").lower():
        return PlainTextResponse("Größe der Anfrage fehlt.", status_code=411)
    if length.isdigit() and int(length) > config.MAX_UPLOAD_BYTES + 1024 * 1024:
        return PlainTextResponse("Die Datei ist zu groß. Erlaubt sind 30 MB.", status_code=413)
    response = _check_access(request) or await call_next(request)
    if not request.url.path.startswith(("/static/", "/uploads/")):
        response.headers.setdefault("Cache-Control", "no-store")
    if request.url.scheme == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


def _wants_json(request: Request) -> bool:
    return request.url.path.startswith(("/api/", "/reminders/", "/settings/test", "/scan/item"))


@app.exception_handler(RuleError)
async def rule_error(request: Request, exc: RuleError):
    if _wants_json(request):
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=422)
    return page(request, "error.html", 422, title="Das geht so nicht", message=str(exc))


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    if _wants_json(request):
        return JSONResponse({"ok": False, "message": "Ungültige Eingabe."}, status_code=422)
    return page(request, "error.html", 422, title="Eingabe unvollständig",
                message="Ein Feld fehlt oder enthält etwas Unerwartetes. Geh zurück und prüfe die Angaben.")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if _wants_json(request):
        return JSONResponse({"ok": False, "message": str(exc.detail)}, status_code=exc.status_code)
    if exc.status_code == 303:
        return RedirectResponse(exc.headers["Location"], status_code=303)
    if exc.status_code == 404:
        return page(request, "error.html", 404, title="Nicht gefunden",
                    message="Diese Seite gibt es nicht, oder der Eintrag wurde gelöscht.")
    return page(request, "error.html", exc.status_code, title="Das hat nicht geklappt", message=str(exc.detail))


@app.get("/uploads/{name}")
def photo(name: str):
    path = photos.path_for(name)
    if not path:
        raise HTTPException(404)
    return FileResponse(path, media_type=photos.SERVED[path.suffix.lower()],
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.get("/uploads/thumbs/{name}")
def thumb(name: str):
    path = photos.thumb_for(name)
    if not path:
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.get("/healthz")
def healthz():
    with get_db() as conn:
        conn.execute("SELECT 1 FROM tools LIMIT 1")
    return {"ok": True}
