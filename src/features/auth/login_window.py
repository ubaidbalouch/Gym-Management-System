"""Login window, shown before the main app; on first run it creates the administrator account."""

import os
import tkinter as tk
from tkinter import ttk
from typing import Optional

from src.common.theme import AppTheme, apply_dark_titlebar
from src.common.widgets import AppButton, AppCard, AppTextField
from .auth_service import AuthError, AuthService, Session


class LoginWindow:
    """Owns its own Tk root. Call ``run()``; it returns a Session, or None if closed."""

    WIDTH = 460

    def __init__(self, auth: AuthService, root: Optional[tk.Tk] = None) -> None:
        self.auth = auth
        self.session: Optional[Session] = None
        self.setup_mode = auth.needs_setup()

        self.root = root or tk.Tk()
        self.root.title("GymOS — Sign in" if not self.setup_mode else "GymOS — First-time setup")
        self.root.resizable(False, False)
        self._apply_icon()
        AppTheme.apply(self.root)
        self.root.configure(bg=AppTheme.colors.background)

        self._build_ui()
        self.root.update_idletasks()
        self._center()
        apply_dark_titlebar(self.root)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)
        self.first_field.focus()

    def _apply_icon(self) -> None:
        icon = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "logo.ico"))
        if os.path.exists(icon):
            try:
                self.root.iconbitmap(icon)
            except tk.TclError:
                pass

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        outer = ttk.Frame(self.root, padding=s.xl)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text="GymOS", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Gym Management Suite", style="Muted.TLabel").pack(
            anchor="w", pady=(0, s.lg)
        )

        if self.setup_mode:
            card = AppCard(
                outer,
                title="Create administrator account",
                subtitle="No accounts exist yet. This first account has full access.",
            )
        else:
            card = AppCard(outer, title="Sign in", subtitle="Enter your staff username and password.")
        card.pack(fill="x")
        body = card.content

        self.username_field = AppTextField(
            body, label="Username", placeholder="e.g. owner", on_submit=self.submit
        )
        self.username_field.pack(fill="x", pady=(0, s.md))
        self.first_field = self.username_field

        self.full_name_field: Optional[AppTextField] = None
        self.confirm_field: Optional[AppTextField] = None
        if self.setup_mode:
            self.full_name_field = AppTextField(
                body, label="Full Name", placeholder="e.g. Ahmed Khan", on_submit=self.submit
            )
            self.full_name_field.pack(fill="x", pady=(0, s.md))

        self.password_field = AppTextField(
            body, label="Password", password=True, on_submit=self.submit
        )
        self.password_field.pack(fill="x", pady=(0, s.md))

        if self.setup_mode:
            self.confirm_field = AppTextField(
                body, label="Confirm Password", password=True, on_submit=self.submit
            )
            self.confirm_field.pack(fill="x", pady=(0, s.md))

        self.error_var = tk.StringVar(value="")
        self.error_label = ttk.Label(
            body, textvariable=self.error_var, style="Error.TLabel", wraplength=self.WIDTH - 90
        )
        self.error_label.pack(anchor="w", pady=(0, s.sm))

        AppButton(
            body,
            text="Create account & sign in" if self.setup_mode else "Sign in",
            variant="primary",
            command=self.submit,
        ).pack(fill="x")

    def _center(self) -> None:
        w = max(self.WIDTH, self.root.winfo_reqwidth())
        h = self.root.winfo_reqheight()
        x = max(0, (self.root.winfo_screenwidth() - w) // 2)
        y = max(0, (self.root.winfo_screenheight() - h) // 3)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def submit(self) -> None:
        """Validate the form, then create the admin (setup) and/or log in."""
        self.error_var.set("")
        username = self.username_field.get()
        password = self.password_field.get()
        try:
            if self.setup_mode:
                assert self.full_name_field and self.confirm_field
                self.auth.create_initial_admin(
                    username, self.full_name_field.get(), password, self.confirm_field.get()
                )
            self.session = self.auth.login(username, password)
        except (AuthError, ValueError) as exc:
            self.error_var.set(str(exc))
            self.password_field.clear()
            if self.confirm_field:
                self.confirm_field.clear()
            self.password_field.focus()
            return
        self.root.destroy()

    def run(self) -> Optional[Session]:
        self.root.mainloop()
        return self.session
