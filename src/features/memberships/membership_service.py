"""Membership rules: subscribe/renew, freeze/unfreeze, cancel, expiry and member status.

Dates are ISO strings (YYYY-MM-DD) in the database; periods are inclusive of both
start and end date. ``clock`` is injectable so tests can move time forward.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
import sqlite3
from typing import Callable, Mapping, Optional

from src.common.database import DatabaseConnection
from src.common.database.migrations import ADMISSION_FEE_TYPE, MEMBERSHIP_FEE_TYPE
from src.common.utils import format_display_date, format_pkr
from src.features.fees.fee_repository import OVERDUE_CONDITION, fee_type_id_by_name, insert_fee
from src.features.members.member_model import MemberProfile
from src.features.members.member_repository import insert_member
from src.features.plans.plan_repository import Plan, PlanRepository

logger = logging.getLogger(__name__)

EXPIRING_SOON_DAYS = 7

# Member status values shown in the UI (computed, never stored).
MEMBER_STATUSES: tuple[str, ...] = (
    "Active",
    "Expiring",
    "Frozen",
    "Upcoming",
    "Expired",
    "Cancelled",
    "No Plan",
)

_MEMBERSHIP_COLUMNS = (
    "membership_id, member_id, plan_id, plan_name, start_date, end_date, list_price, discount, "
    "status, frozen_on, frozen_days, fee_id, notes, created_at"
)


@dataclass(frozen=True)
class Membership:
    membership_id: int
    member_id: int
    plan_id: int
    plan_name: str
    start_date: str
    end_date: str
    list_price: float
    discount: float
    status: str  # Active | Frozen | Expired | Cancelled (stored)
    frozen_on: Optional[str]
    frozen_days: int
    fee_id: Optional[int]
    notes: str
    created_at: str

    @property
    def price(self) -> float:
        return round(self.list_price - self.discount, 2)

    @property
    def period_label(self) -> str:
        return f"{format_display_date(self.start_date)} → {format_display_date(self.end_date)}"

    def display_status(self, today: date) -> str:
        """Stored status, with 'Upcoming' for an active period that has not started yet."""
        if self.status == "Active" and self.start_date > today.isoformat():
            return "Upcoming"
        return self.status

    def days_left(self, today: date) -> int:
        """Days remaining including today (0 once ended)."""
        end = date.fromisoformat(self.end_date)
        return max(0, (end - today).days + 1)

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "Membership":
        return cls(
            membership_id=int(row["membership_id"]),
            member_id=int(row["member_id"]),
            plan_id=int(row["plan_id"]),
            plan_name=str(row["plan_name"]),
            start_date=str(row["start_date"]),
            end_date=str(row["end_date"]),
            list_price=float(row["list_price"]),
            discount=float(row["discount"] or 0),
            status=str(row["status"]),
            frozen_on=str(row["frozen_on"]) if row["frozen_on"] else None,
            frozen_days=int(row["frozen_days"] or 0),
            fee_id=int(row["fee_id"]) if row["fee_id"] is not None else None,
            notes=str(row["notes"] or ""),
            created_at=str(row["created_at"] or ""),
        )


@dataclass(frozen=True)
class MemberStatus:
    """A member's membership situation as shown in lists."""

    status: str
    plan_name: str = ""
    end_date: str = ""
    days_left: Optional[int] = None


@dataclass(frozen=True)
class SubscriptionResult:
    membership_id: int
    start_date: str
    end_date: str
    fee_id: Optional[int]
    admission_fee_id: Optional[int]


@dataclass(frozen=True)
class AttentionItem:
    """A row for the dashboard 'Needs attention' list."""

    category: str  # Expiring | Expired | Overdue
    member_id: int
    member_name: str
    phone: str
    detail: str
    sort_date: str


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


class MembershipService:
    def __init__(
        self,
        db: DatabaseConnection,
        plan_repo: Optional[PlanRepository] = None,
        clock: Callable[[], date] = date.today,
        expiring_days: Optional[Callable[[], int]] = None,
    ) -> None:
        self.db = db
        self.plans = plan_repo or PlanRepository(db)
        self.clock = clock
        self._expiring_days = expiring_days

    @property
    def expiring_soon_days(self) -> int:
        """Days before the end date when a plan counts as 'Expiring' (Settings, default 7)."""
        return self._expiring_days() if self._expiring_days else EXPIRING_SOON_DAYS

    # ----- queries ---------------------------------------------------------------

    def get_by_id(self, membership_id: int) -> Optional[Membership]:
        with self.db.session() as conn:
            row = conn.execute(
                f"SELECT {_MEMBERSHIP_COLUMNS} FROM memberships WHERE membership_id = ?",
                (membership_id,),
            ).fetchone()
        return Membership.from_row(row) if row else None

    def get_member_memberships(self, member_id: int) -> list[Membership]:
        """All of a member's memberships, newest period first."""
        with self.db.session() as conn:
            rows = conn.execute(
                f"SELECT {_MEMBERSHIP_COLUMNS} FROM memberships WHERE member_id = ? "
                "ORDER BY start_date DESC, membership_id DESC",
                (member_id,),
            ).fetchall()
        return [Membership.from_row(r) for r in rows]

    def current_membership(self, member_id: int) -> Optional[Membership]:
        """The membership covering today (or frozen), else the next upcoming one, else the latest."""
        today = self.clock().isoformat()
        memberships = self.get_member_memberships(member_id)
        live = [m for m in memberships if m.status in ("Active", "Frozen")]
        for m in live:
            if m.status == "Frozen" or m.start_date <= today <= m.end_date:
                return m
        upcoming = sorted((m for m in live if m.start_date > today), key=lambda m: m.start_date)
        if upcoming:
            return upcoming[0]
        return memberships[0] if memberships else None

    def member_status(self, member_id: int) -> MemberStatus:
        return self._status_from(self.get_member_memberships(member_id))

    def member_statuses(self) -> dict[int, MemberStatus]:
        """Status for every member that has at least one membership (one query)."""
        with self.db.session() as conn:
            rows = conn.execute(
                f"SELECT {_MEMBERSHIP_COLUMNS} FROM memberships ORDER BY start_date DESC, membership_id DESC"
            ).fetchall()
        by_member: dict[int, list[Membership]] = {}
        for row in rows:
            m = Membership.from_row(row)
            by_member.setdefault(m.member_id, []).append(m)
        days = self.expiring_soon_days  # read the setting once, not once per member
        return {mid: self._status_with(ms, days) for mid, ms in by_member.items()}

    def _status_from(self, memberships: list[Membership]) -> MemberStatus:
        """memberships must be newest-first."""
        if not memberships:
            return MemberStatus("No Plan")
        return self._status_with(memberships, self.expiring_soon_days)

    def _status_with(self, memberships: list[Membership], expiring_days: int) -> MemberStatus:
        today = self.clock()
        iso = today.isoformat()
        for m in memberships:
            if m.status == "Frozen":
                # Time is paused: show what was left on the day it was frozen.
                frozen_on = date.fromisoformat(m.frozen_on) if m.frozen_on else today
                return MemberStatus("Frozen", m.plan_name, m.end_date, m.days_left(frozen_on))
        current = [m for m in memberships if m.status == "Active" and m.start_date <= iso <= m.end_date]
        if current:
            # If renewed already, days left run to the end of the last back-to-back period.
            m = current[0]
            end = self._chain_end(memberships, m)
            days = max(0, (date.fromisoformat(end) - today).days + 1)
            status = "Expiring" if days <= expiring_days else "Active"
            return MemberStatus(status, m.plan_name, end, days)
        upcoming = [m for m in memberships if m.status == "Active" and m.start_date > iso]
        if upcoming:
            m = upcoming[-1]
            return MemberStatus("Upcoming", m.plan_name, m.end_date, m.days_left(today))
        latest = memberships[0]
        if latest.status == "Cancelled" and all(m.status == "Cancelled" for m in memberships):
            return MemberStatus("Cancelled", latest.plan_name, latest.end_date, 0)
        ended = next((m for m in memberships if m.status != "Cancelled"), latest)
        return MemberStatus("Expired", ended.plan_name, ended.end_date, 0)

    @staticmethod
    def _chain_end(memberships: list[Membership], current: Membership) -> str:
        """Follow renewals that start the day after the previous one ends."""
        end = current.end_date
        live = {m.start_date: m for m in memberships if m.status in ("Active", "Frozen")}
        while True:
            next_start = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
            nxt = live.get(next_start)
            if not nxt:
                return end
            end = nxt.end_date

    def next_start_date(self, member_id: int) -> date:
        """Day after the last active/frozen period ends, or today if there is none running."""
        today = self.clock()
        with self.db.session() as conn:
            return self._next_start(conn, member_id, today)

    @staticmethod
    def _next_start(conn: sqlite3.Connection, member_id: int, today: date) -> date:
        row = conn.execute(
            "SELECT MAX(end_date) FROM memberships WHERE member_id = ? "
            "AND status IN ('Active', 'Frozen') AND end_date >= ?",
            (member_id, today.isoformat()),
        ).fetchone()
        if row and row[0]:
            return date.fromisoformat(row[0]) + timedelta(days=1)
        return today

    # ----- expiry ------------------------------------------------------------------

    def expire_due(self) -> int:
        """Mark active memberships whose end date has passed as Expired. Returns the count."""
        with self.db.session() as conn:
            cursor = conn.execute(
                "UPDATE memberships SET status = 'Expired' WHERE status = 'Active' AND end_date < ?",
                (self.clock().isoformat(),),
            )
            count = cursor.rowcount
        if count:
            logger.info("Marked %d membership(s) as expired", count)
        return count

    # ----- subscribe / renew ---------------------------------------------------------

    def subscribe(
        self,
        member_id: int,
        plan_id: int,
        start: Optional[date] = None,
        discount: float = 0.0,
        notes: str = "",
        charge_admission: Optional[bool] = None,
    ) -> SubscriptionResult:
        """Start a plan for a member, creating its fee (and admission fee on a first plan).

        ``start`` defaults to the day after the current period ends (a renewal), or today.
        """
        with self.db.session() as conn:
            return self._subscribe(conn, member_id, plan_id, start, discount, notes, charge_admission)

    def renew(self, member_id: int, plan_id: Optional[int] = None, discount: float = 0.0) -> SubscriptionResult:
        """Continue right after the current period, on the same plan unless another is given."""
        if plan_id is None:
            current = self.current_membership(member_id)
            if not current:
                raise ValueError("This member has no plan to renew. Choose a plan instead.")
            plan_id = current.plan_id
        return self.subscribe(member_id, plan_id, start=None, discount=discount, charge_admission=False)

    def create_member_with_plan(
        self,
        profile: MemberProfile,
        plan_id: Optional[int] = None,
        start: Optional[date] = None,
        discount: float = 0.0,
    ) -> tuple[int, Optional[SubscriptionResult]]:
        """Register a member and (optionally) start their first plan in one transaction."""
        with self.db.session() as conn:
            member_id = insert_member(conn, profile, registration_date=self.clock().isoformat())
            result = None
            if plan_id is not None:
                result = self._subscribe(conn, member_id, plan_id, start, discount, "", None)
            return member_id, result

    def _subscribe(
        self,
        conn: sqlite3.Connection,
        member_id: int,
        plan_id: int,
        start: Optional[date],
        discount: float,
        notes: str,
        charge_admission: Optional[bool],
    ) -> SubscriptionResult:
        plan_row = conn.execute(
            "SELECT plan_id, name, duration_value, duration_unit, price, admission_fee, description, "
            "is_active, created_at FROM plans WHERE plan_id = ?",
            (plan_id,),
        ).fetchone()
        if not plan_row:
            raise ValueError(f"Plan ID {plan_id} does not exist.")
        plan = Plan.from_row(plan_row)
        if not plan.is_active:
            raise ValueError(f"Plan '{plan.name}' is no longer offered.")
        if not conn.execute("SELECT 1 FROM members WHERE member_id = ?", (member_id,)).fetchone():
            raise ValueError(f"Member ID {member_id} does not exist.")

        discount = round(float(discount or 0), 2)
        if discount < 0:
            raise ValueError("Discount cannot be negative.")
        if discount > plan.price:
            raise ValueError(f"Discount cannot be more than the plan price ({format_pkr(plan.price)}).")

        today = self.clock()
        earliest = self._next_start(conn, member_id, today)
        if start is None:
            start = earliest
        elif earliest > today and start < earliest:
            raise ValueError(
                f"This member's current plan runs until {format_display_date((earliest - timedelta(days=1)).isoformat())}. "
                f"The new plan can start on {format_display_date(earliest.isoformat())} or later."
            )
        end = plan.end_date_for(start)

        if charge_admission is None:
            had_plan = conn.execute(
                "SELECT 1 FROM memberships WHERE member_id = ? AND status <> 'Cancelled'", (member_id,)
            ).fetchone()
            charge_admission = not had_plan

        period = f"{format_display_date(start.isoformat())} → {format_display_date(end.isoformat())}"
        price = round(plan.price - discount, 2)
        fee_id = None
        if price > 0:
            fee_notes = f"{plan.name}: {period}" + (f" (discount {format_pkr(discount)})" if discount else "")
            fee_id = insert_fee(
                conn,
                member_id,
                fee_type_id_by_name(conn, MEMBERSHIP_FEE_TYPE),
                price,
                assigned_date=today.isoformat(),
                notes=fee_notes,
                due_date=start.isoformat(),
            )
        admission_fee_id = None
        if charge_admission and plan.admission_fee > 0:
            admission_fee_id = insert_fee(
                conn,
                member_id,
                fee_type_id_by_name(conn, ADMISSION_FEE_TYPE),
                plan.admission_fee,
                assigned_date=today.isoformat(),
                notes=f"Admission with {plan.name}",
                due_date=start.isoformat(),
            )

        cursor = conn.execute(
            """
            INSERT INTO memberships (member_id, plan_id, plan_name, start_date, end_date, list_price,
                                     discount, status, fee_id, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Active', ?, ?, ?)
            """,
            (
                member_id,
                plan.plan_id,
                plan.name,
                start.isoformat(),
                end.isoformat(),
                plan.price,
                discount,
                fee_id,
                notes.strip(),
                _now_iso(),
            ),
        )
        return SubscriptionResult(
            membership_id=int(cursor.lastrowid),
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            fee_id=fee_id,
            admission_fee_id=admission_fee_id,
        )

    # ----- freeze / cancel -------------------------------------------------------------

    def freeze(self, membership_id: int) -> Membership:
        """Pause a running membership from today. Time does not count down while frozen."""
        m = self._require(membership_id)
        today = self.clock()
        if m.status != "Active":
            raise ValueError(f"Only an active membership can be frozen (this one is {m.status}).")
        if not m.start_date <= today.isoformat() <= m.end_date:
            raise ValueError("Only the membership that is running today can be frozen.")
        with self.db.session() as conn:
            conn.execute(
                "UPDATE memberships SET status = 'Frozen', frozen_on = ? WHERE membership_id = ?",
                (today.isoformat(), membership_id),
            )
        return self._require(membership_id)

    def unfreeze(self, membership_id: int) -> tuple[Membership, int]:
        """Resume a frozen membership, extending it (and later renewals) by the days frozen."""
        m = self._require(membership_id)
        if m.status != "Frozen" or not m.frozen_on:
            raise ValueError("This membership is not frozen.")
        days = max(0, (self.clock() - date.fromisoformat(m.frozen_on)).days)
        with self.db.session() as conn:
            conn.execute(
                """
                UPDATE memberships
                SET status = 'Active', frozen_on = NULL, frozen_days = frozen_days + ?,
                    end_date = date(end_date, '+' || ? || ' days')
                WHERE membership_id = ?
                """,
                (days, days, membership_id),
            )
            # Renewals queued after this period move back by the same number of days.
            conn.execute(
                """
                UPDATE memberships
                SET start_date = date(start_date, '+' || ? || ' days'),
                    end_date = date(end_date, '+' || ? || ' days')
                WHERE member_id = ? AND status = 'Active' AND start_date > ?
                """,
                (days, days, m.member_id, m.end_date),
            )
        return self._require(membership_id), days

    def cancel(self, membership_id: int, reason: str = "") -> tuple[Membership, bool]:
        """Cancel a membership. Its fee is removed if nothing was paid towards it.

        Returns the membership and whether the unpaid fee was removed.
        """
        m = self._require(membership_id)
        if m.status == "Cancelled":
            raise ValueError("This membership is already cancelled.")
        removed_fee = False
        with self.db.session() as conn:
            if m.fee_id is not None:
                paid = conn.execute(
                    "SELECT paid_amount FROM member_fees WHERE fee_id = ?", (m.fee_id,)
                ).fetchone()
                if paid is not None and float(paid[0] or 0) == 0:
                    conn.execute("DELETE FROM member_fees WHERE fee_id = ?", (m.fee_id,))
                    removed_fee = True
            note = f"Cancelled {format_display_date(self.clock().isoformat())}" + (
                f": {reason.strip()}" if reason.strip() else ""
            )
            conn.execute(
                """
                UPDATE memberships SET status = 'Cancelled', frozen_on = NULL,
                    notes = CASE WHEN notes = '' THEN ? ELSE notes || ' | ' || ? END
                WHERE membership_id = ?
                """,
                (note, note, membership_id),
            )
        return self._require(membership_id), removed_fee

    def _require(self, membership_id: int) -> Membership:
        m = self.get_by_id(membership_id)
        if not m:
            raise ValueError(f"Membership ID {membership_id} does not exist.")
        return m

    # ----- dashboard -----------------------------------------------------------------

    def attention_items(self, expired_within_days: int = 30) -> list[AttentionItem]:
        """Members expiring soon, recently expired (not renewed), and members with overdue fees."""
        today = self.clock()
        statuses = self.member_statuses()
        with self.db.session() as conn:
            members = {
                int(r["member_id"]): r
                for r in conn.execute("SELECT member_id, name, phone FROM members").fetchall()
            }
            overdue_rows = conn.execute(
                f"""
                SELECT mf.member_id, COUNT(*) AS cnt,
                       SUM(mf.total_amount - mf.paid_amount) AS due, MIN(mf.due_date) AS oldest
                FROM member_fees mf
                WHERE {OVERDUE_CONDITION}
                GROUP BY mf.member_id
                """,
                (today.isoformat(),),
            ).fetchall()

        items: list[AttentionItem] = []
        cutoff = (today - timedelta(days=expired_within_days)).isoformat()
        for member_id, st in statuses.items():
            member = members.get(member_id)
            if not member:
                continue
            if st.status == "Expiring":
                when = "today" if st.days_left == 1 else f"in {st.days_left} days"
                items.append(AttentionItem(
                    "Expiring", member_id, member["name"], member["phone"],
                    f"{st.plan_name} ends {when} ({format_display_date(st.end_date)})", st.end_date,
                ))
            elif st.status == "Expired" and st.end_date >= cutoff:
                items.append(AttentionItem(
                    "Expired", member_id, member["name"], member["phone"],
                    f"{st.plan_name} ended {format_display_date(st.end_date)}", st.end_date,
                ))
        for row in overdue_rows:
            member = members.get(int(row["member_id"]))
            if not member:
                continue
            items.append(AttentionItem(
                "Overdue", int(row["member_id"]), member["name"], member["phone"],
                f"{format_pkr(row['due'])} unpaid on {row['cnt']} fee(s), due since "
                f"{format_display_date(row['oldest'])}",
                str(row["oldest"]),
            ))
        order = {"Overdue": 0, "Expiring": 1, "Expired": 2}
        items.sort(key=lambda i: (order[i.category], i.sort_date))
        return items
