"""Trainer records, personal-training (PT) assignments and salary payouts.

A PT assignment links a member to a trainer for a number of months at a
monthly fee; it creates one *Personal Training* fee for the whole period,
due on the start date.
"""

from dataclasses import dataclass
from datetime import date, timedelta
import re
from typing import Callable, Mapping, Optional

from src.common.database import DatabaseConnection
from src.common.utils import add_months, format_display_date, format_pkr
from src.features.fees.fee_repository import fee_type_id_by_name, insert_fee
from src.features.members.member_validation import phone_digits

PT_FEE_TYPE = "Personal Training"
_TRAINER_COLUMNS = "trainer_id, name, phone, specialization, monthly_salary, join_date, is_active, notes"


@dataclass(frozen=True)
class Trainer:
    trainer_id: int
    name: str
    phone: str
    specialization: str
    monthly_salary: float
    join_date: str
    is_active: bool
    notes: str

    @property
    def option_label(self) -> str:
        spec = f" — {self.specialization}" if self.specialization else ""
        return f"{self.trainer_id} - {self.name}{spec}"

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "Trainer":
        return cls(
            trainer_id=int(row["trainer_id"]),
            name=str(row["name"]),
            phone=str(row["phone"] or ""),
            specialization=str(row["specialization"] or ""),
            monthly_salary=float(row["monthly_salary"] or 0),
            join_date=str(row["join_date"]),
            is_active=bool(row["is_active"]),
            notes=str(row["notes"] or ""),
        )


@dataclass(frozen=True)
class TrainerInput:
    name: str
    phone: str = ""
    specialization: str = ""
    monthly_salary: float = 0.0
    join_date: Optional[str] = None
    notes: str = ""


@dataclass(frozen=True)
class TrainerSummary:
    trainer: Trainer
    active_clients: int
    active_classes: int


@dataclass(frozen=True)
class Assignment:
    assignment_id: int
    member_id: int
    member_name: str
    trainer_id: int
    trainer_name: str
    start_date: str
    end_date: str
    monthly_fee: float
    status: str  # Active | Ended
    fee_id: Optional[int]
    notes: str

    @property
    def period_label(self) -> str:
        return f"{format_display_date(self.start_date)} → {format_display_date(self.end_date)}"

    def display_status(self, today: date) -> str:
        if self.status == "Active" and self.end_date < today.isoformat():
            return "Completed"
        if self.status == "Active" and self.start_date > today.isoformat():
            return "Upcoming"
        return self.status

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "Assignment":
        return cls(
            assignment_id=int(row["assignment_id"]),
            member_id=int(row["member_id"]),
            member_name=str(row["member_name"] or ""),
            trainer_id=int(row["trainer_id"]),
            trainer_name=str(row["trainer_name"] or ""),
            start_date=str(row["start_date"]),
            end_date=str(row["end_date"]),
            monthly_fee=float(row["monthly_fee"]),
            status=str(row["status"]),
            fee_id=int(row["fee_id"]) if row["fee_id"] is not None else None,
            notes=str(row["notes"] or ""),
        )


@dataclass(frozen=True)
class Payout:
    payout_id: int
    trainer_id: int
    trainer_name: str
    period: str  # YYYY-MM
    amount: float
    paid_on: str
    paid_by_name: str
    notes: str


def validate_trainer(
    name: str, phone: str = "", specialization: str = "", monthly_salary: str = "", join_date: Optional[str] = None,
    notes: str = "",
) -> TrainerInput:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Trainer name is required.")
    phone = phone.strip()
    if phone and not (re.fullmatch(r"[+\d][\d\s()-]*", phone) and 7 <= len(phone_digits(phone)) <= 15):
        raise ValueError("Phone number must have 7–15 digits.")
    salary_text = str(monthly_salary).strip().replace(",", "")
    try:
        salary = float(salary_text) if salary_text else 0.0
    except ValueError:
        raise ValueError("Monthly salary must be a number.") from None
    if salary < 0:
        raise ValueError("Monthly salary cannot be negative.")
    return TrainerInput(name, phone, " ".join(specialization.split()), round(salary, 2), join_date, notes.strip())


_ASSIGNMENT_SELECT = """
    SELECT a.assignment_id, a.member_id, m.name AS member_name, a.trainer_id, t.name AS trainer_name,
           a.start_date, a.end_date, a.monthly_fee, a.status, a.fee_id, a.notes
    FROM trainer_assignments a
    JOIN members m ON m.member_id = a.member_id
    JOIN trainers t ON t.trainer_id = a.trainer_id
"""


class TrainerService:
    def __init__(self, db: DatabaseConnection, clock: Callable[[], date] = date.today) -> None:
        self.db = db
        self.clock = clock

    # ----- trainers ----------------------------------------------------------------------

    def get_all(self, active_only: bool = False) -> list[Trainer]:
        where = "WHERE is_active = 1" if active_only else ""
        with self.db.session() as conn:
            rows = conn.execute(
                f"SELECT {_TRAINER_COLUMNS} FROM trainers {where} ORDER BY is_active DESC, name COLLATE NOCASE"
            ).fetchall()
        return [Trainer.from_row(r) for r in rows]

    def get_by_id(self, trainer_id: int) -> Optional[Trainer]:
        with self.db.session() as conn:
            row = conn.execute(f"SELECT {_TRAINER_COLUMNS} FROM trainers WHERE trainer_id = ?", (trainer_id,)).fetchone()
        return Trainer.from_row(row) if row else None

    def summaries(self) -> list[TrainerSummary]:
        today = self.clock().isoformat()
        with self.db.session() as conn:
            clients = dict(conn.execute(
                "SELECT trainer_id, COUNT(DISTINCT member_id) FROM trainer_assignments "
                "WHERE status = 'Active' AND start_date <= ? AND end_date >= ? GROUP BY trainer_id",
                (today, today),
            ).fetchall())
            classes = dict(conn.execute(
                "SELECT trainer_id, COUNT(*) FROM classes WHERE is_active = 1 GROUP BY trainer_id"
            ).fetchall())
        return [TrainerSummary(t, int(clients.get(t.trainer_id, 0)), int(classes.get(t.trainer_id, 0)))
                for t in self.get_all()]

    def create(self, data: TrainerInput) -> int:
        with self.db.session() as conn:
            cursor = conn.execute(
                "INSERT INTO trainers (name, phone, specialization, monthly_salary, join_date, notes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (data.name, data.phone, data.specialization, data.monthly_salary,
                 data.join_date or self.clock().isoformat(), data.notes),
            )
            return int(cursor.lastrowid)

    def update(self, trainer_id: int, data: TrainerInput) -> None:
        with self.db.session() as conn:
            conn.execute(
                "UPDATE trainers SET name = ?, phone = ?, specialization = ?, monthly_salary = ?, "
                "join_date = COALESCE(?, join_date), notes = ? WHERE trainer_id = ?",
                (data.name, data.phone, data.specialization, data.monthly_salary, data.join_date, data.notes,
                 trainer_id),
            )

    def set_active(self, trainer_id: int, active: bool) -> int:
        """Activate/deactivate. Deactivating unassigns the trainer from active classes; returns how many."""
        with self.db.session() as conn:
            conn.execute("UPDATE trainers SET is_active = ? WHERE trainer_id = ?", (1 if active else 0, trainer_id))
            if active:
                return 0
            cursor = conn.execute(
                "UPDATE classes SET trainer_id = NULL WHERE trainer_id = ? AND is_active = 1", (trainer_id,)
            )
            return cursor.rowcount

    # ----- personal training ------------------------------------------------------------------

    def assign(
        self,
        member_id: int,
        trainer_id: int,
        months: int,
        monthly_fee: float,
        start: Optional[date] = None,
        notes: str = "",
    ) -> Assignment:
        """Assign a trainer for ``months`` months and create the Personal Training fee."""
        trainer = self.get_by_id(trainer_id)
        if not trainer:
            raise ValueError(f"Trainer ID {trainer_id} does not exist.")
        if not trainer.is_active:
            raise ValueError(f"{trainer.name} is not an active trainer.")
        if not 1 <= int(months) <= 24:
            raise ValueError("Personal training length must be between 1 and 24 months.")
        monthly_fee = round(float(monthly_fee), 2)
        if monthly_fee < 0:
            raise ValueError("Monthly fee cannot be negative.")
        start = start or self.clock()
        end = add_months(start, int(months)) - timedelta(days=1)
        with self.db.session() as conn:
            overlap = conn.execute(
                "SELECT 1 FROM trainer_assignments WHERE member_id = ? AND trainer_id = ? AND status = 'Active' "
                "AND start_date <= ? AND end_date >= ?",
                (member_id, trainer_id, end.isoformat(), start.isoformat()),
            ).fetchone()
            if overlap:
                raise ValueError(f"This member already trains with {trainer.name} during that period.")
            period = f"{format_display_date(start.isoformat())} → {format_display_date(end.isoformat())}"
            fee_id = None
            total = round(monthly_fee * int(months), 2)
            if total > 0:
                fee_id = insert_fee(
                    conn, member_id, fee_type_id_by_name(conn, PT_FEE_TYPE), total,
                    assigned_date=self.clock().isoformat(),
                    notes=f"PT with {trainer.name}: {period} ({months} × {format_pkr(monthly_fee)})",
                    due_date=start.isoformat(),
                )
            cursor = conn.execute(
                "INSERT INTO trainer_assignments (member_id, trainer_id, start_date, end_date, monthly_fee, "
                "fee_id, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (member_id, trainer_id, start.isoformat(), end.isoformat(), monthly_fee, fee_id, notes.strip()),
            )
            assignment_id = int(cursor.lastrowid)
        return self._get_assignment(assignment_id)

    def end_assignment(self, assignment_id: int) -> tuple[Assignment, bool]:
        """End early (today). An unpaid PT fee is removed; returns (assignment, fee_removed)."""
        a = self._get_assignment(assignment_id)
        if a.status != "Active":
            raise ValueError("This assignment has already ended.")
        today = self.clock()
        new_end = max(today.isoformat(), a.start_date) if a.end_date > today.isoformat() else a.end_date
        removed = False
        with self.db.session() as conn:
            if a.fee_id is not None:
                paid = conn.execute(
                    "SELECT paid_amount, (SELECT COUNT(*) FROM payments p WHERE p.fee_id = mf.fee_id) "
                    "FROM member_fees mf WHERE fee_id = ?", (a.fee_id,)
                ).fetchone()
                if paid is not None and float(paid[0] or 0) == 0 and int(paid[1]) == 0:
                    conn.execute("DELETE FROM member_fees WHERE fee_id = ?", (a.fee_id,))
                    removed = True
            conn.execute(
                "UPDATE trainer_assignments SET status = 'Ended', end_date = ? WHERE assignment_id = ?",
                (new_end, assignment_id),
            )
        return self._get_assignment(assignment_id), removed

    def _get_assignment(self, assignment_id: int) -> Assignment:
        with self.db.session() as conn:
            row = conn.execute(f"{_ASSIGNMENT_SELECT} WHERE a.assignment_id = ?", (assignment_id,)).fetchone()
        if not row:
            raise ValueError(f"Assignment #{assignment_id} does not exist.")
        return Assignment.from_row(row)

    def member_assignments(self, member_id: int) -> list[Assignment]:
        with self.db.session() as conn:
            rows = conn.execute(
                f"{_ASSIGNMENT_SELECT} WHERE a.member_id = ? ORDER BY a.start_date DESC", (member_id,)
            ).fetchall()
        return [Assignment.from_row(r) for r in rows]

    def trainer_clients(self, trainer_id: int) -> list[Assignment]:
        today = self.clock().isoformat()
        with self.db.session() as conn:
            rows = conn.execute(
                f"{_ASSIGNMENT_SELECT} WHERE a.trainer_id = ? AND a.status = 'Active' AND a.end_date >= ? "
                "ORDER BY m.name COLLATE NOCASE",
                (trainer_id, today),
            ).fetchall()
        return [Assignment.from_row(r) for r in rows]

    # ----- payouts --------------------------------------------------------------------------

    def record_payout(self, trainer_id: int, period: str, amount: float, by: str = "", notes: str = "") -> int:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
            raise ValueError("Month must look like 2026-03.")
        amount = round(float(amount), 2)
        if amount <= 0:
            raise ValueError("Amount must be greater than 0.")
        if not self.get_by_id(trainer_id):
            raise ValueError(f"Trainer ID {trainer_id} does not exist.")
        with self.db.session() as conn:
            cursor = conn.execute(
                "INSERT INTO trainer_payouts (trainer_id, period, amount, paid_on, paid_by_name, notes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (trainer_id, period, amount, self.clock().isoformat(), by, notes.strip()),
            )
            return int(cursor.lastrowid)

    def payouts(self, trainer_id: Optional[int] = None) -> list[Payout]:
        where, params = ("WHERE p.trainer_id = ?", (trainer_id,)) if trainer_id else ("", ())
        with self.db.session() as conn:
            rows = conn.execute(
                f"SELECT p.payout_id, p.trainer_id, t.name, p.period, p.amount, p.paid_on, p.paid_by_name, p.notes "
                f"FROM trainer_payouts p JOIN trainers t ON t.trainer_id = p.trainer_id {where} "
                "ORDER BY p.paid_on DESC, p.payout_id DESC",
                params,
            ).fetchall()
        return [Payout(int(r[0]), int(r[1]), str(r[2]), str(r[3]), float(r[4]), str(r[5]), str(r[6]), str(r[7]))
                for r in rows]

    def paid_for_period(self, trainer_id: int, period: str) -> float:
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM trainer_payouts WHERE trainer_id = ? AND period = ?",
                (trainer_id, period),
            ).fetchone()
        return float(row[0])
