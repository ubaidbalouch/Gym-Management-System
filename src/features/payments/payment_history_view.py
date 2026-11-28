"""Payment history view listing every individual payment transaction."""

from tkinter import ttk

from src.common.theme import AppTheme
from src.common.utils import format_display_date, format_pkr
from src.common.widgets import AppButton, AppCard, AppChipGroup, AppTable, TableColumn
from .payment_repository import PaymentRepository


class PaymentHistoryView(ttk.Frame):
    """Shows all payments received, newest first, with a payment-method filter."""

    def __init__(self, parent, payment_repo: PaymentRepository) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.payment_repo = payment_repo
        self._build_ui()
        self.refresh_history()

    def _build_ui(self) -> None:
        s = AppTheme.spacing

        card = AppCard(
            self,
            title="Payment Transactions",
            subtitle="Every payment received, newest first",
        )
        card.pack(fill="both", expand=True)

        filter_bar = ttk.Frame(card.content, style="Surface.TFrame")
        filter_bar.pack(fill="x", pady=(0, s.md))

        options = (("All", "All"),) + tuple((m, m) for m in PaymentRepository.PAYMENT_METHODS)
        self.filter_chips = AppChipGroup(
            filter_bar,
            options=options,
            initial_key="All",
            on_change=lambda _k: self.refresh_history(),
            surface=True,
        )
        self.filter_chips.pack(side="left")

        AppButton(
            filter_bar, text="Refresh", variant="outline", pill=True, command=self.refresh_history
        ).pack(side="right")

        self.total_label = ttk.Label(card.content, text="", style="Muted.TLabel")
        self.total_label.pack(anchor="w", pady=(0, s.sm))

        self.history_table = AppTable(
            card.content,
            columns=(
                TableColumn("payment_id", "Payment ID", width=85, anchor="center", stretch=False),
                TableColumn("date", "Date", width=100, anchor="center"),
                TableColumn("member_name", "Member", width=150, anchor="w"),
                TableColumn("member_id", "Member ID", width=80, anchor="center", stretch=False),
                TableColumn("fee_id", "Fee ID", width=65, anchor="center", stretch=False),
                TableColumn("fee_type", "Fee Type", width=130, anchor="w"),
                TableColumn("amount", "Amount", width=115, anchor="e"),
                TableColumn("method", "Method", width=110, anchor="center"),
                TableColumn("notes", "Notes", width=160, anchor="w"),
            ),
            height=16,
            horizontal_scroll=True,
        )
        self.history_table.pack(fill="both", expand=True)

    def refresh_history(self) -> None:
        """Reload payments matching the active method chip."""
        payments = self.payment_repo.get_payments(method_filter=self.filter_chips.get_selected())
        rows = [
            (
                p.payment_id,
                format_display_date(p.payment_date),
                p.member_name,
                p.member_id,
                p.fee_id,
                p.fee_name,
                format_pkr(p.amount),
                p.payment_method,
                p.notes,
            )
            for p in payments
        ]
        self.history_table.set_rows(rows)
        total = sum(p.amount for p in payments)
        self.total_label.configure(
            text=f"{len(payments)} payment(s) · Total received: {format_pkr(total)}"
        )
