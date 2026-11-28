"""Dashboard: membership and money KPIs, plus a 'Needs attention' list."""

from collections import Counter
from tkinter import ttk

from src.common.theme import AppTheme
from src.common.utils import format_pkr_compact as format_pkr
from src.common.widgets import (
    AppButton,
    AppCard,
    AppTable,
    StatCard,
    TableColumn,
    run_excel_export,
    status_row_tag,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.memberships.membership_service import EXPIRING_SOON_DAYS, MembershipService
from .dashboard_repository import DashboardRepository


class DashboardView(ttk.Frame):
    """Gym KPIs and the members who need follow-up today."""

    def __init__(
        self, parent, repository: DashboardRepository, session: Session, memberships: MembershipService
    ) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.repository = repository
        self.session = session
        self.memberships = memberships
        self._build_ui()
        self.refresh_stats()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        c = AppTheme.colors

        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", pady=(0, s.md))
        ttk.Label(toolbar, text="Overview", style="Title.TLabel").pack(side="left")
        if self.session.can(Permission.EXPORT_REPORTS):
            AppButton(toolbar, text="Export Payment Report", variant="primary", pill=True,
                      command=self.export_payments).pack(side="right")
        AppButton(toolbar, text="Refresh", variant="outline", pill=True,
                  command=self.refresh_stats).pack(side="right", padx=(0, s.sm))

        grid = ttk.Frame(self)
        grid.pack(fill="x", pady=(0, s.md))
        cards = (
            ("active_members_card", "Active Members", "0", "Plan running today", "Active", c.success),
            ("expiring_card", "Expiring Soon", "0", f"Within {EXPIRING_SOON_DAYS} days", "Renew", c.warning),
            ("overdue_card", "Overdue", format_pkr(0), "Unpaid after due date", "Overdue", c.danger),
            ("total_paid_card", "Total Collected", format_pkr(0), "All payments received", "Paid", c.success),
            ("total_members_card", "Total Members", "0", "Registered accounts", "Members", None),
            ("pending_count_card", "Open Fees", "0", "Pending or partly paid", "Open", c.warning),
            ("total_fees_card", "Total Billed", format_pkr(0), "All fees assigned", "PKR", None),
            ("total_pending_card", "Outstanding", format_pkr(0), "Remaining balance", "Due", c.danger),
        )
        for idx, (attr, title, value, caption, badge, dot) in enumerate(cards):
            kwargs = {"caption": caption, "badge_text": badge}
            if dot:
                kwargs["dot_color"] = dot
            card = StatCard(grid, title, value, **kwargs)
            r, col = divmod(idx, 4)
            card.grid(row=r, column=col, sticky="nsew", padx=(0, s.md if col < 3 else 0),
                      pady=(0, s.md if r == 0 else 0))
            setattr(self, attr, card)
        for col in range(4):
            grid.columnconfigure(col, weight=1, uniform="kpi")

        attention_card = AppCard(
            self,
            title="Needs Attention",
            subtitle=f"Overdue fees, plans ending within {EXPIRING_SOON_DAYS} days, and plans that ended in the last 30 days",
        )
        attention_card.pack(fill="both", expand=True)
        self.attention_table = AppTable(
            attention_card.content,
            columns=(
                TableColumn("category", "Reason", width=90, anchor="center", stretch=False),
                TableColumn("member", "Member", width=170),
                TableColumn("id", "ID", width=55, anchor="center", stretch=False),
                TableColumn("phone", "Phone", width=130),
                TableColumn("detail", "Details", width=380),
            ),
            height=8,
        )
        self.attention_table.pack(fill="both", expand=True)

    def refresh_stats(self) -> None:
        """Reload dashboard metrics and the attention list."""
        self.memberships.expire_due()
        today = self.memberships.clock()
        stats = self.repository.get_stats(today)
        counts = Counter(st.status for st in self.memberships.member_statuses().values())

        self.active_members_card.set_value(counts["Active"] + counts["Expiring"])
        self.expiring_card.set_value(counts["Expiring"])
        self.overdue_card.set_value(format_pkr(stats.overdue_amount),
                                    caption=f"{stats.overdue_count} fee(s) past due date")
        self.total_paid_card.set_value(format_pkr(stats.total_paid))
        self.total_members_card.set_value(stats.total_members)
        self.pending_count_card.set_value(stats.pending_count)
        self.total_fees_card.set_value(format_pkr(stats.total_fees))
        self.total_pending_card.set_value(format_pkr(stats.total_pending))

        tags = {"Overdue": "Overdue", "Expiring": "Expiring", "Expired": "Expired"}
        rows = [(i.category, i.member_name, i.member_id, i.phone, i.detail)
                for i in self.memberships.attention_items()]
        if not rows:
            rows = [("—", "Nothing needs attention right now", "", "", "")]
        self.attention_table.set_rows(rows, tag_fn=lambda r, i: status_row_tag(tags.get(str(r[0]), ""), i))

    def export_payments(self) -> None:
        """Prompt for destination and export payment report to Excel."""
        self.session.require(Permission.EXPORT_REPORTS)
        run_excel_export(
            self.repository.export_payment_report,
            initial_filename="gym_payment_report.xlsx",
            parent=self,
            on_success=lambda filename: self.session.audit(
                "report.export", details=f"Payment report: {filename}"
            ),
        )
