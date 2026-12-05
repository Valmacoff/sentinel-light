#!/usr/bin/env python3
"""Initialize, migrate, or reset the Sentinel Light administrator credentials."""

from __future__ import annotations

import argparse
import getpass
import os
import pathlib
import pwd
import secrets
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_DIR = ROOT / "app" if (ROOT / "app" / "admin_auth.py").is_file() else ROOT
sys.path.insert(0, str(MODULE_DIR))
from admin_auth import create_record, load_record, save_record, validate_password  # noqa: E402
from auth_lock import exclusive_auth_transition  # noqa: E402
from session_store import SessionStore, SessionStoreError  # noqa: E402


def _set_owner(path: pathlib.Path, owner: str | None) -> None:
    if not owner:
        return
    account = pwd.getpwnam(owner)
    os.chown(path, account.pw_uid, account.pw_gid)


def _remove_legacy(path: pathlib.Path | None) -> None:
    if path is None:
        return
    if path.is_symlink():
        raise SystemExit("Legacy password path is a symbolic link; refusing to remove it.")
    if not path.exists():
        return
    info = path.lstat()
    if not path.is_file() or info.st_nlink != 1:
        raise SystemExit("Legacy password path is not a regular unlinked regular file; refusing to remove it.")
    path.unlink()


def _save_record(path: pathlib.Path, record: dict, owner: str | None) -> None:
    save_record(path, record)
    _set_owner(path, owner)
    os.chmod(path, 0o600)


def _write(path: pathlib.Path, username: str, password: str, owner: str | None, *, enforce_password_policy: bool = True) -> None:
    record = create_record(username, password, enforce_password_policy=enforce_password_policy)
    _save_record(path, record, owner)


def _auth_lock(args: argparse.Namespace):
    owner = pwd.getpwnam(args.owner) if args.owner else None
    expected_owner = (owner.pw_uid, owner.pw_gid) if owner else None
    lock_path = args.auth_file.parent / "auth-transition.lock"
    return exclusive_auth_transition(lock_path, expected_owner=expected_owner)


def _create_or_migrate(args: argparse.Namespace) -> int:
    with _auth_lock(args):
        return _create_or_migrate_locked(args)


def _create_or_migrate_locked(args: argparse.Namespace) -> int:
    if args.legacy_password_file and args.legacy_password_file.is_symlink():
        raise SystemExit("Legacy password path is a symbolic link; refusing migration.")
    current = load_record(args.auth_file)
    if current is not None:
        _set_owner(args.auth_file, args.owner)
        os.chmod(args.auth_file, 0o600)
        if not args.keep_legacy:
            _remove_legacy(args.legacy_password_file)
        print("Administrator credentials already exist; preserved.")
        return 0

    if args.legacy_password_file and args.legacy_password_file.exists():
        legacy_info = args.legacy_password_file.lstat()
        if args.legacy_password_file.is_symlink() or not args.legacy_password_file.is_file() or legacy_info.st_nlink != 1:
            raise SystemExit("Legacy password path is not a single-link regular file; refusing migration.")
        legacy_password = args.legacy_password_file.read_text(encoding="utf-8").strip()
        if not legacy_password:
            raise SystemExit("Legacy password file is empty; refusing to replace credentials automatically.")
        record = create_record(args.username, validate_password_for_legacy(legacy_password), enforce_password_policy=False)
        save_record(args.auth_file, record)
        _set_owner(args.auth_file, args.owner)
        os.chmod(args.auth_file, 0o600)
        if not args.keep_legacy:
            _remove_legacy(args.legacy_password_file)
        print("Existing administrator password migrated to a salted scrypt hash; login name: " + args.username)
        return 0

    password = secrets.token_urlsafe(24)
    _write(args.auth_file, args.username, password, args.owner)
    print("Administrator account created.")
    print("Login: " + args.username)
    print("One-time password (save it now):")
    print(password)
    return 0


def validate_password_for_legacy(password: str) -> str:
    # Existing releases generated 24-byte random URL-safe credentials. Keep them
    # unchanged even if a future policy raises the minimum for user-chosen passwords.
    try:
        encoded_length = len(password.encode("utf-8", errors="strict"))
    except UnicodeEncodeError as error:
        raise SystemExit("Legacy password has an invalid format; credentials were not changed.") from error
    if encoded_length > 1024 or any(char in password for char in ("\x00", "\r", "\n")):
        raise SystemExit("Legacy password has an invalid format; credentials were not changed.")
    if len(password) < 12:
        raise SystemExit("Legacy password is unexpectedly short; credentials were not changed.")
    return password


def _reset(args: argparse.Namespace) -> int:
    if args.legacy_password_file:
        if args.legacy_password_file.is_symlink():
            raise SystemExit("Legacy password path is a symbolic link; refusing reset.")
        if args.legacy_password_file.exists():
            legacy_info = args.legacy_password_file.lstat()
            if not args.legacy_password_file.is_file() or legacy_info.st_nlink != 1:
                raise SystemExit("Legacy password path is not a single-link regular file; refusing reset.")
    username = input("New administrator login [admin]: ").strip() or "admin"
    while True:
        first = getpass.getpass("New administrator password (at least 12 characters): ")
        second = getpass.getpass("Repeat new administrator password: ")
        if first != second:
            print("Passwords do not match. Try again.", file=sys.stderr)
            continue
        try:
            validate_password(first)
            break
        except ValueError as error:
            print(str(error), file=sys.stderr)
    new_record = create_record(username, first)
    revoked = 0
    try:
        with _auth_lock(args):
            if args.session_db:
                revoked = SessionStore(args.session_db).revoke_all()
                if args.owner:
                    _set_owner(args.session_db, args.owner)
                    os.chmod(args.session_db, 0o600)
                    for suffix in ("-wal", "-shm"):
                        sidecar = pathlib.Path(str(args.session_db) + suffix)
                        if sidecar.exists() and not sidecar.is_symlink():
                            _set_owner(sidecar, args.owner)
                            os.chmod(sidecar, 0o600)
            _save_record(args.auth_file, new_record, args.owner)
            _remove_legacy(args.legacy_password_file)
    except (SessionStoreError, OSError, RuntimeError) as error:
        raise SystemExit("Credentials were not changed because active sessions could not be revoked safely: " + str(error)) from error
    print(f"Administrator credentials updated. Revoked {revoked} active session(s).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "migrate"):
        command = sub.add_parser(name)
        command.add_argument("--auth-file", type=pathlib.Path, required=True)
        command.add_argument("--legacy-password-file", type=pathlib.Path)
        command.add_argument("--username", default="admin")
        command.add_argument("--owner", help="chown the credential file to this system user")
        command.add_argument("--keep-legacy", action="store_true", help="do not remove a legacy plaintext password file")
        command.set_defaults(func=_create_or_migrate)
    reset = sub.add_parser("reset")
    reset.add_argument("--auth-file", type=pathlib.Path, required=True)
    reset.add_argument("--legacy-password-file", type=pathlib.Path)
    reset.add_argument("--owner", help="chown the credential file to this system user")
    reset.add_argument("--session-db", type=pathlib.Path, help="SQLite session database to revoke during credential reset")
    reset.set_defaults(func=_reset)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
