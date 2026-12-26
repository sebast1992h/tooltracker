"""Fotos prüfen, verkleinern und ohne Metadaten (auch ohne GPS-Ort) speichern."""
import asyncio
import io
import uuid
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from . import config
from .errors import RuleError

pillow_heif.register_heif_opener()
MAX_PIXELS = 60_000_000  # reicht für 48-Megapixel-Handys
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
SERVED = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
          ".webp": "image/webp", ".gif": "image/gif"}


def _load(source) -> Image.Image:
    img = Image.open(source)
    if img.width * img.height > MAX_PIXELS:  # vor dem Entpacken prüfen
        raise ValueError("zu viele Bildpunkte")
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        white = Image.new("RGB", img.size, "white")
        white.paste(img, mask=img.getchannel("A"))
        return white
    return img.convert("RGB")


async def store(upload) -> str:
    """Speichert ein hochgeladenes Foto und gibt den Dateinamen zurück."""
    if not upload or not upload.filename:
        return ""
    data = await upload.read()
    if not data:
        return ""
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise RuleError("Das Foto ist zu groß. Erlaubt sind 30 MB.")
    return await asyncio.to_thread(_save, data)


def _save(data: bytes) -> str:
    try:
        img = _load(io.BytesIO(data))
    except Exception:
        raise RuleError("Diese Datei ist kein lesbares Foto. Erlaubt sind JPG, PNG, WebP und HEIC "
                        "bis 60 Megapixel.") from None
    img.thumbnail((1600, 1600))
    name = f"{uuid.uuid4().hex}.jpg"
    img.save(config.UPLOAD_DIR / name, "JPEG", quality=84)
    return name


def delete(name: str) -> None:
    if name:
        (config.UPLOAD_DIR / Path(name).name).unlink(missing_ok=True)
        (config.THUMB_DIR / f"{Path(name).stem}.jpg").unlink(missing_ok=True)


def path_for(name: str) -> Path | None:
    """Nur echte Bildformate ausliefern, nie fremde Dateitypen."""
    path = config.UPLOAD_DIR / Path(name).name
    return path if path.suffix.lower() in SERVED and path.is_file() else None


def thumb_for(name: str) -> Path | None:
    original = path_for(name)
    if not original:
        return None
    thumb = config.THUMB_DIR / f"{original.stem}.jpg"
    if not thumb.exists():
        try:
            img = _load(original)
        except Exception:
            return None
        img.thumbnail((320, 320))
        temp = thumb.with_suffix(f".{uuid.uuid4().hex}.tmp")
        img.save(temp, "JPEG", quality=80)
        temp.replace(thumb)
    return thumb
