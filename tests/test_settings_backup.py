"""Tests for settings (and their effect on the app) and backup/restore."""

from datetime import date, datetime, timedelta
import os
import shutil
import sqlite3
import tempfile
import unittest

from src.common import gym_profile
from src.common.database import DatabaseConnection, initialize_schema
from src.common.database.migrations import SCHEMA_VERSION, get_schema_version
from src.common.utils import currency, format_pkr
from src.features.attendance.attendance_service import AttendanceService
from src.features.members.member_model import MemberProfile
from src.features.members.member_repository import MemberRepository
from src.features.memberships.membership_service import MembershipService
from src.features.payments.payment_repository import PaymentRepository
from src.features.plans.plan_repository import PlanRepository, validate_plan
from src.features.settings.backup_service import BackupService, inspect_backup
from src.features.settings.settings_service import SettingsService, apply_runtime_settings


class SettingsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = DatabaseConnection(os.path.join(self.tmp, "gym.db"))
        initialize_schema(self.db)
        self.settings = SettingsService(self.db)
        self.addCleanup(apply_runtime_settings, None)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def save(self, **overrides) -> None:
        values = dict(gym_name="Iron House", gym_address="Main Blvd, Lahore", gym_phone="042-1234567",
                      receipt_footer="See you tomorrow!", currency="PKR", expiring_days="7",
                      checkin_policy="block", auto_backup_keep="7")
        values.update(overrides)
        self.settings.save_general(**values)


class TestSettings(SettingsTestCase):
    def test_defaults_and_save(self) -> None:
        self.assertEqual(self.settings.gym_profile().name, "GymOS Fitness")
        self.assertEqual(self.settings.expiring_days(), 7)
        self.save(currency="usd", expiring_days="10")
        profile = self.settings.gym_profile()
        self.assertEqual((profile.name, profile.phone, profile.currency), ("Iron House", "042-1234567", "USD"))
        self.assertEqual(self.settings.expiring_days(), 10)
        for bad in (dict(gym_name=" "), dict(currency="dollars!"), dict(expiring_days="0"),
                    dict(checkin_policy="maybe"), dict(auto_backup_keep="x")):
            with self.assertRaises(ValueError):
                self.save(**bad)

    def test_runtime_settings_change_receipts_and_money(self) -> None:
        self.save(gym_name="Iron House", currency="AED")
        apply_runtime_settings(self.settings)
        self.assertEqual(gym_profile.current_profile().name, "Iron House")
        self.assertEqual(format_pkr(1500), "AED 1,500.00")
        apply_runtime_settings(None)
        self.assertEqual(format_pkr(1500), "PKR 1,500.00")
        self.assertEqual(currency.currency_code(), "PKR")

    def test_payment_methods(self) -> None:
        payments = PaymentRepository(self.db)
        self.assertIn("Jazz Cash", payments.payment_methods())
        self.assertEqual(self.settings.set_payment_methods(["Cash", " cash ", "SadaPay", ""]), ("Cash", "SadaPay"))
        self.assertEqual(payments.payment_methods(), ("Cash", "SadaPay"))
        with self.assertRaises(ValueError):
            self.settings.set_payment_methods(["  "])
        member = MemberRepository(self.db).create("Ali")
        from src.features.fees.fee_repository import FeeRepository
        fees = FeeRepository(self.db)
        fee_id = fees.assign_fee(member, fees.get_fee_types()[0].fee_type_id, 1000)
        with self.assertRaisesRegex(ValueError, "Unknown payment method"):
            payments.record(fee_id, 100, "Jazz Cash")
        payments.record(fee_id, 100, "SadaPay")

    def test_fee_types(self) -> None:
        new_id = self.settings.add_fee_type("Locker Rent")
        with self.assertRaises(ValueError):
            self.settings.add_fee_type("locker rent")
        names = [n for _, n, _ in self.settings.fee_types_in_use()]
        self.assertIn("Locker Rent", names)
        protected = next(i for i, n, _ in self.settings.fee_types_in_use() if n == "Membership Fee")
        with self.assertRaisesRegex(ValueError, "used by the app"):
            self.settings.remove_fee_type(protected)
        self.assertEqual(self.settings.remove_fee_type(new_id), "Locker Rent")

    def test_expiring_days_and_checkin_policy(self) -> None:
        today = date(2026, 3, 1)
        ms = MembershipService(self.db, PlanRepository(self.db), clock=lambda: today,
                               expiring_days=self.settings.expiring_days)
        plan = ms.plans.create(validate_plan("Monthly", "1", "months", "3000"))
        member_id, _ = ms.create_member_with_plan(MemberProfile("Ali"), plan)  # ends 2026-03-31
        today = date(2026, 3, 20)  # 12 days left
        ms.clock = lambda: today
        self.assertEqual(ms.member_status(member_id).status, "Active")
        self.save(expiring_days="14")
        self.assertEqual(ms.member_status(member_id).status, "Expiring")

        walk_in, _ = ms.create_member_with_plan(MemberProfile("Walk In"))
        att = AttendanceService(self.db, ms, clock=lambda: datetime(2026, 3, 20, 9),
                                checkin_policy=self.settings.checkin_policy)
        member = MemberRepository(self.db).get_by_id(walk_in)
        self.assertTrue(att.assess(member).blocked)
        self.save(checkin_policy="warn")
        warned = att.assess(member)
        self.assertFalse(warned.blocked)
        self.assertIn("no membership plan", warned.warnings[0])
        att.check_in(member, None)


class TestBackups(SettingsTestCase):
    def test_auto_backup_once_a_day_and_pruning(self) -> None:
        now = [datetime(2026, 3, 1, 8, 0)]
        backups = BackupService(self.db, folder=os.path.join(self.tmp, "backups"), clock=lambda: now[0])
        self.assertIsNotNone(backups.auto_backup(keep=3))
        self.assertIsNone(backups.auto_backup(keep=3))  # same day
        for _ in range(4):
            now[0] += timedelta(days=1)
            backups.auto_backup(keep=3)
        names = [os.path.basename(p) for p in backups.auto_backups()]
        self.assertEqual(len(names), 3)
        self.assertTrue(names[-1].startswith("gym_auto_2026-03-05"))

    def test_backup_and_restore(self) -> None:
        backups = BackupService(self.db, folder=os.path.join(self.tmp, "backups"))
        members = MemberRepository(self.db)
        members.create("Before Backup")
        path = backups.backup_now()
        self.assertEqual(inspect_backup(path), (SCHEMA_VERSION, 1))
        members.create("After Backup")
        safety = backups.restore_from(path)
        self.assertEqual([m.name for m in members.get_all()], ["Before Backup"])
        self.assertEqual(inspect_backup(safety)[1], 2)  # the pre-restore data was kept

    def test_restore_upgrades_old_backups_and_rejects_bad_files(self) -> None:
        old = os.path.join(self.tmp, "old.db")
        conn = sqlite3.connect(old)
        conn.executescript(
            """
            CREATE TABLE members (member_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, phone TEXT,
                registration_date TEXT);
            CREATE TABLE fee_types (fee_type_id INTEGER PRIMARY KEY AUTOINCREMENT, fee_name TEXT);
            CREATE TABLE member_fees (fee_id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER,
                fee_type_id INTEGER, total_amount REAL, paid_amount REAL DEFAULT 0, payment_status TEXT,
                created_date TEXT, notes TEXT, last_payment_date TEXT);
            CREATE TABLE payments (payment_id INTEGER PRIMARY KEY AUTOINCREMENT, fee_id INTEGER, amount REAL,
                payment_method TEXT, notes TEXT, payment_date TEXT);
            INSERT INTO members VALUES (1, 'Legacy Member', '0300', '2026-01-01');
            """
        )
        conn.commit()
        conn.close()
        backups = BackupService(self.db, folder=os.path.join(self.tmp, "backups"))
        self.assertEqual(inspect_backup(old), (0, 1))
        backups.restore_from(old)
        self.assertEqual(get_schema_version(self.db), SCHEMA_VERSION)
        self.assertEqual([m.name for m in MemberRepository(self.db).get_all()], ["Legacy Member"])

        junk = os.path.join(self.tmp, "junk.db")
        with open(junk, "wb") as fh:
            fh.write(b"not a database")
        with self.assertRaises(ValueError):
            inspect_backup(junk)
        empty = os.path.join(self.tmp, "empty.db")
        sqlite3.connect(empty).close()
        with self.assertRaisesRegex(ValueError, "not a GymOS"):
            inspect_backup(empty)
        with self.assertRaisesRegex(ValueError, "currently in use"):
            backups.restore_from(self.db.db_path)


if __name__ == "__main__":
    unittest.main()
