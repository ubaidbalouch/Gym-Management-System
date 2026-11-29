"""Dialog to add a plan to an existing member or renew their current plan."""

from datetime import date
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.utils import currency_code, format_display_date, format_pkr, parse_discount
from src.common.widgets import AppButton, AppDateField, AppDropdown, AppModalDialog, AppTextField
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.members.member_model import Member
from src.features.plans.plan_repository import Plan
from .membership_service import MembershipService, SubscriptionResult


class SubscribeDialog(AppModalDialog):
    """Pick a plan, start date and discount. The start defaults to the day after the current plan."""

    def __init__(
        self,
        parent: tk.Misc,
        member: Member,
        memberships: MembershipService,
        session: Session,
        on_saved: Optional[Callable[[SubscriptionResult], None]] = None,
    ) -> None:
        super().__init__(parent, title=f"Add / Renew Plan — {member.name}", resizable=False)
        session.require(Permission.MANAGE_MEMBERSHIPS)
        self.member = member
        self.memberships = memberships
        self.session = session
        self.on_saved = on_saved
        self.result: Optional[SubscriptionResult] = None
        s = AppTheme.spacing

        plans = memberships.plans.get_all(active_only=True)
        self._plans = {p.option_label: p for p in plans}
        current = memberships.current_membership(member.member_id)
        default = next((label for label, p in self._plans.items() if current and p.plan_id == current.plan_id),
                       next(iter(self._plans), ""))
        self.next_start = memberships.next_start_date(member.member_id)

        intro = (
            f"Current plan: {current.plan_name}, {current.period_label} ({current.display_status(memberships.clock())})."
            if current else "This member has no plan yet."
        )
        ttk.Label(self.body, text=intro, style="Muted.TLabel", wraplength=520).pack(anchor="w", pady=(0, s.md))

        form = ttk.Frame(self.body)
        form.pack(fill="x")
        self.plan_dropdown = AppDropdown(form, label="Plan *", options=tuple(self._plans), initial_value=default,
                                         width=16, surface=False, on_select=lambda _v: self._update_summary())
        self.plan_dropdown.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, s.sm))
        self.start_field = AppDateField(form, label="Start Date (DD-MM-YYYY)", width=10, surface=False)
        self.start_field.set(self.next_start.strftime("%d-%m-%Y"))
        self.start_field.grid(row=1, column=0, sticky="ew", padx=(0, s.md))
        self.discount_field = AppTextField(form, label=f"Discount ({currency_code()} or %)", placeholder="e.g. 500 or 10%", width=8, surface=False)
        self.discount_field.grid(row=1, column=1, sticky="ew")
        form.columnconfigure(0, weight=1, uniform="sub")
        form.columnconfigure(1, weight=1, uniform="sub")
        for entry in (self.start_field.entry, self.discount_field.entry):
            entry.bind("<KeyRelease>", lambda _e: self._update_summary(), add="+")

        self.summary_var = tk.StringVar(value="")
        ttk.Label(self.body, textvariable=self.summary_var, style="Muted.TLabel", wraplength=520).pack(
            anchor="w", pady=(s.md, 0)
        )
        self.error_var = tk.StringVar(value="")
        ttk.Label(self.body, textvariable=self.error_var, style="PageError.TLabel", wraplength=520).pack(
            anchor="w", pady=(s.xs, s.sm)
        )
        actions = ttk.Frame(self.body)
        actions.pack(fill="x")
        AppButton(actions, text="Save Plan", variant="primary", command=self.save).pack(side="right")
        AppButton(actions, text="Cancel", variant="secondary", command=self.destroy).pack(
            side="right", padx=(0, s.sm)
        )
        if not plans:
            self.error_var.set("No active plans. An Admin can add plans on the Plans screen.")
        self._update_summary()
        self.show_modal()

    def _plan(self) -> Optional[Plan]:
        return self._plans.get(self.plan_dropdown.get())

    def _discount(self) -> float:
        plan = self._plan()
        return parse_discount(self.discount_field.get(), plan.price if plan else 0.0)

    def _update_summary(self) -> None:
        plan = self._plan()
        start_iso = self.start_field.get_iso()
        if not plan or not start_iso:
            self.summary_var.set("")
            return
        try:
            discount = self._discount()
        except ValueError:
            discount = 0.0
        end = plan.end_date_for(date.fromisoformat(start_iso))
        self.summary_var.set(
            f"{format_display_date(start_iso)} → {format_display_date(end.isoformat())} · "
            f"Fee: {format_pkr(max(0.0, plan.price - discount))}"
        )

    def save(self) -> Optional[SubscriptionResult]:
        self.error_var.set("")
        plan = self._plan()
        if not plan:
            self.error_var.set("Choose a plan.")
            return None
        start_iso = self.start_field.get_iso()
        if not start_iso:
            self.error_var.set("Start date must be DD-MM-YYYY.")
            return None
        try:
            result = self.memberships.subscribe(
                self.member.member_id, plan.plan_id, start=date.fromisoformat(start_iso),
                discount=self._discount(),
            )
        except ValueError as exc:
            self.error_var.set(str(exc))
            return None
        self.session.audit(
            "membership.create", "member", self.member.member_id,
            f"{plan.name} {format_display_date(result.start_date)} → {format_display_date(result.end_date)}",
        )
        self.result = result
        if self.on_saved:
            self.on_saved(result)
        self.destroy()
        return result
