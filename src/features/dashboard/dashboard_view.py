"""Dashboard: membership and money KPIs, plus a 'Needs attention' list."""

from collections import Counter
import tkinter as tk
from tkinter import ttk
from typing import Optional
import webbrowser

from src.common.theme import AppTheme
from src.common.gym_profile import current_profile
from src.common.utils import format_pkr_compact as format_pkr
from src.common.widgets import (
    AppButton,
    AppCard,
    AppChart,
    AppChipGroup,
    AppTable,
    StatCard,
    TableColumn,
    run_excel_export,
    show_error,
    show_warning,
    status_row_tag,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.memberships.membership_service import AttentionItem, MembershipService
from src.features.reports.reminders import reminder_text, whatsapp_url
from src.features.reports.report_service import ReportService, month_label
from .dashboard_repository import DashboardRepository


class DashboardView(ttk.Frame):
    """Gym KPIs and the members who need follow-up today."""

    def __init__(
        self,
        parent,
        repository: DashboardRepository,
        session: Session,
        memberships: MembershipService,
        reports: Optional[ReportService] = None,
    ) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.repository = repository
        self.session = session
        self.memberships = memberships
        self.reports = reports or ReportService(repository.db)
        self._attention: list[AttentionItem] = []
        self._build_ui()
        self.refresh_stats()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        c = AppTheme.colors

        grid = ttk.Frame(self)
        grid.pack(fill="x", pady=(0, s.md))
        cards = (
            ("active_members_card", "Active Members", "0", "Plan running today", "Active", c.success),
            ("expiring_card", "Expiring Soon", "0", f"Within {self.memberships.expiring_soon_days} days", "Renew",
             c.warning),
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

        switch_row = ttk.Frame(self)
        switch_row.pack(fill="x", pady=(0, s.sm))
        if self.session.can(Permission.EXPORT_REPORTS):
            AppButton(switch_row, text="Export Payment Report", variant="outline", pill=True,
                      command=self.export_payments).pack(side="right")
        AppButton(switch_row, text="Refresh", variant="outline", pill=True,
                  command=self.refresh_stats).pack(side="right", padx=(0, s.sm))
        self.section_switch = AppChipGroup(
            switch_row,
            options=(("attention", "Needs Attention"), ("revenue", "Revenue"), ("members", "Members")),
            initial_key="attention",
            on_change=self.show_section,
            surface=False,
        )
        self.section_switch.pack(side="left")
        stack = ttk.Frame(self)
        stack.pack(fill="both", expand=True)
        stack.rowconfigure(0, weight=1)
        stack.columnconfigure(0, weight=1)

        attention_card = AppCard(
            stack,
            title="Needs Attention",
            subtitle=f"Overdue fees, plans ending within {self.memberships.expiring_soon_days} days, "
            "and plans that ended in the last 30 days",
        )
        attention_card.grid(row=0, column=0, sticky="nsew")
        reminder_bar = ttk.Frame(attention_card.content, style="Surface.TFrame")
        reminder_bar.pack(side="bottom", fill="x", pady=(s.sm, 0))
        AppButton(reminder_bar, text="Copy Reminder", variant="outline", pill=True,
                  command=self.copy_reminder).pack(side="left", padx=(0, s.sm))
        AppButton(reminder_bar, text="Send on WhatsApp", variant="primary", pill=True,
                  command=self.open_whatsapp).pack(side="left")
        self.reminder_status = ttk.Label(reminder_bar, text="", style="Success.TLabel")
        self.reminder_status.pack(side="left", padx=(s.md, 0))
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

        revenue_card = AppCard(stack, title="Revenue by Month (last 12 months)",
                               subtitle="Valid payments received (voids and refunds excluded)")
        revenue_card.grid(row=0, column=0, sticky="nsew")
        self.revenue_chart = AppChart(revenue_card.content, kind="bar")
        self.revenue_chart.pack(fill="both", expand=True)
        members_card = AppCard(stack, title="Total Members (last 12 months)",
                               subtitle="Registered members at the end of each month")
        members_card.grid(row=0, column=0, sticky="nsew")
        self.members_chart = AppChart(members_card.content, kind="line")
        self.members_chart.pack(fill="both", expand=True)
        self._sections = {"attention": attention_card, "revenue": revenue_card, "members": members_card}
        self.show_section("attention")

    def show_section(self, key: str) -> None:
        # AppCard is a Canvas, where tkraise() raises canvas items; use the widget-level raise.
        tk.Misc.tkraise(self._sections[key])
        if self.section_switch.get_selected() != key:
            self.section_switch.select(key, notify=False)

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
        self._attention = self.memberships.attention_items()
        rows = [(i.category, i.member_name, i.member_id, i.phone, i.detail) for i in self._attention]
        if not rows:
            rows = [("—", "Nothing needs attention right now", "", "", "")]
        self.attention_table.set_rows(rows, tag_fn=lambda r, i: status_row_tag(tags.get(str(r[0]), ""), i))
        self.reminder_status.configure(text="")

        revenue = self.reports.monthly_revenue(12)
        self.revenue_chart.set_data(
            [month_label(p.month)[:3] for p in revenue], [p.value for p in revenue],
            value_format=lambda v: f"{v / 1000:,.0f}k" if v >= 1000 else f"{v:,.0f}",
        )
        growth = self.reports.member_growth(12)
        self.members_chart.set_data([month_label(p.month)[:3] for p in growth], [p.value for p in growth],
                                    value_format=lambda v: f"{v:,.0f}")

    # ----- reminders -------------------------------------------------------------------

    def selected_attention(self) -> Optional[AttentionItem]:
        values = self.attention_table.get_selected_values()
        if not values or not values[2]:
            show_warning("Selection Required", "Select a member in the Needs Attention list.", parent=self)
            return None
        # Match by reason + member (not row position: the table can be re-sorted).
        category, member_id = str(values[0]), str(values[2])
        return next((i for i in self._attention if i.category == category and str(i.member_id) == member_id), None)

    def copy_reminder(self) -> Optional[str]:
        item = self.selected_attention()
        if not item:
            return None
        text = reminder_text(item, current_profile())
        self.clipboard_clear()
        self.clipboard_append(text)
        self.reminder_status.configure(text=f"✓ Reminder for {item.member_name} copied — paste it into SMS or WhatsApp.")
        return text

    def open_whatsapp(self) -> Optional[str]:
        item = self.selected_attention()
        if not item:
            return None
        try:
            url = whatsapp_url(item.phone, reminder_text(item, current_profile()))
        except ValueError as exc:
            show_error("WhatsApp", str(exc), parent=self)
            return None
        webbrowser.open(url)
        self.reminder_status.configure(text=f"✓ Opened WhatsApp for {item.member_name}.")
        return url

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
