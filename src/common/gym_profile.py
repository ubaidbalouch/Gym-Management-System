"""Gym details printed on receipts and report headers.

The values come from the Settings screen once the app registers a provider
(see ``settings_service.apply_runtime_settings``); otherwise defaults are used.
"""

from dataclasses import dataclass
import logging
from typing import Callable, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GymProfile:
    name: str = "GymOS Fitness"
    address: str = ""
    phone: str = ""
    receipt_footer: str = "Thank you for training with us!"
    currency: str = "PKR"


_provider: Optional[Callable[[], GymProfile]] = None


def set_provider(provider: Optional[Callable[[], GymProfile]]) -> None:
    global _provider
    _provider = provider


def current_profile() -> GymProfile:
    """Saved gym details, or the defaults if Settings can't be read (never blocks a receipt)."""
    if _provider is None:
        return GymProfile()
    try:
        return _provider()
    except Exception:
        logger.exception("Could not read gym settings; using defaults")
        return GymProfile()
