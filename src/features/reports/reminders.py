"""Ready-to-send reminder messages (copy to clipboard or open in WhatsApp)."""

from urllib.parse import quote

from src.common.gym_profile import GymProfile
from src.features.members.member_validation import phone_digits
from src.features.memberships.membership_service import AttentionItem


def reminder_text(item: AttentionItem, gym: GymProfile) -> str:
    """A polite message matching why the member needs attention."""
    greeting = f"Assalam o Alaikum {item.member_name},"
    if item.category == "Overdue":
        body = (f"this is a friendly reminder from {gym.name}: {item.detail}. "
                "Please clear the payment at the front desk at your earliest convenience.")
    elif item.category == "Expiring":
        body = (f"your membership at {gym.name} is ending soon — {item.detail}. "
                "Renew at the front desk to keep training without a break.")
    else:
        body = (f"we miss you at {gym.name}! {item.detail}. "
                "Renew your membership at the front desk whenever you're ready.")
    sign = "Thank you!" + (f" ({gym.phone})" if gym.phone else "")
    return f"{greeting} {body} {sign}"


def whatsapp_url(phone: str, text: str) -> str:
    """wa.me link with a Pakistani number in international format (03xx... -> 923xx...)."""
    digits = phone_digits(phone)
    if digits.startswith("0"):
        digits = "92" + digits[1:]
    if not digits:
        raise ValueError("This member has no phone number.")
    return f"https://wa.me/{digits}?text={quote(text)}"
