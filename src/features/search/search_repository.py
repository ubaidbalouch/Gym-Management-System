"""SQLite repository for searching members and fetching comprehensive fee summaries."""

from dataclasses import dataclass
from typing import Optional

from src.common.database import DatabaseConnection
from src.features.fees.fee_model import MemberFee
from src.features.fees.fee_repository import FeeRepository
from src.features.fees.fee_service import (
    FeeSummary,
    compute_payment_status,
    remaining_balance,
    summarize_fees,
)
from src.features.members.member_model import Member
from src.features.members.member_repository import MemberRepository


@dataclass(frozen=True)
class MemberComprehensiveDetails:
    """Aggregated profile and financial summary for a single member."""

    member: Member
    fees: list[MemberFee]
    total_fees: float
    paid_amount: float
    pending_amount: float
    overall_status: str


class SearchRepository:
    """Data access methods for member search and comprehensive reports."""

    def __init__(
        self,
        db: DatabaseConnection,
        member_repo: Optional[MemberRepository] = None,
        fee_repo: Optional[FeeRepository] = None,
    ) -> None:
        self.db = db
        self.member_repo = member_repo or MemberRepository(db)
        self.fee_repo = fee_repo or FeeRepository(db)

    @staticmethod
    def _search_clause(term: str) -> tuple[str, tuple[object, ...]]:
        cleaned = term.strip()
        if not cleaned:
            return "", ()
        like = f"%{cleaned}%"
        return (
            "WHERE m.name LIKE ? OR m.phone LIKE ? OR CAST(m.member_id AS TEXT) LIKE ?",
            (like, like, like),
        )

    def search_members(self, term: str) -> list[Member]:
        """Search members by ID, name, or phone substring."""
        where, params = self._search_clause(term)
        with self.db.session() as conn:
            rows = conn.execute(
                f"""
                SELECT m.member_id, m.name, m.phone, m.registration_date
                FROM members m
                {where}
                ORDER BY m.member_id DESC
                """,
                params,
            ).fetchall()
        return [Member.from_row(row) for row in rows]

    def search_members_with_summary(self, term: str) -> list[tuple[Member, FeeSummary]]:
        """Search members and return each with fee totals, in a single query."""
        where, params = self._search_clause(term)
        with self.db.session() as conn:
            rows = conn.execute(
                f"""
                SELECT m.member_id, m.name, m.phone, m.registration_date,
                       COUNT(mf.fee_id) AS fee_count,
                       COALESCE(SUM(mf.total_amount), 0) AS total,
                       COALESCE(SUM(mf.paid_amount), 0) AS paid
                FROM members m
                LEFT JOIN member_fees mf ON mf.member_id = m.member_id
                {where}
                GROUP BY m.member_id
                ORDER BY m.member_id DESC
                """,
                params,
            ).fetchall()

        results: list[tuple[Member, FeeSummary]] = []
        for row in rows:
            total, paid = float(row["total"]), float(row["paid"])
            status = compute_payment_status(total, paid) if row["fee_count"] else "No Fees"
            summary = FeeSummary(
                total=total, paid=paid, pending=remaining_balance(total, paid), status=status
            )
            results.append((Member.from_row(row), summary))
        return results

    def get_member_comprehensive_details(
        self, member_id: int
    ) -> Optional[MemberComprehensiveDetails]:
        """Fetch member profile, all fees, and aggregated payment totals."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return None

        fees = self.fee_repo.get_member_fees(member_id)
        summary = summarize_fees(fees)
        return MemberComprehensiveDetails(
            member=member,
            fees=fees,
            total_fees=summary.total,
            paid_amount=summary.paid,
            pending_amount=summary.pending,
            overall_status=summary.status,
        )
