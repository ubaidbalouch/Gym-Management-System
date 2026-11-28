"""Build, open and print PDF receipts for payments."""

import logging
import os
import sys
from typing import Optional

from src.common.database.db_connection import app_data_dir
from src.common.gym_profile import GymProfile, current_profile
from src.common.utils import format_display_date, format_pkr
from src.common.utils.pdf_export import (
    MISSING_REPORTLAB,
    ReceiptDocument,
    ReceiptLine,
    build_receipt_pdf,
)
from .payment_repository import PaymentRepository, ReceiptContext

logger = logging.getLogger(__name__)


def receipt_document(ctx: ReceiptContext, profile: GymProfile) -> ReceiptDocument:
    p = ctx.payment
    contact = " · ".join(part for part in (profile.address, profile.phone) if part)
    details = [
        ReceiptLine("Fee", f"{p.fee_name} (Fee #{p.fee_id})"),
    ]
    if ctx.fee_notes:
        details.append(ReceiptLine("For", ctx.fee_notes))
    details += [
        ReceiptLine("Payment method", p.payment_method),
        ReceiptLine("Fee total", format_pkr(ctx.fee_total)),
        ReceiptLine("Paid so far", format_pkr(ctx.fee_paid)),
        ReceiptLine("Balance now", format_pkr(ctx.fee_balance), bold=True),
    ]
    if p.notes:
        details.append(ReceiptLine("Note", p.notes))
    if p.recorded_by_name:
        details.append(ReceiptLine("Received by", p.recorded_by_name))
    if not p.is_valid:
        details.append(ReceiptLine(f"{p.status} on", format_display_date(p.voided_at) + f" by {p.voided_by_name}"))
        details.append(ReceiptLine("Reason", p.void_reason))
    member_lines = [ReceiptLine("Member", f"{p.member_name} (ID #{p.member_id})", bold=True)]
    if ctx.member_phone:
        member_lines.append(ReceiptLine("Phone", ctx.member_phone))
    return ReceiptDocument(
        gym_name=profile.name,
        gym_contact=contact,
        receipt_no=p.receipt_no,
        date=format_display_date(p.payment_date),
        member_lines=member_lines,
        detail_lines=details,
        amount_label="Amount received",
        amount_value=format_pkr(p.amount),
        footer=profile.receipt_footer,
        watermark=None if p.is_valid else p.status.upper(),
    )


class ReceiptService:
    def __init__(
        self,
        payments: PaymentRepository,
        folder: Optional[str] = None,
        profile: Optional[GymProfile] = None,
    ) -> None:
        self.payments = payments
        self.folder = folder or os.path.join(app_data_dir(), "receipts")
        self._profile = profile  # fixed profile (tests); otherwise read from Settings each time

    def create(self, payment_id: int) -> str:
        """(Re)generate the receipt PDF and return its path. Raises RuntimeError if PDFs are unavailable."""
        ctx = self.payments.receipt_context(payment_id)
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, f"{ctx.payment.receipt_no}.pdf")
        try:
            build_receipt_pdf(receipt_document(ctx, self._profile or current_profile()), path)
        except ImportError as exc:
            raise RuntimeError(MISSING_REPORTLAB) from exc
        return path


def open_file(path: str, operation: str = "open") -> None:
    """Open (or print) a file with the system's default app. Raises OSError on failure."""
    if sys.platform == "win32":
        os.startfile(path, operation)  # noqa: S606 - user-requested action on our own file
    else:
        import subprocess

        if operation == "print":
            subprocess.run(["lp", path], check=True)
        else:
            subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", path], check=True)
