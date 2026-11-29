"""Business rules for fee payment status and balance aggregation."""

from dataclasses import dataclass
from typing import Iterable

from .fee_model import MemberFee

# Amounts are stored as REAL; treat anything below half a paisa as zero.
AMOUNT_EPSILON = 0.005

FEE_FILTER_OPTIONS: tuple[tuple[str, str], ...] = (
    ("All", "All"),
    ("Paid", "Paid"),
    ("Partial", "Partial"),
    ("Pending", "Pending"),
    ("Overdue", "Overdue"),
)


def compute_payment_status(total_amount: float, paid_amount: float) -> str:
    """Return 'Paid', 'Partial' or 'Pending' for a fee (or a sum of fees)."""
    if paid_amount <= AMOUNT_EPSILON:
        return "Pending" if total_amount > AMOUNT_EPSILON else "Paid"
    if paid_amount + AMOUNT_EPSILON >= total_amount:
        return "Paid"
    return "Partial"


def remaining_balance(total_amount: float, paid_amount: float) -> float:
    """Return the unpaid amount, never negative."""
    return max(0.0, round(total_amount - paid_amount, 2))


@dataclass(frozen=True)
class FeeSummary:
    """Totals across a set of fees, e.g. everything a member owes."""

    total: float
    paid: float
    pending: float
    status: str


def summarize_fees(fees: Iterable[MemberFee]) -> FeeSummary:
    """Aggregate totals and the overall status; status is 'No Fees' for an empty set."""
    fees = list(fees)
    if not fees:
        return FeeSummary(total=0.0, paid=0.0, pending=0.0, status="No Fees")
    total = sum(f.total_amount for f in fees)
    paid = sum(f.paid_amount for f in fees)
    return FeeSummary(
        total=total,
        paid=paid,
        pending=remaining_balance(total, paid),
        status=compute_payment_status(total, paid),
    )
