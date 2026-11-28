"""UI tests: Settings screen, backup/restore sign-out, sortable tables, calendar picker, shortcuts, Help."""

from datetime import date
import os
import shutil
import tempfile
import tkinter as tk
import unittest

from src.common.theme import AppTheme
from src.common.utils import format_pkr
from src.common.widgets import AppDateField, AppTable, TableColumn
from src.common.widgets.app_date_picker import AppDatePickerDialog
from src.features.auth.permissions import ROLE_RECEPTIONIST
from src.features.settings.settings_service import apply_runtime_settings
from tests.test_app_navigation import AppTestCase


class TestSettingsScreen(AppTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(apply_runtime_settings, None)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.app.backups.folder = os.path.join(self.tmp, "backups")
        self.app.select_route("settings")
        self.view = self.app.view("settings")

    def test_save_general_settings_applies_everywhere(self) -> None:
        self.view.gym_name.set("Iron House")
        self.view.currency.set("aed")
        self.view.expiring_days.set("10")
        self.view.checkin_policy.set("Warn only (allow check-in)")
        self.assertTrue(self.view.save_general())
        self.assertEqual(self.app.settings.gym_profile().name, "Iron House")
        self.assertEqual(format_pkr(10), "AED 10.00")
        self.assertEqual(self.app.memberships.expiring_soon_days, 10)
        self.assertEqual(self.app.attendance.checkin_policy, "warn")
        self.assertEqual(self.auth.audit_repo.get_recent(limit=1)[0].action, "settings.update")

        self.view.gym_name.set(" ")
        from unittest import mock
        with mock.patch("src.features.settings.settings_view.show_error") as err:
            self.assertFalse(self.view.save_general())
        err.assert_called_once()

    def test_payment_methods_and_fee_types(self) -> None:
        self.view.method_field.set("SadaPay")
        self.view.add_method()
        self.assertIn("SadaPay", self.app.payment_repo.payment_methods())
        tree = self.view.methods_table.tree
        tree.selection_set(next(i for i in tree.get_children() if tree.set(i, "method") == "Easy Paisa"))
        self.view.remove_method()
        self.assertNotIn("Easy Paisa", self.app.payment_repo.payment_methods())
        # The Payments screen picks up the new list when shown.
        self.app.select_route("payments")
        self.assertIn("SadaPay", self.app.view("payments").payment_method_dropdown._items)

        self.app.select_route("settings")
        self.view.fee_type_field.set("Locker Rent")
        self.view.add_fee_type()
        self.assertIn("Locker Rent", [ft.fee_name for ft in self.app.fee_repo.get_fee_types()])

    def test_backup_and_restore_signs_out(self) -> None:
        path = self.view.backup_now()
        self.assertTrue(os.path.exists(path))
        self.app.member_repo.create("Added After Backup")
        self.assertTrue(self.view.restore(path, confirm=False))
        self.assertEqual(self.app.exit_reason, "logout")
        with self.assertRaises(tk.TclError):  # the main window was closed to sign out
            self.app.root.winfo_exists()
        self.assertEqual(self.app.member_repo.get_all(), [])  # data rolled back to the backup


class TestReceptionistSettings(AppTestCase):
    role = ROLE_RECEPTIONIST

    def test_no_settings_for_receptionist(self) -> None:
        self.assertIsNone(self.app.view("settings"))


class TestShortcutsAndHelp(AppTestCase):
    def test_shortcuts(self) -> None:
        self.app.shortcut_check_in()
        self.assertEqual(self.app.sidebar.get_selected(), "checkin")
        self.app.shortcut_find()
        self.assertEqual(self.app.sidebar.get_selected(), "members")
        self.app.shortcut_new_member()
        def walk(w):
            for child in w.winfo_children():
                yield child
                yield from walk(child)
        dialogs = [w for w in walk(self.app.root) if isinstance(w, tk.Toplevel)]
        self.assertTrue(dialogs)
        for d in dialogs:
            d.destroy()
        self.app.select_route("help")


class TestWidgets(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        AppTheme.apply(self.root)
        self.addCleanup(self.root.destroy)

    def test_table_sorts_money_dates_and_keeps_sort_on_reload(self) -> None:
        table = AppTable(self.root, columns=(TableColumn("name", "Name"), TableColumn("amount", "Amount"),
                                             TableColumn("date", "Date")))
        table.set_rows([("b", "PKR 1,500.00", "01-12-2026"), ("a", "PKR 300.00", "28-11-2026"), ("c", "—", "")])
        tree = table.tree
        names = lambda: [tree.set(i, "name") for i in tree.get_children()]  # noqa: E731
        table.sort_by(1)
        self.assertEqual(names(), ["a", "b", "c"])
        table.sort_by(1)  # toggle descending
        self.assertEqual(names(), ["c", "b", "a"])
        self.assertTrue(tree.heading("amount")["text"].endswith("▼"))
        table.sort_by(2, descending=False)
        self.assertEqual(names(), ["a", "b", "c"])
        table.set_rows([("z", "PKR 1.00", "02-01-2027"), ("y", "PKR 2.00", "01-01-2027")])
        self.assertEqual(names(), ["y", "z"])

    def test_calendar_picker(self) -> None:
        field = AppDateField(self.root)
        field.set("15-02-2028")
        picker = AppDatePickerDialog(field, initial_date_text=field.get(), on_select=field.set)
        self.assertEqual(picker.title_label.cget("text"), "February 2028")
        picker.shift(1)
        self.assertEqual(picker.title_label.cget("text"), "March 2028")
        picker.shift(-3)
        self.assertEqual(picker.title_label.cget("text"), "December 2027")
        filled = [c.cget("text") for c in picker._cells if c.cget("text")]
        self.assertEqual(len(filled), 31)
        picker.pick(date(2027, 12, 24))
        self.assertEqual(field.get(), "24-12-2027")


if __name__ == "__main__":
    unittest.main()
