"""Business reports over a date range. Each report is a plain table (columns + rows + total).

Revenue only counts *valid* payments (voided and refunded ones are excluded and
reported separately). Ranges are inclusive of both dates.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Optional

from src.common.database import DatabaseConnection
from src.common.utils import add_months, format_display_date, format_pkr
from src.features.fees.fee_repository import OVERDUE_CONDITION

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def month_label(ym: str) -> str:
    return f"{_MONTHS[int(ym[5:7]) - 1]} {ym[:4]}"


@dataclass(frozen=True)
class ReportTable:
    key: str
    title: str
    columns: tuple[str, ...]
    rows: list[tuple]
    total: str = ""
    note: str = ""
    numeric_columns: tuple[int, ...] = field(default_factory=tuple)  # right-aligned


@dataclass(frozen=True)
class ReportDefinition:
    key: str
    label: str
    uses_range: bool = True


REPORTS: tuple[ReportDefinition, ...] = (
    ReportDefinition("revenue_daily", "Revenue by Day"),
    ReportDefinition("revenue_monthly", "Revenue by Month"),
    ReportDefinition("revenue_method", "Revenue by Payment Method"),
    ReportDefinition("revenue_type", "Revenue by Fee Type / Plan"),
    ReportDefinition("payments", "All Payments (with receipts)"),
    ReportDefinition("voids", "Voids & Refunds"),
    ReportDefinition("outstanding", "Outstanding Balances (today)", uses_range=False),
    ReportDefinition("new_members", "New Members"),
    ReportDefinition("expiring", "Memberships Ending in Range"),
    ReportDefinition("attendance", "Attendance by Day"),
    ReportDefinition("trainer_payouts", "Trainer Payouts"),
    ReportDefinition("profit_monthly", "Revenue vs Trainer Payouts by Month"),
    ReportDefinition("trainer_clients", "Personal Training Clients (today)", uses_range=False),
)


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("The 'To' date must be on or after the 'From' date.")

    @property
    def label(self) -> str:
        return f"{format_display_date(self.start.isoformat())} to {format_display_date(self.end.isoformat())}"

    @property
    def end_exclusive(self) -> str:
        return (self.end + timedelta(days=1)).isoformat()


def preset_range(name: str, today: date) -> DateRange:
    """Quick ranges: this_month, last_month, last_30, this_year."""
    first = today.replace(day=1)
    if name == "this_month":
        return DateRange(first, today)
    if name == "last_month":
        start = add_months(first, -1)
        return DateRange(start, first - timedelta(days=1))
    if name == "last_30":
        return DateRange(today - timedelta(days=29), today)
    if name == "this_year":
        return DateRange(today.replace(month=1, day=1), today)
    raise ValueError(f"Unknown range '{name}'.")


@dataclass(frozen=True)
class MonthPoint:
    month: str  # YYYY-MM
    value: float


class ReportService:
    def __init__(self, db: DatabaseConnection, clock: Callable[[], date] = date.today) -> None:
        self.db = db
        self.clock = clock

    def build(self, key: str, rng: Optional[DateRange] = None) -> ReportTable:
        builder = getattr(self, f"_report_{key}", None)
        if builder is None:
            raise ValueError(f"Unknown report '{key}'.")
        rng = rng or preset_range("this_month", self.clock())
        return builder(rng)

    def _rows(self, query: str, params: tuple) -> list:
        with self.db.session() as conn:
            return conn.execute(query, params).fetchall()

    # ----- revenue ----------------------------------------------------------------------

    def _revenue_grouped(self, rng: DateRange, group_sql: str) -> list:
        return self._rows(
            f"""
            SELECT {group_sql} AS grp, COUNT(*) AS cnt, SUM(p.amount) AS total
            FROM payments p
            JOIN member_fees mf ON mf.fee_id = p.fee_id
            LEFT JOIN fee_types ft ON ft.fee_type_id = mf.fee_type_id
            LEFT JOIN memberships ms ON ms.fee_id = mf.fee_id
            WHERE p.status = 'Valid' AND p.payment_date >= ? AND p.payment_date < ?
            GROUP BY grp ORDER BY grp
            """,
            (rng.start.isoformat(), rng.end_exclusive),
        )

    def _revenue_table(self, key, title, first_col, rows, rng, label=lambda g: g) -> ReportTable:
        total = sum(float(r["total"]) for r in rows)
        count = sum(int(r["cnt"]) for r in rows)
        return ReportTable(
            key, title, (first_col, "Payments", "Amount", "Share"),
            [(label(r["grp"]), int(r["cnt"]), format_pkr(r["total"]),
              f"{100 * float(r['total']) / total:.1f}%" if total else "—") for r in rows],
            total=f"{count} payment(s) · Total {format_pkr(total)} · {rng.label}",
            numeric_columns=(1, 2, 3),
        )

    def _report_revenue_daily(self, rng: DateRange) -> ReportTable:
        rows = self._revenue_grouped(rng, "substr(p.payment_date, 1, 10)")
        rows = sorted(rows, key=lambda r: r["grp"], reverse=True)
        return self._revenue_table("revenue_daily", "Revenue by Day", "Date", rows, rng, format_display_date)

    def _report_revenue_monthly(self, rng: DateRange) -> ReportTable:
        rows = sorted(self._revenue_grouped(rng, "substr(p.payment_date, 1, 7)"), key=lambda r: r["grp"], reverse=True)
        return self._revenue_table("revenue_monthly", "Revenue by Month", "Month", rows, rng, month_label)

    def _report_revenue_method(self, rng: DateRange) -> ReportTable:
        rows = sorted(self._revenue_grouped(rng, "p.payment_method"), key=lambda r: -float(r["total"]))
        return self._revenue_table("revenue_method", "Revenue by Payment Method", "Method", rows, rng)

    def _report_revenue_type(self, rng: DateRange) -> ReportTable:
        group = ("CASE WHEN ms.plan_name IS NOT NULL THEN 'Plan: ' || ms.plan_name "
                 "ELSE COALESCE(ft.fee_name, 'Other') END")
        rows = sorted(self._revenue_grouped(rng, group), key=lambda r: -float(r["total"]))
        return self._revenue_table("revenue_type", "Revenue by Fee Type / Plan", "Fee Type / Plan", rows, rng)

    def _report_payments(self, rng: DateRange) -> ReportTable:
        rows = self._rows(
            """
            SELECT p.receipt_no, p.payment_date, m.name, m.member_id, COALESCE(ft.fee_name, '') AS fee,
                   p.payment_method, p.amount, p.status, p.recorded_by_name
            FROM payments p JOIN member_fees mf ON mf.fee_id = p.fee_id
            JOIN members m ON m.member_id = mf.member_id
            LEFT JOIN fee_types ft ON ft.fee_type_id = mf.fee_type_id
            WHERE p.payment_date >= ? AND p.payment_date < ?
            ORDER BY p.payment_date DESC, p.payment_id DESC
            """,
            (rng.start.isoformat(), rng.end_exclusive),
        )
        valid = sum(float(r["amount"]) for r in rows if r["status"] == "Valid")
        return ReportTable(
            "payments", "All Payments",
            ("Receipt", "Date", "Member", "ID", "Fee", "Method", "Amount", "Status", "Received By"),
            [(r["receipt_no"], format_display_date(r["payment_date"]), r["name"], r["member_id"], r["fee"],
              r["payment_method"], format_pkr(r["amount"]), r["status"], r["recorded_by_name"]) for r in rows],
            total=f"{len(rows)} payment(s) · Valid total {format_pkr(valid)} · {rng.label}",
            numeric_columns=(3, 6),
        )

    def _report_voids(self, rng: DateRange) -> ReportTable:
        rows = self._rows(
            """
            SELECT p.receipt_no, p.payment_date, substr(p.voided_at, 1, 10) AS voided_on, m.name,
                   p.amount, p.status, p.voided_by_name, p.void_reason
            FROM payments p JOIN member_fees mf ON mf.fee_id = p.fee_id
            JOIN members m ON m.member_id = mf.member_id
            WHERE p.status <> 'Valid' AND p.voided_at >= ? AND p.voided_at < ?
            ORDER BY p.voided_at DESC
            """,
            (rng.start.isoformat(), rng.end_exclusive),
        )
        refunded = sum(float(r["amount"]) for r in rows if r["status"] == "Refunded")
        voided = sum(float(r["amount"]) for r in rows if r["status"] == "Voided")
        return ReportTable(
            "voids", "Voids & Refunds",
            ("Receipt", "Paid On", "Voided On", "Member", "Amount", "Type", "By", "Reason"),
            [(r["receipt_no"], format_display_date(r["payment_date"]), format_display_date(r["voided_on"]),
              r["name"], format_pkr(r["amount"]), r["status"], r["voided_by_name"], r["void_reason"]) for r in rows],
            total=f"Refunded {format_pkr(refunded)} · Voided {format_pkr(voided)} · {rng.label}",
            numeric_columns=(4,),
        )

    # ----- members & balances -----------------------------------------------------------

    def _report_outstanding(self, rng: DateRange) -> ReportTable:
        today = self.clock().isoformat()
        rows = self._rows(
            f"""
            SELECT m.member_id, m.name, m.phone, COUNT(*) AS fees,
                   SUM(mf.total_amount - mf.paid_amount) AS balance,
                   SUM(CASE WHEN {OVERDUE_CONDITION} THEN mf.total_amount - mf.paid_amount ELSE 0 END) AS overdue,
                   MIN(CASE WHEN {OVERDUE_CONDITION} THEN mf.due_date END) AS oldest_due
            FROM member_fees mf JOIN members m ON m.member_id = mf.member_id
            WHERE mf.payment_status <> 'Paid'
            GROUP BY m.member_id ORDER BY overdue DESC, balance DESC
            """,
            (today, today),
        )
        total = sum(float(r["balance"]) for r in rows)
        overdue = sum(float(r["overdue"]) for r in rows)
        return ReportTable(
            "outstanding", "Outstanding Balances",
            ("ID", "Member", "Phone", "Open Fees", "Balance", "Overdue", "Overdue Since"),
            [(r["member_id"], r["name"], r["phone"], r["fees"], format_pkr(r["balance"]),
              format_pkr(r["overdue"]) if r["overdue"] else "—",
              format_display_date(r["oldest_due"]) if r["oldest_due"] else "—") for r in rows],
            total=f"{len(rows)} member(s) owe {format_pkr(total)} · overdue {format_pkr(overdue)} · as of "
            f"{format_display_date(today)}",
            numeric_columns=(0, 3, 4, 5),
        )

    def _report_new_members(self, rng: DateRange) -> ReportTable:
        rows = self._rows(
            """
            SELECT m.member_id, m.name, m.phone, m.registration_date,
                   (SELECT plan_name FROM memberships ms WHERE ms.member_id = m.member_id
                    ORDER BY start_date LIMIT 1) AS first_plan
            FROM members m WHERE m.registration_date >= ? AND m.registration_date < ?
            ORDER BY m.registration_date DESC, m.member_id DESC
            """,
            (rng.start.isoformat(), rng.end_exclusive),
        )
        return ReportTable(
            "new_members", "New Members",
            ("ID", "Member", "Phone", "Registered", "First Plan"),
            [(r["member_id"], r["name"], r["phone"], format_display_date(r["registration_date"]),
              r["first_plan"] or "—") for r in rows],
            total=f"{len(rows)} new member(s) · {rng.label}",
            numeric_columns=(0,),
        )

    def _report_expiring(self, rng: DateRange) -> ReportTable:
        rows = self._rows(
            """
            SELECT ms.member_id, m.name, m.phone, ms.plan_name, ms.end_date, ms.status,
                   EXISTS(SELECT 1 FROM memberships nx WHERE nx.member_id = ms.member_id
                          AND nx.start_date > ms.end_date AND nx.status IN ('Active', 'Frozen')) AS renewed
            FROM memberships ms JOIN members m ON m.member_id = ms.member_id
            WHERE ms.status <> 'Cancelled' AND ms.end_date >= ? AND ms.end_date <= ?
            ORDER BY ms.end_date
            """,
            (rng.start.isoformat(), rng.end.isoformat()),
        )
        renewed = sum(1 for r in rows if r["renewed"])
        return ReportTable(
            "expiring", "Memberships Ending in Range",
            ("ID", "Member", "Phone", "Plan", "Ends", "Status", "Renewed?"),
            [(r["member_id"], r["name"], r["phone"], r["plan_name"], format_display_date(r["end_date"]),
              r["status"], "Yes" if r["renewed"] else "No") for r in rows],
            total=f"{len(rows)} ending · {renewed} already renewed · {rng.label}",
            numeric_columns=(0,),
        )

    def _report_attendance(self, rng: DateRange) -> ReportTable:
        rows = self._rows(
            """
            SELECT substr(check_in_at, 1, 10) AS day, COUNT(*) AS visits, COUNT(DISTINCT member_id) AS members,
                   SUM(override_reason <> '') AS overrides
            FROM attendance WHERE check_in_at >= ? AND check_in_at < ?
            GROUP BY day ORDER BY day DESC
            """,
            (rng.start.isoformat(), rng.end_exclusive),
        )
        total = sum(int(r["visits"]) for r in rows)
        return ReportTable(
            "attendance", "Attendance by Day",
            ("Date", "Check-ins", "Members", "Overrides"),
            [(format_display_date(r["day"]), r["visits"], r["members"], r["overrides"] or 0) for r in rows],
            total=f"{total} check-in(s) on {len(rows)} day(s) · {rng.label}",
            numeric_columns=(1, 2, 3),
        )

    # ----- trainers -----------------------------------------------------------------------

    def _report_trainer_payouts(self, rng: DateRange) -> ReportTable:
        rows = self._rows(
            """
            SELECT p.paid_on, t.name, p.period, p.amount, p.paid_by_name, p.notes
            FROM trainer_payouts p JOIN trainers t ON t.trainer_id = p.trainer_id
            WHERE p.paid_on >= ? AND p.paid_on < ? ORDER BY p.paid_on DESC, p.payout_id DESC
            """,
            (rng.start.isoformat(), rng.end_exclusive),
        )
        total = sum(float(r["amount"]) for r in rows)
        return ReportTable(
            "trainer_payouts", "Trainer Payouts",
            ("Paid On", "Trainer", "For Month", "Amount", "Paid By", "Notes"),
            [(format_display_date(r["paid_on"]), r["name"], month_label(r["period"]), format_pkr(r["amount"]),
              r["paid_by_name"], r["notes"]) for r in rows],
            total=f"{len(rows)} payout(s) · Total {format_pkr(total)} · {rng.label}",
            numeric_columns=(3,),
        )

    def _report_profit_monthly(self, rng: DateRange) -> ReportTable:
        params = (rng.start.isoformat(), rng.end_exclusive)
        revenue = {r["ym"]: float(r["total"]) for r in self._rows(
            "SELECT substr(payment_date, 1, 7) AS ym, SUM(amount) AS total FROM payments "
            "WHERE status = 'Valid' AND payment_date >= ? AND payment_date < ? GROUP BY ym", params)}
        payouts = {r["ym"]: float(r["total"]) for r in self._rows(
            "SELECT substr(paid_on, 1, 7) AS ym, SUM(amount) AS total FROM trainer_payouts "
            "WHERE paid_on >= ? AND paid_on < ? GROUP BY ym", params)}
        months = sorted(set(revenue) | set(payouts), reverse=True)
        rows = [(month_label(m), format_pkr(revenue.get(m, 0)), format_pkr(payouts.get(m, 0)),
                 format_pkr(revenue.get(m, 0) - payouts.get(m, 0))) for m in months]
        net = sum(revenue.values()) - sum(payouts.values())
        return ReportTable(
            "profit_monthly", "Revenue vs Trainer Payouts",
            ("Month", "Revenue", "Trainer Payouts", "Net"),
            rows,
            total=f"Revenue {format_pkr(sum(revenue.values()))} − payouts {format_pkr(sum(payouts.values()))} "
            f"= {format_pkr(net)} · {rng.label}",
            note="Only trainer salaries are recorded as expenses.",
            numeric_columns=(1, 2, 3),
        )

    def _report_trainer_clients(self, rng: DateRange) -> ReportTable:
        today = self.clock().isoformat()
        rows = self._rows(
            """
            SELECT t.name AS trainer, m.member_id, m.name AS member, m.phone, a.start_date, a.end_date, a.monthly_fee
            FROM trainer_assignments a JOIN trainers t ON t.trainer_id = a.trainer_id
            JOIN members m ON m.member_id = a.member_id
            WHERE a.status = 'Active' AND a.start_date <= ? AND a.end_date >= ?
            ORDER BY t.name COLLATE NOCASE, m.name COLLATE NOCASE
            """,
            (today, today),
        )
        return ReportTable(
            "trainer_clients", "Personal Training Clients",
            ("Trainer", "ID", "Member", "Phone", "From", "Until", "Monthly Fee"),
            [(r["trainer"], r["member_id"], r["member"], r["phone"], format_display_date(r["start_date"]),
              format_display_date(r["end_date"]), format_pkr(r["monthly_fee"])) for r in rows],
            total=f"{len(rows)} active PT client(s) · as of {format_display_date(today)}",
            numeric_columns=(1, 6),
        )

    # ----- chart data -----------------------------------------------------------------------

    def _last_months(self, months: int) -> list[str]:
        first = self.clock().replace(day=1)
        return [add_months(first, -i).isoformat()[:7] for i in range(months - 1, -1, -1)]

    def monthly_revenue(self, months: int = 12) -> list[MonthPoint]:
        keys = self._last_months(months)
        rows = self._rows(
            "SELECT substr(payment_date, 1, 7) AS ym, SUM(amount) AS total FROM payments "
            "WHERE status = 'Valid' AND payment_date >= ? GROUP BY ym",
            (f"{keys[0]}-01",),
        )
        found = {r["ym"]: float(r["total"]) for r in rows}
        return [MonthPoint(k, found.get(k, 0.0)) for k in keys]

    def member_growth(self, months: int = 12) -> list[MonthPoint]:
        """Total registered members at the end of each month."""
        keys = self._last_months(months)
        rows = self._rows(
            "SELECT substr(registration_date, 1, 7) AS ym, COUNT(*) AS cnt FROM members GROUP BY ym", ()
        )
        per_month = {r["ym"]: int(r["cnt"]) for r in rows}
        running = sum(cnt for ym, cnt in per_month.items() if ym < keys[0])
        points = []
        for k in keys:
            running += per_month.get(k, 0)
            points.append(MonthPoint(k, float(running)))
        return points
