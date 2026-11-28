"""Tests for check-in rules, visits and attendance reports."""

from datetime import date, datetime, timedelta
import os
import tempfile
import unittest

from src.common.database import DatabaseConnection, initialize_schema
from src.features.attendance.attendance_service import AttendanceService, CheckInBlocked
from src.features.auth import passwords
from src.features.auth.auth_service import AuthService
from src.features.members.member_model import MemberProfile
from src.features.members.member_repository import MemberRepository
from src.features.memberships.membership_service import MembershipService
from src.features.payments.payment_repository import PaymentRepository
from src.features.fees.fee_repository import FeeRepository
from src.features.plans.plan_repository import PlanRepository, validate_plan


class Clock:
    """One clock for both services: datetime for attendance, date for memberships."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def dt(self) -> datetime:
        return self.now

    def day(self) -> date:
        return self.now.date()

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


class AttendanceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._iterations = passwords.DEFAULT_ITERATIONS
        passwords.DEFAULT_ITERATIONS = 1_000
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = DatabaseConnection(self.path)
        initialize_schema(self.db)
        self.clock = Clock(datetime(2026, 3, 2, 7, 30))
        self.memberships = MembershipService(self.db, PlanRepository(self.db), clock=self.clock.day)
        self.attendance = AttendanceService(self.db, self.memberships, clock=self.clock.dt)
        self.members = MemberRepository(self.db)
        self.fees = FeeRepository(self.db)
        self.payments = PaymentRepository(self.db)
        auth = AuthService(self.db)
        auth.create_initial_admin("owner", "Owner", "secret123", "secret123")
        self.user = auth.login("owner", "secret123").user
        self.monthly = self.memberships.plans.create(validate_plan("Monthly", "1", "months", "3000"))

    def tearDown(self) -> None:
        passwords.DEFAULT_ITERATIONS = self._iterations
        os.remove(self.path)

    def member(self, name="Ali Raza", phone="0300-1234567", plan=True, pay=True):
        mid, result = self.memberships.create_member_with_plan(
            MemberProfile(name=name, phone=phone), self.monthly if plan else None
        )
        if plan and pay:
            self.payments.record_payment(result.fee_id, 3000.0, "Cash")
        return self.members.get_by_id(mid)


class TestCheckIn(AttendanceTestCase):
    def test_active_member_checks_in_and_out(self) -> None:
        ali = self.member()
        a = self.attendance.assess(ali)
        self.assertFalse(a.blocked)
        self.assertEqual(a.warnings, ())
        visit = self.attendance.check_in(ali, self.user)
        self.assertEqual((visit.time_in, visit.recorded_by_name, visit.is_open), ("07:30", "owner", True))
        self.assertEqual(self.attendance.assess(ali).open_visit.attendance_id, visit.attendance_id)

        with self.assertRaisesRegex(ValueError, "already checked in since 07:30"):
            self.attendance.check_in(ali, self.user)

        self.clock.advance(hours=1, minutes=25)
        out = self.attendance.check_out(visit.attendance_id)
        self.assertEqual((out.time_out, out.duration_label), ("08:55", "1h 25m"))
        with self.assertRaises(ValueError):
            self.attendance.check_out(visit.attendance_id)
        # A second visit the same day is fine once checked out.
        self.attendance.check_in(ali, self.user)
        self.assertEqual(len(self.attendance.visits_on()), 2)

    def test_open_visit_from_yesterday_does_not_block_today(self) -> None:
        ali = self.member()
        self.attendance.check_in(ali, self.user)
        self.clock.advance(days=1)
        self.assertIsNone(self.attendance.assess(ali).open_visit)
        self.attendance.check_in(ali, self.user)

    def test_member_without_running_plan_is_blocked_unless_overridden(self) -> None:
        walk_in = self.member("Walk In", "0311-0000000", plan=False)
        assessment = self.attendance.assess(walk_in)
        self.assertTrue(assessment.blocked)
        self.assertIn("no membership plan", assessment.block_reason)
        with self.assertRaises(CheckInBlocked):
            self.attendance.check_in(walk_in, self.user)
        visit = self.attendance.check_in(walk_in, self.user, override_reason="Paying at the desk")
        self.assertEqual(visit.override_reason, "Paying at the desk")

    def test_expired_and_frozen_are_blocked(self) -> None:
        ali = self.member()
        self.clock.advance(days=40)
        self.assertIn("expired", self.attendance.assess(ali).block_reason)

        sara = self.member("Sara", "0321-0000000")
        current = self.memberships.current_membership(sara.member_id)
        self.memberships.freeze(current.membership_id)
        self.assertIn("frozen", self.attendance.assess(sara).block_reason)

    def test_overdue_and_expiring_are_warnings_only(self) -> None:
        ali = self.member(pay=False)  # fee due on start day
        self.clock.advance(days=25)  # 2026-03-27; plan ends 2026-04-01
        a = self.attendance.assess(ali)
        self.assertFalse(a.blocked)
        self.assertEqual(a.overdue_amount, 3000.0)
        self.assertTrue(any("Overdue fees" in w for w in a.warnings))
        self.assertTrue(any("Plan ends in 6 days" in w for w in a.warnings))
        self.attendance.check_in(ali, self.user)

    def test_find_members_by_id_phone_name_and_cnic(self) -> None:
        ali = self.member()
        self.memberships.create_member_with_plan(
            MemberProfile(name="Bilal", phone="+92 333 7654321", cnic="35202-1234567-1"))
        self.assertEqual(self.attendance.find_members(str(ali.member_id))[0].member_id, ali.member_id)
        self.assertEqual([m.name for m in self.attendance.find_members("03337654321")], ["Bilal"])
        self.assertEqual([m.name for m in self.attendance.find_members("ali r")], ["Ali Raza"])
        self.assertEqual([m.name for m in self.attendance.find_members("1234567-1")], ["Bilal"])
        self.assertEqual(self.attendance.find_members("  "), [])

    def test_deleting_member_removes_visits(self) -> None:
        ali = self.member()
        self.attendance.check_in(ali, self.user)
        self.members.delete(ali.member_id)
        self.assertEqual(self.attendance.visits_on(), [])


class TestReports(AttendanceTestCase):
    def test_daily_monthly_and_inactive(self) -> None:
        ali = self.member()
        sara = self.member("Sara", "0321-0000000")
        self.member("Never Came", "0345-0000000")
        self.attendance.check_in(ali, self.user)
        self.attendance.check_in(sara, self.user)
        self.clock.advance(days=1)
        self.attendance.check_in(ali, self.user)

        daily = self.attendance.daily_counts(days=7)
        self.assertEqual(len(daily), 7)
        self.assertEqual((daily[0].day, daily[0].visits), ("2026-03-03", 1))
        self.assertEqual((daily[1].day, daily[1].visits, daily[1].unique_members), ("2026-03-02", 2, 2))
        self.assertEqual(daily[2].visits, 0)

        monthly = self.attendance.monthly_counts(months=3)
        self.assertEqual([m.day for m in monthly], ["2026-03", "2026-02", "2026-01"])
        self.assertEqual((monthly[0].visits, monthly[0].unique_members), (3, 2))

        # Day 16 after the last visits: Sara (15 days) and Never Came (registered 16 days ago) are inactive.
        self.clock.advance(days=15)
        self.attendance.check_in(ali, self.user)
        inactive = {m.name: m.days_since for m in self.attendance.inactive_members()}
        self.assertEqual(inactive, {"Never Came": None, "Sara": 16})

    def test_inactive_ignores_new_and_expired_members(self) -> None:
        self.member("Brand New")
        self.assertEqual(self.attendance.inactive_members(), [])
        self.clock.advance(days=60)
        self.assertEqual(self.attendance.inactive_members(), [])  # plan expired: not "inactive"


if __name__ == "__main__":
    unittest.main()
