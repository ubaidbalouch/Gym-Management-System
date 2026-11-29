"""Admin screen for adding staff accounts, changing roles, deactivating and resetting passwords."""

from tkinter import ttk
from typing import Optional

from src.common.theme import AppTheme
from src.common.utils import format_display_date
from src.common.widgets import (
    AppButton,
    AppCard,
    AppDropdown,
    AppTable,
    AppTextField,
    TableColumn,
    ask_confirm,
    show_error,
    show_info,
    show_warning,
)
from .auth_models import User
from .auth_service import AuthService, Session
from .password_dialog import PasswordDialog
from .permissions import ROLE_RECEPTIONIST, ROLES


class UsersView(ttk.Frame):
    """Lists staff accounts and lets an Admin manage them."""

    def __init__(self, parent, auth: AuthService, session: Session) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.auth = auth
        self.session = session
        self._editing: Optional[User] = None
        self._build_ui()
        self.refresh_users()

    def _build_ui(self) -> None:
        s = AppTheme.spacing

        form_card = AppCard(
            self,
            title="Add / Edit Staff Account",
            subtitle="Usernames cannot be changed later. Receptionists cannot delete data, export reports, or manage staff.",
        )
        form_card.pack(fill="x", pady=(0, s.md))

        row = ttk.Frame(form_card.content, style="Surface.TFrame")
        row.pack(fill="x", pady=(0, s.md))
        self.username_field = AppTextField(row, label="Username *", placeholder="e.g. sara", width=18)
        self.username_field.grid(row=0, column=0, sticky="ew", padx=(0, s.md))
        self.full_name_field = AppTextField(row, label="Full Name *", placeholder="e.g. Sara Ahmed", width=24)
        self.full_name_field.grid(row=0, column=1, sticky="ew", padx=(0, s.md))
        self.role_dropdown = AppDropdown(row, label="Role", options=ROLES, initial_value=ROLE_RECEPTIONIST, width=16)
        self.role_dropdown.grid(row=0, column=2, sticky="ew", padx=(0, s.md))
        self.password_field = AppTextField(row, label="Password * (new users)", password=True, width=16)
        self.password_field.grid(row=0, column=3, sticky="ew", padx=(0, s.md))
        self.confirm_field = AppTextField(row, label="Confirm Password *", password=True, width=16)
        self.confirm_field.grid(row=0, column=4, sticky="ew")
        # "uniform" keeps columns equal; plain weights let Tk collapse a column when space is short.
        for col in range(5):
            row.columnconfigure(col, weight=1, uniform="user_form")

        buttons = ttk.Frame(form_card.content, style="Surface.TFrame")
        buttons.pack(fill="x")
        self.add_button = AppButton(buttons, text="Add User", variant="primary", pill=True, command=self.add_user)
        self.add_button.pack(side="left", padx=(0, s.sm))
        self.update_button = AppButton(
            buttons, text="Save Changes", variant="outline", pill=True, command=self.update_user
        )
        self.update_button.pack(side="left", padx=(0, s.sm))
        AppButton(buttons, text="Reset Form", variant="ghost", pill=True, command=self.reset_form).pack(side="left")

        list_card = AppCard(self, title="Staff Accounts", subtitle="Select a row, then choose an action")
        list_card.pack(fill="both", expand=True)
        self.users_table = AppTable(
            list_card.content,
            columns=(
                TableColumn("id", "ID", width=55, anchor="center", stretch=False),
                TableColumn("username", "Username", width=140),
                TableColumn("full_name", "Full Name", width=200),
                TableColumn("role", "Role", width=110, anchor="center"),
                TableColumn("status", "Status", width=100, anchor="center"),
                TableColumn("created", "Created", width=100, anchor="center"),
                TableColumn("last_login", "Last Login", width=150, anchor="center"),
            ),
            height=10,
            on_double_click=lambda _v: self.edit_selected(),
        )
        actions = ttk.Frame(list_card.content, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x")
        self.users_table.pack(fill="both", expand=True, pady=(0, s.md))
        AppButton(actions, text="Edit Selected", variant="outline", pill=True, command=self.edit_selected).pack(
            side="left", padx=(0, s.sm)
        )
        AppButton(actions, text="Reset Password", variant="outline", pill=True, command=self.reset_password).pack(
            side="left", padx=(0, s.sm)
        )
        AppButton(
            actions, text="Activate / Deactivate", variant="danger", pill=True, command=self.toggle_active
        ).pack(side="left")

        self._set_edit_mode(None)

    # ----- data --------------------------------------------------------------

    def refresh_users(self) -> None:
        rows = [
            (
                u.user_id,
                u.username,
                u.full_name,
                u.role,
                "Active" if u.is_active else "Deactivated",
                format_display_date(u.created_at),
                (format_display_date(u.last_login_at) + u.last_login_at[10:16].replace("T", " "))
                if u.last_login_at
                else "Never",
            )
            for u in self.auth.users.get_all()
        ]
        self.users_table.set_rows(
            rows, tag_fn=lambda r, i: "pending" if r[4] == "Deactivated" else ("even" if i % 2 == 0 else "odd")
        )

    def _selected_user(self) -> Optional[User]:
        values = self.users_table.get_selected_values()
        if not values:
            show_warning("Selection Required", "Please select a staff account first.", parent=self)
            return None
        user = self.auth.users.get_by_id(int(values[0]))
        if not user:
            self.refresh_users()
        return user

    # ----- form --------------------------------------------------------------

    def _set_edit_mode(self, user: Optional[User]) -> None:
        self._editing = user
        self.add_button.configure(state="disabled" if user else "normal")
        self.update_button.configure(state="normal" if user else "disabled")

    def reset_form(self) -> None:
        for field in (self.username_field, self.full_name_field, self.password_field, self.confirm_field):
            field.clear()
        self.role_dropdown.set(ROLE_RECEPTIONIST)
        self.users_table.clear_selection()
        self._set_edit_mode(None)

    def edit_selected(self) -> None:
        user = self._selected_user()
        if not user:
            return
        self.reset_form()
        self.username_field.set(user.username)
        self.full_name_field.set(user.full_name)
        self.role_dropdown.set(user.role)
        self._set_edit_mode(user)
        self.full_name_field.focus()

    def add_user(self) -> None:
        try:
            user = self.auth.create_user(
                self.session,
                self.username_field.get(),
                self.full_name_field.get(),
                self.role_dropdown.get(),
                self.password_field.get(),
                self.confirm_field.get(),
            )
        except (ValueError, PermissionError) as exc:
            show_error("Cannot Add User", str(exc), parent=self)
            return
        self.reset_form()
        self.refresh_users()
        show_info("User Added", f"{user.username} can now sign in as {user.role}.", parent=self)

    def update_user(self) -> None:
        if not self._editing:
            return
        try:
            self.auth.update_user(
                self.session, self._editing.user_id, self.full_name_field.get(), self.role_dropdown.get()
            )
        except (ValueError, PermissionError) as exc:
            show_error("Cannot Save Changes", str(exc), parent=self)
            return
        self.reset_form()
        self.refresh_users()

    def toggle_active(self) -> None:
        user = self._selected_user()
        if not user:
            return
        verb = "Deactivate" if user.is_active else "Activate"
        if not ask_confirm(f"{verb} Account", f"{verb} {user.username}?", parent=self):
            return
        try:
            self.auth.set_active(self.session, user.user_id, not user.is_active)
        except (ValueError, PermissionError) as exc:
            show_error(f"Cannot {verb}", str(exc), parent=self)
            return
        self.refresh_users()

    def reset_password(self) -> None:
        user = self._selected_user()
        if not user:
            return
        dialog = PasswordDialog(
            self,
            title=f"Reset Password — {user.username}",
            intro=f"Set a new password for {user.display_name}. Tell them the new password in person.",
            on_submit=lambda _cur, new, confirm: self.auth.reset_password(
                self.session, user.user_id, new, confirm
            ),
        )
        self.wait_window(dialog)
        if dialog.succeeded:
            show_info("Password Reset", f"Password for {user.username} was changed.", parent=self)
