"""Membership plan model, validation and SQLite repository."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Mapping, Optional

from src.common.database import DatabaseConnection
from src.common.utils import add_months, format_pkr

DURATION_UNITS: tuple[str, ...] = ("days", "months")
_PLAN_COLUMNS = (
    "plan_id, name, duration_value, duration_unit, price, admission_fee, description, "
    "is_active, created_at"
)


@dataclass(frozen=True)
class Plan:
    plan_id: int
    name: str
    duration_value: int
    duration_unit: str
    price: float
    admission_fee: float
    description: str
    is_active: bool
    created_at: str

    @property
    def duration_label(self) -> str:
        unit = self.duration_unit.rstrip("s") if self.duration_value == 1 else self.duration_unit
        return f"{self.duration_value} {unit}"

    @property
    def option_label(self) -> str:
        """Text used in plan dropdowns, e.g. '3 - Quarterly (3 months, PKR 8,000.00)'."""
        return f"{self.plan_id} - {self.name} ({self.duration_label}, {format_pkr(self.price)})"

    def end_date_for(self, start: date) -> date:
        """Last day (inclusive) of a period that starts on ``start``."""
        if self.duration_unit == "months":
            return add_months(start, self.duration_value) - timedelta(days=1)
        return start + timedelta(days=self.duration_value - 1)

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "Plan":
        return cls(
            plan_id=int(row["plan_id"]),
            name=str(row["name"]),
            duration_value=int(row["duration_value"]),
            duration_unit=str(row["duration_unit"]),
            price=float(row["price"]),
            admission_fee=float(row["admission_fee"] or 0),
            description=str(row["description"] or ""),
            is_active=bool(row["is_active"]),
            created_at=str(row["created_at"] or ""),
        )


@dataclass(frozen=True)
class PlanInput:
    name: str
    duration_value: int
    duration_unit: str
    price: float
    admission_fee: float = 0.0
    description: str = ""


def validate_plan(
    name: str,
    duration_value: str,
    duration_unit: str,
    price: str,
    admission_fee: str = "",
    description: str = "",
) -> PlanInput:
    """Parse raw form text into a PlanInput, raising ValueError with a friendly message."""
    name = " ".join(name.split())
    if not name:
        raise ValueError("Plan name is required.")
    try:
        duration = int(str(duration_value).strip())
    except ValueError:
        raise ValueError("Duration must be a whole number, e.g. 1 or 3.") from None
    unit = duration_unit.strip().lower()
    if unit not in DURATION_UNITS:
        raise ValueError("Duration unit must be days or months.")
    if duration <= 0 or (unit == "months" and duration > 60) or (unit == "days" and duration > 1830):
        raise ValueError("Duration must be between 1 day and 5 years.")

    def money(raw: str, label: str, required: bool) -> float:
        text = str(raw).strip().replace(",", "")
        if not text:
            if required:
                raise ValueError(f"{label} is required.")
            return 0.0
        try:
            value = float(text)
        except ValueError:
            raise ValueError(f"{label} must be a number.") from None
        if value < 0 or (required and value == 0):
            raise ValueError(f"{label} must be greater than 0." if required else f"{label} cannot be negative.")
        return round(value, 2)

    return PlanInput(
        name=name,
        duration_value=duration,
        duration_unit=unit,
        price=money(price, "Price", required=True),
        admission_fee=money(admission_fee, "Admission fee", required=False),
        description=description.strip(),
    )


class PlanRepository:
    def __init__(self, db: DatabaseConnection) -> None:
        self.db = db

    def get_all(self, active_only: bool = False) -> list[Plan]:
        where = "WHERE is_active = 1" if active_only else ""
        with self.db.session() as conn:
            rows = conn.execute(
                f"SELECT {_PLAN_COLUMNS} FROM plans {where} "
                "ORDER BY is_active DESC, duration_unit DESC, duration_value, name COLLATE NOCASE"
            ).fetchall()
        return [Plan.from_row(r) for r in rows]

    def get_by_id(self, plan_id: int) -> Optional[Plan]:
        with self.db.session() as conn:
            row = conn.execute(f"SELECT {_PLAN_COLUMNS} FROM plans WHERE plan_id = ?", (plan_id,)).fetchone()
        return Plan.from_row(row) if row else None

    def _ensure_unique_name(self, conn, name: str, exclude_id: Optional[int] = None) -> None:
        row = conn.execute(
            "SELECT plan_id FROM plans WHERE name = ? COLLATE NOCASE AND plan_id IS NOT ?",
            (name, exclude_id),
        ).fetchone()
        if row:
            raise ValueError(f"A plan named '{name}' already exists.")

    def create(self, plan: PlanInput) -> int:
        with self.db.session() as conn:
            self._ensure_unique_name(conn, plan.name)
            cursor = conn.execute(
                """
                INSERT INTO plans (name, duration_value, duration_unit, price, admission_fee,
                                   description, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    plan.name,
                    plan.duration_value,
                    plan.duration_unit,
                    plan.price,
                    plan.admission_fee,
                    plan.description,
                    datetime.now().replace(microsecond=0).isoformat(),
                ),
            )
            return int(cursor.lastrowid)

    def update(self, plan_id: int, plan: PlanInput) -> bool:
        """Change a plan. Existing memberships keep the price and dates they were sold with."""
        with self.db.session() as conn:
            self._ensure_unique_name(conn, plan.name, exclude_id=plan_id)
            cursor = conn.execute(
                """
                UPDATE plans SET name = ?, duration_value = ?, duration_unit = ?, price = ?,
                                 admission_fee = ?, description = ?
                WHERE plan_id = ?
                """,
                (
                    plan.name,
                    plan.duration_value,
                    plan.duration_unit,
                    plan.price,
                    plan.admission_fee,
                    plan.description,
                    plan_id,
                ),
            )
            return cursor.rowcount > 0

    def set_active(self, plan_id: int, active: bool) -> bool:
        with self.db.session() as conn:
            cursor = conn.execute(
                "UPDATE plans SET is_active = ? WHERE plan_id = ?", (1 if active else 0, plan_id)
            )
            return cursor.rowcount > 0
