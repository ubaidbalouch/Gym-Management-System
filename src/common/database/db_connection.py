"""SQLite connection manager with safe PyInstaller path resolution and transactions."""

from contextlib import contextmanager
import os
import sqlite3
import sys
from typing import Iterator, Optional

MEMORY_PATH = ":memory:"


def app_data_dir() -> str:
    """Return the folder that holds the database and logs (next to the exe when frozen)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def resolve_database_path(db_path: Optional[str] = None) -> str:
    """Resolve a writable database path for development and PyInstaller builds.

    No database is bundled with the app: a missing file is created empty and the
    schema migrations build it on first run.
    """
    if db_path:
        if db_path == MEMORY_PATH or os.path.isabs(db_path):
            return db_path
        return os.path.abspath(db_path)
    return os.path.join(app_data_dir(), "gym.db")


class DatabaseConnection:
    """Manages SQLite connections with foreign-key enforcement and transactions.

    File databases open a fresh connection per session. An in-memory database
    (``":memory:"``) keeps one shared connection so data survives between sessions.
    """

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = resolve_database_path(db_path)
        self._shared: Optional[sqlite3.Connection] = None
        if self.is_memory:
            self._shared = self._open()

    @property
    def is_memory(self) -> bool:
        return self.db_path == MEMORY_PATH

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def connect(self) -> sqlite3.Connection:
        """Return a SQLite connection configured with Row factory and foreign keys."""
        if self._shared is not None:
            return self._shared
        return self._open()

    def release(self, conn: sqlite3.Connection) -> None:
        """Close a connection obtained from connect() unless it is the shared one."""
        if conn is not self._shared:
            conn.close()

    def close(self) -> None:
        """Close the shared in-memory connection, if any."""
        if self._shared is not None:
            self._shared.close()
            self._shared = None

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        """Yield a transactional SQLite connection that commits or rolls back safely."""
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self.release(conn)
