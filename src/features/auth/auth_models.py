"""Domain models for staff users and audit log entries."""

from dataclasses import dataclass
from typing import Mapping, Optional


@dataclass(frozen=True)
class User:
    """A staff account that can log in to the app."""

    user_id: int
    username: str
    full_name: str
    role: str
    is_active: bool
    created_at: str
    last_login_at: Optional[str]

    @property
    def display_name(self) -> str:
        return self.full_name or self.username

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "User":
        return cls(
            user_id=int(row["user_id"]),
            username=str(row["username"]),
            full_name=str(row["full_name"] or ""),
            role=str(row["role"]),
            is_active=bool(row["is_active"]),
            created_at=str(row["created_at"] or ""),
            last_login_at=str(row["last_login_at"]) if row["last_login_at"] else None,
        )


@dataclass(frozen=True)
class AuditEntry:
    """One recorded action: who did what, to which record, and when."""

    log_id: int
    user_id: Optional[int]
    username: str
    action: str
    entity: str
    entity_id: Optional[int]
    details: str
    created_at: str

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "AuditEntry":
        return cls(
            log_id=int(row["log_id"]),
            user_id=int(row["user_id"]) if row["user_id"] is not None else None,
            username=str(row["username"] or ""),
            action=str(row["action"]),
            entity=str(row["entity"] or ""),
            entity_id=int(row["entity_id"]) if row["entity_id"] is not None else None,
            details=str(row["details"] or ""),
            created_at=str(row["created_at"] or ""),
        )
