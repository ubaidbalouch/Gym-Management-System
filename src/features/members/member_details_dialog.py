"""Member details: profile, membership status & actions, membership history and fees."""

from datetime import date
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.utils import format_display_date, format_pkr, parse_iso_date
from src.common.widgets import (
    AppButton,
    AppCard,
    AppChipGroup,
    AppModalDialog,
    AppTable,
    StatusChip,
    TableColumn,
    ask_confirm,
    run_excel_export,
    show_error,
    show_info,
    status_row_tag,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.fees.fee_repository import FeeRepository
from src.features.fees.fee_service import summarize_fees
from src.features.members.member_model import Member
from src.features.attendance.attendance_service import AttendanceService
from src.features.classes.class_service import ClassService
from src.features.trainers.assign_dialog import AssignTrainerDialog
from src.features.trainers.trainer_service import TrainerService
from src.features.memberships.membership_service import Membership, MembershipService
from src.features.memberships.subscribe_dialog import SubscribeDialog
from .member_form_dialog import MemberFormDialog
from .member_repository import MemberRepository


def _age(dob_iso: Optional[str], today: date) -> str:
    dob = parse_iso_date(dob_iso)
    if not dob:
        return "—"
    years = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    return f"{format_display_date(dob_iso)} ({years} yrs)"


class MemberDetailsDialog(AppModalDialog):
    """Everything about one member, with membership actions."""

    def __init__(
        self,
        parent: tk.Misc,
        member: Member,
        fee_repo: FeeRepository,
        session: Session,
        member_repo: MemberRepository,
        memberships: MembershipService,
        on_changed: Optional[Callable[[], None]] = None,
        attendance: Optional[AttendanceService] = None,
        trainers: Optional[TrainerService] = None,
        classes: Optional[ClassService] = None,
    ) -> None:
        super().__init__(parent, title=f"Member — {member.name} (#{member.member_id})", width=1000, height=700)
        self.member = member
        self.fee_repo = fee_repo
        self.session = session
        self.member_repo = member_repo
        self.memberships = memberships
        self.on_changed = on_changed
        self.attendance = attendance
        self.trainers = trainers
        self.classes = classes
        self._current: Optional[Membership] = None
        self._build_ui()
        self.reload()
        self.show_modal()

    # ----- layout --------------------------------------------------------------------

    def _build_ui(self) -> None:
        s = AppTheme.spacing

        actions = ttk.Frame(self.body)
        actions.pack(side="bottom", fill="x", pady=(s.sm, 0))
        AppButton(actions, text="Close", variant="secondary", command=self.destroy).pack(side="right")
        AppButton(actions, text="Edit Profile", variant="outline", command=self._edit_profile).pack(side="left")
        if self.session.can(Permission.EXPORT_REPORTS):
            AppButton(actions, text="Download Fees (Excel)", variant="outline", command=self._export_excel).pack(
                side="right", padx=(0, s.sm)
            )

        # Profile
        self.profile_card = AppCard(self.body, title=self.member.name)
        self.profile_card.pack(fill="x", pady=(0, s.md))
        self.info_grid = ttk.Frame(self.profile_card.content, style="Surface.TFrame")
        self.info_grid.pack(fill="x")

        # Membership and Fees share the remaining space; a switch shows one at a time.
        self.section_switch = AppChipGroup(
            self.body,
            options=(("membership", "Membership"), ("fees", "Fees & Payments"))
            + ((("visits", "Visits"),) if self.attendance else ())
            + ((("training", "Training & Classes"),) if self.trainers else ()),
            initial_key="membership",
            on_change=self.show_section,
            surface=False,
        )
        self.section_switch.pack(anchor="w", pady=(0, s.sm))
        stack = ttk.Frame(self.body)
        stack.pack(fill="both", expand=True)
        stack.rowconfigure(0, weight=1)
        stack.columnconfigure(0, weight=1)

        # Membership
        membership_card = AppCard(stack, title="Membership")
        membership_card.grid(row=0, column=0, sticky="nsew")
        self._sections = {"membership": membership_card}
        status_row = ttk.Frame(membership_card.content, style="Surface.TFrame")
        status_row.pack(fill="x", pady=(0, s.sm))
        self.membership_chip = StatusChip(status_row, "No Plan")
        self.membership_chip.pack(side="left", padx=(0, s.sm))
        self.membership_text = ttk.Label(status_row, text="", style="Surface.TLabel")
        self.membership_text.pack(side="left")

        buttons = ttk.Frame(membership_card.content, style="Surface.TFrame")
        buttons.pack(side="bottom", fill="x", pady=(s.sm, 0))
        self.freeze_button: Optional[AppButton] = None
        self.cancel_button: Optional[AppButton] = None
        if self.session.can(Permission.MANAGE_MEMBERSHIPS):
            AppButton(buttons, text="Add / Renew Plan", variant="primary", pill=True,
                      command=self._subscribe).pack(side="left", padx=(0, s.sm))
            self.freeze_button = AppButton(buttons, text="Freeze", variant="outline", pill=True,
                                           command=self._toggle_freeze)
            self.freeze_button.pack(side="left", padx=(0, s.sm))
        if self.session.can(Permission.CANCEL_MEMBERSHIPS):
            self.cancel_button = AppButton(buttons, text="Cancel Selected", variant="danger", pill=True,
                                           command=self._cancel_selected)
            self.cancel_button.pack(side="left")

        self.membership_table = AppTable(
            membership_card.content,
            columns=(
                TableColumn("id", "ID", width=50, anchor="center", stretch=False),
                TableColumn("plan", "Plan", width=130),
                TableColumn("period", "Period", width=215, anchor="center"),
                TableColumn("price", "Price", width=110, anchor="e"),
                TableColumn("discount", "Discount", width=100, anchor="e"),
                TableColumn("status", "Status", width=90, anchor="center"),
                TableColumn("frozen", "Frozen", width=70, anchor="center"),
                TableColumn("notes", "Notes", width=180),
            ),
            height=6,
            horizontal_scroll=True,
        )
        self.membership_table.pack(fill="both", expand=True)

        # Fees
        fees_card = AppCard(stack, title="Fees & Payments")
        fees_card.grid(row=0, column=0, sticky="nsew")
        self._sections["fees"] = fees_card
        fee_status_row = ttk.Frame(fees_card.content, style="Surface.TFrame")
        fee_status_row.pack(fill="x", pady=(0, s.sm))
        ttk.Label(fee_status_row, text="Account:", style="FieldLabel.TLabel").pack(side="left", padx=(0, s.sm))
        self.overall_chip = StatusChip(fee_status_row, "No Fees")
        self.overall_chip.pack(side="left", padx=(0, s.sm))
        self.balance_label = ttk.Label(fee_status_row, text="", style="Surface.TLabel")
        self.balance_label.pack(side="left")

        self.fees_table = AppTable(
            fees_card.content,
            columns=(
                TableColumn("fee_id", "Fee ID", width=60, anchor="center", stretch=False),
                TableColumn("type", "Type", width=130),
                TableColumn("total", "Total", width=120, anchor="e"),
                TableColumn("paid", "Paid", width=120, anchor="e"),
                TableColumn("pending", "Balance", width=120, anchor="e"),
                TableColumn("status", "Status", width=80, anchor="center"),
                TableColumn("due", "Due Date", width=95, anchor="center"),
                TableColumn("notes", "Notes", width=220),
            ),
            height=6,
            horizontal_scroll=True,
        )
        self.fees_table.pack(fill="both", expand=True)
        self.visits_table: Optional[AppTable] = None
        if self.attendance:
            visits_card = AppCard(stack, title="Visits")
            visits_card.grid(row=0, column=0, sticky="nsew")
            self._sections["visits"] = visits_card
            self.visits_summary = ttk.Label(visits_card.content, text="", style="Surface.TLabel")
            self.visits_summary.pack(anchor="w", pady=(0, s.sm))
            self.visits_table = AppTable(
                visits_card.content,
                columns=(
                    TableColumn("date", "Date", width=100, anchor="center"),
                    TableColumn("in", "In", width=70, anchor="center"),
                    TableColumn("out", "Out", width=70, anchor="center"),
                    TableColumn("duration", "Time", width=80, anchor="center"),
                    TableColumn("by", "Recorded By", width=110),
                    TableColumn("override", "Override Reason", width=260),
                ),
                height=6,
            )
            self.visits_table.pack(fill="both", expand=True)
        self.pt_table: Optional[AppTable] = None
        if self.trainers:
            training_card = AppCard(stack, title="Personal Training & Classes")
            training_card.grid(row=0, column=0, sticky="nsew")
            self._sections["training"] = training_card
            self.classes_label = ttk.Label(training_card.content, text="", style="Surface.TLabel", wraplength=900)
            self.classes_label.pack(anchor="w", pady=(0, s.sm))
            pt_actions = ttk.Frame(training_card.content, style="Surface.TFrame")
            pt_actions.pack(side="bottom", fill="x", pady=(s.sm, 0))
            if self.session.can(Permission.ASSIGN_TRAINERS):
                AppButton(pt_actions, text="Assign Personal Trainer", variant="primary", pill=True,
                          command=self._assign_trainer).pack(side="left", padx=(0, s.sm))
                AppButton(pt_actions, text="End Selected", variant="outline", pill=True,
                          command=self._end_assignment).pack(side="left")
            self.pt_table = AppTable(
                training_card.content,
                columns=(
                    TableColumn("id", "ID", width=50, anchor="center", stretch=False),
                    TableColumn("trainer", "Trainer", width=160),
                    TableColumn("period", "Period", width=210, anchor="center"),
                    TableColumn("fee", "Monthly Fee", width=120, anchor="e"),
                    TableColumn("status", "Status", width=100, anchor="center"),
                ),
                height=5,
            )
            self.pt_table.pack(fill="both", expand=True)
        self.show_section("membership")

    def show_section(self, key: str) -> None:
        """Show the Membership or Fees & Payments section."""
        # AppCard is a Canvas, where tkraise() raises canvas items; use the widget-level raise.
        tk.Misc.tkraise(self._sections[key])
        if self.section_switch.get_selected() != key:
            self.section_switch.select(key, notify=False)

    # ----- data ----------------------------------------------------------------------------

    def reload(self) -> None:
        member = self.member_repo.get_by_id(self.member.member_id)
        if member:
            self.member = member
        self._load_profile()
        self._load_memberships()
        self._load_fees()
        self._load_visits()
        self._load_training()

    def _load_training(self) -> None:
        if not self.trainers or self.pt_table is None:
            return
        today = self.memberships.clock()
        assignments = self.trainers.member_assignments(self.member.member_id)
        self.pt_table.set_rows([
            (a.assignment_id, a.trainer_name, a.period_label, format_pkr(a.monthly_fee), a.display_status(today))
            for a in assignments
        ] or [("", "No personal training yet", "", "", "")])
        if self.classes:
            joined = self.classes.member_classes(self.member.member_id)
            text = ", ".join(f"{c.name} ({c.day_name[:3]} {c.start_time})" for c in joined) or "none"
            self.classes_label.configure(text=f"Classes: {text}")

    def _assign_trainer(self) -> None:
        AssignTrainerDialog(self, self.member, self.trainers, self.session, on_saved=lambda _a: self._changed())

    def _end_assignment(self, confirm: bool = True) -> None:
        self.session.require(Permission.ASSIGN_TRAINERS)
        values = self.pt_table.get_selected_values() if self.pt_table else None
        if not values or not values[0]:
            show_error("Selection Required", "Select a personal-training row.", parent=self)
            return
        if confirm and not ask_confirm(
            "End Personal Training", "End this personal training today? If nothing has been paid for it, "
            "its fee is removed.", parent=self,
        ):
            return
        try:
            ended, removed = self.trainers.end_assignment(int(values[0]))
        except ValueError as exc:
            show_error("Cannot End", str(exc), parent=self)
            return
        self.session.audit("pt.end", "member", self.member.member_id,
                           f"{ended.trainer_name}" + (" (unpaid fee removed)" if removed else ""))
        self._changed()

    def _load_visits(self) -> None:
        if not self.attendance or self.visits_table is None:
            return
        visits = self.attendance.member_history(self.member.member_id)
        last = format_display_date(visits[0].check_in_at) if visits else "never"
        self.visits_summary.configure(text=f"{len(visits)} visit(s) recorded · last visit: {last}")
        self.visits_table.set_rows([
            (format_display_date(v.check_in_at), v.time_in, v.time_out or "—", v.duration_label or "—",
             v.recorded_by_name, v.override_reason)
            for v in visits
        ])

    def _load_profile(self) -> None:
        s = AppTheme.spacing
        m = self.member
        today = self.memberships.clock()
        for child in self.info_grid.winfo_children():
            child.destroy()
        items = (
            ("Member ID", str(m.member_id)),
            ("Phone", m.phone or "—"),
            ("Gender", m.gender or "—"),
            ("Date of Birth", _age(m.date_of_birth, today)),
            ("CNIC", m.cnic or "—"),
            ("Email", m.email or "—"),
            ("Emergency", m.emergency_contact or "—"),
            ("Registered", format_display_date(m.registration_date) or "—"),
            ("Address", m.address or "—"),
            ("Notes", m.notes or "—"),
        )
        for idx, (label, value) in enumerate(items):
            r, c = divmod(idx, 3)
            ttk.Label(self.info_grid, text=f"{label}:", style="FieldLabel.TLabel").grid(
                row=r, column=c * 2, sticky="w", padx=(0, s.xs), pady=1
            )
            ttk.Label(self.info_grid, text=value, style="Surface.TLabel", wraplength=200).grid(
                row=r, column=c * 2 + 1, sticky="w", padx=(0, s.xl), pady=1
            )
        self.profile_card.refit()

    def _load_memberships(self) -> None:
        today = self.memberships.clock()
        status = self.memberships.member_status(self.member.member_id)
        self._current = self.memberships.current_membership(self.member.member_id)
        self.membership_chip.set_status(status.status)
        if status.status == "No Plan":
            text = "No membership yet."
        elif status.status in ("Active", "Expiring", "Frozen", "Upcoming"):
            days = f" · {status.days_left} day(s) left" if status.days_left is not None else ""
            text = f"{status.plan_name} · until {format_display_date(status.end_date)}{days}"
        else:
            text = f"{status.plan_name} · ended {format_display_date(status.end_date)}"
        self.membership_text.configure(text=text)

        if self.freeze_button is not None:
            frozen = self._current is not None and self._current.status == "Frozen"
            self.freeze_button.configure(text="Unfreeze" if frozen else "Freeze")

        rows = [
            (
                m.membership_id,
                m.plan_name,
                m.period_label,
                format_pkr(m.price),
                format_pkr(m.discount) if m.discount else "—",
                m.display_status(today),
                m.frozen_days or "—",
                m.notes,
            )
            for m in self.memberships.get_member_memberships(self.member.member_id)
        ]
        self.membership_table.set_rows(rows, tag_fn=lambda r, i: status_row_tag(str(r[5]), i))

    def _load_fees(self) -> None:
        today = self.memberships.clock()
        fees = self.fee_repo.get_member_fees(self.member.member_id)
        summary = summarize_fees(fees)
        overdue = any(f.is_overdue(today) for f in fees)
        self.overall_chip.set_status("Overdue" if overdue else summary.status)
        self.balance_label.configure(
            text=f"Billed {format_pkr(summary.total)} · Paid {format_pkr(summary.paid)} · "
            f"Balance {format_pkr(summary.pending)}" if fees else ""
        )
        rows = [
            (
                f.fee_id,
                f.fee_name,
                format_pkr(f.total_amount),
                format_pkr(f.paid_amount),
                format_pkr(f.pending_amount),
                f.display_status(today),
                format_display_date(f.due_date),
                f.notes,
            )
            for f in fees
        ]
        self.fees_table.set_rows(rows, tag_fn=lambda r, i: status_row_tag(str(r[5]), i))

    def _changed(self) -> None:
        self.reload()
        if self.on_changed:
            self.on_changed()

    # ----- actions ---------------------------------------------------------------------------

    def _edit_profile(self) -> None:
        MemberFormDialog(self, self.member_repo, self.memberships, self.session, member=self.member,
                         on_saved=lambda _id: self._changed())

    def _subscribe(self) -> None:
        SubscribeDialog(self, self.member, self.memberships, self.session, on_saved=lambda _r: self._changed())

    def _toggle_freeze(self) -> None:
        self.session.require(Permission.MANAGE_MEMBERSHIPS)
        current = self._current
        if current is None or current.status not in ("Active", "Frozen"):
            show_error("Nothing to Freeze", "This member has no running membership.", parent=self)
            return
        try:
            if current.status == "Frozen":
                resumed, days = self.memberships.unfreeze(current.membership_id)
                self.session.audit("membership.unfreeze", "member", self.member.member_id,
                                   f"{resumed.plan_name}: +{days} day(s), now ends {format_display_date(resumed.end_date)}")
                show_info("Membership Resumed",
                          f"Extended by {days} day(s). Now ends {format_display_date(resumed.end_date)}.",
                          parent=self)
            else:
                if not ask_confirm("Freeze Membership",
                                   f"Freeze {current.plan_name} from today? Days stop counting until you unfreeze.",
                                   parent=self):
                    return
                self.memberships.freeze(current.membership_id)
                self.session.audit("membership.freeze", "member", self.member.member_id, current.plan_name)
        except ValueError as exc:
            show_error("Cannot Change Membership", str(exc), parent=self)
            return
        self._changed()

    def _cancel_selected(self) -> None:
        self.session.require(Permission.CANCEL_MEMBERSHIPS)
        values = self.membership_table.get_selected_values()
        if not values:
            show_error("Selection Required", "Select a membership row to cancel.", parent=self)
            return
        membership = self.memberships.get_by_id(int(values[0]))
        if not membership:
            return
        if not ask_confirm(
            "Cancel Membership",
            f"Cancel {membership.plan_name} ({membership.period_label})?\n\n"
            "If nothing has been paid for it, its fee is removed. Paid fees are kept.",
            icon="warning",
            parent=self,
        ):
            return
        try:
            _, removed_fee = self.memberships.cancel(membership.membership_id)
        except ValueError as exc:
            show_error("Cannot Cancel", str(exc), parent=self)
            return
        self.session.audit("membership.cancel", "member", self.member.member_id,
                           f"{membership.plan_name} {membership.period_label}"
                           + (" (unpaid fee removed)" if removed_fee else ""))
        self._changed()

    def _export_excel(self) -> None:
        self.session.require(Permission.EXPORT_REPORTS)
        member_id = self.member.member_id
        run_excel_export(
            lambda filename: self.fee_repo.export_member_fees_excel(member_id, filename),
            initial_filename=f"member_{member_id}_details.xlsx",
            parent=self,
            on_success=lambda filename: self.session.audit(
                "report.export", details=f"Member #{member_id} details: {filename}"
            ),
        )
