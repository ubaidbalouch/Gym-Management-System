"""Domain models for fee types and assigned member fees."""

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional


def _optional(row: Mapping[str, object], key: str) -> object:
    """Read a column that a query may not select (works for dicts and sqlite3.Row)."""
    return row[key] if key in row.keys() else None


@dataclass(frozen=True)
class FeeType:
    """Represents a catalog fee category (e.g. Monthly Fee)."""

    fee_type_id: int
    fee_name: str

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "FeeType":
        return cls(
            fee_type_id=int(row["fee_type_id"]),
            fee_name=str(row["fee_name"] or ""),
        )


@dataclass(frozen=True)
class MemberFee:
    """Represents a fee assigned to a member with aggregated payment progress."""

    fee_id: int
    member_id: int
    member_name: str
    fee_type_id: int
    fee_name: str
    total_amount: float
    paid_amount: float
    payment_status: str
    last_payment_method: str
    created_date: str
    last_payment_date: str
    notes: str
    due_date: str = ""

    @property
    def pending_amount(self) -> float:
        return max(0.0, self.total_amount - self.paid_amount)

    def is_overdue(self, today: Optional[date] = None) -> bool:
        """Not fully paid and the due date has passed."""
        if self.payment_status == "Paid" or not self.due_date:
            return False
        return self.due_date[:10] < (today or date.today()).isoformat()

    def display_status(self, today: Optional[date] = None) -> str:
        """Payment status, or 'Overdue' when an unpaid fee is past its due date."""
        return "Overdue" if self.is_overdue(today) else self.payment_status

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "MemberFee":
        return cls(
            fee_id=int(row["fee_id"]),
            member_id=int(row["member_id"]),
            member_name=str(_optional(row, "member_name") or "Unknown"),
            fee_type_id=int(row["fee_type_id"] or 0),
            fee_name=str(row["fee_name"] or "Unknown"),
            total_amount=float(row["total_amount"] or 0.0),
            paid_amount=float(row["paid_amount"] or 0.0),
            payment_status=str(row["payment_status"] or "Pending"),
            last_payment_method=str(_optional(row, "last_payment_method") or "N/A"),
            created_date=str(row["created_date"] or ""),
            last_payment_date=str(row["last_payment_date"] or ""),
            notes=str(row["notes"] or ""),
            due_date=str(_optional(row, "due_date") or ""),
        )
