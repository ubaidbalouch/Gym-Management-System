"""Tests for versioned schema migrations, constraints and the connection manager."""

import os
import sqlite3
import tempfile
import unittest

from src.common.database import DatabaseConnection, initialize_schema
from src.common.database.migrations import SCHEMA_VERSION, get_schema_version


def _create_legacy_db(path: str) -> None:
    """Build a database exactly like the original app (v0: no constraints, no user_version)."""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE members (member_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT, phone TEXT, registration_date TEXT);
        CREATE TABLE fee_types (fee_type_id INTEGER PRIMARY KEY AUTOINCREMENT, fee_name TEXT);
        CREATE TABLE member_fees (fee_id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER,
            fee_type_id INTEGER, total_amount REAL, paid_amount REAL DEFAULT 0,
            payment_status TEXT, created_date TEXT, notes TEXT, last_payment_date TEXT);
        CREATE TABLE payments (payment_id INTEGER PRIMARY KEY AUTOINCREMENT, fee_id INTEGER,
            amount REAL, payment_method TEXT, notes TEXT, payment_date TEXT);

        INSERT INTO fee_types (fee_type_id, fee_name) VALUES
            (1, 'Monthly Fee'), (2, 'Admission Fee'), (3, 'Personal Training'), (4, 'Supplement Fee');
        INSERT INTO members VALUES (12, 'sufyan', '03000124703', '2026-02-23');
        INSERT INTO members VALUES (13, 'aliyan', '4567878888', '2026-02-23');
        INSERT INTO member_fees VALUES (10, 12, 2, 1200, 1200, 'Paid', '2026-02-23', '', '2026-02-23');
        INSERT INTO member_fees VALUES (11, 13, 3, 4000, 3000, 'Partial', '2026-02-23', NULL, '2026-02-24');
        INSERT INTO payments VALUES (14, 10, 1200, 'Cash', '', '2026-02-23');
        INSERT INTO payments VALUES (15, 11, 3000, 'Jazz Cash', NULL, '2026-02-24');

        -- Orphans: fee for a deleted member, payment for a missing fee.
        INSERT INTO member_fees VALUES (99, 777, 1, 500, 0, 'Pending', '2026-01-01', '', NULL);
        INSERT INTO payments VALUES (98, 555, 100, 'Cash', '', '2026-01-01');
        """
    )
    conn.commit()
    conn.close()


class TestMigrations(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.path)

    def tearDown(self) -> None:
        for p in (self.path, f"{self.path}.backup-v0"):
            if os.path.exists(p):
                os.remove(p)

    def test_fresh_database_reaches_latest_version(self) -> None:
        db = DatabaseConnection(self.path)
        initialize_schema(db)
        self.assertEqual(get_schema_version(db), SCHEMA_VERSION)
        self.assertFalse(os.path.exists(f"{self.path}.backup-v0"))

    def test_legacy_database_upgrade_keeps_data_and_backs_up(self) -> None:
        _create_legacy_db(self.path)
        db = DatabaseConnection(self.path)
        with self.assertLogs("src.common.database.migrations", level="WARNING") as logs:
            initialize_schema(db)
        self.assertTrue(any("orphaned" in line for line in logs.output))
        initialize_schema(db)  # idempotent

        self.assertEqual(get_schema_version(db), SCHEMA_VERSION)
        self.assertTrue(os.path.exists(f"{self.path}.backup-v0"))
        with db.session() as conn:
            members = [
                tuple(r)
                for r in conn.execute(
                    "SELECT member_id, name, phone, registration_date FROM members ORDER BY member_id"
                )
            ]
            due_dates = [r[0] for r in conn.execute("SELECT due_date FROM member_fees ORDER BY fee_id")]
            fees = [r["fee_id"] for r in conn.execute("SELECT fee_id FROM member_fees ORDER BY fee_id")]
            payments = [r["payment_id"] for r in conn.execute("SELECT payment_id FROM payments")]
            notes = conn.execute("SELECT notes FROM member_fees WHERE fee_id = 11").fetchone()[0]
            fee_types = conn.execute("SELECT COUNT(*) FROM fee_types").fetchone()[0]

        self.assertEqual(
            members,
            [(12, "sufyan", "03000124703", "2026-02-23"), (13, "aliyan", "4567878888", "2026-02-23")],
        )
        self.assertEqual(fees, [10, 11])  # orphan fee 99 dropped
        self.assertEqual(due_dates, ["2026-02-23", "2026-02-23"])  # due date backfilled
        self.assertEqual(sorted(payments), [14, 15])  # orphan payment 98 dropped
        self.assertEqual(notes, "")  # NULL normalised
        self.assertEqual(fee_types, 5)  # 4 legacy + "Membership Fee", no duplicates

    def test_constraints_enforced(self) -> None:
        db = DatabaseConnection(self.path)
        initialize_schema(db)
        with self.assertRaises(sqlite3.IntegrityError):
            with db.session() as conn:
                conn.execute(
                    "INSERT INTO member_fees (member_id, fee_type_id, total_amount, created_date) "
                    "VALUES (424242, 1, 100, '2026-01-01')"
                )
        with self.assertRaises(sqlite3.IntegrityError):
            with db.session() as conn:
                conn.execute(
                    "INSERT INTO members (name, phone, registration_date) VALUES ('  ', '', '2026-01-01')"
                )

    def test_cascade_delete_from_members(self) -> None:
        _create_legacy_db(self.path)
        db = DatabaseConnection(self.path)
        with self.assertLogs("src.common.database.migrations", level="WARNING"):
            initialize_schema(db)
        with db.session() as conn:
            conn.execute("DELETE FROM members WHERE member_id = 13")
        with db.session() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM member_fees").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 1)

    def test_newer_schema_is_refused(self) -> None:
        conn = sqlite3.connect(self.path)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        conn.close()
        with self.assertRaises(RuntimeError):
            initialize_schema(DatabaseConnection(self.path))


class TestInMemoryDatabase(unittest.TestCase):
    def test_memory_database_persists_between_sessions(self) -> None:
        db = DatabaseConnection(":memory:")
        initialize_schema(db)
        with db.session() as conn:
            conn.execute(
                "INSERT INTO members (name, phone, registration_date) VALUES ('A', '', '2026-01-01')"
            )
        with db.session() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM members").fetchone()[0], 1)
        db.close()


if __name__ == "__main__":
    unittest.main()
