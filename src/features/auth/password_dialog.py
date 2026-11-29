"""Modal dialog for changing your own password or resetting a staff member's password."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.widgets import AppButton, AppModalDialog, AppTextField


class PasswordDialog(AppModalDialog):
    """Collects (optionally) the current password plus a new password and confirmation.

    ``on_submit(current, new, confirm)`` should raise ValueError with a user-facing
    message to keep the dialog open; returning normally closes it.
    """

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        on_submit: Callable[[str, str, str], None],
        require_current: bool = False,
        intro: str = "",
    ) -> None:
        super().__init__(parent, title=title, resizable=False)
        self._on_submit = on_submit
        self.succeeded = False
        s = AppTheme.spacing

        if intro:
            ttk.Label(self.body, text=intro, style="Muted.TLabel", wraplength=360).pack(
                anchor="w", pady=(0, s.md)
            )

        form = ttk.Frame(self.body)
        form.pack(fill="x")
        self.current_field: Optional[AppTextField] = None
        if require_current:
            self.current_field = AppTextField(
                form, label="Current Password", password=True, surface=False, on_submit=self._submit
            )
            self.current_field.pack(fill="x", pady=(0, s.md))
        self.new_field = AppTextField(
            form, label="New Password", password=True, surface=False, on_submit=self._submit
        )
        self.new_field.pack(fill="x", pady=(0, s.md))
        self.confirm_field = AppTextField(
            form, label="Confirm New Password", password=True, surface=False, on_submit=self._submit
        )
        self.confirm_field.pack(fill="x", pady=(0, s.md))

        self.error_var = tk.StringVar(value="")
        ttk.Label(self.body, textvariable=self.error_var, style="PageError.TLabel", wraplength=360).pack(
            anchor="w", pady=(0, s.sm)
        )

        actions = ttk.Frame(self.body)
        actions.pack(fill="x")
        AppButton(actions, text="Save Password", variant="primary", command=self._submit).pack(side="right")
        AppButton(actions, text="Cancel", variant="secondary", command=self.destroy).pack(
            side="right", padx=(0, s.sm)
        )

        self.show_modal()
        (self.current_field or self.new_field).focus()

    def _submit(self) -> None:
        current = self.current_field.get() if self.current_field else ""
        try:
            self._on_submit(current, self.new_field.get(), self.confirm_field.get())
        except ValueError as exc:
            self.error_var.set(str(exc))
            return
        self.succeeded = True
        self.destroy()
