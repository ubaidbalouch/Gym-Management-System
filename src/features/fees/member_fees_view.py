"""Member Fees view with segmented status filter pills, data table, and Excel export."""

from tkinter import ttk

from src.common.theme import AppTheme
from src.common.utils import format_display_date, format_pkr
from src.common.widgets import (
    AppButton,
    AppCard,
    AppChipGroup,
    AppTable,
    TableColumn,
    run_excel_export,
    status_row_tag,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from .fee_repository import FeeRepository
from .fee_service import FEE_FILTER_OPTIONS


class MemberFeesView(ttk.Frame):
    """Displays all assigned member fees with status chip filtering and Excel export."""

    FILTER_OPTIONS = FEE_FILTER_OPTIONS

    def __init__(self, parent, fee_repo: FeeRepository, session: Session) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.fee_repo = fee_repo
        self.session = session
        self._build_ui()
        self.refresh_fees_list()

    def _build_ui(self) -> None:
        s = AppTheme.spacing

        card = AppCard(
            self,
            title="All Assigned Fees",
            subtitle="Filter fee records by payment status or export the full ledger",
        )
        card.pack(fill="both", expand=True)

        filter_bar = ttk.Frame(card.content, style="Surface.TFrame")
        filter_bar.pack(fill="x", pady=(0, s.md))

        self.filter_chips = AppChipGroup(
            filter_bar,
            options=self.FILTER_OPTIONS,
            initial_key="All",
            on_change=lambda _key: self.refresh_fees_list(),
            surface=True,
        )
        self.filter_chips.pack(side="left")

        if self.session.can(Permission.EXPORT_REPORTS):
            AppButton(
                filter_bar, text="Export to Excel", variant="primary", pill=True, command=self.export_fees
            ).pack(side="right", padx=(s.sm, 0))
        AppButton(
            filter_bar, text="Refresh", variant="outline", pill=True, command=self.refresh_fees_list
        ).pack(side="right")

        self.fees_table = AppTable(
            card.content,
            columns=(
                TableColumn("fee_id", "Fee ID", width=65, anchor="center", stretch=False),
                TableColumn("member", "Member", width=140, anchor="w"),
                TableColumn("fee_type", "Fee Type", width=130, anchor="w"),
                TableColumn("total", "Total", width=105, anchor="e"),
                TableColumn("paid", "Paid", width=105, anchor="e"),
                TableColumn("pending", "Pending", width=105, anchor="e"),
                TableColumn("status", "Status", width=85, anchor="center"),
                TableColumn("due_date", "Due Date", width=95, anchor="center"),
                TableColumn("method", "Method", width=105, anchor="center"),
                TableColumn("assign_date", "Assign Date", width=95, anchor="center"),
                TableColumn("paid_date", "Paid Date", width=95, anchor="center"),
                TableColumn("notes", "Notes", width=150, anchor="w"),
            ),
            height=17,
            horizontal_scroll=True,
        )
        self.fees_table.pack(fill="both", expand=True)

    def refresh_fees_list(self) -> None:
        """Reload member fees matching the active filter chip."""
        status_filter = self.filter_chips.get_selected()
        fees = self.fee_repo.get_all_fees(status_filter=status_filter)
        rows = [
            (
                f.fee_id,
                f.member_name,
                f.fee_name,
                format_pkr(f.total_amount),
                format_pkr(f.paid_amount),
                format_pkr(f.pending_amount),
                f.display_status(),
                format_display_date(f.due_date),
                f.last_payment_method,
                format_display_date(f.created_date),
                format_display_date(f.last_payment_date),
                f.notes,
            )
            for f in fees
        ]
        self.fees_table.set_rows(rows, tag_fn=lambda r, i: status_row_tag(str(r[6]), i))

    def export_fees(self) -> None:
        """Export all fees to an Excel workbook."""
        self.session.require(Permission.EXPORT_REPORTS)
        run_excel_export(
            self.fee_repo.export_all_fees_excel,
            initial_filename="member_fees.xlsx",
            parent=self,
            on_success=lambda filename: self.session.audit(
                "report.export", details=f"All member fees: {filename}"
            ),
        )
