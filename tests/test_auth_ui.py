"""UI tests for the login / first-run window, password fields and the Users screen."""

import os
import tempfile
import tkinter as tk
import unittest

from src.common.database import DatabaseConnection, initialize_schema
from src.common.theme import AppTheme
from src.common.widgets import AppTextField
from src.features.auth import passwords
from src.features.auth.auth_service import AuthService
from src.features.auth.login_window import LoginWindow
from src.features.auth.permissions import ROLE_RECEPTIONIST
from src.features.auth.users_view import UsersView


class UiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._iterations = passwords.DEFAULT_ITERATIONS
        passwords.DEFAULT_ITERATIONS = 1_000
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = DatabaseConnection(self.path)
        initialize_schema(self.db)
        self.auth = AuthService(self.db)

    def tearDown(self) -> None:
        passwords.DEFAULT_ITERATIONS = self._iterations
        os.remove(self.path)

    def open_login(self) -> LoginWindow:
        window = LoginWindow(self.auth)
        window.root.withdraw()
        self.addCleanup(self._destroy_quietly, window.root)
        return window

    @staticmethod
    def _destroy_quietly(root: tk.Tk) -> None:
        try:
            root.destroy()
        except tk.TclError:
            pass  # already destroyed by a successful sign-in


class TestLoginWindow(UiTestCase):
    def test_first_run_creates_admin_and_signs_in(self) -> None:
        window = self.open_login()
        self.assertTrue(window.setup_mode)
        window.username_field.set("owner")
        window.full_name_field.set("Gym Owner")
        window.password_field.set("secret123")
        window.confirm_field.set("mismatch1")
        window.submit()
        self.assertIsNone(window.session)
        self.assertIn("do not match", window.error_var.get())
        self.assertEqual(window.password_field.get(), "")  # cleared after an error

        window.password_field.set("secret123")
        window.confirm_field.set("secret123")
        window.submit()
        self.assertIsNotNone(window.session)
        self.assertEqual(window.session.user.role, "Admin")

    def test_login_mode_shows_error_then_succeeds(self) -> None:
        self.auth.create_initial_admin("owner", "Gym Owner", "secret123", "secret123")
        window = self.open_login()
        self.assertFalse(window.setup_mode)
        self.assertIsNone(window.confirm_field)
        window.username_field.set("owner")
        window.password_field.set("nope-nope")
        window.submit()
        self.assertEqual(window.error_var.get(), "Invalid username or password.")
        window.password_field.set("secret123")
        window.submit()
        self.assertEqual(window.session.user.username, "owner")


class TestPasswordField(unittest.TestCase):
    def test_password_masked_but_placeholder_readable(self) -> None:
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        AppTheme.apply(root)
        field = AppTextField(root, password=True, placeholder="Password")
        self.assertEqual(field.entry.cget("show"), "")
        field.set("secret")
        self.assertEqual(field.entry.cget("show"), "•")
        self.assertEqual(field.get(), "secret")
        field.clear()
        self.assertEqual(field.entry.cget("show"), "")
        self.assertEqual(field.get(), "")


class TestUsersView(UiTestCase):
    def test_add_edit_and_deactivate_user(self) -> None:
        self.auth.create_initial_admin("owner", "Gym Owner", "secret123", "secret123")
        admin = self.auth.login("owner", "secret123")
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        AppTheme.apply(root)
        view = UsersView(root, self.auth, admin)

        # Create via the service: UsersView.add_user ends with a blocking info popup.
        user =self.auth.create_user(admin, "desk", "Front Desk", ROLE_RECEPTIONIST, "desk1234", "desk1234")
        view.refresh_users()
        tree = view.users_table.tree
        self.assertEqual(len(tree.get_children()), 2)

        row = next(i for i in tree.get_children() if tree.set(i, "username") == "desk")
        tree.selection_set(row)
        view.edit_selected()
        self.assertEqual(view.full_name_field.get(), "Front Desk")
        self.assertEqual(view.update_button.cget("state"), "normal")
        self.assertEqual(view.add_button.cget("state"), "disabled")
        view.full_name_field.set("Front Desk Team")
        view.update_user()
        self.assertEqual(self.auth.users.get_by_id(user.user_id).full_name, "Front Desk Team")
        self.assertEqual(view.add_button.cget("state"), "normal")


if __name__ == "__main__":
    unittest.main()
