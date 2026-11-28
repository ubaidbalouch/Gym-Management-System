"""Admin screen for the membership plan catalogue (name, length, price, admission fee)."""

from tkinter import ttk
from typing import Optional

from src.common.theme import AppTheme
from src.common.utils import currency_code, format_pkr
from src.common.widgets import (
    AppButton,
    AppCard,
    AppDropdown,
    AppTable,
    AppTextField,
    TableColumn,
    ask_confirm,
    show_error,
    show_warning,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from .plan_repository import Plan, PlanRepository, validate_plan

_UNIT_LABELS = {"months": "Months", "days": "Days"}


class PlansView(ttk.Frame):
    def __init__(self, parent, plan_repo: PlanRepository, session: Session) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.plans = plan_repo
        self.session = session
        self._editing: Optional[Plan] = None
        self._build_ui()
        self.refresh_plans()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        form_card = AppCard(
            self,
            title="Add / Edit Plan",
            subtitle="Price changes apply to new sign-ups and renewals; existing memberships keep their price.",
        )
        form_card.pack(fill="x", pady=(0, s.md))

        row = ttk.Frame(form_card.content, style="Surface.TFrame")
        row.pack(fill="x", pady=(0, s.md))
        self.name_field = AppTextField(row, label="Plan Name *", placeholder="e.g. Monthly", width=14)
        self.duration_field = AppTextField(row, label="Length *", placeholder="e.g. 1", width=6)
        self.unit_dropdown = AppDropdown(row, label="Unit", options=tuple(_UNIT_LABELS.values()),
                                         initial_value="Months", width=10)
        self.price_field = AppTextField(row, label=f"Price ({currency_code()}) *", placeholder="e.g. 3000", width=10)
        self.admission_field = AppTextField(row, label=f"Admission Fee ({currency_code()})", placeholder="0", width=10)
        self.description_field = AppTextField(row, label="Description", placeholder="Optional", width=14)
        widgets = (self.name_field, self.duration_field, self.unit_dropdown, self.price_field,
                   self.admission_field, self.description_field)
        for col, widget in enumerate(widgets):
            widget.grid(row=0, column=col, sticky="ew", padx=(0, s.md if col < len(widgets) - 1 else 0))
            row.columnconfigure(col, weight=1, uniform="plan_form")

        buttons = ttk.Frame(form_card.content, style="Surface.TFrame")
        buttons.pack(fill="x")
        self.add_button = AppButton(buttons, text="Add Plan", variant="primary", pill=True, command=self.add_plan)
        self.add_button.pack(side="left", padx=(0, s.sm))
        self.update_button = AppButton(buttons, text="Save Changes", variant="outline", pill=True,
                                       command=self.update_plan)
        self.update_button.pack(side="left", padx=(0, s.sm))
        AppButton(buttons, text="Reset Form", variant="ghost", pill=True, command=self.reset_form).pack(side="left")

        list_card = AppCard(self, title="Plans", subtitle="Inactive plans cannot be sold but stay on old memberships")
        list_card.pack(fill="both", expand=True)
        actions = ttk.Frame(list_card.content, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x")
        AppButton(actions, text="Edit Selected", variant="outline", pill=True, command=self.edit_selected).pack(
            side="left", padx=(0, s.sm)
        )
        AppButton(actions, text="Activate / Deactivate", variant="danger", pill=True,
                  command=self.toggle_active).pack(side="left")

        self.plans_table = AppTable(
            list_card.content,
            columns=(
                TableColumn("id", "ID", width=55, anchor="center", stretch=False),
                TableColumn("name", "Plan", width=160),
                TableColumn("length", "Length", width=100, anchor="center"),
                TableColumn("price", "Price", width=120, anchor="e"),
                TableColumn("admission", "Admission Fee", width=120, anchor="e"),
                TableColumn("status", "Status", width=90, anchor="center"),
                TableColumn("description", "Description", width=220),
            ),
            height=10,
            on_double_click=lambda _v: self.edit_selected(),
        )
        self.plans_table.pack(fill="both", expand=True, pady=(0, s.md))
        self._set_edit_mode(None)

    def refresh_plans(self) -> None:
        rows = [
            (
                p.plan_id,
                p.name,
                p.duration_label,
                format_pkr(p.price),
                format_pkr(p.admission_fee) if p.admission_fee else "—",
                "Active" if p.is_active else "Inactive",
                p.description,
            )
            for p in self.plans.get_all()
        ]
        self.plans_table.set_rows(
            rows, tag_fn=lambda r, i: "pending" if r[5] == "Inactive" else ("even" if i % 2 == 0 else "odd")
        )

    def _read_form(self):
        unit = {v: k for k, v in _UNIT_LABELS.items()}.get(self.unit_dropdown.get(), "months")
        return validate_plan(
            self.name_field.get(),
            self.duration_field.get(),
            unit,
            self.price_field.get(),
            self.admission_field.get(),
            self.description_field.get(),
        )

    def _set_edit_mode(self, plan: Optional[Plan]) -> None:
        self._editing = plan
        self.add_button.configure(state="disabled" if plan else "normal")
        self.update_button.configure(state="normal" if plan else "disabled")

    def reset_form(self) -> None:
        for field in (self.name_field, self.duration_field, self.price_field, self.admission_field,
                      self.description_field):
            field.clear()
        self.unit_dropdown.set("Months")
        self.plans_table.clear_selection()
        self._set_edit_mode(None)

    def _selected_plan(self) -> Optional[Plan]:
        values = self.plans_table.get_selected_values()
        if not values:
            show_warning("Selection Required", "Please select a plan first.", parent=self)
            return None
        return self.plans.get_by_id(int(values[0]))

    def edit_selected(self) -> None:
        plan = self._selected_plan()
        if not plan:
            return
        self.reset_form()
        self.name_field.set(plan.name)
        self.duration_field.set(plan.duration_value)
        self.unit_dropdown.set(_UNIT_LABELS[plan.duration_unit])
        self.price_field.set(f"{plan.price:g}")
        self.admission_field.set(f"{plan.admission_fee:g}" if plan.admission_fee else "")
        self.description_field.set(plan.description)
        self._set_edit_mode(plan)
        self.name_field.focus()

    def add_plan(self) -> None:
        self.session.require(Permission.MANAGE_PLANS)
        try:
            data = self._read_form()
            plan_id = self.plans.create(data)
        except ValueError as exc:
            show_error("Cannot Add Plan", str(exc), parent=self)
            return
        self.session.audit("plan.create", "plan", plan_id, f"{data.name}: {format_pkr(data.price)}")
        self.reset_form()
        self.refresh_plans()

    def update_plan(self) -> None:
        self.session.require(Permission.MANAGE_PLANS)
        if not self._editing:
            return
        try:
            data = self._read_form()
            self.plans.update(self._editing.plan_id, data)
        except ValueError as exc:
            show_error("Cannot Save Plan", str(exc), parent=self)
            return
        self.session.audit("plan.update", "plan", self._editing.plan_id, f"{data.name}: {format_pkr(data.price)}")
        self.reset_form()
        self.refresh_plans()

    def toggle_active(self) -> None:
        self.session.require(Permission.MANAGE_PLANS)
        plan = self._selected_plan()
        if not plan:
            return
        verb = "Deactivate" if plan.is_active else "Activate"
        if not ask_confirm(f"{verb} Plan", f"{verb} the plan '{plan.name}'?", parent=self):
            return
        self.plans.set_active(plan.plan_id, not plan.is_active)
        self.session.audit("plan.deactivate" if plan.is_active else "plan.activate", "plan", plan.plan_id, plan.name)
        self.refresh_plans()
