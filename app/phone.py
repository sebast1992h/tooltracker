"""Telefonnummern erkennen und für WhatsApp und SMS aufbereiten."""
import re

from . import config

PHONE = re.compile(r"\+?\(?\d[\d\s/().-]{5,}\d")


def split_phone(text: str) -> tuple[str, str]:
    """Trennt „0171 2345678, klingeln bei Meier“ in Nummer und Rest."""
    text = (text or "").strip()
    match = PHONE.search(text)
    if not match or sum(c.isdigit() for c in match.group()) < 7:
        return "", text
    rest = (text[:match.start()] + " " + text[match.end():]).strip(" ,;:-")
    return match.group().strip(), " ".join(rest.split())


def international(number: str) -> str:
    """0171 234 567 wird zu 49171234567, ohne Plus."""
    number = re.sub(r"\(0\)", "", number or "")
    digits = re.sub(r"\D", "", number)
    if number.strip().startswith("+"):
        return digits
    if digits.startswith("00"):
        return digits[2:]
    return config.COUNTRY_CODE + digits[1:] if digits.startswith("0") else digits
