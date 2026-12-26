"""Tägliche Sicherung der Datenbank und Komplett-Download als ZIP.

Fotos werden nie verändert, nur neu angelegt. Deshalb reicht für die nächtliche
Sicherung die Datenbank; den Ordner uploads/ kopiert man einfach mit.
"""
import re
import tempfile
import zipfile
from datetime import date
from pathlib import Path

from . import config
from .db import copy_database

PATTERN = re.compile(r"^tools-(\d{4}-\d{2}-\d{2})\.db$")


def _daily() -> list[tuple[date, Path]]:
    found = [(PATTERN.match(p.name), p) for p in config.BACKUP_DIR.iterdir()]
    return sorted((date.fromisoformat(m.group(1)), p) for m, p in found if m)


def create() -> Path:
    target = config.BACKUP_DIR / f"tools-{date.today().isoformat()}.db"
    temp = target.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    copy_database(temp)
    temp.replace(target)
    for _, old in _daily()[:-config.KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    return target


def latest() -> dict | None:
    files = _daily()
    return {"date": files[-1][0], "path": files[-1][1], "count": len(files)} if files else None


def full_zip() -> Path:
    """Datenbank und Fotos in einer Datei. Der Aufrufer löscht sie wieder."""
    with tempfile.TemporaryDirectory() as folder:
        db_copy = Path(folder) / "tools.db"
        copy_database(db_copy)
        handle = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
        with handle, zipfile.ZipFile(handle, "w", zipfile.ZIP_STORED) as archive:
            archive.write(db_copy, "tools.db", zipfile.ZIP_DEFLATED)
            for photo in sorted(config.UPLOAD_DIR.iterdir()):
                if photo.is_file():
                    archive.write(photo, f"uploads/{photo.name}")
    return Path(handle.name)
