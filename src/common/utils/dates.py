"""Date parsing and display helpers."""

from datetime import date
from typing import Optional


def today_ddmmyyyy() -> str:
    """Return today's date formatted as DD-MM-YYYY."""
    return date.today().strftime("%d-%m-%Y")


def parse_ddmmyyyy_to_iso(date_text: str) -> Optional[str]:
    """Convert a DD-MM-YYYY string to YYYY-MM-DD, returning None if empty or invalid."""
    cleaned = date_text.strip()
    if not cleaned:
        return None
    parts = cleaned.split("-")
    if len(parts) != 3:
        return None
    try:
        day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
        parsed = date(year, month, day)
        return parsed.isoformat()
    except ValueError:
        return None


def iso_to_ddmmyyyy(iso_text: Optional[str]) -> str:
    """Convert YYYY-MM-DD to DD-MM-YYYY for filling input fields ('' if empty/invalid)."""
    parsed = parse_iso_date(iso_text)
    return parsed.strftime("%d-%m-%Y") if parsed else ""


def parse_iso_date(iso_text: Optional[str]) -> Optional[date]:
    """Parse the date part of an ISO string, returning None if empty or invalid."""
    if not iso_text:
        return None
    try:
        return date.fromisoformat(str(iso_text)[:10])
    except ValueError:
        return None


def add_months(start: date, months: int) -> date:
    """Add calendar months, clamping the day (31 Jan + 1 month = 28/29 Feb)."""
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    if month == 12:
        days_in_month = 31
    else:
        days_in_month = (date(year, month + 1, 1) - date(year, month, 1)).days
    return date(year, month, min(start.day, days_in_month))


def format_display_date(iso_text: Optional[str]) -> str:
    """Format a stored ISO date (YYYY-MM-DD[...]) as DD-MM-YYYY, matching the input forms.

    Values that are not valid ISO dates are returned unchanged.
    """
    if not iso_text:
        return ""
    text = str(iso_text)
    try:
        return date.fromisoformat(text[:10]).strftime("%d-%m-%Y")
    except ValueError:
        return text
