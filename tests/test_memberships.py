"""Tests for plans, member profiles, memberships (subscribe/renew/freeze/cancel/expiry) and overdue fees."""

from datetime import date, timedelta
import os
import tempfile
import unittest

from src.common.database import DatabaseConnection, initialize_schema
from src.common.utils import add_months
from src.features.fees.fee_repository import FeeRepository
from src.features.members.member_model import MemberProfile
from src.features.members.member_repository import MemberRepository
from src.features.members.member_validation import ProfileError, phone_digits, validate_profile
from src.features.memberships.membership_service import MembershipService
from src.features.payments.payment_repository import PaymentRepository
from src.features.plans.plan_repository import PlanRepository, validate_plan


class Clock:
    def __init__(self, today: date) -> None:
        self.today = today

    def __call__(self) -> date:
        return self.today

    def advance(self, days: int) -> None:
        self.today += timedelta(days=days)


class TestDateAndValidation(unittest.TestCase):
    def test_add_months_clamps_day(self) -> None:
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2028, 1, 31), 1), date(2028, 2, 29))
        self.assertEqual(add_months(date(2026, 11, 15), 3), date(2027, 2, 15))
        self.assertEqual(add_months(date(2026, 12, 31), 12), date(2027, 12, 31))

    def test_profile_validation(self) -> None:
        today = date(2026, 11, 28)
        p = validate_profile("  ali   raza ", phone="0300-1234567", cnic="3520212345671",
                             email=" Ali@Example.COM ", date_of_birth="1995-05-01", today=today)
        self.assertEqual((p.name, p.cnic, p.email), ("ali raza", "35202-1234567-1", "ali@example.com"))
        for kwargs, field in (
            ({"name": " "}, "name"),
            ({"name": "A", "phone": "12ab"}, "phone"),
            ({"name": "A", "phone": "123"}, "phone"),
            ({"name": "A", "cnic": "12345"}, "cnic"),
            ({"name": "A", "email": "nope"}, "email"),
            ({"name": "A", "gender": "Robot"}, "gender"),
            ({"name": "A", "date_of_birth": "2027-01-01"}, "date_of_birth"),
        ):
            with self.assertRaises(ProfileError) as ctx:
                validate_profile(today=today, **kwargs)
            self.assertEqual(ctx.exception.field, field)

    def test_phone_digits_normalises_country_code(self) -> None:
        self.assertEqual(phone_digits("+92 300 1234567"), "03001234567")
        self.assertEqual(phone_digits("0300-1234567"), "03001234567")

    def test_plan_validation(self) -> None:
        plan = validate_plan("Quarterly", "3", "Months", "8,000", "1500")
        self.assertEqual((plan.duration_unit, plan.price, plan.admission_fee), ("months", 8000.0, 1500.0))
        for args in (("", "1", "months", "100"), ("X", "0", "months", "100"), ("X", "1", "weeks", "100"),
                     ("X", "1", "months", "0"), ("X", "1", "months", "100", "-5")):
            with self.assertRaises(ValueError):
                validate_plan(*args)


class MembershipTestCase(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = DatabaseConnection(self.path)
        initialize_schema(self.db)
        self.clock = Clock(date(2026, 1, 31))
        self.plans = PlanRepository(self.db)
        self.members = MemberRepository(self.db)
        self.fees = FeeRepository(self.db)
        self.payments = PaymentRepository(self.db)
        self.service = MembershipService(self.db, self.plans, clock=self.clock)
        self.monthly = self.plans.create(validate_plan("Monthly", "1", "months", "3000", "1000"))
        self.quarterly = self.plans.create(validate_plan("Quarterly", "3", "months", "8000", "1000"))
        self.day_pass = self.plans.create(validate_plan("Day Pass", "1", "days", "300"))

    def tearDown(self) -> None:
        os.remove(self.path)

    def new_member(self, name: str = "Ali Raza", phone: str = "", plan_id=None, **kw):
        return self.service.create_member_with_plan(MemberProfile(name=name, phone=phone), plan_id, **kw)


class TestPlansAndProfiles(MembershipTestCase):
    def test_plan_names_unique_and_deactivation(self) -> None:
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.plans.create(validate_plan("monthly", "1", "months", "100"))
        self.plans.set_active(self.day_pass, False)
        self.assertNotIn(self.day_pass, [p.plan_id for p in self.plans.get_all(active_only=True)])
        member_id, _ = self.new_member()
        with self.assertRaisesRegex(ValueError, "no longer offered"):
            self.service.subscribe(member_id, self.day_pass)

    def test_duplicate_phone_rejected_across_formats(self) -> None:
        self.new_member("A", "0300-1234567")
        with self.assertRaises(ProfileError):
            self.new_member("B", "+92 300 1234567")
        b, _ = self.new_member("B", "0311-0000000")
        with self.assertRaises(ProfileError):
            self.members.update_profile(b, MemberProfile(name="B", phone="03001234567"))
        # Updating a member with their own number is fine.
        self.members.update_profile(b, MemberProfile(name="B2", phone="0311-0000000", cnic="x"))
        self.assertEqual(self.members.get_by_id(b).name, "B2")

    def test_profile_fields_roundtrip(self) -> None:
        profile = validate_profile("Sara", phone="0321-5556677", gender="Female", date_of_birth="1999-03-02",
                                   cnic="35202-1234567-1", email="sara@x.pk", address="Lahore",
                                   emergency_contact="Father 0300-1112233", notes="Knee injury")
        member_id, _ = self.service.create_member_with_plan(profile)
        member = self.members.get_by_id(member_id)
        self.assertEqual(member.profile, profile)
        self.assertEqual(member.registration_date, "2026-01-31")


class TestSubscriptions(MembershipTestCase):
    def test_first_plan_creates_membership_fee_and_admission(self) -> None:
        member_id, result = self.new_member(plan_id=self.monthly)
        self.assertEqual((result.start_date, result.end_date), ("2026-01-31", "2026-02-27"))
        fees = {f.fee_name: f for f in self.fees.get_member_fees(member_id)}
        self.assertEqual(fees["Membership Fee"].total_amount, 3000)
        self.assertEqual(fees["Membership Fee"].due_date, "2026-01-31")
        self.assertEqual(fees["Admission Fee"].total_amount, 1000)
        self.assertEqual(self.service.member_status(member_id).status, "Active")

    def test_create_member_with_plan_is_atomic(self) -> None:
        with self.assertRaises(ValueError):
            self.new_member(plan_id=9999)
        self.assertEqual(self.members.get_all(), [])

    def test_renewal_continues_after_current_period_without_admission(self) -> None:
        member_id, first = self.new_member(plan_id=self.monthly)
        renewal = self.service.renew(member_id, plan_id=self.quarterly, discount=500)
        self.assertEqual(renewal.start_date, "2026-02-28")
        self.assertEqual(renewal.end_date, "2026-05-27")
        self.assertIsNone(renewal.admission_fee_id)
        status = self.service.member_status(member_id)
        self.assertEqual((status.status, status.end_date), ("Active", "2026-05-27"))
        renewal_fee = next(f for f in self.fees.get_member_fees(member_id) if f.fee_id == renewal.fee_id)
        self.assertEqual(renewal_fee.total_amount, 7500)
        with self.assertRaisesRegex(ValueError, "can start on"):
            self.service.subscribe(member_id, self.monthly, start=date(2026, 3, 1))

    def test_discount_limits(self) -> None:
        member_id, _ = self.new_member()
        with self.assertRaises(ValueError):
            self.service.subscribe(member_id, self.monthly, discount=3000.01)
        free = self.service.subscribe(member_id, self.monthly, discount=3000)
        self.assertIsNone(free.fee_id)  # fully discounted: nothing to pay for the plan

    def test_expiry_and_expiring_soon(self) -> None:
        member_id, _ = self.new_member(plan_id=self.monthly)  # ends 2026-02-27
        self.clock.today = date(2026, 2, 21)
        st = self.service.member_status(member_id)
        self.assertEqual((st.status, st.days_left), ("Expiring", 7))
        self.clock.today = date(2026, 2, 28)
        self.assertEqual(self.service.expire_due(), 1)
        self.assertEqual(self.service.member_status(member_id).status, "Expired")
        self.assertEqual(self.service.expire_due(), 0)
        # Renewing after expiry starts today, not back-dated.
        renewal = self.service.renew(member_id)
        self.assertEqual(renewal.start_date, "2026-02-28")
        self.assertEqual(self.service.member_status(member_id).status, "Active")

    def test_upcoming_status(self) -> None:
        member_id, _ = self.new_member()
        self.service.subscribe(member_id, self.monthly, start=date(2026, 2, 10))
        self.assertEqual(self.service.member_status(member_id).status, "Upcoming")

    def test_freeze_extends_membership_and_queued_renewals(self) -> None:
        member_id, first = self.new_member(plan_id=self.monthly)  # 01-31 .. 02-27
        renewal = self.service.renew(member_id)  # 02-28 .. 03-27
        self.clock.today = date(2026, 2, 10)
        self.service.freeze(first.membership_id)
        st = self.service.member_status(member_id)
        self.assertEqual((st.status, st.days_left), ("Frozen", 18))
        self.clock.advance(10)
        self.assertEqual(self.service.expire_due(), 0)  # frozen memberships never expire
        self.assertEqual(self.service.member_status(member_id).days_left, 18)
        resumed, days = self.service.unfreeze(first.membership_id)
        self.assertEqual(days, 10)
        self.assertEqual((resumed.end_date, resumed.frozen_days), ("2026-03-09", 10))
        moved = self.service.get_by_id(renewal.membership_id)
        self.assertEqual((moved.start_date, moved.end_date), ("2026-03-10", "2026-04-06"))
        with self.assertRaises(ValueError):
            self.service.unfreeze(first.membership_id)

    def test_cannot_freeze_future_or_expired(self) -> None:
        member_id, _ = self.new_member()
        upcoming = self.service.subscribe(member_id, self.monthly, start=date(2026, 3, 1))
        with self.assertRaisesRegex(ValueError, "running today"):
            self.service.freeze(upcoming.membership_id)

    def test_cancel_removes_unpaid_fee_but_keeps_paid_one(self) -> None:
        member_id, first = self.new_member(plan_id=self.monthly)
        cancelled, removed = self.service.cancel(first.membership_id, "Moved city")
        self.assertTrue(removed)
        self.assertIn("Moved city", cancelled.notes)
        self.assertIsNone(cancelled.fee_id)
        self.assertEqual(self.service.member_status(member_id).status, "Cancelled")

        second = self.service.subscribe(member_id, self.monthly)
        self.payments.record_payment(second.fee_id, 1000.0, "Cash")
        _, removed = self.service.cancel(second.membership_id)
        self.assertFalse(removed)
        self.assertIsNotNone(self.service.get_by_id(second.membership_id).fee_id)

    def test_deleting_member_removes_memberships(self) -> None:
        member_id, _ = self.new_member(plan_id=self.monthly)
        self.members.delete(member_id)
        self.assertEqual(self.service.get_member_memberships(member_id), [])


class TestOverdueAndAttention(MembershipTestCase):
    def test_overdue_fees_and_attention_list(self) -> None:
        a, _ = self.new_member("Ahmed", plan_id=self.monthly)  # fees due 2026-01-31
        b, _ = self.new_member("Bilal", plan_id=self.day_pass)  # ends same day
        self.clock.today = date(2026, 2, 21)
        self.service.expire_due()

        fee = next(f for f in self.fees.get_member_fees(a) if f.fee_name == "Membership Fee")
        self.assertTrue(fee.is_overdue(self.clock.today))
        self.assertEqual(fee.display_status(self.clock.today), "Overdue")
        overdue = self.fees.get_all_fees("Overdue", today=self.clock.today)
        self.assertEqual({f.member_name for f in overdue}, {"Ahmed", "Bilal"})

        items = self.service.attention_items()
        categories = {(i.category, i.member_name) for i in items}
        self.assertIn(("Overdue", "Ahmed"), categories)
        self.assertIn(("Expiring", "Ahmed"), categories)
        self.assertIn(("Expired", "Bilal"), categories)
        self.assertEqual(items[0].category, "Overdue")

        # Paying everything clears the overdue entry.
        for f in self.fees.get_member_fees(a):
            self.payments.record_payment(f.fee_id, f.pending_amount, "Cash")
        self.assertNotIn(("Overdue", "Ahmed"), {(i.category, i.member_name) for i in self.service.attention_items()})


if __name__ == "__main__":
    unittest.main()
