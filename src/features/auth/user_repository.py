"""SQLite repositories for staff users and the audit log."""

from datetime import datetime
from typing import Optional

from src.common.database import DatabaseConnection
from .auth_models import AuditEntry, User
from .permissions import ROLE_ADMIN

_USER_COLUMNS = "user_id, username, full_name, role, is_active, created_at, last_login_at"


def now_iso() -> str:
    """Local timestamp with second precision, e.g. 2026-11-28T19:05:42."""
    return datetime.now().replace(microsecond=0).isoformat()


class UserRepository:
    """Data access for staff accounts. Password hashes never leave this class except via get_password_hash."""

    def __init__(self, db: DatabaseConnection) -> None:
        self.db = db

    def count(self) -> int:
        with self.db.session() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def count_active_admins(self) -> int:
        with self.db.session() as conn:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM users WHERE role = ? AND is_active = 1", (ROLE_ADMIN,)
                ).fetchone()[0]
            )

    def get_all(self) -> list[User]:
        with self.db.session() as conn:
            rows = conn.execute(
                f"SELECT {_USER_COLUMNS} FROM users ORDER BY is_active DESC, username COLLATE NOCASE"
            ).fetchall()
        return [User.from_row(r) for r in rows]

    def get_by_id(self, user_id: int) -> Optional[User]:
        with self.db.session() as conn:
            row = conn.execute(
                f"SELECT {_USER_COLUMNS} FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return User.from_row(row) if row else None

    def get_by_username(self, username: str) -> Optional[User]:
        with self.db.session() as conn:
            row = conn.execute(
                f"SELECT {_USER_COLUMNS} FROM users WHERE username = ? COLLATE NOCASE",
                (username.strip(),),
            ).fetchone()
        return User.from_row(row) if row else None

    def get_password_hash(self, user_id: int) -> Optional[str]:
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT password_hash FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return str(row[0]) if row else None

    def create(self, username: str, full_name: str, password_hash: str, role: str) -> int:
        with self.db.session() as conn:
            cursor = conn.execute(
                """
                INSERT INTO users (username, full_name, password_hash, role, is_active, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (username.strip(), full_name.strip(), password_hash, role, now_iso()),
            )
            return int(cursor.lastrowid)

    def update_profile(self, user_id: int, full_name: str, role: str) -> bool:
        with self.db.session() as conn:
            cursor = conn.execute(
                "UPDATE users SET full_name = ?, role = ? WHERE user_id = ?",
                (full_name.strip(), role, user_id),
            )
            return cursor.rowcount > 0

    def set_active(self, user_id: int, active: bool) -> bool:
        with self.db.session() as conn:
            cursor = conn.execute(
                "UPDATE users SET is_active = ? WHERE user_id = ?", (1 if active else 0, user_id)
            )
            return cursor.rowcount > 0

    def set_password_hash(self, user_id: int, password_hash: str) -> bool:
        with self.db.session() as conn:
            cursor = conn.execute(
                "UPDATE users SET password_hash = ? WHERE user_id = ?", (password_hash, user_id)
            )
            return cursor.rowcount > 0

    def touch_last_login(self, user_id: int) -> None:
        with self.db.session() as conn:
            conn.execute(
                "UPDATE users SET last_login_at = ? WHERE user_id = ?", (now_iso(), user_id)
            )


class AuditRepository:
    """Append-only audit log of who did what."""

    def __init__(self, db: DatabaseConnection) -> None:
        self.db = db

    def log(
        self,
        user: Optional[User],
        action: str,
        entity: str = "",
        entity_id: Optional[int] = None,
        details: str = "",
        username: str = "",
    ) -> None:
        """Record an action. ``username`` is used when there is no logged-in user (e.g. a failed login)."""
        with self.db.session() as conn:
            conn.execute(
                """
                INSERT INTO audit_log (user_id, username, action, entity, entity_id, details, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user.user_id if user else None,
                    user.username if user else username.strip(),
                    action,
                    entity,
                    entity_id,
                    details,
                    now_iso(),
                ),
            )

    def get_recent(self, limit: int = 500, search: str = "") -> list[AuditEntry]:
        """Return the newest entries first, optionally filtered by a text search."""
        query = (
            "SELECT log_id, user_id, username, action, entity, entity_id, details, created_at "
            "FROM audit_log"
        )
        params: list[object] = []
        cleaned = search.strip()
        if cleaned:
            like = f"%{cleaned}%"
            query += " WHERE username LIKE ? OR action LIKE ? OR entity LIKE ? OR details LIKE ?"
            params.extend([like, like, like, like])
        query += " ORDER BY log_id DESC LIMIT ?"
        params.append(limit)
        with self.db.session() as conn:
            rows = conn.execute(query, params).fetchall()
        return [AuditEntry.from_row(r) for r in rows]
