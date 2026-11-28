"""Integration tests for the app shell: role-based routes, refresh behaviour and audit wiring."""

import os
import tempfile
import unittest

from src.common.database import DatabaseConnection, initialize_schema
from src.features.auth import passwords
from src.features.auth.auth_service import AuthService
from src.features.auth.permissions import ROLE_RECEPTIONIST
from src.features.settings.settings_service import apply_runtime_settings
from src.main import NAV_ITEMS, GymManagementApp


class AppTestCase(unittest.TestCase):
    role = "Admin"

    def setUp(self) -> None:
        self._iterations = passwords.DEFAULT_ITERATIONS
        passwords.DEFAULT_ITERATIONS = 1_000
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = DatabaseConnection(self.path)
        initialize_schema(self.db)
        self.auth = AuthService(self.db)
        self.auth.create_initial_admin("owner", "Gym Owner", "secret123", "secret123")
        session = self.auth.login("owner", "secret123")
        if self.role == ROLE_RECEPTIONIST:
            self.auth.create_user(session, "desk", "Front Desk", ROLE_RECEPTIONIST, "desk1234", "desk1234")
            session = self.auth.login("desk", "desk1234")
        self.app = GymManagementApp(self.auth, session)
        self.app.root.withdraw()

    def tearDown(self) -> None:
        passwords.DEFAULT_ITERATIONS = self._iterations
        try:
            self.app.root.destroy()
        except Exception:
            pass  # already closed (e.g. signed out by the test)
        apply_runtime_settings(None)  # the app pointed receipts/currency at this test's database
        os.remove(self.path)

    def seed_member_with_payment(self) -> int:
        mid = self.app.member_repo.create("Usman Tariq", "0301-7778899")
        fee_type_id = self.app.fee_repo.get_fee_types()[0].fee_type_id
        fee_id = self.app.fee_repo.assign_fee(mid, fee_type_id, 4000.0)
        self.app.payment_repo.record_payment(fee_id, 1500.0, "Cash")
        return mid


class TestAdminShell(AppTestCase):
    def test_admin_sees_every_route_and_views_refresh_when_shown(self) -> None:
        self.assertEqual([i.key for i in self.app.nav_items], [i.key for i in NAV_ITEMS])
        self.seed_member_with_payment()

        tables = {
            "members": "members_table",
            "fees": "fees_table",
            "history": "history_table",
            "search": "results_table",
        }
        for item in NAV_ITEMS:
            self.app.select_route(item.key)
            self.app.root.update_idletasks()
            self.assertEqual(self.app.sidebar.get_selected(), item.key)
            self.assertEqual(self.app.topbar_title_var.get(), item.label)
            if item.key in tables:
                table = getattr(self.app.view(item.key), tables[item.key])
                self.assertEqual(len(table.tree.get_children()), 1, item.key)

        self.app.select_route("dashboard")
        dashboard = self.app.view("dashboard")
        self.assertEqual(dashboard.total_members_card.value_var.get(), "1")
        self.assertEqual(dashboard.pending_count_card.value_var.get(), "1")

    def test_refresh_all_reloads_the_active_view(self) -> None:
        self.app.select_route("members")
        self.app.member_repo.create("Hina Malik", "0345-1234567")
        self.app.refresh_all()
        self.assertEqual(len(self.app.view("members").members_table.tree.get_children()), 1)

    def test_editing_member_keeps_phone_leading_zero_and_is_audited(self) -> None:
        mid = self.app.member_repo.create("Sufyan", "03000124703")
        self.app.select_route("members")
        members = self.app.view("members")
        tree = members.members_table.tree
        tree.selection_set(tree.get_children()[0])
        dialog = members.edit_selected()
        self.assertEqual(dialog.phone_field.get(), "03000124703")
        dialog.email_field.set("sufyan@example.com")
        self.assertEqual(dialog.save(), mid)
        member = self.app.member_repo.get_by_id(mid)
        self.assertEqual((member.phone, member.email), ("03000124703", "sufyan@example.com"))

        last = self.auth.audit_repo.get_recent(limit=1)[0]
        self.assertEqual((last.action, last.entity_id, last.username), ("member.update", mid, "owner"))

    def test_admin_has_destructive_actions(self) -> None:
        self.assertIsNotNone(self.app.view("members").delete_button)


class TestReceptionistShell(AppTestCase):
    role = ROLE_RECEPTIONIST

    def test_receptionist_routes_are_restricted(self) -> None:
        keys = [i.key for i in self.app.nav_items]
        self.assertEqual(
            keys, ["checkin", "members", "fees", "classes", "payments", "history", "search", "attendance", "help"]
        )
        self.assertEqual(self.app.home_route, "checkin")  # the desk opens on Check-in
        for hidden in ("dashboard", "users", "activity"):
            self.assertIsNone(self.app.view(hidden))
            self.app.select_route(hidden)  # ignored, not an error
            self.assertNotEqual(self.app.sidebar.get_selected(), hidden)

    def test_receptionist_cannot_delete_or_clear(self) -> None:
        mid = self.seed_member_with_payment()
        members = self.app.view("members")
        self.assertIsNone(members.delete_button)
        with self.assertRaises(PermissionError):
            members.delete_selected()
        with self.assertRaises(PermissionError):
            members.clear_all_data()
        with self.assertRaises(PermissionError):
            self.app.view("fees").export_fees()
        self.assertIsNotNone(self.app.member_repo.get_by_id(mid))

    def test_receptionist_actions_are_attributed(self) -> None:
        members = self.app.view("members")
        dialog = members.open_new_member_form()
        dialog.name_field.set("New Member")
        dialog.save()
        last = self.auth.audit_repo.get_recent(limit=1)[0]
        self.assertEqual((last.action, last.username), ("member.create", "desk"))


if __name__ == "__main__":
    unittest.main()
