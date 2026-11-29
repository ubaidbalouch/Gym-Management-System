"""Domain models for gym members and their editable profile."""

from dataclasses import dataclass
from typing import Mapping, Optional

GENDERS: tuple[str, ...] = ("Male", "Female", "Other")

MEMBER_COLUMNS = (
    "member_id, name, phone, registration_date, gender, date_of_birth, cnic, email, "
    "address, emergency_contact, notes"
)


@dataclass(frozen=True)
class MemberProfile:
    """The fields a user can enter or edit for a member (already validated/cleaned)."""

    name: str
    phone: str = ""
    gender: str = ""
    date_of_birth: Optional[str] = None  # ISO date
    cnic: str = ""
    email: str = ""
    address: str = ""
    emergency_contact: str = ""
    notes: str = ""


@dataclass(frozen=True)
class Member:
    """Represents a registered gym member."""

    member_id: int
    name: str
    phone: str
    registration_date: str
    gender: str = ""
    date_of_birth: Optional[str] = None
    cnic: str = ""
    email: str = ""
    address: str = ""
    emergency_contact: str = ""
    notes: str = ""

    @property
    def profile(self) -> MemberProfile:
        return MemberProfile(
            name=self.name,
            phone=self.phone,
            gender=self.gender,
            date_of_birth=self.date_of_birth,
            cnic=self.cnic,
            email=self.email,
            address=self.address,
            emergency_contact=self.emergency_contact,
            notes=self.notes,
        )

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "Member":
        keys = row.keys()

        def text(key: str) -> str:
            return str(row[key] or "") if key in keys else ""

        return cls(
            member_id=int(row["member_id"]),
            name=str(row["name"] or ""),
            phone=str(row["phone"] or ""),
            registration_date=str(row["registration_date"] or ""),
            gender=text("gender"),
            date_of_birth=text("date_of_birth") or None,
            cnic=text("cnic"),
            email=text("email"),
            address=text("address"),
            emergency_contact=text("emergency_contact"),
            notes=text("notes"),
        )
