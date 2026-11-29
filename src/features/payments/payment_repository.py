"""SQLite repository for recording, listing, voiding and refunding payments."""

from dataclasses import dataclass
from datetime import date, datetime
import sqlite3
from typing import Optional

from src.common.database import DatabaseConnection
from src.common.database.migrations import receipt_number
from src.common.utils import format_pkr
from src.features.fees.fee_service import (
    AMOUNT_EPSILON,
    compute_payment_status,
    remaining_balance,
)
from src.features.settings.settings_service import DEFAULT_PAYMENT_METHODS, SettingsService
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
        p.payment_date,
        p.receipt_no,
        p.status,
        p.recorded_by_name,
        p.voided_at,
        p.voided_by_name,
        p.void_reason
    FROM payments p
    JOIN member_fees mf ON mf.fee_id = p.fee_id
    LEFT JOIN members m ON m.member_id = mf.member_id
    LEFT JOIN fee_types ft ON ft.fee_type_id = mf.fee_type_id
"""


@dataclass(frozen=True)
class ReceiptContext:
    """Everything printed on a receipt."""

    payment: Payment
    member_phone: str
    fee_total: float
    fee_paid: float
    fee_balance: float
    fee_notes: str
    fee_status: str


def _recalculate_fee(conn: sqlite3.Connection, fee_id: int) -> str:
    """Recompute a fee's paid amount, status and last payment date from its valid payments."""
    row = conn.execute(
        """
        SELECT mf.total_amount,
               COALESCE(SUM(CASE WHEN p.status = 'Valid' THEN p.amount END), 0) AS paid,
               MAX(CASE WHEN p.status = 'Valid' THEN p.payment_date END) AS last_date
        FROM member_fees mf LEFT JOIN payments p ON p.fee_id = mf.fee_id
        WHERE mf.fee_id = ? GROUP BY mf.fee_id
        """,
        (fee_id,),
    ).fetchone()
    total, paid = float(row["total_amount"]), round(float(row["paid"]), 2)
    status = compute_payment_status(total, paid)
    conn.execute(
        "UPDATE member_fees SET paid_amount = ?, payment_status = ?, last_payment_date = ? WHERE fee_id = ?",
        (paid, status, row["last_date"], fee_id),
    )
    return status


class PaymentRepository:
    """Data access methods for fee payments."""

    PAYMENT_METHODS = DEFAULT_PAYMENT_METHODS  # defaults; the live list comes from Settings
    STATUS_FILTERS = ("All", "Valid", "Voided", "Refunded")

    def __init__(self, db: DatabaseConnection) -> None:
        self.db = db
        self.settings = SettingsService(db)

    def payment_methods(self) -> tuple[str, ...]:
        """Payment methods offered for new payments (editable in Settings)."""
        return self.settings.payment_methods()

    def record(
        self,
        fee_id: int,
        amount: float,
        payment_method: str = "Cash",
        notes: str = "",
        payment_date: Optional[str] = None,
        recorded_by: str = "",
    ) -> tuple[Payment, str]:
        """Record a payment and return it with the fee's new status ('Paid' or 'Partial').

        Rejects payments that exceed the fee's remaining balance.
        """
        if amount <= 0:
            raise ValueError("Payment amount must be greater than 0!")
        method = payment_method.strip() or "Cash"
        if method not in self.payment_methods():
            raise ValueError(f"Unknown payment method '{method}'.")
        pdate_iso = payment_date or date.today().isoformat()

        with self.db.session() as conn:
            fee_row = conn.execute(
                "SELECT fee_id, total_amount, paid_amount FROM member_fees WHERE fee_id = ?", (fee_id,)
            ).fetchone()
            if not fee_row:
                raise ValueError(f"Fee ID {fee_id} does not exist!")
            balance = remaining_balance(float(fee_row["total_amount"]), float(fee_row["paid_amount"] or 0))
            if balance <= AMOUNT_EPSILON:
                raise ValueError(f"Fee ID {fee_id} is already fully paid.")
            if float(amount) > balance + AMOUNT_EPSILON:
                raise ValueError(
                    f"Payment of {format_pkr(amount)} is more than the remaining balance "
                    f"of {format_pkr(balance)} for Fee ID {fee_id}."
                )
            cursor = conn.execute(
                """
                INSERT INTO payments (fee_id, amount, payment_method, notes, payment_date, recorded_by_name)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (fee_id, float(amount), method, notes.strip(), pdate_iso, recorded_by),
            )
            payment_id = int(cursor.lastrowid)
            conn.execute(
                "UPDATE payments SET receipt_no = ? WHERE payment_id = ?",
                (receipt_number(payment_id, pdate_iso), payment_id),
            )
            new_status = _recalculate_fee(conn, fee_id)
        payment = self.get_by_id(payment_id)
        assert payment is not None
        return payment, new_status

    def record_payment(
        self,
        fee_id: int,
        amount: float,
        payment_method: str = "Cash",
        notes: str = "",
        payment_date: Optional[str] = None,
    ) -> str:
        """Record a payment and return only the fee's new status."""
        return self.record(fee_id, amount, payment_method, notes, payment_date)[1]

    def void(self, payment_id: int, reason: str, by: str = "", refund: bool = False) -> Payment:
        """Void (entered by mistake) or refund (money returned) a payment.

        Either way the payment stops counting towards its fee and revenue; the
        record and its receipt number are kept for the audit trail.
        """
        reason = reason.strip()
        if not reason:
            raise ValueError("A reason is required.")
        with self.db.session() as conn:
            row = conn.execute("SELECT fee_id, status FROM payments WHERE payment_id = ?", (payment_id,)).fetchone()
            if not row:
                raise ValueError(f"Payment #{payment_id} does not exist.")
            if row["status"] != "Valid":
                raise ValueError(f"This payment is already {row['status'].lower()}.")
            conn.execute(
                """
                UPDATE payments SET status = ?, voided_at = ?, voided_by_name = ?, void_reason = ?
                WHERE payment_id = ?
                """,
                ("Refunded" if refund else "Voided", datetime.now().replace(microsecond=0).isoformat(),
                 by, reason, payment_id),
            )
            _recalculate_fee(conn, int(row["fee_id"]))
        payment = self.get_by_id(payment_id)
        assert payment is not None
        return payment

    def get_by_id(self, payment_id: int) -> Optional[Payment]:
        with self.db.session() as conn:
            row = conn.execute(f"{_BASE_PAYMENT_SELECT} WHERE p.payment_id = ?", (payment_id,)).fetchone()
        return Payment.from_row(row) if row else None

    def get_by_receipt(self, receipt_no: str) -> Optional[Payment]:
        with self.db.session() as conn:
            row = conn.execute(f"{_BASE_PAYMENT_SELECT} WHERE p.receipt_no = ?", (receipt_no,)).fetchone()
        return Payment.from_row(row) if row else None

    def get_payments(
        self, method_filter: Optional[str] = None, status_filter: Optional[str] = None
    ) -> list[Payment]:
        """All payment transactions, newest first, optionally filtered by method and status."""
        clauses, params = [], []
        if method_filter and method_filter.lower() != "all":
            clauses.append("p.payment_method = ?")
            params.append(method_filter)
        if status_filter and status_filter.lower() != "all":
            clauses.append("p.status = ?")
            params.append(status_filter)
        query = _BASE_PAYMENT_SELECT
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY p.payment_date DESC, p.payment_id DESC"
        with self.db.session() as conn:
            rows = conn.execute(query, params).fetchall()
        return [Payment.from_row(row) for row in rows]

    def receipt_context(self, payment_id: int) -> ReceiptContext:
        payment = self.get_by_id(payment_id)
        if not payment:
            raise ValueError(f"Payment #{payment_id} does not exist.")
        with self.db.session() as conn:
            row = conn.execute(
                """
                SELECT mf.total_amount, mf.paid_amount, mf.payment_status, mf.notes, m.phone
                FROM member_fees mf JOIN members m ON m.member_id = mf.member_id WHERE mf.fee_id = ?
                """,
                (payment.fee_id,),
            ).fetchone()
        total, paid = float(row["total_amount"]), float(row["paid_amount"] or 0)
        return ReceiptContext(
            payment=payment,
            member_phone=str(row["phone"] or ""),
            fee_total=total,
            fee_paid=paid,
            fee_balance=remaining_balance(total, paid),
            fee_notes=str(row["notes"] or ""),
            fee_status=str(row["payment_status"]),
        )
