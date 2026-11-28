"""Database backups: automatic daily copies, manual backup, and restore from a file.

Copies are made with SQLite's online backup API, so they are consistent even
while the app is open.
"""

from datetime import date, datetime
import glob
import logging
import os
import sqlite3
from typing import Callable, Optional

from src.common.database import DatabaseConnection, initialize_schema
from src.common.database.db_connection import app_data_dir
from src.common.database.migrations import SCHEMA_VERSION

logger = logging.getLogger(__name__)

REQUIRED_TABLES = {"members", "fee_types", "member_fees", "payments"}


def _copy_database(source: str, target: str) -> None:
    src = sqlite3.connect(source)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def inspect_backup(path: str) -> tuple[int, int]:
    """Return (schema version, member count) of a backup file, or raise ValueError if it isn't one."""
    if not os.path.isfile(path):
        raise ValueError("That file does not exist.")
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if not REQUIRED_TABLES <= tables:
                raise ValueError("This file is not a GymOS database backup.")
            members = int(conn.execute("SELECT COUNT(*) FROM members").fetchone()[0])
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise ValueError("This file is not a valid database (it may be damaged).") from exc
    if version > SCHEMA_VERSION:
        raise ValueError("This backup was made by a newer version of GymOS. Update the app first.")
    return version, members


class BackupService:
    def __init__(
        self,
        db: DatabaseConnection,
        folder: Optional[str] = None,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.db = db
        self.folder = folder or os.path.join(app_data_dir(), "backups")
        self.clock = clock

    def _stamp(self) -> str:
        return self.clock().strftime("%Y-%m-%d_%H%M%S")

    def backup_to(self, path: str) -> str:
        """Write a consistent copy of the live database to ``path``."""
        if self.db.is_memory:
            raise ValueError("An in-memory database cannot be backed up.")
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        _copy_database(self.db.db_path, path)
        logger.info("Database backed up to %s", path)
        return path

    def backup_now(self) -> str:
        return self.backup_to(os.path.join(self.folder, f"gym_manual_{self._stamp()}.db"))

    def auto_backups(self) -> list[str]:
        return sorted(glob.glob(os.path.join(self.folder, "gym_auto_*.db")))

    def auto_backup(self, keep: int = 7) -> Optional[str]:
        """Once per day: copy the database and delete automatic copies beyond the newest ``keep``."""
        today = self.clock().date().isoformat()
        if any(os.path.basename(p).startswith(f"gym_auto_{today}") for p in self.auto_backups()):
            return None
        if self.db.is_memory or not os.path.exists(self.db.db_path):
            return None
        path = self.backup_to(os.path.join(self.folder, f"gym_auto_{self._stamp()}.db"))
        for old in self.auto_backups()[:-keep]:
            try:
                os.remove(old)
            except OSError:
                logger.warning("Could not delete old backup %s", old)
        return path

    def restore_from(self, path: str) -> str:
        """Replace the live data with a backup. A safety copy of the current data is made first.

        Returns the safety copy's path. The restored data is upgraded to the current schema.
        """
        inspect_backup(path)
        if os.path.abspath(path) == os.path.abspath(self.db.db_path):
            raise ValueError("That is the database currently in use.")
        safety = self.backup_to(os.path.join(self.folder, f"gym_before_restore_{self._stamp()}.db"))
        _copy_database(path, self.db.db_path)
        initialize_schema(self.db)
        logger.info("Database restored from %s (safety copy %s)", path, safety)
        return safety

    def list_backups(self) -> list[tuple[str, str, int]]:
        """(path, modified time, size in bytes) for every backup in the folder, newest first."""
        files = glob.glob(os.path.join(self.folder, "*.db"))
        info = [(p, datetime.fromtimestamp(os.path.getmtime(p)).strftime("%d-%m-%Y %H:%M"), os.path.getsize(p))
                for p in files]
        return sorted(info, key=lambda i: os.path.getmtime(i[0]), reverse=True)


def last_backup_date(service: BackupService) -> Optional[date]:
    backups = service.list_backups()
    if not backups:
        return None
    return datetime.fromtimestamp(os.path.getmtime(backups[0][0])).date()
