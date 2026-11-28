"""UI helpers for receipts: open/print a payment's PDF, and the 'payment recorded' dialog."""

import logging
import tkinter as tk
from tkinter import ttk
from typing import Optional

from src.common.theme import AppTheme
from src.common.utils import format_pkr
from src.common.widgets import AppButton, AppModalDialog, show_error
from .payment_model import Payment
from .receipt_service import ReceiptService, open_file

logger = logging.getLogger(__name__)


def show_receipt(parent: tk.Misc, receipts: ReceiptService, payment_id: int, print_it: bool = False) -> Optional[str]:
    """Generate the receipt and open (or print) it. Shows an error dialog on failure."""
    try:
        path = receipts.create(payment_id)
    except (RuntimeError, ValueError) as exc:
        show_error("Receipt", str(exc), parent=parent)
        return None
    try:
        open_file(path, "print" if print_it else "open")
    except OSError as exc:
        logger.warning("Could not %s receipt %s: %s", "print" if print_it else "open", path, exc)
        hint = (
            "Windows could not send it to a printer. Open the receipt and print from the PDF viewer instead."
            if print_it else "No PDF viewer is set up on this computer."
        )
        show_error("Receipt", f"The receipt was saved to:\n{path}\n\n{hint}", parent=parent)
    return path


class PaymentRecordedDialog(AppModalDialog):
    """Shown after a payment is saved: summary plus Open / Print receipt buttons."""

    def __init__(self, parent: tk.Misc, payment: Payment, new_status: str, receipts: ReceiptService) -> None:
        super().__init__(parent, title="Payment Recorded", resizable=False)
        self.payment = payment
        self.receipts = receipts
        s = AppTheme.spacing
        ttk.Label(self.body, text=f"✓ {format_pkr(payment.amount)} received", style="PageSection.TLabel").pack(
            anchor="w"
        )
        lines = (
            f"Receipt: {payment.receipt_no}",
            f"Member: {payment.member_name} (ID #{payment.member_id})",
            f"Fee #{payment.fee_id} ({payment.fee_name}) is now {new_status}.",
            f"Method: {payment.payment_method}",
        )
        ttk.Label(self.body, text="\n".join(lines), style="Muted.TLabel", justify="left").pack(
            anchor="w", pady=(s.sm, s.md)
        )
        actions = ttk.Frame(self.body)
        actions.pack(fill="x")
        AppButton(actions, text="Close", variant="secondary", command=self.destroy).pack(side="right")
        AppButton(actions, text="Print Receipt", variant="outline",
                  command=lambda: show_receipt(self, receipts, payment.payment_id, print_it=True)).pack(
            side="right", padx=(0, s.sm)
        )
        AppButton(actions, text="Open Receipt", variant="primary",
                  command=lambda: show_receipt(self, receipts, payment.payment_id)).pack(
            side="right", padx=(0, s.sm)
        )
        self.show_modal()
