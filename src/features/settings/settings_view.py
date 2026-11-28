"""Admin Settings: gym details and rules, payment methods and fee types, backup & restore."""

import os
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.widgets import (
    AppButton,
    AppCard,
    AppChipGroup,
    AppDropdown,
    AppTable,
    AppTextField,
    TableColumn,
    ask_confirm,
    show_error,
    show_info,
    show_warning,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.payments.receipt_service import open_file
from .backup_service import BackupService, inspect_backup
from .settings_service import CHECKIN_POLICIES, PROTECTED_FEE_TYPES, SettingsService, apply_runtime_settings


class SettingsView(ttk.Frame):
    def __init__(
        self,
        parent,
        settings: SettingsService,
        backups: BackupService,
        session: Session,
        on_restored: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.settings, self.backups, self.session, self.on_restored = settings, backups, session, on_restored
        self._build_ui()
        self.refresh()

    # ----- layout -------------------------------------------------------------------------

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        self.switch = AppChipGroup(
            self, options=(("general", "General"), ("payments", "Payment Methods & Fee Types"),
                           ("backup", "Backup & Restore")),
            initial_key="general", on_change=self.show_section, surface=False,
        )
        self.switch.pack(anchor="w", pady=(0, s.sm))
        stack = ttk.Frame(self)
        stack.pack(fill="both", expand=True)
        stack.rowconfigure(0, weight=1)
        stack.columnconfigure(0, weight=1)
        self._sections = {
            "general": self._build_general(stack),
            "payments": self._build_payments(stack),
            "backup": self._build_backup(stack),
        }
        self.show_section("general")

    def _build_general(self, parent) -> AppCard:
        s = AppTheme.spacing
        card = AppCard(parent, title="Gym Details & Rules",
                       subtitle="Gym details appear on receipts and report PDFs.")
        card.grid(row=0, column=0, sticky="nsew")
        form = ttk.Frame(card.content, style="Surface.TFrame")
        form.pack(fill="x")
        self.gym_name = AppTextField(form, label="Gym Name *", width=12)
        self.gym_phone = AppTextField(form, label="Phone", width=12)
        self.gym_address = AppTextField(form, label="Address", width=12)
        self.receipt_footer = AppTextField(form, label="Receipt Footer", width=12)
        self.currency = AppTextField(form, label="Currency Code", placeholder="e.g. PKR", width=6)
        self.expiring_days = AppTextField(form, label="'Expiring Soon' = days before end", width=6)
        self.checkin_policy = AppDropdown(form, label="Members without a running plan at check-in",
                                          options=tuple(CHECKIN_POLICIES.values()), width=12)
        self.backup_keep = AppTextField(form, label="Automatic backups to keep", width=6)
        layout = ((self.gym_name, 0, 0), (self.gym_phone, 0, 1), (self.gym_address, 1, 0), (self.receipt_footer, 1, 1),
                  (self.currency, 2, 0), (self.expiring_days, 2, 1), (self.checkin_policy, 3, 0),
                  (self.backup_keep, 3, 1))
        for widget, r, c in layout:
            widget.grid(row=r, column=c, sticky="ew", padx=(0, s.md if c == 0 else 0), pady=(0, s.sm))
        form.columnconfigure(0, weight=1, uniform="settings")
        form.columnconfigure(1, weight=1, uniform="settings")
        actions = ttk.Frame(card.content, style="Surface.TFrame")
        actions.pack(fill="x", pady=(s.sm, 0))
        AppButton(actions, text="Save Settings", variant="primary", pill=True, command=self.save_general).pack(side="left")
        self.general_status = ttk.Label(actions, text="", style="Success.TLabel")
        self.general_status.pack(side="left", padx=(s.md, 0))
        return card

    def _build_payments(self, parent) -> AppCard:
        s = AppTheme.spacing
        card = AppCard(parent, title="Payment Methods & Fee Types")
        card.grid(row=0, column=0, sticky="nsew")
        cols = ttk.Frame(card.content, style="Surface.TFrame")
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=1, uniform="pay")
        cols.columnconfigure(1, weight=1, uniform="pay")
        cols.rowconfigure(0, weight=1)

        left = ttk.Frame(cols, style="Surface.TFrame")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, s.lg))
        ttk.Label(left, text="Payment methods (shown when recording payments)", style="FieldLabel.TLabel").pack(anchor="w")
        method_bar = ttk.Frame(left, style="Surface.TFrame")
        method_bar.pack(side="bottom", fill="x", pady=(s.sm, 0))
        self.method_field = AppTextField(method_bar, placeholder="e.g. SadaPay", width=10, on_submit=self.add_method)
        self.method_field.pack(side="left", fill="x", expand=True, padx=(0, s.sm))
        AppButton(method_bar, text="Add", variant="primary", pill=True, command=self.add_method).pack(side="left", padx=(0, s.xs))
        AppButton(method_bar, text="Remove", variant="outline", pill=True, command=self.remove_method).pack(side="left")
        self.methods_table = AppTable(left, columns=(TableColumn("method", "Method", width=200, sortable=False),),
                                      height=7)
        self.methods_table.pack(fill="both", expand=True, pady=(s.xs, 0))

        right = ttk.Frame(cols, style="Surface.TFrame")
        right.grid(row=0, column=1, sticky="nsew")
        ttk.Label(right, text="Fee types (used when assigning fees)", style="FieldLabel.TLabel").pack(anchor="w")
        type_bar = ttk.Frame(right, style="Surface.TFrame")
        type_bar.pack(side="bottom", fill="x", pady=(s.sm, 0))
        self.fee_type_field = AppTextField(type_bar, placeholder="e.g. Locker Rent", width=10, on_submit=self.add_fee_type)
        self.fee_type_field.pack(side="left", fill="x", expand=True, padx=(0, s.sm))
        AppButton(type_bar, text="Add", variant="primary", pill=True, command=self.add_fee_type).pack(side="left", padx=(0, s.xs))
        AppButton(type_bar, text="Remove", variant="outline", pill=True, command=self.remove_fee_type).pack(side="left")
        self.fee_types_table = AppTable(
            right,
            columns=(TableColumn("id", "ID", width=45, anchor="center", stretch=False),
                     TableColumn("name", "Fee Type", width=160),
                     TableColumn("used", "Fees", width=60, anchor="center")),
            height=7,
        )
        self.fee_types_table.pack(fill="both", expand=True, pady=(s.xs, 0))
        return card

    def _build_backup(self, parent) -> AppCard:
        s = AppTheme.spacing
        card = AppCard(parent, title="Backup & Restore",
                       subtitle="A backup is made automatically once a day when the app starts.")
        card.grid(row=0, column=0, sticky="nsew")
        self.backup_folder_label = ttk.Label(card.content, text="", style="SurfaceMuted.TLabel", wraplength=900)
        self.backup_folder_label.pack(anchor="w", pady=(0, s.sm))
        actions = ttk.Frame(card.content, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x", pady=(s.sm, 0))
        AppButton(actions, text="Back Up Now", variant="primary", pill=True, command=self.backup_now).pack(
            side="left", padx=(0, s.sm))
        AppButton(actions, text="Save a Copy As…", variant="outline", pill=True, command=self.backup_as).pack(
            side="left", padx=(0, s.sm))
        AppButton(actions, text="Open Backups Folder", variant="ghost", pill=True, command=self.open_folder).pack(
            side="left")
        AppButton(actions, text="Restore from Backup…", variant="danger", pill=True, command=self.restore).pack(
            side="right")
        self.backup_status = ttk.Label(card.content, text="", style="Success.TLabel")
        self.backup_status.pack(side="bottom", anchor="w")
        self.backups_table = AppTable(
            card.content,
            columns=(TableColumn("file", "Backup File", width=320),
                     TableColumn("when", "Saved", width=150, anchor="center"),
                     TableColumn("size", "Size", width=100, anchor="e")),
            height=7,
        )
        self.backups_table.pack(fill="both", expand=True)
        return card

    def show_section(self, key: str) -> None:
        # AppCard is a Canvas, where tkraise() raises canvas items; use the widget-level raise.
        tk.Misc.tkraise(self._sections[key])
        if self.switch.get_selected() != key:
            self.switch.select(key, notify=False)

    # ----- data ----------------------------------------------------------------------------

    def refresh(self) -> None:
        st = self.settings
        profile = st.gym_profile()
        self.gym_name.set(profile.name)
        self.gym_phone.set(profile.phone)
        self.gym_address.set(profile.address)
        self.receipt_footer.set(profile.receipt_footer)
        self.currency.set(st.currency())
        self.expiring_days.set(st.expiring_days())
        self.checkin_policy.set(CHECKIN_POLICIES[st.checkin_policy()])
        self.backup_keep.set(st.auto_backup_keep())
        self.general_status.configure(text="")
        self.methods_table.set_rows([(m,) for m in st.payment_methods()])
        self.fee_types_table.set_rows([
            (i, n + (" (built-in)" if n in PROTECTED_FEE_TYPES else ""), used) for i, n, used in st.fee_types_in_use()
        ])
        self.backup_folder_label.configure(text=f"Backups folder: {self.backups.folder}")
        self.backups_table.set_rows([
            (os.path.basename(p), when, f"{size / 1024:,.0f} KB") for p, when, size in self.backups.list_backups()[:50]
        ] or [("No backups yet", "", "")])

    # ----- general ---------------------------------------------------------------------------

    def save_general(self) -> bool:
        self.session.require(Permission.MANAGE_SETTINGS)
        policy = next(k for k, v in CHECKIN_POLICIES.items() if v == self.checkin_policy.get())
        try:
            self.settings.save_general(
                self.gym_name.get(), self.gym_address.get(), self.gym_phone.get(), self.receipt_footer.get(),
                self.currency.get(), self.expiring_days.get(), policy, self.backup_keep.get(),
            )
        except ValueError as exc:
            show_error("Cannot Save Settings", str(exc), parent=self)
            return False
        apply_runtime_settings(self.settings)
        self.session.audit("settings.update", details=f"Gym '{self.gym_name.get().strip()}', "
                                                      f"currency {self.settings.currency()}, check-in: {policy}")
        self.refresh()
        self.general_status.configure(text="✓ Saved. Some labels update after you sign in again.")
        return True

    # ----- payment methods & fee types ----------------------------------------------------------

    def add_method(self) -> None:
        self.session.require(Permission.MANAGE_SETTINGS)
        name = self.method_field.get()
        try:
            methods = self.settings.set_payment_methods(list(self.settings.payment_methods()) + [name])
        except ValueError as exc:
            show_error("Payment Methods", str(exc), parent=self)
            return
        self.session.audit("settings.payment_methods", details=", ".join(methods))
        self.method_field.clear()
        self.refresh()

    def remove_method(self) -> None:
        self.session.require(Permission.MANAGE_SETTINGS)
        values = self.methods_table.get_selected_values()
        if not values:
            show_warning("Selection Required", "Select a payment method.", parent=self)
            return
        try:
            methods = self.settings.set_payment_methods([m for m in self.settings.payment_methods() if m != values[0]])
        except ValueError as exc:
            show_error("Payment Methods", str(exc), parent=self)
            return
        self.session.audit("settings.payment_methods", details=", ".join(methods))
        self.refresh()

    def add_fee_type(self) -> None:
        self.session.require(Permission.MANAGE_SETTINGS)
        try:
            self.settings.add_fee_type(self.fee_type_field.get())
        except ValueError as exc:
            show_error("Fee Types", str(exc), parent=self)
            return
        self.session.audit("settings.fee_type_add", details=self.fee_type_field.get().strip())
        self.fee_type_field.clear()
        self.refresh()

    def remove_fee_type(self) -> None:
        self.session.require(Permission.MANAGE_SETTINGS)
        values = self.fee_types_table.get_selected_values()
        if not values:
            show_warning("Selection Required", "Select a fee type.", parent=self)
            return
        try:
            name = self.settings.remove_fee_type(int(values[0]))
        except ValueError as exc:
            show_error("Fee Types", str(exc), parent=self)
            return
        self.session.audit("settings.fee_type_remove", details=name)
        self.refresh()

    # ----- backup & restore ---------------------------------------------------------------------

    def backup_now(self) -> Optional[str]:
        self.session.require(Permission.MANAGE_SETTINGS)
        try:
            path = self.backups.backup_now()
        except (OSError, ValueError) as exc:
            show_error("Backup Failed", str(exc), parent=self)
            return None
        self.session.audit("backup.create", details=path)
        self.refresh()
        self.backup_status.configure(text=f"✓ Backed up to {os.path.basename(path)}")
        return path

    def backup_as(self, path: Optional[str] = None) -> Optional[str]:
        self.session.require(Permission.MANAGE_SETTINGS)
        path = path or filedialog.asksaveasfilename(
            parent=self, defaultextension=".db", initialfile="gym_backup.db",
            filetypes=[("GymOS backup", "*.db"), ("All files", "*.*")])
        if not path:
            return None
        try:
            self.backups.backup_to(path)
        except (OSError, ValueError) as exc:
            show_error("Backup Failed", str(exc), parent=self)
            return None
        self.session.audit("backup.create", details=path)
        self.backup_status.configure(text=f"✓ Copy saved to {path}")
        return path

    def open_folder(self) -> None:
        os.makedirs(self.backups.folder, exist_ok=True)
        try:
            open_file(self.backups.folder)
        except OSError as exc:
            show_error("Open Folder", str(exc), parent=self)

    def restore(self, path: Optional[str] = None, confirm: bool = True) -> bool:
        self.session.require(Permission.MANAGE_SETTINGS)
        path = path or filedialog.askopenfilename(
            parent=self, initialdir=self.backups.folder,
            filetypes=[("GymOS backup", "*.db"), ("All files", "*.*")])
        if not path:
            return False
        try:
            _, members = inspect_backup(path)
        except ValueError as exc:
            show_error("Cannot Restore", str(exc), parent=self)
            return False
        if confirm and not ask_confirm(
            "Restore Backup",
            f"Replace ALL current data with this backup?\n\n{os.path.basename(path)} — {members} member(s).\n\n"
            "A copy of the current data is saved first. You will be signed out afterwards.",
            icon="warning", parent=self,
        ):
            return False
        try:
            safety = self.backups.restore_from(path)
        except (OSError, ValueError) as exc:
            show_error("Restore Failed", str(exc), parent=self)
            return False
        self.session.audit("backup.restore", details=f"{path} (previous data saved as {os.path.basename(safety)})")
        if confirm:
            show_info("Restore Complete",
                      f"Data restored. The previous data was saved as:\n{safety}\n\nPlease sign in again.", parent=self)
        if self.on_restored:
            self.on_restored()
        return True
