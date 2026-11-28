"""Add / edit member dialog: full profile, plus an optional first plan for new members."""

from datetime import date
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.utils import currency_code, format_display_date, format_pkr, iso_to_ddmmyyyy, parse_discount
from src.common.widgets import (
    AppButton,
    AppDateField,
    AppDropdown,
    AppModalDialog,
    AppTextField,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.memberships.membership_service import MembershipService
from src.features.plans.plan_repository import Plan
from .member_model import GENDERS, Member
from .member_repository import MemberRepository
from .member_validation import ProfileError, validate_profile

NO_GENDER = "Not specified"
NO_PLAN = "No plan for now"


class MemberFormDialog(AppModalDialog):
    """Create a member (optionally with a first plan) or edit an existing member's profile."""

    def __init__(
        self,
        parent: tk.Misc,
        member_repo: MemberRepository,
        memberships: MembershipService,
        session: Session,
        member: Optional[Member] = None,
        on_saved: Optional[Callable[[int], None]] = None,
    ) -> None:
        title = f"Edit Member — {member.name} (#{member.member_id})" if member else "New Member"
        super().__init__(parent, title=title, resizable=False)
        self.minsize(720, 0)
        self.member_repo = member_repo
        self.memberships = memberships
        self.session = session
        self.member = member
        self.on_saved = on_saved
        self.saved_member_id: Optional[int] = None
        self._plans: dict[str, Plan] = {}
        self._build_ui()
        if member:
            self._load(member)
        self.show_modal()
        self.name_field.focus()

    # ----- layout --------------------------------------------------------------------

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        form = ttk.Frame(self.body)
        form.pack(fill="x")

        def field(row: int, col: int, widget, colspan: int = 1) -> None:
            widget.grid(row=row, column=col, columnspan=colspan, sticky="ew",
                        padx=(0, s.md if col == 0 and colspan == 1 else 0), pady=(0, s.sm))

        self.name_field = AppTextField(form, label="Full Name *", placeholder="e.g. Ali Raza", width=12, surface=False)
        self.phone_field = AppTextField(form, label="Phone", placeholder="e.g. 0300-1234567", width=12, surface=False)
        self.gender_dropdown = AppDropdown(form, label="Gender", options=(NO_GENDER,) + GENDERS,
                                           initial_value=NO_GENDER, width=12, surface=False)
        self.dob_field = AppDateField(form, label="Date of Birth (DD-MM-YYYY)", width=10, surface=False)
        self.cnic_field = AppTextField(form, label="CNIC", placeholder="e.g. 35202-1234567-1", width=12, surface=False)
        self.email_field = AppTextField(form, label="Email", placeholder="e.g. ali@example.com", width=12, surface=False)
        self.emergency_field = AppTextField(form, label="Emergency Contact",
                                            placeholder="e.g. Father — 0300-7654321", width=12, surface=False)
        self.address_field = AppTextField(form, label="Address", placeholder="Optional", width=12, surface=False)
        self.notes_field = AppTextField(form, label="Notes", placeholder="e.g. medical conditions, goals",
                                        width=12, surface=False)
        field(0, 0, self.name_field)
        field(0, 1, self.phone_field)
        field(1, 0, self.gender_dropdown)
        field(1, 1, self.dob_field)
        field(2, 0, self.cnic_field)
        field(2, 1, self.email_field)
        field(3, 0, self.emergency_field)
        field(3, 1, self.address_field)
        field(4, 0, self.notes_field, colspan=2)
        form.columnconfigure(0, weight=1, uniform="member_form")
        form.columnconfigure(1, weight=1, uniform="member_form")

        self._fields = {
            "name": self.name_field,
            "phone": self.phone_field,
            "gender": self.gender_dropdown,
            "date_of_birth": self.dob_field,
            "cnic": self.cnic_field,
            "email": self.email_field,
            "emergency_contact": self.emergency_field,
            "address": self.address_field,
            "notes": self.notes_field,
        }

        self.plan_dropdown: Optional[AppDropdown] = None
        if not self.member and self.session.can(Permission.MANAGE_MEMBERSHIPS):
            self._build_plan_section()

        self.error_var = tk.StringVar(value="")
        ttk.Label(self.body, textvariable=self.error_var, style="PageError.TLabel", wraplength=640).pack(
            anchor="w", pady=(s.xs, s.sm)
        )
        actions = ttk.Frame(self.body)
        actions.pack(fill="x")
        AppButton(actions, text="Save Member", variant="primary", command=self.save).pack(side="right")
        AppButton(actions, text="Cancel", variant="secondary", command=self.destroy).pack(
            side="right", padx=(0, s.sm)
        )

    def _build_plan_section(self) -> None:
        s = AppTheme.spacing
        ttk.Separator(self.body, orient="horizontal").pack(fill="x", pady=(s.sm, s.md))
        ttk.Label(self.body, text="Membership Plan", style="PageSection.TLabel").pack(anchor="w", pady=(0, s.sm))

        plans = self.memberships.plans.get_all(active_only=True)
        self._plans = {p.option_label: p for p in plans}
        row = ttk.Frame(self.body)
        row.pack(fill="x")
        self.plan_dropdown = AppDropdown(
            row, label="Plan", options=(NO_PLAN,) + tuple(self._plans), initial_value=NO_PLAN,
            width=16, surface=False, on_select=lambda _v: self._update_summary(),
        )
        self.start_field = AppDateField(row, label="Start Date", width=10, surface=False)
        self.start_field.set(self.memberships.clock().strftime("%d-%m-%Y"))
        self.discount_field = AppTextField(row, label=f"Discount ({currency_code()} or %)", placeholder="e.g. 500 or 10%", width=8, surface=False)
        self.discount_field.entry.bind("<KeyRelease>", lambda _e: self._update_summary(), add="+")
        self.start_field.entry.bind("<KeyRelease>", lambda _e: self._update_summary(), add="+")
        for col, widget in enumerate((self.plan_dropdown, self.start_field, self.discount_field)):
            widget.grid(row=0, column=col, sticky="ew", padx=(0, s.md if col < 2 else 0))
        row.columnconfigure(0, weight=2)
        row.columnconfigure(1, weight=1)
        row.columnconfigure(2, weight=1)

        self.summary_var = tk.StringVar(value="")
        ttk.Label(self.body, textvariable=self.summary_var, style="Muted.TLabel", wraplength=640).pack(
            anchor="w", pady=(s.sm, 0)
        )
        if not plans:
            self.summary_var.set("No plans exist yet. An Admin can add them on the Plans screen.")
        self._update_summary()

    def _selected_plan(self) -> Optional[Plan]:
        if not self.plan_dropdown:
            return None
        return self._plans.get(self.plan_dropdown.get())

    def _update_summary(self) -> None:
        plan = self._selected_plan()
        if not plan:
            if self._plans:
                self.summary_var.set("The member will be saved without a plan. You can add one later.")
            return
        try:
            discount = parse_discount(self.discount_field.get(), plan.price)
        except ValueError:
            discount = 0.0
        start_iso = self.start_field.get_iso()
        period = ""
        if start_iso:
            end = plan.end_date_for(date.fromisoformat(start_iso))
            period = f"{format_display_date(start_iso)} → {format_display_date(end.isoformat())}. "
        total = max(0.0, plan.price - discount) + plan.admission_fee
        parts = f"plan {format_pkr(max(0.0, plan.price - discount))}"
        if plan.admission_fee:
            parts += f" + admission {format_pkr(plan.admission_fee)}"
        self.summary_var.set(f"{period}Fees to collect: {format_pkr(total)} ({parts}).")

    def _load(self, member: Member) -> None:
        self.name_field.set(member.name)
        self.phone_field.set(member.phone)
        self.gender_dropdown.set(member.gender or NO_GENDER)
        self.dob_field.set(iso_to_ddmmyyyy(member.date_of_birth))
        self.cnic_field.set(member.cnic)
        self.email_field.set(member.email)
        self.emergency_field.set(member.emergency_contact)
        self.address_field.set(member.address)
        self.notes_field.set(member.notes)

    # ----- save --------------------------------------------------------------------------

    def _fail(self, field_name: Optional[str], message: str) -> None:
        self.error_var.set(message)
        widget = self._fields.get(field_name or "")
        if widget is not None:
            widget.set_error(message)
            if hasattr(widget, "focus"):
                widget.focus()

    def save(self) -> Optional[int]:
        """Validate and save. Returns the member_id on success (the dialog closes)."""
        self.error_var.set("")
        for widget in self._fields.values():
            widget.clear_error()
        if self.dob_field.get().strip() and not self.dob_field.get_iso():
            self._fail("date_of_birth", "Date of birth must be DD-MM-YYYY.")
            return None
        gender = self.gender_dropdown.get()
        try:
            profile = validate_profile(
                name=self.name_field.get(),
                phone=self.phone_field.get(),
                gender="" if gender == NO_GENDER else gender,
                date_of_birth=self.dob_field.get_iso(),
                cnic=self.cnic_field.get(),
                email=self.email_field.get(),
                address=self.address_field.get(),
                emergency_contact=self.emergency_field.get(),
                notes=self.notes_field.get(),
                today=self.memberships.clock(),
            )
            if self.member:
                self.member_repo.update_profile(self.member.member_id, profile)
                member_id = self.member.member_id
                self.session.audit("member.update", "member", member_id, profile.name)
            else:
                member_id = self._create(profile)
        except ProfileError as exc:
            self._fail(exc.field, str(exc))
            return None
        except ValueError as exc:
            self._fail(None, str(exc))
            return None

        self.saved_member_id = member_id
        if self.on_saved:
            self.on_saved(member_id)
        self.destroy()
        return member_id

    def _create(self, profile) -> int:
        plan = self._selected_plan()
        start = None
        discount = 0.0
        if plan:
            start_iso = self.start_field.get_iso()
            if not start_iso:
                raise ValueError("Plan start date must be DD-MM-YYYY.")
            start = date.fromisoformat(start_iso)
            discount = parse_discount(self.discount_field.get(), plan.price)
        member_id, result = self.memberships.create_member_with_plan(
            profile, plan.plan_id if plan else None, start=start, discount=discount
        )
        self.session.audit("member.create", "member", member_id, profile.name)
        if plan and result:
            self.session.audit(
                "membership.create", "member", member_id,
                f"{plan.name} {format_display_date(result.start_date)} → {format_display_date(result.end_date)}",
            )
        return member_id
