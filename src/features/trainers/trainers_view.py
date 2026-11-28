"""Admin screen: trainer records, their clients and classes, and salary payouts."""

from tkinter import ttk
from typing import Optional

from src.common.theme import AppTheme
from src.common.utils import currency_code, format_display_date, format_pkr, iso_to_ddmmyyyy, parse_positive_amount
from src.common.widgets import (
    AppButton,
    AppCard,
    AppDateField,
    AppTable,
    AppTextField,
    TableColumn,
    ask_confirm,
    ask_text,
    show_error,
    show_info,
    show_warning,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from .trainer_service import Trainer, TrainerService, validate_trainer


class TrainersView(ttk.Frame):
    def __init__(self, parent, trainers: TrainerService, session: Session) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.trainers = trainers
        self.session = session
        self._editing: Optional[Trainer] = None
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        form = AppCard(self, title="Add / Edit Trainer")
        form.pack(fill="x", pady=(0, s.md))
        row = ttk.Frame(form.content, style="Surface.TFrame")
        row.pack(fill="x", pady=(0, s.md))
        self.name_field = AppTextField(row, label="Name *", placeholder="e.g. Sara Khan", width=12)
        self.phone_field = AppTextField(row, label="Phone", placeholder="e.g. 0300-1234567", width=10)
        self.spec_field = AppTextField(row, label="Specialization", placeholder="e.g. Yoga, Strength", width=10)
        self.salary_field = AppTextField(row, label=f"Monthly Salary ({currency_code()})", placeholder="e.g. 40000", width=8)
        self.join_field = AppDateField(row, label="Joined", width=9)
        fields = (self.name_field, self.phone_field, self.spec_field, self.salary_field, self.join_field)
        for col, widget in enumerate(fields):
            widget.grid(row=0, column=col, sticky="ew", padx=(0, s.md if col < len(fields) - 1 else 0))
            row.columnconfigure(col, weight=1, uniform="trainer_form")
        buttons = ttk.Frame(form.content, style="Surface.TFrame")
        buttons.pack(fill="x")
        self.add_button = AppButton(buttons, text="Add Trainer", variant="primary", pill=True, command=self.add)
        self.add_button.pack(side="left", padx=(0, s.sm))
        self.save_button = AppButton(buttons, text="Save Changes", variant="outline", pill=True, command=self.save)
        self.save_button.pack(side="left", padx=(0, s.sm))
        AppButton(buttons, text="Reset Form", variant="ghost", pill=True, command=self.reset_form).pack(side="left")

        list_card = AppCard(self, title="Trainers", subtitle="Clients = members with personal training running today")
        list_card.pack(fill="both", expand=True)
        actions = ttk.Frame(list_card.content, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x", pady=(s.sm, 0))
        AppButton(actions, text="Edit Selected", variant="outline", pill=True, command=self.edit_selected).pack(
            side="left", padx=(0, s.sm))
        AppButton(actions, text="Show Clients", variant="outline", pill=True, command=self.show_clients).pack(
            side="left", padx=(0, s.sm))
        AppButton(actions, text="Record Salary Payment", variant="primary", pill=True,
                  command=self.record_salary).pack(side="left", padx=(0, s.sm))
        AppButton(actions, text="Activate / Deactivate", variant="danger", pill=True,
                  command=self.toggle_active).pack(side="right")
        self.table = AppTable(
            list_card.content,
            columns=(
                TableColumn("id", "ID", width=50, anchor="center", stretch=False),
                TableColumn("name", "Name", width=150),
                TableColumn("phone", "Phone", width=120),
                TableColumn("spec", "Specialization", width=130),
                TableColumn("salary", "Monthly Salary", width=120, anchor="e"),
                TableColumn("clients", "Clients", width=70, anchor="center"),
                TableColumn("classes", "Classes", width=70, anchor="center"),
                TableColumn("paid", "Paid This Month", width=120, anchor="e"),
                TableColumn("status", "Status", width=80, anchor="center"),
            ),
            height=10,
            horizontal_scroll=True,
            on_double_click=lambda _v: self.edit_selected(),
        )
        self.table.pack(fill="both", expand=True)
        self._set_editing(None)

    # ----- data --------------------------------------------------------------------------

    def refresh(self) -> None:
        month = self.trainers.clock().isoformat()[:7]
        rows = []
        for sm in self.trainers.summaries():
            t = sm.trainer
            rows.append((t.trainer_id, t.name, t.phone, t.specialization or "—",
                         format_pkr(t.monthly_salary) if t.monthly_salary else "—",
                         sm.active_clients, sm.active_classes,
                         format_pkr(self.trainers.paid_for_period(t.trainer_id, month)),
                         "Active" if t.is_active else "Inactive"))
        self.table.set_rows(rows, tag_fn=lambda r, i: "pending" if r[8] == "Inactive" else ("even" if i % 2 == 0 else "odd"))

    def _selected(self) -> Optional[Trainer]:
        values = self.table.get_selected_values()
        if not values:
            show_warning("Selection Required", "Select a trainer first.", parent=self)
            return None
        return self.trainers.get_by_id(int(values[0]))

    def _set_editing(self, trainer: Optional[Trainer]) -> None:
        self._editing = trainer
        self.add_button.configure(state="disabled" if trainer else "normal")
        self.save_button.configure(state="normal" if trainer else "disabled")

    def reset_form(self) -> None:
        for field in (self.name_field, self.phone_field, self.spec_field, self.salary_field, self.join_field):
            field.clear()
        self.table.clear_selection()
        self._set_editing(None)

    def _read(self):
        if self.join_field.get().strip() and not self.join_field.get_iso():
            raise ValueError("Joined date must be DD-MM-YYYY.")
        return validate_trainer(self.name_field.get(), self.phone_field.get(), self.spec_field.get(),
                                self.salary_field.get(), self.join_field.get_iso())

    # ----- actions -------------------------------------------------------------------------

    def add(self) -> None:
        self.session.require(Permission.MANAGE_TRAINERS)
        try:
            data = self._read()
        except ValueError as exc:
            show_error("Cannot Add Trainer", str(exc), parent=self)
            return
        trainer_id = self.trainers.create(data)
        self.session.audit("trainer.create", "trainer", trainer_id, data.name)
        self.reset_form()
        self.refresh()

    def edit_selected(self) -> None:
        trainer = self._selected()
        if not trainer:
            return
        self.reset_form()
        self.name_field.set(trainer.name)
        self.phone_field.set(trainer.phone)
        self.spec_field.set(trainer.specialization)
        self.salary_field.set(f"{trainer.monthly_salary:g}" if trainer.monthly_salary else "")
        self.join_field.set(iso_to_ddmmyyyy(trainer.join_date))
        self._set_editing(trainer)

    def save(self) -> None:
        self.session.require(Permission.MANAGE_TRAINERS)
        if not self._editing:
            return
        try:
            data = self._read()
        except ValueError as exc:
            show_error("Cannot Save Trainer", str(exc), parent=self)
            return
        self.trainers.update(self._editing.trainer_id, data)
        self.session.audit("trainer.update", "trainer", self._editing.trainer_id, data.name)
        self.reset_form()
        self.refresh()

    def toggle_active(self) -> None:
        self.session.require(Permission.MANAGE_TRAINERS)
        trainer = self._selected()
        if not trainer:
            return
        if trainer.is_active and not ask_confirm(
            "Deactivate Trainer",
            f"Deactivate {trainer.name}? They will be removed from their classes (the classes stay on the "
            "timetable without a trainer). Existing personal-training clients are not changed.",
            parent=self,
        ):
            return
        moved = self.trainers.set_active(trainer.trainer_id, not trainer.is_active)
        self.session.audit("trainer.deactivate" if trainer.is_active else "trainer.activate", "trainer",
                           trainer.trainer_id, trainer.name + (f" (left {moved} class(es))" if moved else ""))
        self.refresh()

    def show_clients(self) -> None:
        trainer = self._selected()
        if not trainer:
            return
        clients = self.trainers.trainer_clients(trainer.trainer_id)
        if not clients:
            show_info("Clients", f"{trainer.name} has no personal-training clients right now.", parent=self)
            return
        lines = "\n".join(f"• {c.member_name} (#{c.member_id}) — until {format_display_date(c.end_date)}"
                          for c in clients)
        show_info(f"{trainer.name} — Clients", lines, parent=self)

    def record_salary(self, amount: Optional[str] = None, period: Optional[str] = None) -> Optional[int]:
        self.session.require(Permission.MANAGE_TRAINERS)
        trainer = self._selected()
        if not trainer:
            return None
        month = period or self.trainers.clock().isoformat()[:7]
        already = self.trainers.paid_for_period(trainer.trainer_id, month)
        if amount is None:
            suggested = max(0.0, trainer.monthly_salary - already)
            amount = ask_text(
                self, "Record Salary Payment",
                f"Pay {trainer.name} for {month}. Salary {format_pkr(trainer.monthly_salary)}, "
                f"already paid {format_pkr(already)}.\nAmount (PKR) — suggested {suggested:,.0f}:",
            )
        if not amount:
            return None
        try:
            payout_id = self.trainers.record_payout(
                trainer.trainer_id, month, parse_positive_amount(amount, "Amount"), by=self.session.user.username)
        except ValueError as exc:
            show_error("Cannot Record Payment", str(exc), parent=self)
            return None
        self.session.audit("trainer.payout", "trainer", trainer.trainer_id,
                           f"{trainer.name}: {format_pkr(float(amount.replace(',', '')))} for {month}")
        self.refresh()
        return payout_id
