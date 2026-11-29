"""Versioned SQLite schema migrations and default fee-type seeding.

The schema version is stored in SQLite's built-in ``PRAGMA user_version``.
Each entry in ``MIGRATIONS`` upgrades the database by exactly one version and
runs inside its own transaction, so a failed step leaves the database untouched.
Before upgrading an existing file database, a backup copy is written next to it.
"""

import logging
import os
import shutil
import sqlite3
from typing import Callable

from .db_connection import DatabaseConnection

logger = logging.getLogger(__name__)

DEFAULT_FEE_TYPES = (
    "Monthly Fee",
    "Admission Fee",
    "Personal Training",
    "Supplement Fee",
    "Membership Fee",
)

# Fee type used for plan subscriptions and renewals.
MEMBERSHIP_FEE_TYPE = "Membership Fee"
ADMISSION_FEE_TYPE = "Admission Fee"

FEE_STATUSES = ("Pending", "Partial", "Paid")


def _migration_1_legacy_baseline(conn: sqlite3.Connection) -> None:
    """Create the original (pre-constraint) tables so legacy and new DBs share a baseline."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS members (
            member_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            phone TEXT,
            registration_date TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fee_types (
            fee_type_id INTEGER PRIMARY KEY AUTOINCREMENT,
            fee_name TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS member_fees (
            fee_id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER,
            fee_type_id INTEGER,
            total_amount REAL,
            paid_amount REAL DEFAULT 0,
            payment_status TEXT,
            created_date TEXT,
            notes TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS payments (
            payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
            fee_id INTEGER,
            amount REAL,
            payment_method TEXT,
            notes TEXT,
            payment_date TEXT
        )
        """
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(member_fees)")}
    if "last_payment_date" not in columns:
        conn.execute("ALTER TABLE member_fees ADD COLUMN last_payment_date TEXT")


def _migration_2_constraints(conn: sqlite3.Connection) -> None:
    """Rebuild every table with foreign keys, NOT NULL and CHECK constraints.

    Orphaned rows (fees without a member/fee type, payments without a fee) cannot
    satisfy the new foreign keys and are dropped; their count is logged.
    """
    status_list = ", ".join(f"'{s}'" for s in FEE_STATUSES)

    conn.execute(
        """
        CREATE TABLE members_new (
            member_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            phone TEXT NOT NULL DEFAULT '',
            registration_date TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE fee_types_new (
            fee_type_id INTEGER PRIMARY KEY AUTOINCREMENT,
            fee_name TEXT NOT NULL UNIQUE
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE member_fees_new (
            fee_id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER NOT NULL
                REFERENCES members(member_id) ON DELETE CASCADE,
            fee_type_id INTEGER NOT NULL
                REFERENCES fee_types(fee_type_id) ON DELETE RESTRICT,
            total_amount REAL NOT NULL CHECK (total_amount >= 0),
            paid_amount REAL NOT NULL DEFAULT 0 CHECK (paid_amount >= 0),
            payment_status TEXT NOT NULL DEFAULT 'Pending'
                CHECK (payment_status IN ({status_list})),
            created_date TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            last_payment_date TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE payments_new (
            payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
            fee_id INTEGER NOT NULL
                REFERENCES member_fees(fee_id) ON DELETE CASCADE,
            amount REAL NOT NULL CHECK (amount > 0),
            payment_method TEXT NOT NULL DEFAULT 'Cash',
            notes TEXT NOT NULL DEFAULT '',
            payment_date TEXT NOT NULL
        )
        """
    )

    conn.execute(
        """
        INSERT INTO members_new (member_id, name, phone, registration_date)
        SELECT member_id,
               CASE WHEN length(trim(COALESCE(name, ''))) > 0 THEN trim(name)
                    ELSE 'Member #' || member_id END,
               trim(COALESCE(phone, '')),
               COALESCE(NULLIF(registration_date, ''), date('now', 'localtime'))
        FROM members
        """
    )
    # Fee type names become UNIQUE: keep the lowest id per name.
    conn.execute(
        """
        INSERT INTO fee_types_new (fee_type_id, fee_name)
        SELECT MIN(fee_type_id), trim(fee_name)
        FROM fee_types
        WHERE length(trim(COALESCE(fee_name, ''))) > 0
        GROUP BY trim(fee_name)
        """
    )
    conn.execute(
        f"""
        INSERT INTO member_fees_new
            (fee_id, member_id, fee_type_id, total_amount, paid_amount,
             payment_status, created_date, notes, last_payment_date)
        SELECT mf.fee_id,
               mf.member_id,
               (SELECT ftn.fee_type_id FROM fee_types_new ftn
                 WHERE ftn.fee_name = trim(ft.fee_name)),
               MAX(COALESCE(mf.total_amount, 0), 0),
               MAX(COALESCE(mf.paid_amount, 0), 0),
               CASE WHEN mf.payment_status IN ({status_list}) THEN mf.payment_status
                    ELSE 'Pending' END,
               COALESCE(NULLIF(mf.created_date, ''), date('now', 'localtime')),
               COALESCE(mf.notes, ''),
               mf.last_payment_date
        FROM member_fees mf
        JOIN members_new m ON m.member_id = mf.member_id
        JOIN fee_types ft ON ft.fee_type_id = mf.fee_type_id
        WHERE length(trim(COALESCE(ft.fee_name, ''))) > 0
        """
    )
    conn.execute(
        """
        INSERT INTO payments_new (payment_id, fee_id, amount, payment_method, notes, payment_date)
        SELECT p.payment_id,
               p.fee_id,
               p.amount,
               COALESCE(NULLIF(trim(p.payment_method), ''), 'Cash'),
               COALESCE(p.notes, ''),
               COALESCE(NULLIF(p.payment_date, ''), date('now', 'localtime'))
        FROM payments p
        JOIN member_fees_new mf ON mf.fee_id = p.fee_id
        WHERE COALESCE(p.amount, 0) > 0
        """
    )

    for old, new in (
        ("members", "members_new"),
        ("fee_types", "fee_types_new"),
        ("member_fees", "member_fees_new"),
        ("payments", "payments_new"),
    ):
        before = conn.execute(f"SELECT COUNT(*) FROM {old}").fetchone()[0]
        after = conn.execute(f"SELECT COUNT(*) FROM {new}").fetchone()[0]
        if before != after:
            logger.warning(
                "Migration 2: %s kept %d of %d rows (invalid or orphaned rows dropped)",
                old,
                after,
                before,
            )

    for table in ("payments", "member_fees", "fee_types", "members"):
        conn.execute(f"DROP TABLE {table}")
    for table in ("members", "fee_types", "member_fees", "payments"):
        conn.execute(f"ALTER TABLE {table}_new RENAME TO {table}")

    conn.execute("CREATE INDEX idx_member_fees_member ON member_fees(member_id)")
    conn.execute("CREATE INDEX idx_member_fees_status ON member_fees(payment_status)")
    conn.execute("CREATE INDEX idx_payments_fee ON payments(fee_id)")
    conn.execute("CREATE INDEX idx_members_phone ON members(phone)")


def _migration_3_users_and_audit_log(conn: sqlite3.Connection) -> None:
    """Add staff accounts with roles and an append-only audit log."""
    conn.execute(
        """
        CREATE TABLE users (
            user_id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE
                CHECK (length(trim(username)) >= 3),
            full_name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('Admin', 'Receptionist')),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL,
            last_login_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE audit_log (
            log_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
            username TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL,
            entity TEXT NOT NULL DEFAULT '',
            entity_id INTEGER,
            details TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX idx_audit_log_created ON audit_log(created_at)")


MEMBERSHIP_STATUSES = ("Active", "Frozen", "Expired", "Cancelled")


def _migration_4_profiles_plans_memberships(conn: sqlite3.Connection) -> None:
    """Richer member profiles, fee due dates, membership plans and memberships."""
    for column in (
        "gender TEXT NOT NULL DEFAULT ''",
        "date_of_birth TEXT",
        "cnic TEXT NOT NULL DEFAULT ''",
        "email TEXT NOT NULL DEFAULT ''",
        "address TEXT NOT NULL DEFAULT ''",
        "emergency_contact TEXT NOT NULL DEFAULT ''",
        "notes TEXT NOT NULL DEFAULT ''",
    ):
        conn.execute(f"ALTER TABLE members ADD COLUMN {column}")

    # Existing fees were due on the day they were assigned.
    conn.execute("ALTER TABLE member_fees ADD COLUMN due_date TEXT")
    conn.execute("UPDATE member_fees SET due_date = created_date")
    conn.execute("CREATE INDEX idx_member_fees_due ON member_fees(due_date)")

    conn.execute(
        """
        CREATE TABLE plans (
            plan_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(trim(name)) > 0),
            duration_value INTEGER NOT NULL CHECK (duration_value > 0),
            duration_unit TEXT NOT NULL CHECK (duration_unit IN ('days', 'months')),
            price REAL NOT NULL CHECK (price > 0),
            admission_fee REAL NOT NULL DEFAULT 0 CHECK (admission_fee >= 0),
            description TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL
        )
        """
    )
    status_list = ", ".join(f"'{s}'" for s in MEMBERSHIP_STATUSES)
    conn.execute(
        f"""
        CREATE TABLE memberships (
            membership_id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER NOT NULL REFERENCES members(member_id) ON DELETE CASCADE,
            plan_id INTEGER NOT NULL REFERENCES plans(plan_id) ON DELETE RESTRICT,
            plan_name TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            list_price REAL NOT NULL CHECK (list_price >= 0),
            discount REAL NOT NULL DEFAULT 0 CHECK (discount >= 0),
            status TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ({status_list})),
            frozen_on TEXT,
            frozen_days INTEGER NOT NULL DEFAULT 0 CHECK (frozen_days >= 0),
            fee_id INTEGER REFERENCES member_fees(fee_id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            CHECK (end_date >= start_date),
            CHECK (discount <= list_price)
        )
        """
    )
    conn.execute("CREATE INDEX idx_memberships_member ON memberships(member_id)")
    conn.execute("CREATE INDEX idx_memberships_status_end ON memberships(status, end_date)")


def _migration_5_attendance(conn: sqlite3.Connection) -> None:
    """Member visits: check-in/out times, who recorded them, and any Admin override."""
    conn.execute(
        """
        CREATE TABLE attendance (
            attendance_id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER NOT NULL REFERENCES members(member_id) ON DELETE CASCADE,
            check_in_at TEXT NOT NULL,
            check_out_at TEXT,
            recorded_by INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
            recorded_by_name TEXT NOT NULL DEFAULT '',
            override_reason TEXT NOT NULL DEFAULT '',
            CHECK (check_out_at IS NULL OR check_out_at >= check_in_at)
        )
        """
    )
    conn.execute("CREATE INDEX idx_attendance_check_in ON attendance(check_in_at)")
    conn.execute("CREATE INDEX idx_attendance_member ON attendance(member_id, check_in_at)")


PAYMENT_STATUSES = ("Valid", "Voided", "Refunded")


def receipt_number(payment_id: int, payment_date: str) -> str:
    """Receipt numbers are derived from the payment ID, e.g. RCP-2026-000014."""
    return f"RCP-{str(payment_date)[:4]}-{payment_id:06d}"


def _migration_6_receipts_and_voids(conn: sqlite3.Connection) -> None:
    """Receipt numbers, who took each payment, and void/refund tracking."""
    for column in (
        "receipt_no TEXT",
        "status TEXT NOT NULL DEFAULT 'Valid'",
        "recorded_by_name TEXT NOT NULL DEFAULT ''",
        "voided_at TEXT",
        "voided_by_name TEXT NOT NULL DEFAULT ''",
        "void_reason TEXT NOT NULL DEFAULT ''",
    ):
        conn.execute(f"ALTER TABLE payments ADD COLUMN {column}")
    for row in conn.execute("SELECT payment_id, payment_date FROM payments").fetchall():
        conn.execute(
            "UPDATE payments SET receipt_no = ? WHERE payment_id = ?",
            (receipt_number(row[0], row[1]), row[0]),
        )
    conn.execute("CREATE UNIQUE INDEX idx_payments_receipt ON payments(receipt_no)")
    conn.execute("CREATE INDEX idx_payments_date ON payments(payment_date)")
    # ALTER TABLE cannot add a CHECK constraint, so guard the status values with triggers.
    statuses = ", ".join(f"'{s}'" for s in PAYMENT_STATUSES)
    for event in ("INSERT", "UPDATE OF status"):
        name = "insert" if event == "INSERT" else "update"
        conn.execute(
            f"""
            CREATE TRIGGER trg_payments_status_{name} BEFORE {event} ON payments
            WHEN NEW.status NOT IN ({statuses})
            BEGIN SELECT RAISE(ABORT, 'invalid payment status'); END
            """
        )


def _migration_7_trainers_and_classes(conn: sqlite3.Connection) -> None:
    """Trainers, personal-training assignments, weekly classes, enrollments and salary payouts."""
    conn.execute(
        """
        CREATE TABLE trainers (
            trainer_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            phone TEXT NOT NULL DEFAULT '',
            specialization TEXT NOT NULL DEFAULT '',
            monthly_salary REAL NOT NULL DEFAULT 0 CHECK (monthly_salary >= 0),
            join_date TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE trainer_assignments (
            assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER NOT NULL REFERENCES members(member_id) ON DELETE CASCADE,
            trainer_id INTEGER NOT NULL REFERENCES trainers(trainer_id) ON DELETE RESTRICT,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            monthly_fee REAL NOT NULL CHECK (monthly_fee >= 0),
            status TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Ended')),
            fee_id INTEGER REFERENCES member_fees(fee_id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            CHECK (end_date >= start_date)
        )
        """
    )
    conn.execute("CREATE INDEX idx_assignments_member ON trainer_assignments(member_id)")
    conn.execute("CREATE INDEX idx_assignments_trainer ON trainer_assignments(trainer_id)")
    conn.execute(
        """
        CREATE TABLE classes (
            class_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            trainer_id INTEGER REFERENCES trainers(trainer_id) ON DELETE SET NULL,
            weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            capacity INTEGER NOT NULL CHECK (capacity > 0),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            notes TEXT NOT NULL DEFAULT '',
            CHECK (end_time > start_time)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE class_enrollments (
            enrollment_id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL REFERENCES classes(class_id) ON DELETE CASCADE,
            member_id INTEGER NOT NULL REFERENCES members(member_id) ON DELETE CASCADE,
            enrolled_at TEXT NOT NULL,
            UNIQUE (class_id, member_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE trainer_payouts (
            payout_id INTEGER PRIMARY KEY AUTOINCREMENT,
            trainer_id INTEGER NOT NULL REFERENCES trainers(trainer_id) ON DELETE RESTRICT,
            period TEXT NOT NULL,
            amount REAL NOT NULL CHECK (amount > 0),
            paid_on TEXT NOT NULL,
            paid_by_name TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute("CREATE INDEX idx_payouts_paid_on ON trainer_payouts(paid_on)")


def _migration_8_settings(conn: sqlite3.Connection) -> None:
    """Key/value app settings (gym details, currency, payment methods, rules)."""
    conn.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


MIGRATIONS: tuple[Callable[[sqlite3.Connection], None], ...] = (
    _migration_1_legacy_baseline,
    _migration_2_constraints,
    _migration_3_users_and_audit_log,
    _migration_4_profiles_plans_memberships,
    _migration_5_attendance,
    _migration_6_receipts_and_voids,
    _migration_7_trainers_and_classes,
    _migration_8_settings,
)

SCHEMA_VERSION = len(MIGRATIONS)


def get_schema_version(db: DatabaseConnection) -> int:
    """Return the database's current schema version."""
    with db.session() as conn:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _has_user_tables(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchone()
    return int(row[0]) > 0


def _backup_before_upgrade(db: DatabaseConnection, from_version: int) -> None:
    if db.is_memory or not os.path.exists(db.db_path):
        return
    backup_path = f"{db.db_path}.backup-v{from_version}"
    if not os.path.exists(backup_path):
        shutil.copy2(db.db_path, backup_path)
        logger.info("Backed up database to %s before schema upgrade", backup_path)


def apply_migrations(db: DatabaseConnection) -> int:
    """Apply all pending migrations in order and return the resulting schema version."""
    conn = db.connect()
    try:
        current = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"Database schema v{current} is newer than this app supports (v{SCHEMA_VERSION}). "
                "Please update the application."
            )
        if current == SCHEMA_VERSION:
            return current

        if _has_user_tables(conn):
            _backup_before_upgrade(db, current)

        previous_isolation = conn.isolation_level
        conn.isolation_level = None  # manual transaction control
        # Foreign keys must be off while tables are rebuilt; must be set outside a transaction.
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            for version in range(current + 1, SCHEMA_VERSION + 1):
                conn.execute("BEGIN")
                try:
                    MIGRATIONS[version - 1](conn)
                    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                    if violations:
                        raise RuntimeError(
                            f"Migration {version} left {len(violations)} foreign-key violations"
                        )
                    conn.execute(f"PRAGMA user_version = {version}")
                    conn.execute("COMMIT")
                    logger.info("Applied database migration %d", version)
                except Exception:
                    conn.execute("ROLLBACK")
                    logger.exception("Database migration %d failed; rolled back", version)
                    raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.isolation_level = previous_isolation
        return SCHEMA_VERSION
    finally:
        db.release(conn)


def seed_default_fee_types(db: DatabaseConnection) -> None:
    """Insert any missing default fee types (idempotent)."""
    with db.session() as conn:
        for fee_name in DEFAULT_FEE_TYPES:
            conn.execute("INSERT OR IGNORE INTO fee_types (fee_name) VALUES (?)", (fee_name,))


def initialize_schema(db: DatabaseConnection) -> None:
    """Bring the database up to the latest schema and seed default fee types."""
    apply_migrations(db)
    seed_default_fee_types(db)
