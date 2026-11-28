"""Login, first-run setup, staff management rules, and the logged-in Session."""

from dataclasses import dataclass, field
import logging
import re
import time
from typing import Callable, Optional

from src.common.database import DatabaseConnection
from .auth_models import User
from .passwords import dummy_hash, hash_password, verify_password
from .permissions import ROLE_ADMIN, ROLES, Permission, can_open_route, has_permission
from .user_repository import AuditRepository, UserRepository

logger = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH = 6
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 60
_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")


class AuthError(Exception):
    """Login failed or an account rule was broken. The message is safe to show to the user."""


def validate_username(username: str) -> str:
    cleaned = username.strip()
    if not _USERNAME_RE.match(cleaned):
        raise ValueError("Username must be 3–32 characters: letters, numbers, dot, dash or underscore.")
    return cleaned


def validate_password(password: str, confirm: Optional[str] = None) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if password != password.strip():
        raise ValueError("Password cannot start or end with a space.")
    if confirm is not None and password != confirm:
        raise ValueError("Passwords do not match.")
    return password


def validate_full_name(full_name: str) -> str:
    cleaned = full_name.strip()
    if not cleaned:
        raise ValueError("Full name is required.")
    return cleaned


def validate_role(role: str) -> str:
    if role not in ROLES:
        raise ValueError(f"Role must be one of: {', '.join(ROLES)}.")
    return role


@dataclass
class Session:
    """The logged-in user plus helpers to check permissions and write the audit log."""

    user: User
    audit_repo: AuditRepository

    def can(self, permission: str) -> bool:
        return has_permission(self.user.role, permission)

    def can_open(self, route_key: str) -> bool:
        return can_open_route(self.user.role, route_key)

    def require(self, permission: str) -> None:
        """Raise PermissionError if the user lacks the permission (guards actions, not just buttons)."""
        if not self.can(permission):
            raise PermissionError("You do not have permission to do this.")

    def audit(
        self, action: str, entity: str = "", entity_id: Optional[int] = None, details: str = ""
    ) -> None:
        """Record an action by this user. Never raises: a logging failure must not block work."""
        try:
            self.audit_repo.log(self.user, action, entity, entity_id, details)
        except Exception:
            logger.exception("Failed to write audit log entry %s", action)


@dataclass
class _Attempts:
    failures: int = 0
    locked_until: float = 0.0


@dataclass
class AuthService:
    """Account rules. Every method that changes accounts takes the acting Session."""

    db: DatabaseConnection
    clock: Callable[[], float] = time.monotonic
    users: UserRepository = field(init=False)
    audit_repo: AuditRepository = field(init=False)
    _attempts: dict[str, _Attempts] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        self.users = UserRepository(self.db)
        self.audit_repo = AuditRepository(self.db)

    # ----- first run & login -------------------------------------------------

    def needs_setup(self) -> bool:
        """True until the first administrator account exists."""
        return self.users.count() == 0

    def create_initial_admin(
        self, username: str, full_name: str, password: str, confirm: str
    ) -> User:
        if not self.needs_setup():
            raise AuthError("An administrator account already exists.")
        user_id = self.users.create(
            validate_username(username),
            validate_full_name(full_name),
            hash_password(validate_password(password, confirm)),
            ROLE_ADMIN,
        )
        user = self.users.get_by_id(user_id)
        assert user is not None
        self.audit_repo.log(user, "auth.setup_admin", "user", user_id, "First administrator created")
        return user

    def login(self, username: str, password: str) -> Session:
        key = username.strip().lower()
        attempts = self._attempts.setdefault(key, _Attempts())
        now = self.clock()
        if attempts.locked_until > now:
            wait = int(attempts.locked_until - now) + 1
            raise AuthError(f"Too many failed attempts. Try again in {wait} seconds.")

        user = self.users.get_by_username(username) if key else None
        stored = self.users.get_password_hash(user.user_id) if user else None
        password_ok = verify_password(password, stored or dummy_hash())

        if not user or not password_ok:
            attempts.failures += 1
            if attempts.failures >= MAX_FAILED_ATTEMPTS:
                attempts.failures = 0
                attempts.locked_until = now + LOCKOUT_SECONDS
            self.audit_repo.log(None, "auth.login_failed", "user", user.user_id if user else None,
                                username=username)
            raise AuthError("Invalid username or password.")

        if not user.is_active:
            self.audit_repo.log(user, "auth.login_blocked", "user", user.user_id, "Account deactivated")
            raise AuthError("This account is deactivated. Please contact an administrator.")

        self._attempts.pop(key, None)
        self.users.touch_last_login(user.user_id)
        refreshed = self.users.get_by_id(user.user_id) or user
        self.audit_repo.log(refreshed, "auth.login", "user", user.user_id)
        return Session(user=refreshed, audit_repo=self.audit_repo)

    def logout(self, session: Session) -> None:
        session.audit("auth.logout", "user", session.user.user_id)

    # ----- staff management (Admin) -----------------------------------------

    def create_user(
        self, actor: Session, username: str, full_name: str, role: str, password: str, confirm: str
    ) -> User:
        actor.require(Permission.MANAGE_USERS)
        username = validate_username(username)
        if self.users.get_by_username(username):
            raise ValueError(f"Username '{username}' is already taken.")
        user_id = self.users.create(
            username,
            validate_full_name(full_name),
            hash_password(validate_password(password, confirm)),
            validate_role(role),
        )
        actor.audit("user.create", "user", user_id, f"{username} ({role})")
        user = self.users.get_by_id(user_id)
        assert user is not None
        return user

    def update_user(self, actor: Session, user_id: int, full_name: str, role: str) -> User:
        actor.require(Permission.MANAGE_USERS)
        target = self._get_user(user_id)
        role = validate_role(role)
        if target.role == ROLE_ADMIN and role != ROLE_ADMIN:
            self._ensure_not_last_admin(target)
        self.users.update_profile(user_id, validate_full_name(full_name), role)
        changes = f"role {target.role} → {role}" if target.role != role else "profile updated"
        actor.audit("user.update", "user", user_id, f"{target.username}: {changes}")
        return self._get_user(user_id)

    def set_active(self, actor: Session, user_id: int, active: bool) -> User:
        actor.require(Permission.MANAGE_USERS)
        target = self._get_user(user_id)
        if not active:
            if target.user_id == actor.user.user_id:
                raise ValueError("You cannot deactivate your own account.")
            if target.role == ROLE_ADMIN:
                self._ensure_not_last_admin(target)
        self.users.set_active(user_id, active)
        actor.audit("user.activate" if active else "user.deactivate", "user", user_id, target.username)
        return self._get_user(user_id)

    def reset_password(self, actor: Session, user_id: int, new_password: str, confirm: str) -> None:
        actor.require(Permission.MANAGE_USERS)
        target = self._get_user(user_id)
        self.users.set_password_hash(user_id, hash_password(validate_password(new_password, confirm)))
        self._attempts.pop(target.username.lower(), None)
        actor.audit("user.reset_password", "user", user_id, target.username)

    def change_own_password(
        self, session: Session, current_password: str, new_password: str, confirm: str
    ) -> None:
        stored = self.users.get_password_hash(session.user.user_id) or ""
        if not verify_password(current_password, stored):
            raise ValueError("Current password is incorrect.")
        validate_password(new_password, confirm)
        if new_password == current_password:
            raise ValueError("New password must be different from the current one.")
        self.users.set_password_hash(session.user.user_id, hash_password(new_password))
        session.audit("user.change_password", "user", session.user.user_id)

    # ----- helpers -------------------------------------------------------------

    def _get_user(self, user_id: int) -> User:
        user = self.users.get_by_id(user_id)
        if not user:
            raise ValueError(f"User ID {user_id} does not exist.")
        return user

    def _ensure_not_last_admin(self, target: User) -> None:
        if target.is_active and self.users.count_active_admins() <= 1:
            raise ValueError("At least one active administrator is required.")
