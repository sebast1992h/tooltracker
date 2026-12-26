"""Gemeinsames für alle Seiten: Vorlagen, Weiterleitung mit Rückmeldung, Formularhilfen."""
import base64
import json
from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from . import config, dates

templates = Jinja2Templates(directory=str(config.APP_DIR / "templates"))
templates.env.filters["datum"] = dates.spoken
templates.env.filters["seit"] = dates.since
templates.env.filters["tage"] = dates.days_text

FLASH = "tt_flash"


def _asset_version() -> str:
    files = [p for p in (config.APP_DIR / "static").glob("*.*")]
    return str(int(max((p.stat().st_mtime for p in files), default=0)))


templates.env.globals["asset_version"] = _asset_version()


def page(request: Request, name: str, status_code: int = 200, **context):
    """Seite rendern und die Rückmeldung der letzten Aktion einmalig anzeigen."""
    flash = None
    raw = request.cookies.get(FLASH)
    if raw:
        try:
            flash = json.loads(base64.urlsafe_b64decode(raw))
            if not safe_path(flash.get("undo", ""), ""):
                flash["undo"] = ""
        except (ValueError, AttributeError):
            flash = None
    context.update(flash=flash, today=date.today().isoformat(), path=request.url.path)
    response = templates.TemplateResponse(request, name, context, status_code=status_code)
    if raw:
        response.delete_cookie(FLASH)
    return response


def safe_path(target: Optional[str], fallback: str = "/") -> str:
    """Nur Ziele innerhalb der App zulassen."""
    if target and target.startswith("/") and not target.startswith("//") \
            and "\\" not in target and target.isprintable():
        return target
    return fallback


def go(url: str, text: str = "", undo: str = "", error: bool = False) -> RedirectResponse:
    """Weiterleiten. `undo` ist die Adresse, die die Aktion zurücknimmt."""
    response = RedirectResponse(url, status_code=303)
    if text:
        data = json.dumps({"text": text, "undo": undo, "error": error}).encode()
        response.set_cookie(FLASH, base64.urlsafe_b64encode(data).decode(),
                            max_age=60, httponly=True, samesite="lax")
    return response


def is_photo(name: str) -> bool:
    return Path(name or "").suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}


templates.env.tests["photo"] = is_photo
