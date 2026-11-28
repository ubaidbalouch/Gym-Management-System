"""Admin screen listing the audit log: who did what, and when."""

from tkinter import ttk

from src.common.theme import AppTheme
from src.common.widgets import AppButton, AppCard, AppTable, AppTextField, TableColumn
from .user_repository import AuditRepository

# Friendly labels for logged action codes; unknown codes are shown as-is.
ACTION_LABELS = {
    "auth.setup_admin": "Created first admin",
    "auth.login": "Signed in",
    "auth.logout": "Signed out",
    "auth.login_failed": "Failed sign-in",
    "auth.login_blocked": "Blocked sign-in (deactivated)",
    "user.create": "Added staff account",
    "user.update": "Edited staff account",
    "user.activate": "Activated account",
    "user.deactivate": "Deactivated account",
    "user.reset_password": "Reset password",
    "user.change_password": "Changed own password",
    "member.create": "Added member",
    "member.update": "Edited member",
    "member.delete": "Deleted member",
    "member.clear_all": "Cleared all data",
    "fee.assign": "Assigned fee",
    "payment.record": "Recorded payment",
    "report.export": "Exported report",
    "membership.create": "Added / renewed plan",
    "membership.freeze": "Froze membership",
    "membership.unfreeze": "Unfroze membership",
    "membership.cancel": "Cancelled membership",
    "plan.create": "Added plan",
    "plan.update": "Edited plan",
    "plan.activate": "Activated plan",
    "plan.deactivate": "Deactivated plan",
    "attendance.override": "Check-in override",
    "payment.void": "Voided payment",
    "payment.refund": "Refunded payment",
    "fee.update": "Changed fee amount",
    "fee.delete": "Deleted unpaid fee",
    "trainer.create": "Added trainer",
    "trainer.update": "Edited trainer",
    "trainer.activate": "Activated trainer",
    "trainer.deactivate": "Deactivated trainer",
    "trainer.payout": "Paid trainer",
    "pt.assign": "Assigned personal trainer",
    "pt.end": "Ended personal training",
    "class.create": "Added class",
    "class.update": "Edited class",
    "class.activate": "Activated class",
    "class.deactivate": "Deactivated class",
    "class.enroll": "Enrolled in class",
    "class.unenroll": "Removed from class",
    "settings.update": "Changed settings",
    "settings.payment_methods": "Changed payment methods",
    "settings.fee_type_add": "Added fee type",
    "settings.fee_type_remove": "Removed fee type",
    "backup.create": "Made a backup",
    "backup.restore": "Restored a backup",
}


class ActivityLogView(ttk.Frame):
    """Shows the most recent audit entries with a text filter."""

    LIMIT = 500

    def __init__(self, parent, audit_repo: AuditRepository) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.audit_repo = audit_repo
        self._build_ui()
        self.refresh_log()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        card = AppCard(
            self,
            title="Activity Log",
            subtitle=f"The latest {self.LIMIT} recorded actions, newest first",
        )
        card.pack(fill="both", expand=True)

        bar = ttk.Frame(card.content, style="Surface.TFrame")
        bar.pack(fill="x", pady=(0, s.md))
        self.search_field = AppTextField(
            bar, placeholder="Filter by user, action or details…", width=40, on_submit=self.refresh_log
        )
        self.search_field.pack(side="left", fill="x", expand=True, padx=(0, s.sm))
        AppButton(bar, text="Filter", variant="primary", pill=True, command=self.refresh_log).pack(
            side="left", padx=(0, s.sm)
        )
        AppButton(bar, text="Clear", variant="outline", pill=True, command=self._clear_filter).pack(side="left")

        self.log_table = AppTable(
            card.content,
            columns=(
                TableColumn("time", "Date & Time", width=150, anchor="center", stretch=False),
                TableColumn("user", "User", width=120),
                TableColumn("action", "Action", width=200),
                TableColumn("record", "Record", width=110, anchor="center"),
                TableColumn("details", "Details", width=320),
            ),
            height=18,
            horizontal_scroll=True,
        )
        self.log_table.pack(fill="both", expand=True)

    def _clear_filter(self) -> None:
        self.search_field.clear()
        self.refresh_log()

    def refresh_log(self) -> None:
        entries = self.audit_repo.get_recent(limit=self.LIMIT, search=self.search_field.get())
        rows = [
            (
                e.created_at.replace("T", " "),
                e.username or "—",
                ACTION_LABELS.get(e.action, e.action),
                f"{e.entity} #{e.entity_id}" if e.entity_id is not None else e.entity,
                e.details,
            )
            for e in entries
        ]
        self.log_table.set_rows(
            rows,
            tag_fn=lambda r, i: "pending" if r[2] in ("Failed sign-in", "Deleted member", "Cleared all data",
                                                 "Cancelled membership",
                                                 "Voided payment", "Refunded payment", "Deleted unpaid fee")
            else ("even" if i % 2 == 0 else "odd"),
        )
