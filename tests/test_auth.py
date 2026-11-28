"""Tests for password hashing, login, lockout, role permissions and account rules."""

import os
import tempfile
import unittest

from src.common.database import DatabaseConnection, initialize_schema
from src.features.auth import passwords
from src.features.auth.auth_service import AuthError, AuthService, LOCKOUT_SECONDS
from src.features.auth.passwords import hash_password, verify_password
from src.features.auth.permissions import (
    ROLE_ADMIN,
    ROLE_RECEPTIONIST,
    Permission,
    can_open_route,
    has_permission,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class AuthTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._iterations = passwords.DEFAULT_ITERATIONS
        passwords.DEFAULT_ITERATIONS = 1_000  # keep tests fast
        passwords.dummy_hash.cache_clear()
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = DatabaseConnection(self.path)
        initialize_schema(self.db)
        self.clock = FakeClock()
        self.auth = AuthService(self.db, clock=self.clock)

    def tearDown(self) -> None:
        passwords.DEFAULT_ITERATIONS = self._iterations
        passwords.dummy_hash.cache_clear()
        os.remove(self.path)

    def make_admin(self):
        self.auth.create_initial_admin("owner", "Gym Owner", "secret123", "secret123")
        return self.auth.login("owner", "secret123")

    def audit_actions(self) -> list[str]:
        return [e.action for e in self.auth.audit_repo.get_recent()]


class TestPasswords(unittest.TestCase):
    def test_hash_roundtrip_and_salting(self) -> None:
        h1 = hash_password("hunter22", iterations=1000)
        h2 = hash_password("hunter22", iterations=1000)
        self.assertNotEqual(h1, h2)
        self.assertTrue(h1.startswith("pbkdf2_sha256$1000$"))
        self.assertTrue(verify_password("hunter22", h1))
        self.assertFalse(verify_password("hunter23", h1))
        self.assertFalse(verify_password("x", "garbage"))


class TestPermissions(unittest.TestCase):
    def test_role_matrix(self) -> None:
        for perm in (Permission.DELETE_MEMBERS, Permission.CLEAR_ALL_DATA, Permission.EXPORT_REPORTS,
                     Permission.MANAGE_USERS, Permission.VIEW_AUDIT_LOG, Permission.VIEW_DASHBOARD):
            self.assertTrue(has_permission(ROLE_ADMIN, perm))
            self.assertFalse(has_permission(ROLE_RECEPTIONIST, perm), perm)
        self.assertTrue(has_permission(ROLE_RECEPTIONIST, Permission.MANAGE_PAYMENTS))
        self.assertTrue(can_open_route(ROLE_RECEPTIONIST, "members"))
        self.assertFalse(can_open_route(ROLE_RECEPTIONIST, "users"))
        self.assertFalse(can_open_route("Hacker", "members"))
        self.assertFalse(can_open_route(ROLE_ADMIN, "no-such-route"))


class TestSetupAndLogin(AuthTestCase):
    def test_first_run_setup_only_once(self) -> None:
        self.assertTrue(self.auth.needs_setup())
        session = self.make_admin()
        self.assertFalse(self.auth.needs_setup())
        self.assertEqual(session.user.role, ROLE_ADMIN)
        self.assertIsNotNone(session.user.last_login_at)
        with self.assertRaises(AuthError):
            self.auth.create_initial_admin("other", "X", "secret123", "secret123")
        self.assertEqual(self.audit_actions(), ["auth.login", "auth.setup_admin"])

    def test_setup_validation(self) -> None:
        with self.assertRaises(ValueError):
            self.auth.create_initial_admin("ab", "Owner", "secret123", "secret123")
        with self.assertRaises(ValueError):
            self.auth.create_initial_admin("owner", "Owner", "short", "short")
        with self.assertRaises(ValueError):
            self.auth.create_initial_admin("owner", "Owner", "secret123", "secret124")
        self.assertTrue(self.auth.needs_setup())

    def test_login_is_case_insensitive_on_username_only(self) -> None:
        self.make_admin()
        self.assertEqual(self.auth.login("OWNER", "secret123").user.username, "owner")
        with self.assertRaises(AuthError):
            self.auth.login("owner", "SECRET123")

    def test_failed_logins_lock_account_temporarily(self) -> None:
        self.make_admin()
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.login("owner", "wrong-pass")
        with self.assertRaisesRegex(AuthError, "Too many failed attempts"):
            self.auth.login("owner", "secret123")  # correct password, still locked
        self.clock.now += LOCKOUT_SECONDS + 1
        self.assertEqual(self.auth.login("owner", "secret123").user.username, "owner")
        self.assertEqual(self.audit_actions().count("auth.login_failed"), 5)

    def test_unknown_user_gets_generic_error(self) -> None:
        self.make_admin()
        with self.assertRaisesRegex(AuthError, "Invalid username or password"):
            self.auth.login("ghost", "secret123")


class TestUserManagement(AuthTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = self.make_admin()

    def test_create_receptionist_and_restrictions(self) -> None:
        user = self.auth.create_user(self.admin, "sara", "Sara Ahmed", ROLE_RECEPTIONIST, "desk1234", "desk1234")
        desk = self.auth.login("sara", "desk1234")
        self.assertEqual(desk.user.user_id, user.user_id)
        self.assertFalse(desk.can(Permission.DELETE_MEMBERS))
        with self.assertRaises(PermissionError):
            self.auth.create_user(desk, "bob", "Bob", ROLE_ADMIN, "bob12345", "bob12345")
        with self.assertRaises(PermissionError):
            self.auth.set_active(desk, self.admin.user.user_id, False)

    def test_duplicate_username_rejected_case_insensitive(self) -> None:
        with self.assertRaisesRegex(ValueError, "already taken"):
            self.auth.create_user(self.admin, "Owner", "Dup", ROLE_RECEPTIONIST, "abc12345", "abc12345")

    def test_deactivated_user_cannot_login(self) -> None:
        user = self.auth.create_user(self.admin, "sara", "Sara", ROLE_RECEPTIONIST, "desk1234", "desk1234")
        self.auth.set_active(self.admin, user.user_id, False)
        with self.assertRaisesRegex(AuthError, "deactivated"):
            self.auth.login("sara", "desk1234")
        self.auth.set_active(self.admin, user.user_id, True)
        self.auth.login("sara", "desk1234")

    def test_last_admin_and_self_protection(self) -> None:
        with self.assertRaisesRegex(ValueError, "own account"):
            self.auth.set_active(self.admin, self.admin.user.user_id, False)
        with self.assertRaisesRegex(ValueError, "At least one active administrator"):
            self.auth.update_user(self.admin, self.admin.user.user_id, "Owner", ROLE_RECEPTIONIST)
        second = self.auth.create_user(self.admin, "manager", "Manager", ROLE_ADMIN, "mgr12345", "mgr12345")
        updated = self.auth.update_user(self.admin, second.user_id, "Manager", ROLE_RECEPTIONIST)
        self.assertEqual(updated.role, ROLE_RECEPTIONIST)

    def test_reset_and_change_password(self) -> None:
        user = self.auth.create_user(self.admin, "sara", "Sara", ROLE_RECEPTIONIST, "desk1234", "desk1234")
        self.auth.reset_password(self.admin, user.user_id, "newdesk99", "newdesk99")
        desk = self.auth.login("sara", "newdesk99")
        with self.assertRaisesRegex(ValueError, "incorrect"):
            self.auth.change_own_password(desk, "wrong", "another99", "another99")
        self.auth.change_own_password(desk, "newdesk99", "another99", "another99")
        self.auth.login("sara", "another99")
        self.assertIn("user.reset_password", self.audit_actions())
        self.assertIn("user.change_password", self.audit_actions())

    def test_audit_search(self) -> None:
        self.auth.create_user(self.admin, "sara", "Sara", ROLE_RECEPTIONIST, "desk1234", "desk1234")
        found = self.auth.audit_repo.get_recent(search="sara")
        self.assertEqual([e.action for e in found], ["user.create"])
        self.assertEqual(found[0].username, "owner")


if __name__ == "__main__":
    unittest.main()
