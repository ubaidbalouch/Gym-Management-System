"""Payment history: every payment with its receipt; open/print receipts; Admin void/refund."""

from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.utils import format_display_date, format_pkr
from src.common.widgets import (
    AppButton,
    AppCard,
    AppChipGroup,
    AppDropdown,
    AppTable,
    TableColumn,
    ask_confirm,
    ask_text,
    show_error,
    show_warning,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from .payment_model import Payment
from .payment_repository import PaymentRepository
from .receipt_actions import show_receipt
from .receipt_service import ReceiptService


class PaymentHistoryView(ttk.Frame):
    """All payments received, newest first, filterable by method and status."""

    def __init__(
        self,
        parent,
        payment_repo: PaymentRepository,
        session: Session,
        receipts: Optional[ReceiptService] = None,
        on_data_changed: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.payment_repo = payment_repo
        self.session = session
        self.receipts = receipts or ReceiptService(payment_repo)
        self.on_data_changed = on_data_changed
        self._build_ui()
        self.refresh_history()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        card = AppCard(self, title="Payment Transactions",
                       subtitle="Every payment received, newest first. Voided and refunded payments stay listed.")
        card.pack(fill="both", expand=True)

        filter_bar = ttk.Frame(card.content, style="Surface.TFrame")
        filter_bar.pack(fill="x", pady=(0, s.sm))
        AppButton(filter_bar, text="Refresh", variant="outline", pill=True, command=self.refresh_history).pack(
            side="right"
        )
        self.status_dropdown = AppDropdown(filter_bar, options=PaymentRepository.STATUS_FILTERS, initial_value="All",
                                           width=8, on_select=lambda _v: self.refresh_history())
        self.status_dropdown.pack(side="right", padx=(0, s.sm))
        ttk.Label(filter_bar, text="Status", style="FieldLabel.TLabel").pack(side="right", padx=(0, s.xs))
        options = (("All", "All"),) + tuple((m, m) for m in self.payment_repo.payment_methods())
        self.filter_chips = AppChipGroup(filter_bar, options=options, initial_key="All",
                                         on_change=lambda _k: self.refresh_history(), surface=True)
        self.filter_chips.pack(side="left")

        self.total_label = ttk.Label(card.content, text="", style="SurfaceMuted.TLabel")
        self.total_label.pack(anchor="w", pady=(0, s.sm))

        actions = ttk.Frame(card.content, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x", pady=(s.sm, 0))
        AppButton(actions, text="Open Receipt", variant="primary", pill=True,
                  command=lambda: self.receipt_for_selected()).pack(side="left", padx=(0, s.sm))
        AppButton(actions, text="Print Receipt", variant="outline", pill=True,
                  command=lambda: self.receipt_for_selected(print_it=True)).pack(side="left", padx=(0, s.sm))
        self.void_button: Optional[AppButton] = None
        if self.session.can(Permission.VOID_PAYMENTS):
            AppButton(actions, text="Refund", variant="outline", pill=True,
                      command=lambda: self.void_selected(refund=True)).pack(side="right")
            self.void_button = AppButton(actions, text="Void", variant="danger", pill=True,
                                         command=lambda: self.void_selected(refund=False))
            self.void_button.pack(side="right", padx=(0, s.sm))

        self.history_table = AppTable(
            card.content,
            columns=(
                TableColumn("receipt", "Receipt", width=150, anchor="center", stretch=False),
                TableColumn("date", "Date", width=95, anchor="center"),
                TableColumn("member_name", "Member", width=140),
                TableColumn("fee_type", "Fee", width=120),
                TableColumn("amount", "Amount", width=110, anchor="e"),
                TableColumn("method", "Method", width=95, anchor="center"),
                TableColumn("status", "Status", width=80, anchor="center"),
                TableColumn("by", "By", width=80),
                TableColumn("notes", "Notes / Reason", width=180),
            ),
            height=14,
            horizontal_scroll=True,
            on_double_click=lambda _v: self.receipt_for_selected(),
        )
        self.history_table.pack(fill="both", expand=True)

    def refresh_history(self) -> None:
        payments = self.payment_repo.get_payments(
            method_filter=self.filter_chips.get_selected(), status_filter=self.status_dropdown.get()
        )
        rows = [
            (
                p.receipt_no,
                format_display_date(p.payment_date),
                p.member_name,
                p.fee_name,
                format_pkr(p.amount),
                p.payment_method,
                p.status,
                p.recorded_by_name,
                p.void_reason if not p.is_valid else p.notes,
            )
            for p in payments
        ]
        self.history_table.set_rows(
            rows, tag_fn=lambda r, i: "pending" if r[6] != "Valid" else ("even" if i % 2 == 0 else "odd")
        )
        valid = [p for p in payments if p.is_valid]
        self.total_label.configure(
            text=f"{len(payments)} payment(s) shown · Valid total received: {format_pkr(sum(p.amount for p in valid))}"
        )

    def _selected(self) -> Optional[Payment]:
        values = self.history_table.get_selected_values()
        if not values:
            show_warning("Selection Required", "Select a payment first.", parent=self)
            return None
        return self.payment_repo.get_by_receipt(str(values[0]))

    def receipt_for_selected(self, print_it: bool = False) -> Optional[str]:
        payment = self._selected()
        if not payment:
            return None
        return show_receipt(self, self.receipts, payment.payment_id, print_it=print_it)

    def void_selected(self, refund: bool = False, reason: Optional[str] = None) -> Optional[Payment]:
        """Admin: void (mistake) or refund (money returned) the selected payment."""
        self.session.require(Permission.VOID_PAYMENTS)
        payment = self._selected()
        if not payment:
            return None
        if not payment.is_valid:
            show_error("Not Allowed", f"This payment is already {payment.status.lower()}.", parent=self)
            return None
        verb = "Refund" if refund else "Void"
        if reason is None:
            if not ask_confirm(
                f"{verb} Payment",
                f"{verb} {payment.receipt_no} — {format_pkr(payment.amount)} from {payment.member_name}?\n\n"
                "The amount will be added back to the member's balance. The record and receipt number are kept.",
                icon="warning", parent=self,
            ):
                return None
            reason = ask_text(self, f"{verb} Payment", f"Why is this payment being {verb.lower()}ed?")
        if not reason:
            return None
        try:
            updated = self.payment_repo.void(payment.payment_id, reason, by=self.session.user.username, refund=refund)
        except ValueError as exc:
            show_error(f"Cannot {verb}", str(exc), parent=self)
            return None
        self.session.audit("payment.refund" if refund else "payment.void", "payment", payment.payment_id,
                           f"{payment.receipt_no} {format_pkr(payment.amount)}: {reason}")
        if self.on_data_changed:
            self.on_data_changed()
        else:
            self.refresh_history()
        return updated
