"""Inter-process lock for administrator login and credential transitions."""

from __future__ import annotations

import fcntl
import math
import os
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


class AuthLockError(RuntimeError):
    """Raised when the authorization transition lock is unsafe or unavailable."""


def _reject_symlink_components(path: Path) -> None:
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for component in absolute.parts[1:]:
        current = current / component
        if current.is_symlink():
            raise AuthLockError("Authorization lock path must not contain symbolic links")


@contextmanager
def exclusive_auth_transition(
    path: Path,
    *,
    expected_owner: tuple[int, int] | None = None,
    timeout_seconds: float = 5.0,
) -> Iterator[None]:
    """Serialize password checks/session creation against credential resets.

    The lock is a private regular file in DATA and uses Linux advisory flock so
    both the web process and the root-only recovery utility share one lock.
    """
    if (type(timeout_seconds) not in (int, float) or not math.isfinite(timeout_seconds)
            or timeout_seconds < 0 or timeout_seconds > 60):
        raise AuthLockError("Authorization lock timeout is outside the permitted range")
    lock_path = Path(path)
    _reject_symlink_components(lock_path.parent)
    parent = lock_path.parent.stat(follow_symlinks=False)
    if not stat.S_ISDIR(parent.st_mode) or stat.S_IMODE(parent.st_mode) & 0o022:
        raise AuthLockError("Authorization lock directory must not be group/world writable")
    if os.geteuid() != 0 and parent.st_uid != os.geteuid():
        raise AuthLockError("Authorization lock directory must be owned by the service account")

    base_flags = os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    created = False
    try:
        try:
            descriptor = os.open(lock_path, base_flags | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
        except FileExistsError:
            descriptor = os.open(lock_path, base_flags)
    except OSError as error:
        raise AuthLockError("Unable to open authorization transition lock safely") from error

    try:
        if created and expected_owner is not None:
            os.fchown(descriptor, expected_owner[0], expected_owner[1])
        if created:
            os.fchmod(descriptor, 0o600)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise AuthLockError("Authorization lock must be a regular file without hardlinks")
        if stat.S_IMODE(info.st_mode) != 0o600:
            raise AuthLockError("Authorization lock must have mode 0600")
        if expected_owner is not None:
            if (info.st_uid, info.st_gid) != expected_owner:
                raise AuthLockError("Authorization lock owner does not match the service account")
        elif os.geteuid() != 0 and info.st_uid != os.geteuid():
            raise AuthLockError("Authorization lock must be owned by the service account")

        deadline = time.monotonic() + float(timeout_seconds)
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise AuthLockError("Timed out waiting for authorization transition lock")
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
            except OSError as error:
                raise AuthLockError("Unable to acquire authorization transition lock") from error
        try:
            yield
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        os.close(descriptor)
