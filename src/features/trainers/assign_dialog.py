"""Dialog to sell personal training: trainer, start date, months and monthly fee."""

from datetime import date
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.utils import currency_code, format_pkr, parse_positive_amount
from src.common.widgets import AppButton, AppDateField, AppDropdown, AppModalDialog, AppTextField
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.members.member_model import Member
from .trainer_service import Assignment, TrainerService

MONTH_OPTIONS = ("1", "2", "3", "6", "12")


class AssignTrainerDialog(AppModalDialog):
    def __init__(self, parent: tk.Misc, member: Member, trainers: TrainerService, session: Session,
                 on_saved: Optional[Callable[[Assignment], None]] = None) -> None:
        super().__init__(parent, title=f"Personal Training — {member.name}", resizable=False)
        session.require(Permission.ASSIGN_TRAINERS)
        self.minsize(520, 0)
        self.member, self.trainers, self.session, self.on_saved = member, trainers, session, on_saved
        s = AppTheme.spacing
        self._options = {t.option_label: t.trainer_id for t in trainers.get_all(active_only=True)}
        form = ttk.Frame(self.body)
        form.pack(fill="x")
        self.trainer_dropdown = AppDropdown(form, label="Trainer *", options=tuple(self._options),
                                            initial_value=next(iter(self._options), ""), width=14, surface=False,
                                            on_select=lambda _v: self._update())
        self.trainer_dropdown.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, s.sm))
        self.start_field = AppDateField(form, label="Start Date", width=9, surface=False)
        self.start_field.set(trainers.clock().strftime("%d-%m-%Y"))
        self.start_field.grid(row=1, column=0, sticky="ew", padx=(0, s.md), pady=(0, s.sm))
        self.months_dropdown = AppDropdown(form, label="Months", options=MONTH_OPTIONS, initial_value="1", width=4,
                                           surface=False, on_select=lambda _v: self._update())
        self.months_dropdown.grid(row=1, column=1, sticky="ew", pady=(0, s.sm))
        self.fee_field = AppTextField(form, label=f"Monthly Fee ({currency_code()}) *", placeholder="e.g. 5000", width=8,
                                      surface=False, on_submit=self.save)
        self.fee_field.grid(row=2, column=0, sticky="ew", padx=(0, s.md))
        self.fee_field.entry.bind("<KeyRelease>", lambda _e: self._update(), add="+")
        form.columnconfigure(0, weight=1, uniform="pt")
        form.columnconfigure(1, weight=1, uniform="pt")
        self.summary = tk.StringVar(value="")
        ttk.Label(self.body, textvariable=self.summary, style="Muted.TLabel").pack(anchor="w", pady=(s.sm, 0))
        self.error_var = tk.StringVar(value="" if self._options else "No active trainers. An Admin can add them on the Trainers screen.")
        ttk.Label(self.body, textvariable=self.error_var, style="PageError.TLabel", wraplength=480).pack(
            anchor="w", pady=(s.xs, s.sm))
        actions = ttk.Frame(self.body)
        actions.pack(fill="x")
        AppButton(actions, text="Assign Trainer", variant="primary", command=self.save).pack(side="right")
        AppButton(actions, text="Cancel", variant="secondary", command=self.destroy).pack(side="right", padx=(0, s.sm))
        self.show_modal()

    def _update(self) -> None:
        try:
            fee = parse_positive_amount(self.fee_field.get(), "Monthly fee")
        except ValueError:
            self.summary.set("")
            return
        months = int(self.months_dropdown.get() or 1)
        self.summary.set(f"A Personal Training fee of {format_pkr(fee * months)} will be added "
                         f"({months} × {format_pkr(fee)}), due on the start date.")

    def save(self) -> Optional[Assignment]:
        self.error_var.set("")
        trainer_id = self._options.get(self.trainer_dropdown.get())
        if trainer_id is None:
            self.error_var.set("Choose a trainer.")
            return None
        start_iso = self.start_field.get_iso()
        if not start_iso:
            self.error_var.set("Start date must be DD-MM-YYYY.")
            return None
        try:
            fee = parse_positive_amount(self.fee_field.get(), "Monthly fee")
            assignment = self.trainers.assign(self.member.member_id, trainer_id, int(self.months_dropdown.get()),
                                              fee, start=date.fromisoformat(start_iso))
        except ValueError as exc:
            self.error_var.set(str(exc))
            return None
        self.session.audit("pt.assign", "member", self.member.member_id,
                           f"{assignment.trainer_name}: {assignment.period_label}, {format_pkr(fee)}/month")
        if self.on_saved:
            self.on_saved(assignment)
        self.destroy()
        return assignment
