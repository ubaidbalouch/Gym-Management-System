"""Key/value settings with defaults, validation and typed accessors.

Values are stored as text in the ``settings`` table; lists are JSON.
"""

import json
import re
from typing import Optional

from src.common.database import DatabaseConnection
from src.common.gym_profile import GymProfile

DEFAULT_PAYMENT_METHODS: tuple[str, ...] = ("Cash", "Card", "Bank Transfer", "Jazz Cash", "Easy Paisa")
CHECKIN_POLICIES = {"block": "Block (Admin override needed)", "warn": "Warn only (allow check-in)"}

DEFAULTS: dict[str, str] = {
    "gym_name": "GymOS Fitness",
    "gym_address": "",
    "gym_phone": "",
    "receipt_footer": "Thank you for training with us!",
    "currency": "PKR",
    "payment_methods": json.dumps(list(DEFAULT_PAYMENT_METHODS)),
    "expiring_days": "7",
    "checkin_policy": "block",
    "auto_backup_keep": "7",
}

# Fee types the app itself relies on; they cannot be removed.
PROTECTED_FEE_TYPES = ("Membership Fee", "Admission Fee", "Personal Training")


class SettingsService:
    def __init__(self, db: DatabaseConnection) -> None:
        self.db = db

    # ----- raw access ------------------------------------------------------------------

    def get(self, key: str) -> str:
        with self.db.session() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return str(row[0]) if row else DEFAULTS.get(key, "")

    def set_many(self, values: dict[str, str]) -> None:
        unknown = set(values) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"Unknown setting(s): {', '.join(sorted(unknown))}")
        with self.db.session() as conn:
            conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                list(values.items()),
            )

    # ----- typed accessors --------------------------------------------------------------

    def gym_profile(self) -> GymProfile:
        return GymProfile(
            name=self.get("gym_name") or DEFAULTS["gym_name"],
            address=self.get("gym_address"),
            phone=self.get("gym_phone"),
            receipt_footer=self.get("receipt_footer"),
            currency=self.currency(),
        )

    def currency(self) -> str:
        return self.get("currency") or "PKR"

    def payment_methods(self) -> tuple[str, ...]:
        try:
            methods = tuple(str(m) for m in json.loads(self.get("payment_methods")) if str(m).strip())
        except (ValueError, TypeError):
            methods = ()
        return methods or DEFAULT_PAYMENT_METHODS

    def expiring_days(self) -> int:
        try:
            return max(1, min(60, int(self.get("expiring_days"))))
        except ValueError:
            return 7

    def checkin_policy(self) -> str:
        policy = self.get("checkin_policy")
        return policy if policy in CHECKIN_POLICIES else "block"

    def auto_backup_keep(self) -> int:
        try:
            return max(1, min(60, int(self.get("auto_backup_keep"))))
        except ValueError:
            return 7

    # ----- saving from the Settings screen -------------------------------------------------

    def save_general(
        self,
        gym_name: str,
        gym_address: str,
        gym_phone: str,
        receipt_footer: str,
        currency: str,
        expiring_days: str,
        checkin_policy: str,
        auto_backup_keep: str,
    ) -> None:
        name = " ".join(gym_name.split())
        if not name:
            raise ValueError("Gym name is required (it is printed on receipts).")
        currency = currency.strip().upper()
        if not re.fullmatch(r"[A-Z]{2,4}|Rs\.?", currency, flags=re.IGNORECASE):
            raise ValueError("Currency should be a short code like PKR, USD or AED.")
        try:
            days = int(str(expiring_days).strip())
        except ValueError:
            raise ValueError("'Expiring soon' days must be a whole number.") from None
        if not 1 <= days <= 60:
            raise ValueError("'Expiring soon' days must be between 1 and 60.")
        try:
            keep = int(str(auto_backup_keep).strip())
        except ValueError:
            raise ValueError("Backups to keep must be a whole number.") from None
        if not 1 <= keep <= 60:
            raise ValueError("Backups to keep must be between 1 and 60.")
        if checkin_policy not in CHECKIN_POLICIES:
            raise ValueError("Choose a check-in rule.")
        self.set_many({
            "gym_name": name,
            "gym_address": " ".join(gym_address.split()),
            "gym_phone": gym_phone.strip(),
            "receipt_footer": receipt_footer.strip(),
            "currency": currency,
            "expiring_days": str(days),
            "checkin_policy": checkin_policy,
            "auto_backup_keep": str(keep),
        })

    def set_payment_methods(self, methods: list[str]) -> tuple[str, ...]:
        cleaned: list[str] = []
        for m in methods:
            m = " ".join(m.split())
            if m and m.lower() not in (c.lower() for c in cleaned):
                cleaned.append(m)
        if not cleaned:
            raise ValueError("Keep at least one payment method.")
        if any(len(m) > 30 for m in cleaned):
            raise ValueError("Payment method names must be 30 characters or less.")
        self.set_many({"payment_methods": json.dumps(cleaned)})
        return tuple(cleaned)

    # ----- fee types ---------------------------------------------------------------------------

    def fee_types_in_use(self) -> list[tuple[int, str, int]]:
        """(fee_type_id, name, number of fees using it)."""
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT ft.fee_type_id, ft.fee_name, COUNT(mf.fee_id) FROM fee_types ft "
                "LEFT JOIN member_fees mf ON mf.fee_type_id = ft.fee_type_id "
                "GROUP BY ft.fee_type_id ORDER BY ft.fee_type_id"
            ).fetchall()
        return [(int(r[0]), str(r[1]), int(r[2])) for r in rows]

    def add_fee_type(self, name: str) -> int:
        name = " ".join(name.split())
        if not name:
            raise ValueError("Enter a fee type name.")
        with self.db.session() as conn:
            if conn.execute("SELECT 1 FROM fee_types WHERE fee_name = ? COLLATE NOCASE", (name,)).fetchone():
                raise ValueError(f"'{name}' already exists.")
            return int(conn.execute("INSERT INTO fee_types (fee_name) VALUES (?)", (name,)).lastrowid)

    def remove_fee_type(self, fee_type_id: int) -> str:
        with self.db.session() as conn:
            row = conn.execute("SELECT fee_name FROM fee_types WHERE fee_type_id = ?", (fee_type_id,)).fetchone()
            if not row:
                raise ValueError("That fee type does not exist.")
            name = str(row[0])
            if name in PROTECTED_FEE_TYPES:
                raise ValueError(f"'{name}' is used by the app itself and cannot be removed.")
            if conn.execute("SELECT 1 FROM member_fees WHERE fee_type_id = ?", (fee_type_id,)).fetchone():
                raise ValueError(f"'{name}' is used by existing fees and cannot be removed.")
            conn.execute("DELETE FROM fee_types WHERE fee_type_id = ?", (fee_type_id,))
        return name


def apply_runtime_settings(settings: Optional[SettingsService]) -> None:
    """Point the shared helpers (receipts, money formatting) at the saved settings."""
    from src.common import gym_profile
    from src.common.utils import currency

    if settings is None:
        gym_profile.set_provider(None)
        currency.set_currency_code("PKR")
        return
    gym_profile.set_provider(settings.gym_profile)
    currency.set_currency_code(settings.currency())
