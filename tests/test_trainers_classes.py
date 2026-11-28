"""Tests for trainers, personal training, payouts, classes and enrollments."""

from datetime import date
import os
import shutil
import tempfile
import unittest

from src.common.database import DatabaseConnection, initialize_schema
from src.features.classes.class_service import ClassService, parse_time, validate_class
from src.features.fees.fee_repository import FeeRepository
from src.features.members.member_model import MemberProfile
from src.features.members.member_repository import MemberRepository
from src.features.memberships.membership_service import MembershipService
from src.features.payments.payment_repository import PaymentRepository
from src.features.plans.plan_repository import PlanRepository, validate_plan
from src.features.reports.report_service import DateRange, ReportService
from src.features.trainers.trainer_service import TrainerService, validate_trainer


class TrainersTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = DatabaseConnection(os.path.join(self.tmp, "gym.db"))
        initialize_schema(self.db)
        self.today = date(2026, 3, 10)
        clock = lambda: self.today  # noqa: E731
        self.memberships = MembershipService(self.db, PlanRepository(self.db), clock=clock)
        self.trainers = TrainerService(self.db, clock=clock)
        self.classes = ClassService(self.db, self.memberships)
        self.fees = FeeRepository(self.db)
        self.payments = PaymentRepository(self.db)
        self.reports = ReportService(self.db, clock=clock)
        self.plan = self.memberships.plans.create(validate_plan("Monthly", "1", "months", "3000"))
        self.sara = self.trainers.create(validate_trainer("Sara Khan", "0300-1112233", "Yoga", "40,000"))
        self.omar = self.trainers.create(validate_trainer("Omar", "", "Strength", ""))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def member(self, name: str, plan: bool = True) -> int:
        mid, _ = self.memberships.create_member_with_plan(MemberProfile(name), self.plan if plan else None)
        return mid


class TestTrainers(TrainersTestCase):
    def test_validation(self) -> None:
        t = validate_trainer("  Sara   Khan ", "0300 1112233", " Yoga ", "40,000")
        self.assertEqual((t.name, t.specialization, t.monthly_salary), ("Sara Khan", "Yoga", 40000.0))
        for args in (("",), ("X", "12"), ("X", "", "", "abc"), ("X", "", "", "-1")):
            with self.assertRaises(ValueError):
                validate_trainer(*args)

    def test_personal_training_creates_fee_and_can_end(self) -> None:
        ali = self.member("Ali")
        a = self.trainers.assign(ali, self.sara, months=3, monthly_fee=5000)
        self.assertEqual((a.start_date, a.end_date, a.status), ("2026-03-10", "2026-06-09", "Active"))
        fee = self.fees.get_by_id(a.fee_id)
        self.assertEqual((fee.fee_name, fee.total_amount, fee.due_date), ("Personal Training", 15000.0, "2026-03-10"))
        self.assertIn("Sara Khan", fee.notes)
        with self.assertRaisesRegex(ValueError, "already trains"):
            self.trainers.assign(ali, self.sara, months=1, monthly_fee=5000, start=date(2026, 4, 1))
        self.assertEqual([c.member_name for c in self.trainers.trainer_clients(self.sara)], ["Ali"])
        summary = {s.trainer.name: s.active_clients for s in self.trainers.summaries()}
        self.assertEqual(summary, {"Sara Khan": 1, "Omar": 0})

        ended, removed = self.trainers.end_assignment(a.assignment_id)
        self.assertTrue(removed)  # nothing paid -> fee removed
        self.assertEqual((ended.status, ended.end_date), ("Ended", "2026-03-10"))
        with self.assertRaises(ValueError):
            self.trainers.end_assignment(a.assignment_id)

    def test_ending_keeps_paid_fee(self) -> None:
        ali = self.member("Ali")
        a = self.trainers.assign(ali, self.sara, months=1, monthly_fee=5000)
        self.payments.record(a.fee_id, 1000, "Cash")
        _, removed = self.trainers.end_assignment(a.assignment_id)
        self.assertFalse(removed)
        self.assertIsNotNone(self.fees.get_by_id(a.fee_id))

    def test_inactive_trainer_cannot_take_clients_and_leaves_classes(self) -> None:
        cid = self.classes.create(validate_class("Yoga", self.sara, "Monday", "7:00", "8:00", "10"))
        moved = self.trainers.set_active(self.sara, False)
        self.assertEqual(moved, 1)
        self.assertIsNone(self.classes.get_by_id(cid).trainer_id)
        with self.assertRaisesRegex(ValueError, "not an active trainer"):
            self.trainers.assign(self.member("Ali"), self.sara, 1, 5000)

    def test_payouts_and_reports(self) -> None:
        self.trainers.record_payout(self.sara, "2026-02", 40000, by="owner")
        self.trainers.record_payout(self.sara, "2026-03", 20000, by="owner")
        with self.assertRaises(ValueError):
            self.trainers.record_payout(self.sara, "2026-13", 100)
        self.assertEqual(self.trainers.paid_for_period(self.sara, "2026-03"), 20000.0)
        ali = self.member("Ali")
        fee_id = self.fees.get_member_fees(ali)[0].fee_id
        self.payments.record(fee_id, 3000, "Cash", payment_date="2026-03-05")

        rng = DateRange(date(2026, 3, 1), date(2026, 3, 31))
        payouts = self.reports.build("trainer_payouts", rng)
        self.assertEqual(len(payouts.rows), 2)  # both paid "today"
        profit = self.reports.build("profit_monthly", rng)
        self.assertEqual(profit.rows[0], ("Mar 2026", "PKR 3,000.00", "PKR 60,000.00", "PKR -57,000.00"))
        self.trainers.assign(ali, self.omar, 1, 2000)
        clients = self.reports.build("trainer_clients")
        self.assertEqual([(r[0], r[2]) for r in clients.rows], [("Omar", "Ali")])


class TestClasses(TrainersTestCase):
    def test_time_and_class_validation(self) -> None:
        self.assertEqual([parse_time(t, "x") for t in ("7:00", "07:30", "1930", "6.45")],
                         ["07:00", "07:30", "19:30", "06:45"])
        for bad in ("25:00", "7", "abc"):
            with self.assertRaises(ValueError):
                parse_time(bad, "x")
        with self.assertRaisesRegex(ValueError, "after the start"):
            validate_class("Yoga", None, "Monday", "8:00", "7:00", "10")
        with self.assertRaises(ValueError):
            validate_class("Yoga", None, "Funday", "7:00", "8:00", "10")
        with self.assertRaises(ValueError):
            validate_class("Yoga", None, "Monday", "7:00", "8:00", "0")

    def test_trainer_cannot_be_double_booked(self) -> None:
        self.classes.create(validate_class("Yoga", self.sara, "Monday", "07:00", "08:00", "10"))
        with self.assertRaisesRegex(ValueError, "already teaches Yoga"):
            self.classes.create(validate_class("Pilates", self.sara, "Monday", "07:30", "08:30", "10"))
        # Back-to-back is fine, another day is fine, another trainer is fine.
        self.classes.create(validate_class("Pilates", self.sara, "Monday", "08:00", "09:00", "10"))
        self.classes.create(validate_class("Pilates", self.sara, "Tuesday", "07:30", "08:30", "10"))
        self.classes.create(validate_class("HIIT", self.omar, "Monday", "07:30", "08:30", "10"))
        week = self.classes.schedule()
        self.assertEqual([c.name for c in week[0]], ["Yoga", "HIIT", "Pilates"])
        self.assertEqual([c.name for c in week[1]], ["Pilates"])

    def test_enrollment_rules(self) -> None:
        cid = self.classes.create(validate_class("Spin", None, "Friday", "18:00", "19:00", "2"))
        a, b, c = self.member("A"), self.member("B"), self.member("C")
        walk_in = self.member("Walk", plan=False)
        self.classes.enroll(cid, a)
        with self.assertRaisesRegex(ValueError, "already in the class"):
            self.classes.enroll(cid, a)
        with self.assertRaisesRegex(ValueError, "current plan"):
            self.classes.enroll(cid, walk_in)
        full = self.classes.enroll(cid, b)
        self.assertTrue(full.is_full)
        with self.assertRaisesRegex(ValueError, "full"):
            self.classes.enroll(cid, c)
        with self.assertRaisesRegex(ValueError, "below the 2"):
            self.classes.update(cid, validate_class("Spin", None, "Friday", "18:00", "19:00", "1"))
        self.assertTrue(self.classes.unenroll(cid, a))
        self.classes.enroll(cid, c)
        self.assertEqual([r.name for r in self.classes.roster(cid)], ["B", "C"])
        self.assertEqual([k.name for k in self.classes.member_classes(c)], ["Spin"])
        self.classes.set_active(cid, False)
        with self.assertRaisesRegex(ValueError, "not running"):
            self.classes.enroll(cid, a)
        MemberRepository(self.db).delete(b)
        self.assertEqual([r.name for r in self.classes.roster(cid)], ["C"])


if __name__ == "__main__":
    unittest.main()
