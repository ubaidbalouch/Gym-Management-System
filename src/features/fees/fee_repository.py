"""SQLite repository for fee types, fee assignment, and fee queries."""

from datetime import date
import sqlite3
from typing import Optional

from src.common.database import DatabaseConnection
from src.common.utils import export_query_to_excel
from .fee_model import FeeType, MemberFee
from .fee_service import compute_payment_status

# Most recent payment method used against a fee (alias ``mf`` = member_fees).
LAST_PAYMENT_METHOD_SQL = """(
    SELECT p.payment_method FROM payments p
    WHERE p.fee_id = mf.fee_id
    ORDER BY p.payment_id DESC LIMIT 1
)"""

_BASE_FEE_SELECT = f"""
    SELECT
        mf.fee_id,
        mf.member_id,
        COALESCE(m.name, 'Unknown') AS member_name,
        mf.fee_type_id,
        COALESCE(ft.fee_name, 'Unknown') AS fee_name,
        mf.total_amount,
        COALESCE(mf.paid_amount, 0) AS paid_amount,
        COALESCE(mf.payment_status, 'Pending') AS payment_status,
        mf.created_date,
        mf.due_date,
        mf.last_payment_date,
        mf.notes,
        {LAST_PAYMENT_METHOD_SQL} AS last_payment_method
    FROM member_fees mf
    LEFT JOIN fee_types ft ON mf.fee_type_id = ft.fee_type_id
    LEFT JOIN members m ON mf.member_id = m.member_id
"""


# A fee is overdue when it is not fully paid and its due date has passed.
OVERDUE_CONDITION = "mf.payment_status <> 'Paid' AND mf.due_date IS NOT NULL AND mf.due_date < ?"


def insert_fee(
    conn: sqlite3.Connection,
    member_id: int,
    fee_type_id: int,
    amount: float,
    assigned_date: Optional[str] = None,
    notes: str = "",
    due_date: Optional[str] = None,
) -> int:
    """Insert a Pending fee inside an existing transaction and return its fee_id."""
    if amount <= 0:
        raise ValueError("Amount must be greater than 0!")
    if not conn.execute("SELECT 1 FROM members WHERE member_id = ?", (member_id,)).fetchone():
        raise ValueError(f"Member ID {member_id} does not exist!")
    if not conn.execute("SELECT 1 FROM fee_types WHERE fee_type_id = ?", (fee_type_id,)).fetchone():
        raise ValueError(f"Fee Type ID {fee_type_id} does not exist!")

    assigned = assigned_date or date.today().isoformat()
    cursor = conn.execute(
        """
        INSERT INTO member_fees
            (member_id, fee_type_id, total_amount, paid_amount, payment_status,
             created_date, notes, due_date)
        VALUES (?, ?, ?, 0, 'Pending', ?, ?, ?)
        """,
        (member_id, fee_type_id, float(amount), assigned, notes.strip(), due_date or assigned),
    )
    return int(cursor.lastrowid)


def fee_type_id_by_name(conn: sqlite3.Connection, fee_name: str) -> int:
    row = conn.execute("SELECT fee_type_id FROM fee_types WHERE fee_name = ?", (fee_name,)).fetchone()
    if not row:
        raise ValueError(f"Fee type '{fee_name}' is missing.")
    return int(row[0])


class FeeRepository:
    """Data access methods for fee types and assigned member fees."""

    def __init__(self, db: DatabaseConnection) -> None:
        self.db = db

    def get_fee_types(self) -> list[FeeType]:
        """Return all available fee categories."""
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT fee_type_id, fee_name FROM fee_types ORDER BY fee_type_id ASC"
            ).fetchall()
        return [FeeType.from_row(row) for row in rows]

    def assign_fee(
        self,
        member_id: int,
        fee_type_id: int,
        amount: float,
        assigned_date: Optional[str] = None,
        notes: str = "",
        due_date: Optional[str] = None,
    ) -> int:
        """Assign a fee to a member and return the newly created fee_id.

        ``due_date`` defaults to the assigned date.
        """
        if due_date and assigned_date and due_date < assigned_date:
            raise ValueError("Due date cannot be before the assigned date.")
        with self.db.session() as conn:
            return insert_fee(conn, member_id, fee_type_id, amount, assigned_date, notes, due_date)

    def get_all_fees(
        self, status_filter: Optional[str] = None, today: Optional[date] = None
    ) -> list[MemberFee]:
        """Return all member fees, optionally filtered by Paid/Partial/Pending or 'Overdue'."""
        query = _BASE_FEE_SELECT
        params: list[object] = []
        if status_filter and status_filter.lower() == "overdue":
            query += f" WHERE {OVERDUE_CONDITION}"
            params.append((today or date.today()).isoformat())
        elif status_filter and status_filter.lower() != "all":
            query += " WHERE LOWER(COALESCE(mf.payment_status, 'Pending')) = LOWER(?)"
            params.append(status_filter)
        query += " ORDER BY mf.fee_id DESC"

        with self.db.session() as conn:
            rows = conn.execute(query, params).fetchall()
        return [MemberFee.from_row(row) for row in rows]

    def get_member_fees(self, member_id: int) -> list[MemberFee]:
        """Return all fees assigned to a specific member."""
        query = f"{_BASE_FEE_SELECT} WHERE mf.member_id = ? ORDER BY mf.fee_id DESC"
        with self.db.session() as conn:
            rows = conn.execute(query, (member_id,)).fetchall()
        return [MemberFee.from_row(row) for row in rows]

    def get_by_id(self, fee_id: int) -> Optional[MemberFee]:
        with self.db.session() as conn:
            row = conn.execute(f"{_BASE_FEE_SELECT} WHERE mf.fee_id = ?", (fee_id,)).fetchone()
        return MemberFee.from_row(row) if row else None

    def update_total(self, fee_id: int, new_total: float) -> MemberFee:
        """Correct a fee's amount. It can never go below what has already been paid."""
        fee = self.get_by_id(fee_id)
        if not fee:
            raise ValueError(f"Fee ID {fee_id} does not exist.")
        new_total = round(float(new_total), 2)
        if new_total <= 0:
            raise ValueError("Amount must be greater than 0.")
        if new_total + 0.005 < fee.paid_amount:
            raise ValueError(f"Amount cannot be less than what is already paid ({fee.paid_amount:,.2f}).")
        with self.db.session() as conn:
            conn.execute(
                "UPDATE member_fees SET total_amount = ?, payment_status = ? WHERE fee_id = ?",
                (new_total, compute_payment_status(new_total, fee.paid_amount), fee_id),
            )
        updated = self.get_by_id(fee_id)
        assert updated is not None
        return updated

    def delete_unpaid(self, fee_id: int) -> MemberFee:
        """Remove a fee that was assigned by mistake. Fees with any payment records are kept."""
        fee = self.get_by_id(fee_id)
        if not fee:
            raise ValueError(f"Fee ID {fee_id} does not exist.")
        with self.db.session() as conn:
            if conn.execute("SELECT 1 FROM payments WHERE fee_id = ?", (fee_id,)).fetchone():
                raise ValueError("This fee has payment records (receipts). Edit its amount instead.")
            conn.execute("DELETE FROM member_fees WHERE fee_id = ?", (fee_id,))
        return fee

    def export_member_fees_excel(self, member_id: int, filename: str) -> tuple[bool, str]:
        """Export a single member's fees to Excel."""
        query = f"""
            SELECT
                m.name AS 'Member Name',
                mf.fee_id AS 'Fee ID',
                ft.fee_name AS 'Type',
                mf.total_amount AS 'Total',
                COALESCE(mf.paid_amount, 0) AS 'Paid',
                (mf.total_amount - COALESCE(mf.paid_amount, 0)) AS 'Pending',
                COALESCE(mf.payment_status, 'Pending') AS 'Status',
                {LAST_PAYMENT_METHOD_SQL} AS 'Method'
            FROM member_fees mf
            LEFT JOIN fee_types ft ON mf.fee_type_id = ft.fee_type_id
            LEFT JOIN members m ON mf.member_id = m.member_id
            WHERE mf.member_id = ?
            ORDER BY mf.fee_id DESC
        """
        return export_query_to_excel(
            self.db,
            query,
            filename,
            params=(member_id,),
            fill_na_columns=("Method",),
        )

    def export_all_fees_excel(self, filename: str) -> tuple[bool, str]:
        """Export all member fees and payment statuses to Excel."""
        query = f"""
            SELECT
                m.name AS 'Member Name',
                ft.fee_name AS 'Fee Type',
                {LAST_PAYMENT_METHOD_SQL} AS 'Payment Method',
                COALESCE(mf.payment_status, 'Pending') AS 'Status',
                mf.created_date AS 'Fee Date',
                mf.total_amount AS 'Total Amount',
                COALESCE(mf.paid_amount, 0) AS 'Paid Amount',
                (mf.total_amount - COALESCE(mf.paid_amount, 0)) AS 'Pending'
            FROM member_fees mf
            LEFT JOIN fee_types ft ON mf.fee_type_id = ft.fee_type_id
            LEFT JOIN members m ON mf.member_id = m.member_id
            ORDER BY mf.fee_id DESC
        """
        return export_query_to_excel(
            self.db,
            query,
            filename,
            fill_na_columns=("Payment Method",),
        )
