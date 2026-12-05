"""Password hashing and storage for the Sentinel Light administrator account."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import tempfile
from threading import BoundedSemaphore
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
KDF_NAME = "scrypt"
SCRYPT_N = 1 << 15
SCRYPT_R = 8
SCRYPT_P = 3
SCRYPT_MAXMEM = 64 * 1024 * 1024
SALT_BYTES = 16
HASH_BYTES = 32
_HASH_SLOTS = BoundedSemaphore(value=2)


class HashingBusyError(RuntimeError):
    """Raised instead of queueing unlimited request threads behind password hashing."""


USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{2,31}\Z")


def normalize_username(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Имя администратора должно быть текстом")
    if not value.isascii():
        raise ValueError("Логин должен использовать только ASCII-символы")
    username = value.strip().lower()
    if not USERNAME_RE.fullmatch(username):
        raise ValueError("Логин: 3–32 символа, латинские буквы, цифры, точка, дефис или подчёркивание; первый символ — буква или цифра")
    return username


def validate_password(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Пароль должен быть текстом")
    try:
        encoded = value.encode("utf-8", errors="strict")
    except UnicodeEncodeError as error:
        raise ValueError("Пароль содержит некорректные Unicode-символы") from error
    if len(value) < 12:
        raise ValueError("Новый пароль должен содержать не менее 12 символов")
    if len(encoded) > 1024 or any(char in value for char in ("\x00", "\r", "\n")):
        raise ValueError("Пароль слишком длинный или содержит недопустимые управляющие символы")
    return value


def _derive(password: str, salt: bytes) -> bytes:
    if not isinstance(password, str):
        raise ValueError("Password must be text")
    try:
        password_bytes = password.encode("utf-8", errors="strict")
    except UnicodeEncodeError as error:
        raise ValueError("Password contains invalid Unicode") from error
    if len(password_bytes) > 1024:
        raise ValueError("Password exceeds the maximum encoded length")
    # Bound both memory and waiting request threads: each scrypt operation
    # reserves roughly 32 MiB, and excess attempts fail fast instead of queueing.
    if not _HASH_SLOTS.acquire(blocking=False):
        raise HashingBusyError("Сервер занят проверкой пароля. Попробуй ещё раз.")
    try:
        return hashlib.scrypt(
            password_bytes, salt=salt,
            n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
            maxmem=SCRYPT_MAXMEM, dklen=HASH_BYTES,
        )
    finally:
        _HASH_SLOTS.release()


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Authentication record contains duplicate JSON keys")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Authentication record contains invalid numeric value: {value}")


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _unb64(value: Any, expected_size: int) -> bytes:
    if not isinstance(value, str) or len(value) > 128:
        raise ValueError("Некорректный формат данных авторизации")
    padded = value + "=" * (-len(value) % 4)
    try:
        decoded = base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
    except (ValueError, UnicodeEncodeError) as error:
        raise ValueError("Некорректный формат данных авторизации") from error
    if len(decoded) != expected_size:
        raise ValueError("Некорректный размер данных авторизации")
    return decoded


def create_record(username: str, password: str, *, enforce_password_policy: bool = True) -> dict[str, Any]:
    normalized = normalize_username(username)
    if enforce_password_policy:
        password = validate_password(password)
    elif not isinstance(password, str) or not password or any(char in password for char in ("\x00", "\r", "\n")):
        raise ValueError("Старый пароль имеет недопустимый формат")
    else:
        try:
            if len(password.encode("utf-8", errors="strict")) > 1024:
                raise ValueError("Старый пароль имеет недопустимый формат")
        except UnicodeEncodeError as error:
            raise ValueError("Старый пароль имеет недопустимый формат") from error
    salt = secrets.token_bytes(SALT_BYTES)
    digest = _derive(password, salt)
    return {
        "version": SCHEMA_VERSION,
        "username": normalized,
        "kdf": KDF_NAME,
        "scrypt_n": SCRYPT_N,
        "scrypt_r": SCRYPT_R,
        "scrypt_p": SCRYPT_P,
        "salt": _b64(salt),
        "password_hash": _b64(digest),
    }


def validate_record(record: Any) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ValueError("Файл авторизации должен содержать JSON-объект")
    expected_keys = {"version", "username", "kdf", "scrypt_n", "scrypt_r", "scrypt_p", "salt", "password_hash"}
    if set(record) != expected_keys:
        raise ValueError("Файл авторизации содержит неизвестные или отсутствующие поля")
    if (
        type(record.get("version")) is not int or record.get("version") != SCHEMA_VERSION
        or record.get("kdf") != KDF_NAME
        or type(record.get("scrypt_n")) is not int or record.get("scrypt_n") != SCRYPT_N
        or type(record.get("scrypt_r")) is not int or record.get("scrypt_r") != SCRYPT_R
        or type(record.get("scrypt_p")) is not int or record.get("scrypt_p") != SCRYPT_P
    ):
        raise ValueError("Неподдерживаемая или небезопасная конфигурация хеша пароля")
    username = normalize_username(record.get("username"))
    _unb64(record.get("salt"), SALT_BYTES)
    _unb64(record.get("password_hash"), HASH_BYTES)
    return record | {"username": username}


def _validate_private_parent(path: Path) -> None:
    try:
        info = path.stat(follow_symlinks=False)
    except OSError as error:
        raise ValueError("Каталог файла авторизации недоступен") from error
    if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o022:
        raise ValueError("Каталог файла авторизации не должен быть доступен для записи группе или остальным")
    if os.geteuid() != 0 and info.st_uid != os.geteuid():
        raise ValueError("Каталог файла авторизации должен принадлежать системной учётной записи")


def _reject_symlink_components(path: Path) -> None:
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for component in absolute.parts[1:]:
        current = current / component
        if current.is_symlink():
            raise ValueError("Путь к файлу авторизации не должен содержать символические ссылки")


def load_record(path: Path) -> dict[str, Any] | None:
    _reject_symlink_components(path.parent)
    _validate_private_parent(path.parent)
    _reject_symlink_components(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ValueError("Не удалось безопасно открыть файл авторизации") from error

    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
            or info.st_size > 4096
            or (os.geteuid() != 0 and info.st_uid != os.geteuid())
        ):
            raise ValueError("Файл авторизации должен быть обычным файлом размером до 4 КиБ с правами 0600")
        with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
            descriptor = -1
            raw = handle.read(4097)
        if len(raw.encode("utf-8")) > 4096:
            raise ValueError("Файл авторизации превышает допустимый размер")
        record = json.loads(raw, object_pairs_hook=_unique_json_object, parse_constant=_reject_json_constant)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Не удалось прочитать файл авторизации") from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    return validate_record(record)


def save_record(path: Path, record: dict[str, Any]) -> None:
    validated = validate_record(record)
    _reject_symlink_components(path.parent)
    if path.is_symlink():
        raise ValueError("Путь к файлу авторизации не должен содержать символические ссылки")
    path.parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink_components(path.parent)
    _validate_private_parent(path.parent)
    payload = json.dumps(validated, ensure_ascii=True, separators=(",", ":")) + "\n"
    fd, temporary_name = tempfile.mkstemp(prefix=".admin-auth-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
        os.chmod(path, 0o600)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def verify_credentials(record: dict[str, Any] | None, username: Any, password: Any) -> bool:
    if record is None or not isinstance(password, str):
        return False
    try:
        candidate_username = normalize_username(username)
    except ValueError:
        candidate_username = "invalid-user"
    salt = _unb64(record["salt"], SALT_BYTES)
    expected = _unb64(record["password_hash"], HASH_BYTES)
    try:
        actual = _derive(password, salt)
    except ValueError:
        return False
    username_ok = hmac.compare_digest(candidate_username, record["username"])
    password_ok = hmac.compare_digest(actual, expected)
    return username_ok and password_ok
