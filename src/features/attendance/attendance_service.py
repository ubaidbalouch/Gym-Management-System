"""Check-in rules, visit records and attendance reports.

Timestamps are local ISO strings with second precision (``YYYY-MM-DDTHH:MM:SS``).
``clock`` is injectable so tests can control the time; the membership service
should use the same day (see ``MembershipService.clock``).
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import re
from typing import Callable, Mapping, Optional

from src.common.database import DatabaseConnection
from src.common.utils import format_display_date, format_pkr
from src.features.auth.auth_models import User
from src.features.fees.fee_repository import OVERDUE_CONDITION
from src.features.members.member_model import MEMBER_COLUMNS, Member
from src.features.members.member_validation import phone_digits
from src.features.memberships.membership_service import MemberStatus, MembershipService

# A visit is only allowed while a plan is running today.
ALLOWED_STATUSES = ("Active", "Expiring")
INACTIVE_AFTER_DAYS = 14

_BLOCK_REASONS = {
    "No Plan": "has no membership plan",
    "Expired": "has an expired membership",
    "Cancelled": "has a cancelled membership",
    "Frozen": "has a frozen membership (unfreeze it first)",
    "Upcoming": "has a plan that has not started yet",
}

_VISIT_COLUMNS = (
    "a.attendance_id, a.member_id, m.name AS member_name, a.check_in_at, a.check_out_at, "
    "a.recorded_by_name, a.override_reason"
)


class CheckInBlocked(Exception):
    """Check-in is not allowed without an Admin override. The message is user-facing."""


@dataclass(frozen=True)
class Visit:
    attendance_id: int
    member_id: int
    member_name: str
    check_in_at: str
    check_out_at: Optional[str]
    recorded_by_name: str
    override_reason: str

    @property
    def is_open(self) -> bool:
        return self.check_out_at is None

    @property
    def time_in(self) -> str:
        return self.check_in_at[11:16]

    @property
    def time_out(self) -> str:
        return self.check_out_at[11:16] if self.check_out_at else ""

    @property
    def duration_label(self) -> str:
        if not self.check_out_at:
            return ""
        minutes = int(
            (datetime.fromisoformat(self.check_out_at) - datetime.fromisoformat(self.check_in_at)).total_seconds()
            // 60
        )
        return f"{minutes // 60}h {minutes % 60:02d}m"

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "Visit":
        return cls(
            attendance_id=int(row["attendance_id"]),
            member_id=int(row["member_id"]),
            member_name=str(row["member_name"] or ""),
            check_in_at=str(row["check_in_at"]),
            check_out_at=str(row["check_out_at"]) if row["check_out_at"] else None,
            recorded_by_name=str(row["recorded_by_name"] or ""),
            override_reason=str(row["override_reason"] or ""),
        )


@dataclass(frozen=True)
class CheckInAssessment:
    """What the desk needs to know before letting a member in."""

    member: Member
    status: MemberStatus
    open_visit: Optional[Visit]
    balance_due: float
    overdue_amount: float
    block_reason: str = ""  # non-empty => needs an Admin override
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def blocked(self) -> bool:
        return bool(self.block_reason)


@dataclass(frozen=True)
class DayCount:
    day: str  # ISO date or YYYY-MM for monthly
    visits: int
    unique_members: int


@dataclass(frozen=True)
class InactiveMember:
    member_id: int
    name: str
    phone: str
    plan_name: str
    last_visit: Optional[str]
    days_since: Optional[int]


class AttendanceService:
    def __init__(
        self,
        db: DatabaseConnection,
        memberships: MembershipService,
        clock: Callable[[], datetime] = datetime.now,
        checkin_policy: Optional[Callable[[], str]] = None,
    ) -> None:
        self.db = db
        self.memberships = memberships
        self.clock = clock
        self._checkin_policy = checkin_policy

    @property
    def checkin_policy(self) -> str:
        """'block' (default): no running plan needs an Admin override; 'warn': only a warning."""
        return self._checkin_policy() if self._checkin_policy else "block"

    def _now(self) -> datetime:
        return self.clock().replace(microsecond=0)

    def _today(self) -> date:
        return self._now().date()

    # ----- finding members -------------------------------------------------------

    def find_members(self, term: str, limit: int = 20) -> list[Member]:
        """Exact member ID first, then name, phone (any format) and CNIC matches."""
        cleaned = term.strip().lower()
        if not cleaned:
            return []
        digits = phone_digits(cleaned) if re.search(r"\d", cleaned) else ""
        with self.db.session() as conn:
            rows = conn.execute(f"SELECT {MEMBER_COLUMNS} FROM members ORDER BY name COLLATE NOCASE").fetchall()
        members = [Member.from_row(r) for r in rows]

        exact = [m for m in members if cleaned.isdigit() and m.member_id == int(cleaned)]
        matches = []
        for m in members:
            if m in exact:
                continue
            if cleaned in m.name.lower():
                matches.append(m)
            elif len(digits) >= 3 and (
                digits in phone_digits(m.phone) or digits in re.sub(r"\D", "", m.cnic)
            ):
                matches.append(m)
        return (exact + matches)[:limit]

    # ----- assessment & check-in ---------------------------------------------------

    def open_visit_today(self, member_id: int) -> Optional[Visit]:
        with self.db.session() as conn:
            row = conn.execute(
                f"""
                SELECT {_VISIT_COLUMNS} FROM attendance a JOIN members m ON m.member_id = a.member_id
                WHERE a.member_id = ? AND a.check_out_at IS NULL AND a.check_in_at >= ?
                ORDER BY a.check_in_at DESC LIMIT 1
                """,
                (member_id, self._today().isoformat()),
            ).fetchone()
        return Visit.from_row(row) if row else None

    def assess(self, member: Member) -> CheckInAssessment:
        self.memberships.expire_due()
        status = self.memberships.member_status(member.member_id)
        with self.db.session() as conn:
            balance = conn.execute(
                "SELECT COALESCE(SUM(total_amount - paid_amount), 0) FROM member_fees WHERE member_id = ?",
                (member.member_id,),
            ).fetchone()[0]
            overdue = conn.execute(
                f"SELECT COALESCE(SUM(mf.total_amount - mf.paid_amount), 0) FROM member_fees mf "
                f"WHERE mf.member_id = ? AND {OVERDUE_CONDITION}",
                (member.member_id, self._today().isoformat()),
            ).fetchone()[0]

        block = ""
        warnings = []
        if status.status not in ALLOWED_STATUSES:
            reason = f"{member.name} {_BLOCK_REASONS.get(status.status, 'cannot check in')}."
            if self.checkin_policy == "warn":
                warnings.append(reason)
            else:
                block = reason
        if overdue > 0:
            warnings.append(f"Overdue fees: {format_pkr(overdue)}. Please collect payment.")
        if status.status == "Expiring":
            when = "today" if status.days_left == 1 else f"in {status.days_left} days"
            warnings.append(f"Plan ends {when} ({format_display_date(status.end_date)}). Offer a renewal.")
        return CheckInAssessment(
            member=member,
            status=status,
            open_visit=self.open_visit_today(member.member_id),
            balance_due=float(balance or 0),
            overdue_amount=float(overdue or 0),
            block_reason=block,
            warnings=tuple(warnings),
        )

    def check_in(self, member: Member, by: Optional[User], override_reason: str = "") -> Visit:
        """Record a visit. Raises CheckInBlocked unless allowed or an override reason is given.

        Permission to override is the caller's responsibility (Session.require).
        """
        assessment = self.assess(member)
        if assessment.open_visit:
            raise ValueError(f"{member.name} is already checked in since {assessment.open_visit.time_in}.")
        override_reason = override_reason.strip()
        if assessment.blocked and not override_reason:
            raise CheckInBlocked(assessment.block_reason)
        with self.db.session() as conn:
            cursor = conn.execute(
                """
                INSERT INTO attendance (member_id, check_in_at, recorded_by, recorded_by_name, override_reason)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    member.member_id,
                    self._now().isoformat(),
                    by.user_id if by else None,
                    by.username if by else "",
                    override_reason if assessment.blocked else "",
                ),
            )
            visit_id = int(cursor.lastrowid)
        return self._get(visit_id)

    def check_out(self, attendance_id: int) -> Visit:
        visit = self._get(attendance_id)
        if not visit.is_open:
            raise ValueError(f"{visit.member_name} already checked out at {visit.time_out}.")
        now = max(self._now().isoformat(), visit.check_in_at)
        with self.db.session() as conn:
            conn.execute("UPDATE attendance SET check_out_at = ? WHERE attendance_id = ?", (now, attendance_id))
        return self._get(attendance_id)

    def _get(self, attendance_id: int) -> Visit:
        with self.db.session() as conn:
            row = conn.execute(
                f"SELECT {_VISIT_COLUMNS} FROM attendance a JOIN members m ON m.member_id = a.member_id "
                "WHERE a.attendance_id = ?",
                (attendance_id,),
            ).fetchone()
        if not row:
            raise ValueError(f"Visit #{attendance_id} does not exist.")
        return Visit.from_row(row)

    # ----- lists & reports ------------------------------------------------------------

    def visits_on(self, day: Optional[date] = None) -> list[Visit]:
        """All visits that started on a day (today by default), newest first."""
        day = day or self._today()
        with self.db.session() as conn:
            rows = conn.execute(
                f"""
                SELECT {_VISIT_COLUMNS} FROM attendance a JOIN members m ON m.member_id = a.member_id
                WHERE a.check_in_at >= ? AND a.check_in_at < ?
                ORDER BY a.check_in_at DESC, a.attendance_id DESC
                """,
                (day.isoformat(), (day + timedelta(days=1)).isoformat()),
            ).fetchall()
        return [Visit.from_row(r) for r in rows]

    def member_history(self, member_id: int, limit: int = 200) -> list[Visit]:
        with self.db.session() as conn:
            rows = conn.execute(
                f"""
                SELECT {_VISIT_COLUMNS} FROM attendance a JOIN members m ON m.member_id = a.member_id
                WHERE a.member_id = ? ORDER BY a.check_in_at DESC LIMIT ?
                """,
                (member_id, limit),
            ).fetchall()
        return [Visit.from_row(r) for r in rows]

    def daily_counts(self, days: int = 30) -> list[DayCount]:
        """One row per day for the last ``days`` days (including days with no visits), newest first."""
        today = self._today()
        start = today - timedelta(days=days - 1)
        with self.db.session() as conn:
            rows = conn.execute(
                """
                SELECT substr(check_in_at, 1, 10) AS day, COUNT(*) AS visits,
                       COUNT(DISTINCT member_id) AS members
                FROM attendance WHERE check_in_at >= ? GROUP BY day
                """,
                (start.isoformat(),),
            ).fetchall()
        found = {r["day"]: (int(r["visits"]), int(r["members"])) for r in rows}
        result = []
        for offset in range(days):
            d = (today - timedelta(days=offset)).isoformat()
            visits, members = found.get(d, (0, 0))
            result.append(DayCount(d, visits, members))
        return result

    def monthly_counts(self, months: int = 12) -> list[DayCount]:
        """One row per calendar month for the last ``months`` months, newest first."""
        today = self._today()
        keys = []
        year, month = today.year, today.month
        for _ in range(months):
            keys.append(f"{year:04d}-{month:02d}")
            month -= 1
            if month == 0:
                year, month = year - 1, 12
        with self.db.session() as conn:
            rows = conn.execute(
                """
                SELECT substr(check_in_at, 1, 7) AS month, COUNT(*) AS visits,
                       COUNT(DISTINCT member_id) AS members
                FROM attendance WHERE check_in_at >= ? GROUP BY month
                """,
                (f"{keys[-1]}-01",),
            ).fetchall()
        found = {r["month"]: (int(r["visits"]), int(r["members"])) for r in rows}
        return [DayCount(k, *found.get(k, (0, 0))) for k in keys]

    def inactive_members(self, days: int = INACTIVE_AFTER_DAYS) -> list[InactiveMember]:
        """Members with a running plan who have not visited for ``days`` days (or never)."""
        today = self._today()
        statuses = self.memberships.member_statuses()
        with self.db.session() as conn:
            rows = conn.execute(
                """
                SELECT m.member_id, m.name, m.phone, m.registration_date,
                       MAX(substr(a.check_in_at, 1, 10)) AS last_visit
                FROM members m LEFT JOIN attendance a ON a.member_id = m.member_id
                GROUP BY m.member_id
                """
            ).fetchall()
        result = []
        for r in rows:
            st = statuses.get(int(r["member_id"]))
            if not st or st.status not in ALLOWED_STATUSES:
                continue
            last = r["last_visit"]
            since = (today - date.fromisoformat(last)).days if last else None
            if since is None:
                # Never visited: only flag once they've been a member long enough.
                registered = date.fromisoformat(str(r["registration_date"])[:10])
                if (today - registered).days < days:
                    continue
            elif since < days:
                continue
            result.append(InactiveMember(int(r["member_id"]), str(r["name"]), str(r["phone"] or ""),
                                         st.plan_name, last, since))
        result.sort(key=lambda m: (m.days_since is not None, -(m.days_since or 0)))
        return result
