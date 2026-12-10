"""Single-use, operation-bound approvals for direct serial transmission."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import stat
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Optional


TOKEN_TTL_SECONDS = 300
MAX_PAYLOAD_BYTES = 4096


class SerialApprovalError(Exception):
    """A serial approval could not be issued or consumed safely."""


def decode_serial_payload(value: str) -> bytes:
    """Decode the legacy serial CLI escape format with a strict size bound."""
    if not isinstance(value, str) or not value:
        raise SerialApprovalError("serial payload must be non-empty text")
    try:
        payload = value.encode("utf-8").decode("unicode_escape").encode("latin-1")
    except (UnicodeError, ValueError) as exc:
        raise SerialApprovalError("serial payload contains an invalid escape or unsupported character") from exc
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise SerialApprovalError("serial payload exceeds 4096 bytes")
    return payload


def serial_approval_database_path(base_dir: Optional[Path] = None) -> Path:
    """Resolve the approval database absolutely, anchoring relative overrides."""
    override = os.environ.get("ANTNESS_SERIAL_APPROVAL_DB")
    if override:
        path = Path(override).expanduser()
    elif os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base).expanduser() if base else Path.home() / "AppData" / "Local"
    elif _sys_platform() == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))).expanduser()
    if not override:
        path = root / "antness" / "serial-approvals.sqlite3"
    if not path.is_absolute():
        path = (base_dir or Path.cwd()) / path
    return Path(os.path.abspath(str(path)))


def _sys_platform() -> str:
    # Kept behind a helper so tests can cover the state-path selection without
    # changing process-global platform modules.
    import sys

    return sys.platform


def serial_operation(
    action: str,
    target: str,
    baud: int,
    payload: bytes,
    timeout: float,
    expect: Optional[str],
) -> dict[str, object]:
    """Return the canonical, non-secret serial operation approval fields."""
    return {
        "action": action,
        "target": target,
        "baud": baud,
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "timeout_seconds": float(timeout),
        "expect_pattern": expect,
    }


def _connect(path: Path) -> sqlite3.Connection:
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.parent.is_symlink():
            raise SerialApprovalError("serial approval state directory must not be a symlink")
        if os.name != "nt":
            parent_stat = path.parent.lstat()
            if not stat.S_ISDIR(parent_stat.st_mode) or parent_stat.st_uid != os.getuid():
                raise SerialApprovalError("serial approval state directory is not owned by this user")
            if stat.S_IMODE(parent_stat.st_mode) & 0o077:
                raise SerialApprovalError("serial approval state directory permissions must be 0700")
        if path.exists() or path.is_symlink():
            info = path.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or (os.name != "nt" and info.st_uid != os.getuid())
                or (os.name != "nt" and info.st_nlink != 1)
            ):
                raise SerialApprovalError("serial approval database is not a user-owned regular file")
            if os.name != "nt":
                os.chmod(str(path), 0o600)
        elif os.name != "nt":
            no_follow = getattr(os, "O_NOFOLLOW", 0)
            try:
                descriptor = os.open(
                    str(path),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY | no_follow,
                    0o600,
                )
            except FileExistsError:
                descriptor = None
            if descriptor is not None:
                os.close(descriptor)
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise SerialApprovalError("serial approval database is not a user-owned regular file")
        connection = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS serial_approvals ("
            "token_hash TEXT PRIMARY KEY, operation_fingerprint TEXT NOT NULL, "
            "expires_at INTEGER NOT NULL)"
        )
        return connection
    except SerialApprovalError:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise SerialApprovalError("serial approval state is unavailable") from exc


def _fingerprint(operation: Mapping[str, object]) -> str:
    try:
        canonical = json.dumps(
            operation,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise SerialApprovalError("serial approval parameters cannot be canonicalized") from exc
    return hashlib.sha256(canonical).hexdigest()


def issue_serial_approval(
    operation: Mapping[str, object],
    *,
    now: Optional[int] = None,
    database_path: Optional[Path] = None,
) -> str:
    """Create an opaque, short-lived token bound to the exact operation."""
    issued_at = int(time.time()) if now is None else now
    # Keep the CLI value safe as a separate argparse option value even when the
    # URL-safe random payload happens to begin with '-' or '_'.
    token = "a" + secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    fingerprint = _fingerprint(operation)
    connection = _connect(database_path or serial_approval_database_path())
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM serial_approvals WHERE expires_at <= ?", (issued_at,))
        connection.execute(
            "INSERT INTO serial_approvals(token_hash, operation_fingerprint, expires_at) "
            "VALUES (?, ?, ?)",
            (token_hash, fingerprint, issued_at + TOKEN_TTL_SECONDS),
        )
        connection.execute("COMMIT")
        return token
    except sqlite3.Error as exc:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise SerialApprovalError("serial approval could not be issued") from exc
    finally:
        connection.close()


def consume_serial_approval(
    token: str,
    operation: Mapping[str, object],
    *,
    now: Optional[int] = None,
    database_path: Optional[Path] = None,
) -> bool:
    """Consume a matching unexpired token once; return false for every mismatch."""
    if not isinstance(token, str) or not token or len(token) > 128:
        return False
    consumed_at = int(time.time()) if now is None else now
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    fingerprint = _fingerprint(operation)
    connection = _connect(database_path or serial_approval_database_path())
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT operation_fingerprint, expires_at FROM serial_approvals WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None or row[0] != fingerprint or row[1] <= consumed_at:
            if row is not None and row[1] <= consumed_at:
                connection.execute("DELETE FROM serial_approvals WHERE token_hash = ?", (token_hash,))
            connection.execute("COMMIT")
            return False
        connection.execute("DELETE FROM serial_approvals WHERE token_hash = ?", (token_hash,))
        connection.execute("COMMIT")
        return True
    except sqlite3.Error as exc:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise SerialApprovalError("serial approval could not be consumed") from exc
    finally:
        connection.close()
