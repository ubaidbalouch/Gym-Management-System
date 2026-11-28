"""SQLite repository for recording payments and listing payment transactions."""

from datetime import date
from typing import Optional

from src.common.database import DatabaseConnection
from src.common.utils import format_pkr
from src.features.fees.fee_service import (
    AMOUNT_EPSILON,
    compute_payment_status,
    remaining_balance,
)
from .payment_model import Payment

_BASE_PAYMENT_SELECT = """
    SELECT
        p.payment_id,
        p.fee_id,
        mf.member_id,
        COALESCE(m.name, 'Unknown') AS member_name,
        COALESCE(ft.fee_name, 'Unknown') AS fee_name,
        p.amount,
        p.payment_method,
        p.notes,
        p.payment_date
    FROM payments p
    JOIN member_fees mf ON mf.fee_id = p.fee_id
    LEFT JOIN members m ON m.member_id = mf.member_id
    LEFT JOIN fee_types ft ON ft.fee_type_id = mf.fee_type_id
"""


class PaymentRepository:
    """Data access methods for fee payments."""

    PAYMENT_METHODS = ("Cash", "Card", "Bank Transfer", "Jazz Cash", "Easy Paisa")

    def __init__(self, db: DatabaseConnection) -> None:
        self.db = db

    def record_payment(
        self,
        fee_id: int,
        amount: float,
        payment_method: str = "Cash",
        notes: str = "",
        payment_date: Optional[str] = None,
    ) -> str:
        """Record a payment against a fee and update its status atomically.

        Rejects payments that exceed the fee's remaining balance.
        Returns the updated payment_status ('Paid' or 'Partial').
        """
        if amount <= 0:
            raise ValueError("Payment amount must be greater than 0!")

        method = payment_method.strip() or "Cash"
        if method not in self.PAYMENT_METHODS:
            raise ValueError(f"Unknown payment method '{method}'.")
        pdate_iso = payment_date or date.today().isoformat()

        with self.db.session() as conn:
            fee_row = conn.execute(
                "SELECT fee_id, total_amount, paid_amount FROM member_fees WHERE fee_id = ?",
                (fee_id,),
            ).fetchone()
            if not fee_row:
                raise ValueError(f"Fee ID {fee_id} does not exist!")

            current_paid = float(fee_row["paid_amount"] or 0.0)
            total_amount = float(fee_row["total_amount"] or 0.0)
            balance = remaining_balance(total_amount, current_paid)
            if balance <= AMOUNT_EPSILON:
                raise ValueError(f"Fee ID {fee_id} is already fully paid.")
            if float(amount) > balance + AMOUNT_EPSILON:
                raise ValueError(
                    f"Payment of {format_pkr(amount)} is more than the remaining balance "
                    f"of {format_pkr(balance)} for Fee ID {fee_id}."
                )

            new_paid = current_paid + float(amount)
            new_status = compute_payment_status(total_amount, new_paid)

            conn.execute(
                """
                INSERT INTO payments (fee_id, amount, payment_method, notes, payment_date)
                VALUES (?, ?, ?, ?, ?)
                """,
                (fee_id, float(amount), method, notes.strip(), pdate_iso),
            )
            conn.execute(
                """
                UPDATE member_fees
                SET paid_amount = ?, payment_status = ?, last_payment_date = ?
                WHERE fee_id = ?
                """,
                (new_paid, new_status, pdate_iso, fee_id),
            )
            return new_status

    def get_payments(self, method_filter: Optional[str] = None) -> list[Payment]:
        """Return every payment transaction, newest first, optionally filtered by method."""
        query = _BASE_PAYMENT_SELECT
        params: list[object] = []
        if method_filter and method_filter.lower() != "all":
            query += " WHERE p.payment_method = ?"
            params.append(method_filter)
        query += " ORDER BY p.payment_date DESC, p.payment_id DESC"
        with self.db.session() as conn:
            rows = conn.execute(query, params).fetchall()
        return [Payment.from_row(row) for row in rows]
