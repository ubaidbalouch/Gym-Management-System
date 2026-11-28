"""Domain model for individual payment transactions."""

from dataclasses import dataclass
from typing import Mapping, Optional


@dataclass(frozen=True)
class Payment:
    """A single payment transaction against a member fee, with member/fee context."""

    payment_id: int
    fee_id: int
    member_id: int
    member_name: str
    fee_name: str
    amount: float
    payment_method: str
    notes: str
    payment_date: str
    receipt_no: str = ""
    status: str = "Valid"  # Valid | Voided | Refunded
    recorded_by_name: str = ""
    voided_at: Optional[str] = None
    voided_by_name: str = ""
    void_reason: str = ""

    @property
    def is_valid(self) -> bool:
        return self.status == "Valid"

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "Payment":
        keys = row.keys()

        def opt(key: str, default: object = "") -> object:
            return row[key] if key in keys and row[key] is not None else default

        return cls(
            payment_id=int(row["payment_id"]),
            fee_id=int(row["fee_id"]),
            member_id=int(row["member_id"] or 0),
            member_name=str(row["member_name"] or "Unknown"),
            fee_name=str(row["fee_name"] or "Unknown"),
            amount=float(row["amount"] or 0.0),
            payment_method=str(row["payment_method"] or "Cash"),
            notes=str(row["notes"] or ""),
            payment_date=str(row["payment_date"] or ""),
            receipt_no=str(opt("receipt_no")),
            status=str(opt("status", "Valid")),
            recorded_by_name=str(opt("recorded_by_name")),
            voided_at=str(opt("voided_at")) or None,
            voided_by_name=str(opt("voided_by_name")),
            void_reason=str(opt("void_reason")),
        )
