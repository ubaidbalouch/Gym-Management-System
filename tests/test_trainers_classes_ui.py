"""UI tests for the Trainers screen, Classes timetable/roster and personal training in member details."""

import unittest
from unittest import mock

from src.features.auth.permissions import ROLE_RECEPTIONIST
from src.features.classes.class_service import validate_class
from src.features.members.member_model import MemberProfile
from src.features.plans.plan_repository import validate_plan
from src.features.trainers.trainer_service import validate_trainer
from tests.test_app_navigation import AppTestCase

DETAILS = "src.features.members.member_details_dialog"


class TrainingUiTestCase(AppTestCase):
    def setUp(self) -> None:
        super().setUp()
        plan = self.app.plan_repo.create(validate_plan("Monthly", "1", "months", "3000"))
        self.ali, _ = self.app.memberships.create_member_with_plan(MemberProfile("Ali Raza", "0300-1234567"), plan)
        self.sara = self.app.trainers.create(validate_trainer("Sara Khan", "", "Yoga", "40000"))
        self.yoga = self.app.classes.create(validate_class("Yoga", self.sara, "Monday", "07:00", "08:00", "1"))

    def select_member_row(self, member_id: int) -> None:
        self.app.select_route("members")
        tree = self.app.view("members").members_table.tree
        tree.selection_set(next(i for i in tree.get_children() if tree.set(i, "id") == str(member_id)))


class TestTrainersScreen(TrainingUiTestCase):
    def test_add_trainer_and_record_salary(self) -> None:
        self.app.select_route("trainers")
        view = self.app.view("trainers")
        view.name_field.set("Omar")
        view.salary_field.set("30000")
        view.add()
        tree = view.table.tree
        row = next(i for i in tree.get_children() if tree.set(i, "name") == "Omar")
        self.assertEqual(tree.set(row, "salary"), "PKR 30,000.00")
        sara_row = next(i for i in tree.get_children() if tree.set(i, "name") == "Sara Khan")
        self.assertEqual(tree.set(sara_row, "classes"), "1")
        tree.selection_set(sara_row)
        self.assertIsNotNone(view.record_salary(amount="40,000"))
        sara_row = next(i for i in tree.get_children() if tree.set(i, "name") == "Sara Khan")
        self.assertEqual(tree.set(sara_row, "paid"), "PKR 40,000.00")
        self.assertEqual(self.auth.audit_repo.get_recent(limit=1)[0].action, "trainer.payout")


class TestClassesScreen(TrainingUiTestCase):
    def test_timetable_enroll_and_capacity(self) -> None:
        self.app.select_route("classes")
        view = self.app.view("classes")
        view.select_class(self.yoga)
        self.assertIn("Yoga — Monday 07:00–08:00", view.class_title.cget("text"))
        view.enroll_field.set("0300 1234567")
        view.enroll_from_field()
        self.assertIn("Ali Raza enrolled", view.feedback.cget("text"))
        self.assertEqual(len(view.roster_table.tree.get_children()), 1)

        bilal, _ = self.app.memberships.create_member_with_plan(
            MemberProfile("Bilal"), self.app.plan_repo.get_all()[0].plan_id)
        view.enroll_field.set(str(bilal))
        view.enroll_from_field()
        self.assertIn("full", view.feedback.cget("text"))

        tree = view.roster_table.tree
        tree.selection_set(tree.get_children()[0])
        view.remove_selected()
        self.assertEqual(len(tree.get_children()), 0)

    def test_admin_creates_and_deactivates_class(self) -> None:
        self.app.select_route("classes")
        view = self.app.view("classes")
        dialog = view.new_class()
        dialog.name_field.set("HIIT")
        dialog.day_dropdown.set("Monday")
        dialog.trainer_dropdown.set(next(k for k in dialog._trainers if "Sara" in k))
        dialog.start_field.set("07:30")
        dialog.end_field.set("08:30")
        dialog.capacity_field.set("12")
        self.assertIsNone(dialog.save())
        self.assertIn("already teaches Yoga", dialog.error_var.get())
        dialog.start_field.set("08:00")
        dialog.end_field.set("09:00")
        class_id = dialog.save()
        self.assertEqual(view.selected.class_id, class_id)
        view.deactivate_selected_class(confirm=False)
        self.assertIsNone(view.selected)
        self.assertNotIn("HIIT", [c.name for c in self.app.classes.get_all()])


class TestPersonalTrainingInDetails(TrainingUiTestCase):
    def test_assign_and_end_from_member_details(self) -> None:
        self.app.classes.enroll(self.yoga, self.ali)
        self.select_member_row(self.ali)
        details = self.app.view("members").open_selected_details()
        details.show_section("training")
        self.assertIn("Yoga (Mon 07:00)", details.classes_label.cget("text"))

        from src.features.trainers.assign_dialog import AssignTrainerDialog
        dialog = AssignTrainerDialog(details, details.member, self.app.trainers, self.app.session,
                                     on_saved=lambda _a: details._changed())
        dialog.months_dropdown.set("3")
        dialog.fee_field.set("5000")
        assignment = dialog.save()
        self.assertIsNotNone(assignment, dialog.error_var.get())
        tree = details.pt_table.tree
        self.assertEqual(tree.set(tree.get_children()[0], "trainer"), "Sara Khan")
        fee_names = [f.fee_name for f in self.app.fee_repo.get_member_fees(self.ali)]
        self.assertIn("Personal Training", fee_names)

        tree.selection_set(tree.get_children()[0])
        details._end_assignment(confirm=False)
        self.assertEqual(tree.set(tree.get_children()[0], "status"), "Ended")
        self.assertNotIn("Personal Training", [f.fee_name for f in self.app.fee_repo.get_member_fees(self.ali)])
        details.destroy()


class TestReceptionistTraining(TrainingUiTestCase):
    role = ROLE_RECEPTIONIST

    def test_receptionist_enrolls_but_cannot_manage(self) -> None:
        self.assertIsNone(self.app.view("trainers"))
        self.app.select_route("classes")
        view = self.app.view("classes")
        self.assertFalse(hasattr(view, "new_class_button"))
        with self.assertRaises(PermissionError):
            view.deactivate_selected_class(confirm=False)
        view.select_class(self.yoga)
        view.enroll_field.set(str(self.ali))
        view.enroll_from_field()
        self.assertIn("enrolled", view.feedback.cget("text"))


if __name__ == "__main__":
    unittest.main()
