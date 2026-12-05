"""Persistent, revocable administrator sessions for VALMAC Sentinel Light."""

from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import stat
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Any

NORMAL_IDLE_SECONDS = 2 * 60 * 60
NORMAL_ABSOLUTE_SECONDS = 8 * 60 * 60
REMEMBER_IDLE_SECONDS = 7 * 24 * 60 * 60
REMEMBER_ABSOLUTE_SECONDS = 30 * 24 * 60 * 60
MAX_ACTIVE_SESSIONS = 32


class SessionStoreError(RuntimeError):
    """Raised when the session database cannot be used safely."""


class SessionLimitError(SessionStoreError):
    """Raised when the administrator has reached the active-session limit."""


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_user_agent(value: Any) -> str:
    raw = str(value or "Unknown browser")
    # User-Agent is untrusted metadata. Strip control and formatting characters
    # (including bidi overrides) before storing or displaying it in Settings.
    cleaned = "".join(" " if unicodedata.category(char) in {"Cc", "Cf", "Cs"} else char for char in raw)
    text = " ".join(cleaned.split())
    return text[:256] or "Unknown browser"


class SessionStore:
    """SQLite-backed session registry. Raw cookie tokens are never persisted."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0, isolation_level="IMMEDIATE")
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _reject_symlink_components(path: Path) -> None:
        absolute = path.absolute()
        current = Path(absolute.anchor)
        for component in absolute.parts[1:]:
            current = current / component
            if current.is_symlink():
                raise SessionStoreError("Session database path must not contain symbolic links")

    def _prepare_private_file(self) -> None:
        """Create the database with private permissions before SQLite opens it."""
        self._reject_symlink_components(self.path.parent)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._reject_symlink_components(self.path.parent)
        parent_info = self.path.parent.stat(follow_symlinks=False)
        if not stat.S_ISDIR(parent_info.st_mode) or stat.S_IMODE(parent_info.st_mode) & 0o022:
            raise SessionStoreError("Session database directory must not be group/world writable")
        if os.geteuid() != 0 and parent_info.st_uid != os.geteuid():
            raise SessionStoreError("Session database directory must be owned by the service account")

        flags = os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self.path, flags | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            descriptor = os.open(self.path, flags)
        try:
            info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600
                or (os.geteuid() != 0 and info.st_uid != os.geteuid())
            ):
                raise SessionStoreError("Session database must be a private regular file owned by the service account")
        finally:
            os.close(descriptor)

        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(self.path) + suffix)
            if not sidecar.exists() and not sidecar.is_symlink():
                continue
            if sidecar.is_symlink():
                raise SessionStoreError("SQLite session sidecar files must not be symbolic links")
            info = sidecar.stat(follow_symlinks=False)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600
                or (os.geteuid() != 0 and info.st_uid != os.geteuid())
            ):
                raise SessionStoreError("SQLite session sidecar files must be private regular files")

    def _initialize(self) -> None:
        try:
            self._prepare_private_file()
            with self._connection() as connection:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = FULL")
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS admin_sessions (
                        session_id TEXT PRIMARY KEY,
                        token_hash TEXT NOT NULL UNIQUE,
                        username TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        last_seen_at REAL NOT NULL,
                        idle_expires_at REAL NOT NULL,
                        absolute_expires_at REAL NOT NULL,
                        persistent INTEGER NOT NULL CHECK (persistent IN (0, 1)),
                        user_agent TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_admin_sessions_last_seen ON admin_sessions(last_seen_at DESC)"
                )
            os.chmod(self.path, 0o600)
            for suffix in ("-wal", "-shm"):
                sidecar = Path(str(self.path) + suffix)
                if sidecar.exists() and not sidecar.is_symlink():
                    os.chmod(sidecar, 0o600)
        except SessionStoreError:
            raise
        except (OSError, sqlite3.Error) as error:
            raise SessionStoreError("Unable to initialize the administrator session database") from error

    @staticmethod
    def _policy(persistent: bool) -> tuple[int, int]:
        if persistent:
            return REMEMBER_IDLE_SECONDS, REMEMBER_ABSOLUTE_SECONDS
        return NORMAL_IDLE_SECONDS, NORMAL_ABSOLUTE_SECONDS

    def create(
        self,
        token: str,
        username: str,
        persistent: bool,
        user_agent: str,
        *,
        now: float | None = None,
    ) -> dict[str, Any]:
        timestamp = time.time() if now is None else float(now)
        idle_ttl, absolute_ttl = self._policy(bool(persistent))
        record = {
            "session_id": secrets.token_urlsafe(18),
            "token_hash": _digest(token),
            "username": str(username),
            "created_at": timestamp,
            "last_seen_at": timestamp,
            "idle_expires_at": timestamp + idle_ttl,
            "absolute_expires_at": timestamp + absolute_ttl,
            "persistent": bool(persistent),
            "user_agent": _safe_user_agent(user_agent),
        }
        try:
            with self._connection() as connection:
                # Clean expired records before enforcing a hard cap. The write
                # transaction serializes concurrent login attempts.
                connection.execute(
                    "DELETE FROM admin_sessions WHERE idle_expires_at <= ? OR absolute_expires_at <= ?",
                    (timestamp, timestamp),
                )
                active_count = int(connection.execute("SELECT COUNT(*) FROM admin_sessions").fetchone()[0])
                if active_count >= MAX_ACTIVE_SESSIONS:
                    raise SessionLimitError("The active administrator-session limit has been reached")
                connection.execute(
                    """INSERT INTO admin_sessions (
                        session_id, token_hash, username, created_at,
                        last_seen_at, idle_expires_at, absolute_expires_at,
                        persistent, user_agent
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        record["session_id"], record["token_hash"], record["username"],
                        record["created_at"], record["last_seen_at"],
                        record["idle_expires_at"], record["absolute_expires_at"],
                        int(record["persistent"]), record["user_agent"],
                    ),
                )
            return record
        except SessionLimitError:
            raise
        except sqlite3.Error as error:
            raise SessionStoreError("Unable to create administrator session") from error

    def get(self, token: str, *, now: float | None = None) -> dict[str, Any] | None:
        if not token or len(token) > 256:
            return None
        timestamp = time.time() if now is None else float(now)
        token_hash = _digest(token)
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT * FROM admin_sessions WHERE token_hash = ?", (token_hash,)
                ).fetchone()
                if row is None:
                    return None
                if row["idle_expires_at"] <= timestamp or row["absolute_expires_at"] <= timestamp:
                    connection.execute("DELETE FROM admin_sessions WHERE session_id = ?", (row["session_id"],))
                    return None
                idle_ttl, _absolute_ttl = self._policy(bool(row["persistent"]))
                next_expiry = min(timestamp + idle_ttl, float(row["absolute_expires_at"]))
                connection.execute(
                    "UPDATE admin_sessions SET last_seen_at = ?, idle_expires_at = ? WHERE session_id = ?",
                    (timestamp, next_expiry, row["session_id"]),
                )
                return {
                    "id": row["session_id"],
                    "username": row["username"],
                    "created_at": float(row["created_at"]),
                    "last_seen_at": timestamp,
                    "expires_at": next_expiry,
                    "absolute_expires_at": float(row["absolute_expires_at"]),
                    "persistent": bool(row["persistent"]),
                    "user_agent": row["user_agent"],
                }
        except sqlite3.Error as error:
            raise SessionStoreError("Unable to read administrator session") from error

    def list(self, current_session_id: str, *, now: float | None = None) -> list[dict[str, Any]]:
        timestamp = time.time() if now is None else float(now)
        try:
            with self._connection() as connection:
                connection.execute(
                    "DELETE FROM admin_sessions WHERE idle_expires_at <= ? OR absolute_expires_at <= ?",
                    (timestamp, timestamp),
                )
                rows = connection.execute(
                    """SELECT session_id, username, created_at, last_seen_at,
                              idle_expires_at, absolute_expires_at, persistent, user_agent
                       FROM admin_sessions ORDER BY last_seen_at DESC"""
                ).fetchall()
            return [
                {
                    "id": row["session_id"],
                    "username": row["username"],
                    "created_at": float(row["created_at"]),
                    "last_seen_at": float(row["last_seen_at"]),
                    "expires_at": float(row["idle_expires_at"]),
                    "absolute_expires_at": float(row["absolute_expires_at"]),
                    "persistent": bool(row["persistent"]),
                    "user_agent": row["user_agent"],
                    "current": secrets.compare_digest(str(row["session_id"]), str(current_session_id)),
                }
                for row in rows
            ]
        except sqlite3.Error as error:
            raise SessionStoreError("Unable to list administrator sessions") from error

    def revoke(self, session_id: str) -> bool:
        try:
            with self._connection() as connection:
                cursor = connection.execute("DELETE FROM admin_sessions WHERE session_id = ?", (str(session_id),))
                return cursor.rowcount > 0
        except sqlite3.Error as error:
            raise SessionStoreError("Unable to revoke administrator session") from error

    def revoke_others(self, current_session_id: str) -> int:
        try:
            with self._connection() as connection:
                cursor = connection.execute("DELETE FROM admin_sessions WHERE session_id != ?", (str(current_session_id),))
                return int(cursor.rowcount)
        except sqlite3.Error as error:
            raise SessionStoreError("Unable to revoke other administrator sessions") from error

    def revoke_all(self) -> int:
        try:
            with self._connection() as connection:
                cursor = connection.execute("DELETE FROM admin_sessions")
                return int(cursor.rowcount)
        except sqlite3.Error as error:
            raise SessionStoreError("Unable to revoke administrator sessions") from error
