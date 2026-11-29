"""Weekly classes (e.g. Yoga, Mon 07:00–08:00) with capacity, trainer clash checks and enrollments."""

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Mapping, Optional

from src.common.database import DatabaseConnection
from src.features.memberships.membership_service import MembershipService

WEEKDAYS: tuple[str, ...] = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ENROLLABLE_STATUSES = ("Active", "Expiring", "Upcoming")

_CLASS_SELECT = """
    SELECT c.class_id, c.name, c.trainer_id, t.name AS trainer_name, c.weekday, c.start_time, c.end_time,
           c.capacity, c.is_active, c.notes,
           (SELECT COUNT(*) FROM class_enrollments e WHERE e.class_id = c.class_id) AS enrolled
    FROM classes c LEFT JOIN trainers t ON t.trainer_id = c.trainer_id
"""


@dataclass(frozen=True)
class GymClass:
    class_id: int
    name: str
    trainer_id: Optional[int]
    trainer_name: str
    weekday: int
    start_time: str
    end_time: str
    capacity: int
    is_active: bool
    notes: str
    enrolled: int

    @property
    def day_name(self) -> str:
        return WEEKDAYS[self.weekday]

    @property
    def time_label(self) -> str:
        return f"{self.start_time}–{self.end_time}"

    @property
    def spots_left(self) -> int:
        return max(0, self.capacity - self.enrolled)

    @property
    def is_full(self) -> bool:
        return self.enrolled >= self.capacity

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "GymClass":
        return cls(
            class_id=int(row["class_id"]),
            name=str(row["name"]),
            trainer_id=int(row["trainer_id"]) if row["trainer_id"] is not None else None,
            trainer_name=str(row["trainer_name"] or ""),
            weekday=int(row["weekday"]),
            start_time=str(row["start_time"]),
            end_time=str(row["end_time"]),
            capacity=int(row["capacity"]),
            is_active=bool(row["is_active"]),
            notes=str(row["notes"] or ""),
            enrolled=int(row["enrolled"] or 0),
        )


@dataclass(frozen=True)
class ClassInput:
    name: str
    trainer_id: Optional[int]
    weekday: int
    start_time: str
    end_time: str
    capacity: int
    notes: str = ""


@dataclass(frozen=True)
class RosterEntry:
    member_id: int
    name: str
    phone: str
    enrolled_at: str
    membership_status: str


def parse_time(text: str, label: str) -> str:
    """Accept 7:00, 07:00, 7.30 or 1930 and return HH:MM (24-hour)."""
    cleaned = text.strip().replace(".", ":")
    match = re.fullmatch(r"(\d{1,2}):?(\d{2})", cleaned)
    if not match:
        raise ValueError(f"{label} must be a 24-hour time like 07:00 or 18:30.")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        raise ValueError(f"{label} must be a valid time.")
    return f"{hour:02d}:{minute:02d}"


def validate_class(
    name: str, trainer_id: Optional[int], weekday: str | int, start_time: str, end_time: str, capacity: str,
    notes: str = "",
) -> ClassInput:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Class name is required.")
    if isinstance(weekday, str):
        if weekday not in WEEKDAYS:
            raise ValueError("Choose a day of the week.")
        day = WEEKDAYS.index(weekday)
    else:
        day = int(weekday)
    start, end = parse_time(start_time, "Start time"), parse_time(end_time, "End time")
    if end <= start:
        raise ValueError("End time must be after the start time.")
    try:
        cap = int(str(capacity).strip())
    except ValueError:
        raise ValueError("Capacity must be a whole number.") from None
    if not 1 <= cap <= 500:
        raise ValueError("Capacity must be between 1 and 500.")
    return ClassInput(name, trainer_id, day, start, end, cap, notes.strip())


class ClassService:
    def __init__(self, db: DatabaseConnection, memberships: MembershipService) -> None:
        self.db = db
        self.memberships = memberships

    def get_all(self, active_only: bool = True) -> list[GymClass]:
        where = "WHERE c.is_active = 1" if active_only else ""
        with self.db.session() as conn:
            rows = conn.execute(f"{_CLASS_SELECT} {where} ORDER BY c.weekday, c.start_time, c.name").fetchall()
        return [GymClass.from_row(r) for r in rows]

    def get_by_id(self, class_id: int) -> Optional[GymClass]:
        with self.db.session() as conn:
            row = conn.execute(f"{_CLASS_SELECT} WHERE c.class_id = ?", (class_id,)).fetchone()
        return GymClass.from_row(row) if row else None

    def schedule(self) -> dict[int, list[GymClass]]:
        """Active classes grouped by weekday (0 = Monday)."""
        week: dict[int, list[GymClass]] = {d: [] for d in range(7)}
        for c in self.get_all():
            week[c.weekday].append(c)
        return week

    def _check_trainer_clash(self, conn, data: ClassInput, exclude_id: Optional[int] = None) -> None:
        if data.trainer_id is None:
            return
        trainer = conn.execute("SELECT name, is_active FROM trainers WHERE trainer_id = ?", (data.trainer_id,)).fetchone()
        if not trainer:
            raise ValueError(f"Trainer ID {data.trainer_id} does not exist.")
        if not trainer["is_active"]:
            raise ValueError(f"{trainer['name']} is not an active trainer.")
        clash = conn.execute(
            "SELECT name, start_time, end_time FROM classes WHERE trainer_id = ? AND weekday = ? AND is_active = 1 "
            "AND class_id IS NOT ? AND start_time < ? AND end_time > ?",
            (data.trainer_id, data.weekday, exclude_id, data.end_time, data.start_time),
        ).fetchone()
        if clash:
            raise ValueError(
                f"{trainer['name']} already teaches {clash['name']} on {WEEKDAYS[data.weekday]} "
                f"{clash['start_time']}–{clash['end_time']}."
            )

    def create(self, data: ClassInput) -> int:
        with self.db.session() as conn:
            self._check_trainer_clash(conn, data)
            cursor = conn.execute(
                "INSERT INTO classes (name, trainer_id, weekday, start_time, end_time, capacity, notes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (data.name, data.trainer_id, data.weekday, data.start_time, data.end_time, data.capacity, data.notes),
            )
            return int(cursor.lastrowid)

    def update(self, class_id: int, data: ClassInput) -> None:
        current = self.get_by_id(class_id)
        if not current:
            raise ValueError(f"Class #{class_id} does not exist.")
        if data.capacity < current.enrolled:
            raise ValueError(f"Capacity cannot be below the {current.enrolled} member(s) already enrolled.")
        with self.db.session() as conn:
            self._check_trainer_clash(conn, data, exclude_id=class_id)
            conn.execute(
                "UPDATE classes SET name = ?, trainer_id = ?, weekday = ?, start_time = ?, end_time = ?, "
                "capacity = ?, notes = ? WHERE class_id = ?",
                (data.name, data.trainer_id, data.weekday, data.start_time, data.end_time, data.capacity,
                 data.notes, class_id),
            )

    def set_active(self, class_id: int, active: bool) -> None:
        cls = self.get_by_id(class_id)
        if not cls:
            raise ValueError(f"Class #{class_id} does not exist.")
        if active and cls.trainer_id is not None:
            with self.db.session() as conn:
                self._check_trainer_clash(
                    conn, ClassInput(cls.name, cls.trainer_id, cls.weekday, cls.start_time, cls.end_time,
                                     cls.capacity), exclude_id=class_id)
        with self.db.session() as conn:
            conn.execute("UPDATE classes SET is_active = ? WHERE class_id = ?", (1 if active else 0, class_id))

    # ----- enrollment -------------------------------------------------------------------------

    def enroll(self, class_id: int, member_id: int) -> GymClass:
        cls = self.get_by_id(class_id)
        if not cls or not cls.is_active:
            raise ValueError("This class is not running.")
        status = self.memberships.member_status(member_id).status
        if status not in ENROLLABLE_STATUSES:
            raise ValueError(f"Only members with a current plan can join classes (this member: {status}).")
        with self.db.session() as conn:
            if conn.execute("SELECT 1 FROM class_enrollments WHERE class_id = ? AND member_id = ?",
                            (class_id, member_id)).fetchone():
                raise ValueError("This member is already in the class.")
            count = conn.execute("SELECT COUNT(*) FROM class_enrollments WHERE class_id = ?", (class_id,)).fetchone()[0]
            if count >= cls.capacity:
                raise ValueError(f"{cls.name} is full ({cls.capacity} places).")
            conn.execute(
                "INSERT INTO class_enrollments (class_id, member_id, enrolled_at) VALUES (?, ?, ?)",
                (class_id, member_id, datetime.now().replace(microsecond=0).isoformat()),
            )
        updated = self.get_by_id(class_id)
        assert updated is not None
        return updated

    def unenroll(self, class_id: int, member_id: int) -> bool:
        with self.db.session() as conn:
            cursor = conn.execute(
                "DELETE FROM class_enrollments WHERE class_id = ? AND member_id = ?", (class_id, member_id)
            )
            return cursor.rowcount > 0

    def roster(self, class_id: int) -> list[RosterEntry]:
        statuses = self.memberships.member_statuses()
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT m.member_id, m.name, m.phone, e.enrolled_at FROM class_enrollments e "
                "JOIN members m ON m.member_id = e.member_id WHERE e.class_id = ? ORDER BY m.name COLLATE NOCASE",
                (class_id,),
            ).fetchall()
        return [
            RosterEntry(int(r["member_id"]), str(r["name"]), str(r["phone"] or ""), str(r["enrolled_at"]),
                        statuses.get(int(r["member_id"])).status if statuses.get(int(r["member_id"])) else "No Plan")
            for r in rows
        ]

    def member_classes(self, member_id: int) -> list[GymClass]:
        with self.db.session() as conn:
            rows = conn.execute(
                f"{_CLASS_SELECT} JOIN class_enrollments e ON e.class_id = c.class_id "
                "WHERE e.member_id = ? AND c.is_active = 1 ORDER BY c.weekday, c.start_time",
                (member_id,),
            ).fetchall()
        return [GymClass.from_row(r) for r in rows]
