"""Datumsangaben, wie man sie sagen würde."""
from datetime import date

MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
          "August", "September", "Oktober", "November", "Dezember"]


def parse(value) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat((value or "").strip()[:10])


def spoken(value) -> str:
    """28. Dezember, bei anderem Jahr mit Jahreszahl."""
    if not value:
        return ""
    day = parse(value)
    text = f"{day.day}. {MONTHS[day.month - 1]}"
    return text if day.year == date.today().year else f"{text} {day.year}"


def days_text(count: int) -> str:
    return "1 Tag" if count == 1 else f"{count} Tage"


def since(value) -> str:
    count = (date.today() - parse(value)).days
    if count <= 0:
        return "seit heute"
    if count == 1:
        return "seit gestern"
    return f"seit {count} Tagen"


def due_text(due: date) -> str:
    left = (due - date.today()).days
    if left < -1:
        return f"Seit {-left} Tagen überfällig"
    return {-1: "Seit gestern überfällig", 0: "Heute fällig", 1: "Morgen fällig"}.get(
        left, f"Fällig in {left} Tagen"
    )
