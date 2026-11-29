"""UI tests for the Members screen, member form, plan dialogs, details dialog and Plans screen."""

import unittest
from unittest import mock

from src.features.auth.permissions import ROLE_RECEPTIONIST
from src.features.memberships.subscribe_dialog import SubscribeDialog
from src.features.plans.plan_repository import validate_plan
from tests.test_app_navigation import AppTestCase

DETAILS = "src.features.members.member_details_dialog"


class MembershipUiTestCase(AppTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.monthly = self.app.plan_repo.create(validate_plan("Monthly", "1", "months", "3000", "1000"))
        self.app.select_route("members")
        self.members = self.app.view("members")

    def add_member(self, name: str, phone: str = "", plan: bool = True) -> int:
        dialog = self.members.open_new_member_form()
        dialog.name_field.set(name)
        dialog.phone_field.set(phone)
        if plan:
            label = next(k for k in dialog._plans if k.startswith(f"{self.monthly} - "))
            dialog.plan_dropdown.set(label)
            dialog.discount_field.set("500")
        member_id = dialog.save()
        self.assertIsNotNone(member_id, dialog.error_var.get())
        return member_id

    def select_member(self, member_id: int) -> None:
        tree = self.members.members_table.tree
        row = next(i for i in tree.get_children() if tree.set(i, "id") == str(member_id))
        tree.selection_set(row)


class TestMembersScreen(MembershipUiTestCase):
    def test_new_member_with_plan_shows_status_and_fees(self) -> None:
        member_id = self.add_member("Hamza Ali", "0300-1112233")
        tree = self.members.members_table.tree
        row = tree.get_children()[0]
        self.assertEqual(tree.set(row, "status"), "Active")
        self.assertEqual(tree.set(row, "plan"), "Monthly")
        fees = {f.fee_name: f.total_amount for f in self.app.fee_repo.get_member_fees(member_id)}
        self.assertEqual(fees, {"Membership Fee": 2500.0, "Admission Fee": 1000.0})
        actions = [e.action for e in self.auth.audit_repo.get_recent(limit=2)]
        self.assertEqual(actions, ["membership.create", "member.create"])

    def test_form_shows_field_error_and_keeps_dialog_open(self) -> None:
        self.add_member("First", "0300-1112233", plan=False)
        dialog = self.members.open_new_member_form()
        dialog.name_field.set("Second")
        dialog.phone_field.set("+92 300 1112233")
        self.assertIsNone(dialog.save())
        self.assertIn("already belongs to First", dialog.error_var.get())
        self.assertTrue(dialog.winfo_exists())
        dialog.cnic_field.set("123")
        dialog.phone_field.set("0311-0000000")
        self.assertIsNone(dialog.save())
        self.assertIn("CNIC", dialog.error_var.get())
        dialog.destroy()

    def test_search_and_status_filter(self) -> None:
        self.add_member("Ayesha Khan", "0321-1234567")
        self.add_member("Bilal", "0333-7654321", plan=False)
        tree = self.members.members_table.tree
        self.members.status_filter.select("No Plan")
        self.assertEqual([tree.set(i, "name") for i in tree.get_children()], ["Bilal"])
        self.members.status_filter.select("All")
        self.members.search_field.set("1234567")
        self.members.refresh_members_list()
        self.assertEqual([tree.set(i, "name") for i in tree.get_children()], ["Ayesha Khan"])


class TestMemberDetails(MembershipUiTestCase):
    def test_renew_freeze_unfreeze_cancel(self) -> None:
        member_id = self.add_member("Sara", "0345-0000001")
        self.select_member(member_id)
        details = self.members.open_selected_details()
        self.assertEqual(details.membership_chip.cget("text"), "Active")

        dialog = SubscribeDialog(details, details.member, self.app.memberships, self.app.session,
                                 on_saved=lambda _r: details._changed())
        result = dialog.save()
        self.assertIsNotNone(result, dialog.error_var.get())
        self.assertEqual(len(details.membership_table.tree.get_children()), 2)
        self.assertIsNone(result.admission_fee_id)  # renewal: no second admission fee

        with mock.patch(f"{DETAILS}.ask_confirm", return_value=True):
            details._toggle_freeze()
        self.assertEqual(details.membership_chip.cget("text"), "Frozen")
        self.assertEqual(details.freeze_button.cget("text"), "Unfreeze")
        with mock.patch(f"{DETAILS}.show_info"):
            details._toggle_freeze()
        self.assertEqual(details.freeze_button.cget("text"), "Freeze")

        tree = details.membership_table.tree
        tree.selection_set(tree.get_children()[0])  # newest (the renewal)
        with mock.patch(f"{DETAILS}.ask_confirm", return_value=True):
            details._cancel_selected()
        statuses = [tree.set(i, "status") for i in tree.get_children()]
        self.assertIn("Cancelled", statuses)
        self.assertEqual(self.auth.audit_repo.get_recent(limit=1)[0].action, "membership.cancel")
        details.destroy()


class TestPlansScreen(MembershipUiTestCase):
    def test_add_and_edit_plan(self) -> None:
        self.app.select_route("plans")
        plans = self.app.view("plans")
        plans.name_field.set("Quarterly")
        plans.duration_field.set("3")
        plans.price_field.set("8000")
        plans.add_plan()
        tree = plans.plans_table.tree
        names = [tree.set(i, "name") for i in tree.get_children()]
        self.assertIn("Quarterly", names)
        row = next(i for i in tree.get_children() if tree.set(i, "name") == "Quarterly")
        self.assertEqual(tree.set(row, "length"), "3 months")
        tree.selection_set(row)
        plans.edit_selected()
        plans.price_field.set("7500")
        plans.update_plan()
        row = next(i for i in tree.get_children() if tree.set(i, "name") == "Quarterly")
        self.assertEqual(tree.set(row, "price"), "PKR 7,500.00")


class TestReceptionistMemberships(MembershipUiTestCase):
    role = ROLE_RECEPTIONIST

    def test_receptionist_can_sell_plans_but_not_cancel_or_manage_plans(self) -> None:
        self.assertIsNone(self.app.view("plans"))
        member_id = self.add_member("Desk Sale", "0300-5550000")
        self.select_member(member_id)
        details = self.members.open_selected_details()
        self.assertIsNotNone(details.freeze_button)
        self.assertIsNone(details.cancel_button)
        with self.assertRaises(PermissionError):
            details._cancel_selected()
        details.destroy()


if __name__ == "__main__":
    unittest.main()
