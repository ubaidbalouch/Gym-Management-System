"""Gym details printed on receipts and report headers.

These are defaults; the Settings screen (Phase 10) will make them editable.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class GymProfile:
    name: str = "GymOS Fitness"
    address: str = ""
    phone: str = ""
    receipt_footer: str = "Thank you for training with us!"
    currency: str = "PKR"


def current_profile() -> GymProfile:
    return GymProfile()
