"""Validation and normalisation of member profile input."""

from datetime import date
import re
from typing import Optional

from .member_model import GENDERS, MemberProfile

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ProfileError(ValueError):
    """A profile field is invalid. ``field`` names the input to highlight."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def phone_digits(phone: str) -> str:
    """Digits only, with a Pakistani +92 prefix folded to a leading 0 (for duplicate checks)."""
    digits = re.sub(r"\D", "", phone)
    if digits.startswith("92") and len(digits) == 12:
        digits = "0" + digits[2:]
    return digits


def validate_profile(
    name: str,
    phone: str = "",
    gender: str = "",
    date_of_birth: Optional[str] = None,
    cnic: str = "",
    email: str = "",
    address: str = "",
    emergency_contact: str = "",
    notes: str = "",
    today: Optional[date] = None,
) -> MemberProfile:
    """Return a cleaned MemberProfile or raise ProfileError for the first invalid field."""
    today = today or date.today()

    name = " ".join(name.split())
    if not name:
        raise ProfileError("name", "Full name is required.")
    if len(name) > 80:
        raise ProfileError("name", "Full name is too long (max 80 characters).")

    phone = phone.strip()
    if phone:
        if not re.fullmatch(r"[+\d][\d\s()-]*", phone):
            raise ProfileError("phone", "Phone can contain digits, spaces, dashes and a leading +.")
        if not 7 <= len(phone_digits(phone)) <= 15:
            raise ProfileError("phone", "Phone number must have 7–15 digits.")

    gender = gender.strip()
    if gender and gender not in GENDERS:
        raise ProfileError("gender", f"Gender must be one of: {', '.join(GENDERS)}.")

    if date_of_birth:
        try:
            dob = date.fromisoformat(date_of_birth)
        except ValueError:
            raise ProfileError("date_of_birth", "Date of birth must be a valid date.") from None
        if dob > today:
            raise ProfileError("date_of_birth", "Date of birth cannot be in the future.")
        if today.year - dob.year > 120:
            raise ProfileError("date_of_birth", "Date of birth looks wrong (over 120 years).")

    cnic = cnic.strip()
    if cnic:
        cnic_digits = re.sub(r"\D", "", cnic)
        if len(cnic_digits) != 13 or not re.fullmatch(r"[\d-]+", cnic):
            raise ProfileError("cnic", "CNIC must have 13 digits, e.g. 35202-1234567-1.")
        cnic = f"{cnic_digits[:5]}-{cnic_digits[5:12]}-{cnic_digits[12]}"

    email = email.strip()
    if email and not _EMAIL_RE.match(email):
        raise ProfileError("email", "Enter a valid email address, e.g. name@example.com.")

    emergency_contact = emergency_contact.strip()
    if len(emergency_contact) > 120:
        raise ProfileError("emergency_contact", "Emergency contact is too long (max 120 characters).")

    return MemberProfile(
        name=name,
        phone=phone,
        gender=gender,
        date_of_birth=date_of_birth or None,
        cnic=cnic,
        email=email.lower(),
        address=address.strip(),
        emergency_contact=emergency_contact,
        notes=notes.strip(),
    )
