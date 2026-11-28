"""Integration tests verifying GymManagementApp sidebar shell and all 7 routes."""

import os
import tempfile
import unittest

from src.main import GymManagementApp, NAV_ITEMS


class TestAppNavigation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.app = GymManagementApp(db_path=self._tmp.name)
        self.app.root.withdraw()

    def tearDown(self) -> None:
        if self.app.root.winfo_exists():
            self.app.root.destroy()
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def test_all_seven_routes_mounted_and_refresh_cleanly(self) -> None:
        self.assertEqual(len(NAV_ITEMS), 7)

        mid = self.app.member_repo.create("Usman Tariq", "0301-7778899")
        fee_type_id = self.app.fee_repo.get_fee_types()[0].fee_type_id
        fee_id = self.app.fee_repo.assign_fee(mid, fee_type_id, 4000.0)
        self.app.payment_repo.record_payment(fee_id, 1500.0, "Cash")

        # Each view reloads when it is shown, so visiting a route shows fresh data.
        expected_rows = {
            "members": lambda: self.app.member_view.members_table,
            "fees": lambda: self.app.fees_view.fees_table,
            "history": lambda: self.app.history_view.history_table,
            "search": lambda: self.app.search_view.results_table,
        }
        for item in NAV_ITEMS:
            self.app.select_route(item.key)
            self.app.root.update_idletasks()
            self.assertEqual(self.app.sidebar.get_selected(), item.key)
            self.assertEqual(self.app.topbar_title_var.get(), item.label)
            if item.key in expected_rows:
                table = expected_rows[item.key]()
                self.assertEqual(len(table.tree.get_children()), 1, item.key)

        self.app.select_route("dashboard")
        self.assertEqual(self.app.dashboard_view.total_members_card.value_var.get(), "1")
        self.assertEqual(self.app.dashboard_view.pending_count_card.value_var.get(), "1")

    def test_refresh_all_reloads_the_active_view(self) -> None:
        self.app.select_route("members")
        self.app.member_repo.create("Hina Malik", "0345-1234567")
        self.app.refresh_all()
        self.assertEqual(len(self.app.member_view.members_table.tree.get_children()), 1)

    def test_editing_member_keeps_phone_leading_zero(self) -> None:
        mid = self.app.member_repo.create("Sufyan", "03000124703")
        self.app.select_route("members")
        tree = self.app.member_view.members_table.tree
        tree.selection_set(tree.get_children()[0])
        self.app.member_view.edit_selected()
        self.assertEqual(self.app.member_view.phone_field.get(), "03000124703")
        self.app.member_view.update_member()
        self.assertEqual(self.app.member_repo.get_by_id(mid).phone, "03000124703")

if __name__ == "__main__":
    unittest.main()
