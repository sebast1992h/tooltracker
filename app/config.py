"""Pfade und Umgebungsvariablen."""
import os
from pathlib import Path

APP_DIR = Path(__file__).parent
DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data"))
UPLOAD_DIR = DATA_DIR / "uploads"
THUMB_DIR = UPLOAD_DIR / "thumbs"
BACKUP_DIR = DATA_DIR / "backups"
DB_PATH = DATA_DIR / "tools.db"

TELEGRAM_API = os.getenv("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
PUBLIC_URL = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
REQUIRE_2FA = os.getenv("REQUIRE_2FA", "true").strip().lower() not in ("0", "false", "nein", "no")
COUNTRY_CODE = os.getenv("COUNTRY_CODE", "49").strip().lstrip("+")
MAX_UPLOAD_BYTES = 30 * 1024 * 1024
KEEP_BACKUPS = 14

for folder in (DATA_DIR, UPLOAD_DIR, THUMB_DIR, BACKUP_DIR):
    folder.mkdir(parents=True, exist_ok=True)
