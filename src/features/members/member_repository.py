"""SQLite repository for member CRUD operations."""

from datetime import date
import sqlite3
from typing import Optional

from src.common.database import DatabaseConnection
from .member_model import MEMBER_COLUMNS, Member, MemberProfile
from .member_validation import ProfileError, phone_digits

_PROFILE_FIELDS = (
    "name",
    "phone",
    "gender",
    "date_of_birth",
    "cnic",
    "email",
    "address",
    "emergency_contact",
    "notes",
)


def _profile_values(profile: MemberProfile) -> tuple[object, ...]:
    return tuple(getattr(profile, field) for field in _PROFILE_FIELDS)


def ensure_phone_unique(
    conn: sqlite3.Connection, phone: str, exclude_member_id: Optional[int] = None
) -> None:
    """Raise ProfileError if another member already uses this phone number."""
    digits = phone_digits(phone)
    if not digits:
        return
    rows = conn.execute(
        "SELECT member_id, name, phone FROM members WHERE phone <> '' AND member_id IS NOT ?",
        (exclude_member_id,),
    ).fetchall()
    for row in rows:
        if phone_digits(row["phone"]) == digits:
            raise ProfileError(
                "phone", f"This phone number already belongs to {row['name']} (ID #{row['member_id']})."
            )


def insert_member(
    conn: sqlite3.Connection, profile: MemberProfile, registration_date: Optional[str] = None
) -> int:
    """Insert a member inside an existing transaction and return the new member_id."""
    ensure_phone_unique(conn, profile.phone)
    columns = ", ".join(_PROFILE_FIELDS) + ", registration_date"
    placeholders = ", ".join("?" for _ in range(len(_PROFILE_FIELDS) + 1))
    cursor = conn.execute(
        f"INSERT INTO members ({columns}) VALUES ({placeholders})",
        _profile_values(profile) + (registration_date or date.today().isoformat(),),
    )
    return int(cursor.lastrowid)


class MemberRepository:
    """Data access methods for gym members."""

    def __init__(self, db: DatabaseConnection) -> None:
        self.db = db

    def get_all(self) -> list[Member]:
        """Return all members ordered by newest first."""
        with self.db.session() as conn:
            rows = conn.execute(
                f"SELECT {MEMBER_COLUMNS} FROM members ORDER BY member_id DESC"
            ).fetchall()
        return [Member.from_row(row) for row in rows]

    def get_by_id(self, member_id: int) -> Optional[Member]:
        """Return a single member by ID, or None if not found."""
        with self.db.session() as conn:
            row = conn.execute(
                f"SELECT {MEMBER_COLUMNS} FROM members WHERE member_id = ?", (member_id,)
            ).fetchone()
        return Member.from_row(row) if row else None

    def create(self, name: str, phone: str = "") -> int:
        """Insert a member with just a name and phone (validation is the caller's job)."""
        return self.create_profile(MemberProfile(name=name.strip(), phone=phone.strip()))

    def create_profile(self, profile: MemberProfile) -> int:
        """Insert a member from a validated profile and return the new member_id."""
        with self.db.session() as conn:
            return insert_member(conn, profile)

    def update(self, member_id: int, name: str, phone: str) -> bool:
        """Update only name and phone, keeping the other profile fields."""
        member = self.get_by_id(member_id)
        if not member:
            return False
        profile = member.profile
        return self.update_profile(
            member_id,
            MemberProfile(**{**profile.__dict__, "name": name.strip(), "phone": phone.strip()}),
        )

    def update_profile(self, member_id: int, profile: MemberProfile) -> bool:
        """Replace a member's profile fields."""
        assignments = ", ".join(f"{field} = ?" for field in _PROFILE_FIELDS)
        with self.db.session() as conn:
            ensure_phone_unique(conn, profile.phone, exclude_member_id=member_id)
            cursor = conn.execute(
                f"UPDATE members SET {assignments} WHERE member_id = ?",
                _profile_values(profile) + (member_id,),
            )
            return cursor.rowcount > 0

    def delete(self, member_id: int) -> bool:
        """Delete a member; their fees, payments and memberships cascade."""
        with self.db.session() as conn:
            cursor = conn.execute("DELETE FROM members WHERE member_id = ?", (member_id,))
            return cursor.rowcount > 0

    def delete_all(self) -> None:
        """Permanently delete all members (cascading to their fees, payments and memberships)."""
        with self.db.session() as conn:
            conn.execute("DELETE FROM members")
