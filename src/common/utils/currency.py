"""PKR currency formatting and amount validation helpers."""


def format_pkr(amount: float | int | None) -> str:
    """Format a numeric amount as PKR currency."""
    value = float(amount or 0.0)
    return f"PKR {value:,.2f}"


def format_pkr_compact(amount: float | int | None) -> str:
    """Short PKR text for stat cards: 'PKR 25,000', 'PKR 1,250.50', 'PKR 1.25M'."""
    value = float(amount or 0.0)
    if abs(value) >= 1_000_000:
        return f"PKR {value / 1_000_000:,.2f}M"
    if value == int(value):
        return f"PKR {int(value):,}"
    return f"PKR {value:,.2f}"


def parse_positive_amount(raw: str, field_name: str = "Amount") -> float:
    """Parse a positive amount from user input (thousands commas allowed), raising ValueError with context."""
    cleaned = raw.strip().replace(",", "")
    if not cleaned:
        raise ValueError(f"Please enter {field_name}!")
    try:
        value = float(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid {field_name}: '{cleaned}'. Please enter a valid number.") from exc
    if value <= 0:
        raise ValueError(f"{field_name} must be greater than 0!")
    return value


def parse_optional_amount(raw: str, field_name: str = "Amount") -> float:
    """Parse an optional non-negative amount (blank = 0), allowing thousands commas."""
    cleaned = raw.strip().replace(",", "")
    if not cleaned:
        return 0.0
    try:
        value = float(cleaned)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a number.") from exc
    if value < 0:
        raise ValueError(f"{field_name} cannot be negative.")
    return round(value, 2)


def parse_discount(raw: str, base_amount: float) -> float:
    """Parse a discount as an amount ('500') or a percentage of ``base_amount`` ('10%')."""
    text = raw.strip().replace(",", "")
    if text.endswith("%"):
        try:
            percent = float(text[:-1].strip())
        except ValueError as exc:
            raise ValueError("Discount must be a number or a percentage, e.g. 500 or 10%.") from exc
        if not 0 <= percent <= 100:
            raise ValueError("Discount percentage must be between 0% and 100%.")
        return round(base_amount * percent / 100, 2)
    return parse_optional_amount(text, "Discount")
