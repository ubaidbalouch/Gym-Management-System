"""UI tests for the Check-in desk, the Attendance report and the member Visits section."""

import unittest

from src.features.auth.permissions import ROLE_RECEPTIONIST
from src.features.members.member_model import MemberProfile
from src.features.plans.plan_repository import validate_plan
from tests.test_app_navigation import AppTestCase


class CheckInUiTestCase(AppTestCase):
    def setUp(self) -> None:
        super().setUp()
        plan = self.app.plan_repo.create(validate_plan("Monthly", "1", "months", "3000"))
        ms = self.app.memberships
        self.ali_id, result = ms.create_member_with_plan(MemberProfile("Ali Raza", "0300-1234567"), plan)
        self.app.payment_repo.record_payment(result.fee_id, 3000.0, "Cash")
        self.walk_in_id, _ = ms.create_member_with_plan(MemberProfile("Walk In", "0311-7654321"))
        self.app.select_route("checkin")
        self.desk = self.app.view("checkin")

    def find(self, term: str) -> None:
        self.desk.search_field.set(term)
        self.desk.search()


class TestCheckInDesk(CheckInUiTestCase):
    def test_find_check_in_and_check_out(self) -> None:
        self.find("0300 1234567")
        self.assertEqual(self.desk.assessment.member.member_id, self.ali_id)
        self.assertEqual(self.desk.status_chip.cget("text"), "Active")
        self.assertEqual(self.desk.check_in_button.cget("state"), "normal")
        self.assertEqual(self.desk.check_out_button.cget("state"), "disabled")

        self.desk.check_in()
        self.assertIn("Ali Raza checked in", self.desk.feedback.cget("text"))
        self.assertIsNone(self.desk.assessment)  # desk cleared for the next member
        self.assertEqual(self.desk.search_field.get(), "")
        tree = self.desk.today_table.tree
        self.assertEqual(len(tree.get_children()), 1)
        self.assertEqual(tree.set(tree.get_children()[0], "out"), "in gym")
        self.assertIn("1 in the gym now", self.desk.count_label.cget("text"))

        # Same member again: check-in disabled, check-out offered.
        self.find(str(self.ali_id))
        self.assertEqual(self.desk.check_in_button.cget("state"), "disabled")
        self.assertEqual(self.desk.check_out_button.cget("state"), "normal")
        self.desk.check_out_selected_member()
        self.assertIn("checked out", self.desk.feedback.cget("text"))
        self.assertIn("0 in the gym now", self.desk.count_label.cget("text"))

    def test_blocked_member_needs_admin_override_with_reason(self) -> None:
        self.find("Walk In")
        self.assertIn("no membership plan", self.desk.block_label.cget("text"))
        self.assertEqual(self.desk.check_in_button.cget("state"), "disabled")
        self.assertEqual(self.desk.override_button.cget("state"), "normal")
        self.desk.override_check_in(reason="Trial session")
        self.assertIn("(override)", self.desk.feedback.cget("text"))
        last = self.auth.audit_repo.get_recent(limit=1)[0]
        self.assertEqual((last.action, last.details), ("attendance.override", "Trial session"))

    def test_multiple_matches_and_no_match(self) -> None:
        self.find("zzz")
        self.assertIn("No member found", self.desk.feedback.cget("text"))
        self.find("a")  # Ali Raza and Walk In
        self.assertIsNone(self.desk.assessment)
        self.assertEqual(len(self.desk.matches_table.tree.get_children()), 2)
        self.desk.select_member_id(self.walk_in_id)
        self.assertEqual(self.desk.assessment.member.name, "Walk In")

    def test_report_and_member_visits(self) -> None:
        self.find("Ali")
        self.desk.check_in()
        self.app.select_route("attendance")
        report = self.app.view("attendance")
        self.assertEqual(report.today_card.value_var.get(), "1")
        first = report.daily_table.tree.get_children()[0]
        self.assertEqual(report.daily_table.tree.set(first, "visits"), "1")
        report.show("monthly")
        report.show("inactive")

        self.app.select_route("members")
        members = self.app.view("members")
        tree = members.members_table.tree
        tree.selection_set(next(i for i in tree.get_children() if tree.set(i, "id") == str(self.ali_id)))
        details = members.open_selected_details()
        details.show_section("visits")
        self.assertEqual(len(details.visits_table.tree.get_children()), 1)
        details.destroy()


class TestReceptionistDesk(CheckInUiTestCase):
    role = ROLE_RECEPTIONIST

    def test_receptionist_cannot_override(self) -> None:
        self.assertEqual(self.app.home_route, "checkin")
        self.assertIsNone(self.desk.override_button)
        self.find("Walk In")
        with self.assertRaises(PermissionError):
            self.desk.override_check_in(reason="please")
        self.find("Ali")
        self.desk.check_in()
        visit = self.app.attendance.visits_on()[0]
        self.assertEqual(visit.recorded_by_name, "desk")


if __name__ == "__main__":
    unittest.main()
