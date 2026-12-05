#!/usr/bin/env python3
"""Read-only VALMAC Sentinel Light backend for a small Debian homelab server."""

from __future__ import annotations

import argparse
import base64
import binascii
import fcntl
import hmac
import hashlib
import json
import logging
import mimetypes
import os
import platform
import ipaddress
import re
import shutil
import secrets
import shlex
import socket
import stat
import struct
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore, Lock
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import psutil
from admin_auth import HashingBusyError, create_record, load_record, save_record, validate_password, verify_credentials
from auth_lock import AuthLockError, exclusive_auth_transition
from session_store import SessionLimitError, SessionStore, SessionStoreError

APP_VERSION = "0.3.2"
APP_DIR = Path(__file__).resolve().parent
ASSET_DIR = APP_DIR / "assets"
CONFIG_PATH = Path(os.environ.get("VALMAC_CONFIG_PATH", "/var/lib/valmac-dashboard/config.json"))
ADMIN_AUTH_PATH = Path(os.environ.get("VALMAC_ADMIN_AUTH_PATH", str(CONFIG_PATH.parent / "admin-auth.json")))
SESSION_COOKIE = "valmac_session"
SESSION_DB_PATH = Path(os.environ.get("VALMAC_SESSION_DB_PATH", str(CONFIG_PATH.parent / "sentinel.db")))
AUTH_TRANSITION_LOCK_PATH = Path(os.environ.get("VALMAC_AUTH_LOCK_PATH", str(CONFIG_PATH.parent / "auth-transition.lock")))
SESSION_STORE = SessionStore(SESSION_DB_PATH)
_login_failures: dict[str, tuple[int, float, float]] = {}
_login_lock = Lock()
_MAX_LOGIN_TRACKED_IPS = 4096
_LOGIN_FAILURE_TTL_SECONDS = 600
LOG = logging.getLogger("valmac-dashboard")
MAX_STATIC_FILE_SIZE = 8 * 1024 * 1024
ALLOWED_STATIC_FILES = {"index.html", "styles.css", "app.js", "i18n.js", "assets/default-logo.svg"}
MAX_LOGO_BYTES = 2 * 1024 * 1024
KUMA_CACHE_TTL_SECONDS = 60
REQUEST_SOCKET_TIMEOUT_SECONDS = 15
MAX_HTTP_REQUEST_THREADS = 16
_OVERVIEW_REQUEST_SLOT = BoundedSemaphore(value=1)
_HARDWARE_REQUEST_SLOT = BoundedSemaphore(value=1)
_HARDWARE_CACHE_TTL_SECONDS = 20
_hardware_cache_lock = Lock()
_hardware_cache_at = 0.0
_hardware_cache_value: dict[str, Any] | None = None
_kuma_cache_lock = Lock()
_kuma_cache_at = 0.0
_kuma_cache_key = ""
_kuma_cache_value: dict[str, Any] | None = None


MAX_CONFIG_BYTES = 1024 * 1024


def _reject_config_path_symlinks(path: Path) -> None:
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for component in absolute.parts[1:]:
        current = current / component
        if current.is_symlink():
            raise ValueError("Путь к config.json не должен содержать символические ссылки")


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("config.json содержит повторяющийся JSON-ключ")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"config.json содержит недопустимое числовое значение: {value}")


def load_config() -> dict[str, Any]:
    """Load installation state only from a private, regular, non-linked file."""
    _reject_config_path_symlinks(CONFIG_PATH)
    try:
        parent_info = CONFIG_PATH.parent.stat(follow_symlinks=False)
        if not stat.S_ISDIR(parent_info.st_mode) or stat.S_IMODE(parent_info.st_mode) & 0o022:
            raise ValueError("Каталог DATA должен быть каталогом без прав записи для группы и остальных")
        if os.geteuid() != 0 and parent_info.st_uid != os.geteuid():
            raise ValueError("Каталог DATA должен принадлежать системной учётной записи Sentinel")
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(CONFIG_PATH, flags)
    except FileNotFoundError as error:
        raise ValueError("config.json не найден. Повторите установку или восстановите DATA.") from error
    except OSError as error:
        raise ValueError("Не удалось безопасно открыть config.json") from error

    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_size > MAX_CONFIG_BYTES
            or (os.geteuid() != 0 and info.st_uid != os.geteuid())
        ):
            raise ValueError("config.json должен быть обычным файлом до 1 МиБ с правами 0600 и без hardlink")
        with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
            descriptor = -1
            raw = handle.read(MAX_CONFIG_BYTES + 1)
        if len(raw.encode("utf-8")) > MAX_CONFIG_BYTES:
            raise ValueError("config.json превышает допустимый размер 1 МиБ")
        config = json.loads(
            raw,
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Не удалось прочитать config.json") from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)

    if not isinstance(config, dict):
        raise ValueError("config.json должен содержать JSON-объект")
    config.setdefault("bind_host", "127.0.0.1")
    config.setdefault("port", 8088)
    config.setdefault("cookie_secure", False)
    config.setdefault("allowed_hosts", [])
    config.setdefault("refresh_interval_seconds", 12)
    config.setdefault("network_interface", "")
    config.setdefault("services", [])
    config.setdefault("uptime_kuma", {})
    if not isinstance(config["bind_host"], str) or len(config["bind_host"]) > 128:
        raise ValueError("bind_host в config.json имеет неверный формат")
    if type(config["port"]) is not int or not 1 <= config["port"] <= 65535:
        raise ValueError("port в config.json должен быть целым числом от 1 до 65535")
    if type(config["cookie_secure"]) is not bool:
        raise ValueError("cookie_secure в config.json должен быть true или false")
    if type(config["refresh_interval_seconds"]) is not int or not 5 <= config["refresh_interval_seconds"] <= 300:
        raise ValueError("refresh_interval_seconds в config.json должен быть от 5 до 300")
    if not isinstance(config["network_interface"], str) or len(config["network_interface"]) > 128:
        raise ValueError("network_interface в config.json имеет неверный формат")
    if not isinstance(config["allowed_hosts"], list) or len(config["allowed_hosts"]) > 64 or any(
        not isinstance(value, str) or len(value) > 255 for value in config["allowed_hosts"]
    ):
        raise ValueError("allowed_hosts в config.json имеет неверный формат")
    if not isinstance(config["services"], list) or len(config["services"]) > 32:
        raise ValueError("services в config.json должен быть списком не более чем из 32 мониторов")
    if not isinstance(config["uptime_kuma"], dict):
        config["uptime_kuma"] = {}
    config["uptime_kuma"].setdefault("base_url", "http://127.0.0.1:3002")
    config["uptime_kuma"].setdefault("status_page_slug", "")
    return config


CONFIG = load_config()


def save_config_atomic(config: dict[str, Any]) -> None:
    """Persist installation state atomically without following linked paths."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _reject_config_path_symlinks(CONFIG_PATH)
    if CONFIG_PATH.exists():
        existing_info = CONFIG_PATH.lstat()
        if not stat.S_ISREG(existing_info.st_mode) or existing_info.st_nlink != 1:
            raise ValueError("config.json должен быть обычным файлом без hardlink")
    fd, temp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(CONFIG_PATH.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(config, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, CONFIG_PATH)
        directory_fd = os.open(CONFIG_PATH.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _load_admin_auth() -> dict[str, Any] | None:
    return load_record(ADMIN_AUTH_PATH)


def _header_values(headers: Any, name: str) -> list[str]:
    getter = getattr(headers, "get_all", None)
    if callable(getter):
        values = getter(name, []) or []
        return [str(value) for value in values]
    value = headers.get(name)
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [str(value)]


def _session_cookie(session_token: str, max_age: int | None) -> str:
    secure_attribute = "; Secure" if (CONFIG.get("cookie_secure", False) is True) else ""
    age_attribute = f"; Max-Age={max_age}" if max_age is not None else ""
    return f"{SESSION_COOKIE}={session_token}; HttpOnly; SameSite=Strict; Path=/{age_attribute}{secure_attribute}"


def _request_session(handler: BaseHTTPRequestHandler) -> dict[str, Any] | None:
    cookie_headers = _header_values(handler.headers, "Cookie")
    if len(cookie_headers) > 1:
        return None
    cookie = cookie_headers[0] if cookie_headers else ""
    matches: list[str] = []
    for part in cookie.split(";"):
        key, separator, value = part.strip().partition("=")
        if separator and key == SESSION_COOKIE:
            matches.append(value)
    # Duplicate cookie names are ambiguous across cookie libraries and can be
    # abused for cookie-tossing denial of service. Treat them as unauthenticated.
    if len(matches) != 1:
        return None
    session_token = matches[0]
    if not re.fullmatch(r"[A-Za-z0-9_-]{40,64}", session_token):
        return None
    try:
        session = SESSION_STORE.get(session_token)
        if session:
            session["csrf"] = hmac.new(session_token.encode("utf-8"), b"VALMAC Sentinel CSRF v1", hashlib.sha256).hexdigest()
        return session
    except SessionStoreError:
        LOG.exception("Unable to read administrator session")
        return None


def _create_session(handler: BaseHTTPRequestHandler, username: str, persistent: bool) -> tuple[str, str, dict[str, Any]]:
    session_token = secrets.token_urlsafe(32)
    csrf_token = hmac.new(session_token.encode("utf-8"), b"VALMAC Sentinel CSRF v1", hashlib.sha256).hexdigest()
    record = SESSION_STORE.create(
        session_token,
        username,
        persistent,
        handler.headers.get("User-Agent", ""),
    )
    return session_token, csrf_token, record


def _csrf_matches(session: dict[str, Any], supplied: str) -> bool:
    if not supplied:
        return False
    return hmac.compare_digest(str(session.get("csrf", "")), supplied)


def _same_origin_request(handler: BaseHTTPRequestHandler) -> bool:
    """Require a syntactically valid Origin with the exact request authority."""
    origin_headers = _header_values(handler.headers, "Origin")
    host_headers = _header_values(handler.headers, "Host")
    if len(origin_headers) != 1 or len(host_headers) != 1:
        return False
    origin = origin_headers[0].strip()
    host = host_headers[0].strip()
    if not origin or not host:
        return False
    try:
        parsed = urlsplit(origin)
        request_authority = urlsplit("//" + host)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path != ""
            or parsed.query
            or parsed.fragment
            or not request_authority.hostname
            or request_authority.username is not None
            or request_authority.password is not None
            or request_authority.path
            or request_authority.query
            or request_authority.fragment
        ):
            return False
        origin_host = _normalize_host_header(parsed.hostname)
        request_host = _normalize_host_header(request_authority.hostname)
        if not origin_host or origin_host != request_host:
            return False
        default_port = 443 if parsed.scheme == "https" else 80
        origin_port = parsed.port if parsed.port is not None else default_port
        request_port = request_authority.port if request_authority.port is not None else default_port
        return origin_port == request_port
    except ValueError:
        return False


def _parse_origin_request_path(target: Any) -> str | None:
    """Accept only bounded origin-form request targets, never absolute-form URLs."""
    if not isinstance(target, str) or not target or len(target) > 8192:
        return None
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return None
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in target):
        return None
    # All application routes and static assets are ASCII and do not need
    # percent-encoded path segments. Reject them to avoid proxy/backend path
    # normalization differences such as encoded slashes or dot segments.
    if "%" in target:
        return None
    try:
        parsed = urlsplit(target)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc or parsed.fragment:
        return None
    return parsed.path


def _read_json_body(handler: BaseHTTPRequestHandler, maximum: int = 65536) -> dict[str, Any]:
    # Reject ambiguous framing. The server does not implement chunked requests;
    # duplicate Content-Length or Transfer-Encoding can otherwise create parser
    # disagreements with an upstream reverse proxy.
    content_lengths = handler.headers.get_all("Content-Length", [])
    transfer_encodings = handler.headers.get_all("Transfer-Encoding", [])
    content_types = handler.headers.get_all("Content-Type", [])
    if len(content_lengths) != 1 or transfer_encodings or len(content_types) != 1:
        raise ValueError("Требуются один Content-Length и один Content-Type без Transfer-Encoding")
    content_type = content_types[0].split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise ValueError("Ожидается Content-Type: application/json")
    raw_length = content_lengths[0].strip()
    if not re.fullmatch(r"[0-9]{1,10}", raw_length):
        raise ValueError("Некорректный Content-Length")
    length = int(raw_length)
    if length <= 0 or length > maximum:
        raise ValueError("Размер запроса недопустим")
    raw = handler.rfile.read(length)
    if len(raw) != length:
        raise ValueError("Тело запроса передано не полностью")
    try:
        payload = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as error:
        raise ValueError("Некорректный JSON или повторяющиеся ключи") from error
    if not isinstance(payload, dict):
        raise ValueError("Ожидается JSON-объект")
    return payload


_LOCAL_IPV4_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",  # shared address space commonly used by CGNAT and mesh VPNs
))
_LOCAL_IPV6_NETWORKS = (ipaddress.ip_network("fc00::/7"),)


def _is_safe_private_host(host: str) -> bool:
    """Accept only explicit local-use ranges; do not rely on Python's broad is_private flag.

    ipaddress.is_private also classifies documentation/reserved ranges as private on
    some Python releases. These are not suitable monitor targets and can be routed
    in unusual networks, so the accepted ranges are explicit.
    """
    host = str(host or "").strip().lower().strip("[]")
    # Scope identifiers and percent-encoded host tricks are not needed for
    # supported local monitor targets and can be parsed differently by clients.
    if not host or "%" in host:
        return False
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.is_unspecified or address.is_multicast or address.is_link_local:
        return False
    if address.is_loopback:
        return True
    if address.is_reserved:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        return any(address in network for network in _LOCAL_IPV4_NETWORKS)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return _is_safe_private_host(str(address.ipv4_mapped))
    return isinstance(address, ipaddress.IPv6Address) and any(address in network for network in _LOCAL_IPV6_NETWORKS)


def _validate_local_http_url(value: Any, field: str = "URL") -> str:
    raw = str(value or "").strip()
    if len(raw) > 2048 or any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7f for char in raw):
        raise ValueError(f"{field}: URL слишком длинный или содержит управляющие символы")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise ValueError(f"{field}: нужен корректный HTTP(S)-адрес без логина и пароля")
    if not _is_safe_private_host(parsed.hostname):
        raise ValueError(f"{field}: разрешены только локальные IP-адреса/localhost, например 192.168.100.50")
    try:
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError
    except ValueError as error:
        raise ValueError(f"{field}: некорректный порт") from error
    return raw


def _validate_link_url(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if len(raw) > 2048 or any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7f for char in raw):
        raise ValueError("Ссылка сервиса слишком длинная или содержит управляющие символы")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise ValueError("Ссылка сервиса должна быть корректным HTTP(S)-адресом")
    if parsed.scheme == "http" and not _is_safe_private_host(parsed.hostname):
        raise ValueError("Внешние ссылки должны использовать HTTPS")
    try:
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError
    except ValueError as error:
        raise ValueError("Ссылка сервиса содержит некорректный порт") from error
    return raw


def _validate_icon_url(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    parsed = urlsplit(raw)
    if (len(raw) > 1024 or any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7f for char in raw)
            or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment):
        raise ValueError("Иконка должна быть HTTPS-ссылкой на изображение")
    try:
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError
    except ValueError as error:
        raise ValueError("Иконка содержит некорректный порт") from error
    return raw


def _validate_display_text(value: Any, field: str, maximum: int, default: str = "") -> str:
    text = str(value if value is not None else default).strip()
    if len(text) > maximum or any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in text):
        raise ValueError(f"{field}: слишком длинный текст или управляющие символы")
    return text


def _sanitize_external_text(value: Any, maximum: int) -> str:
    text = "".join(" " if unicodedata.category(char) in {"Cc", "Cf", "Cs"} else char for char in str(value))
    return " ".join(text.split())[:maximum]


def _validate_service(service: Any, existing: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(service, dict):
        raise ValueError("Каждый монитор должен быть объектом")
    monitor_id = str(service.get("id") or "").strip()
    if not monitor_id:
        monitor_id = "monitor-" + secrets.token_hex(4)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,39}", monitor_id):
        raise ValueError("ID монитора: латинские буквы, цифры, дефис или подчёркивание (2-40 символов)")
    name = _validate_display_text(service.get("name") or "", "Название монитора", 60)
    description = _validate_display_text(service.get("description") or "", "Описание монитора", 120)
    if not name:
        raise ValueError("Название монитора обязательно и должно быть короче 60 символов")
    kind = str(service.get("kind") or "")
    if kind not in {"http", "tcp", "systemd", "json_api"}:
        raise ValueError("Неизвестный тип монитора")

    clean: dict[str, Any] = {
        "id": monitor_id,
        "name": name,
        "description": description,
        "kind": kind,
        "icon_url": _validate_icon_url(service.get("icon_url")),
        "url": _validate_link_url(service.get("url")),
    }
    uptime_monitor_id = str(service.get("uptime_monitor_id") or "").strip()
    uptime_monitor_name = _validate_display_text(service.get("uptime_monitor_name") or "", "Имя монитора Uptime Kuma", 60)
    if uptime_monitor_id:
        if not re.fullmatch(r"[0-9]{1,12}", uptime_monitor_id):
            raise ValueError("ID монитора Uptime Kuma должен быть числом")
        clean["uptime_monitor_id"] = uptime_monitor_id
    if uptime_monitor_name:
        clean["uptime_monitor_name"] = uptime_monitor_name
    if kind == "http":
        clean["target"] = _validate_local_http_url(service.get("target"), "Проверяемый URL")
    elif kind == "tcp":
        host = str(service.get("host") or "").strip()
        if not _is_safe_private_host(host):
            raise ValueError("TCP-монитор: разрешён только локальный IP или localhost")
        raw_port = service.get("port", 0)
        if type(raw_port) is int:
            port = raw_port
        elif isinstance(raw_port, str) and re.fullmatch(r"[0-9]{1,5}", raw_port.strip()):
            port = int(raw_port.strip())
        else:
            raise ValueError("TCP-порт должен быть целым числом")
        if not 1 <= port <= 65535:
            raise ValueError("TCP-порт должен быть от 1 до 65535")
        clean.update({"host": host, "port": port})
    elif kind == "systemd":
        unit = str(service.get("unit") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@:-]{1,99}", unit):
            raise ValueError("Укажите корректное имя systemd-службы, например docker.service")
        clean["unit"] = unit
    elif kind == "json_api":
        clean["target"] = _validate_local_http_url(service.get("target"), "API endpoint")
        value_path = str(service.get("value_path") or "").strip()
        status_path = str(service.get("status_path") or "").strip()
        if not value_path and not status_path:
            raise ValueError("Для JSON API укажи хотя бы JSON-путь к значению или статусу")
        for path_value in (value_path, status_path):
            if path_value and (len(path_value) > 180 or not re.fullmatch(r"[A-Za-z0-9_.$\[\]-]+", path_value)):
                raise ValueError("JSON-путь содержит недопустимые символы")
        expected = _validate_display_text(service.get("expected_value", "true"), "Ожидаемое значение", 80)
        api_token = str(service.get("api_token") or "").strip()
        if len(api_token) > 512 or (api_token and not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", api_token)):
            raise ValueError("API-токен должен соответствовать формату Bearer token (ASCII без пробелов), до 512 символов")
        old = existing.get(monitor_id, {})
        if service.get("clear_api_token"):
            api_token = ""
        elif not api_token:
            api_token = str(old.get("api_token") or "")
        clean.update({
            "value_path": value_path,
            "status_path": status_path,
            "expected_value": expected[:80],
            "value_unit": _validate_display_text(service.get("value_unit") or "", "Единица измерения", 20),
            "value_label": _validate_display_text(service.get("value_label") or "Показатель", "Подпись показателя", 40),
        })
        if api_token:
            clean["api_token"] = api_token
    return clean


def _configured_services() -> list[dict[str, Any]]:
    """Revalidate persisted monitor definitions before any outbound network check."""
    raw_services = CONFIG.get("services", [])
    if not isinstance(raw_services, list):
        LOG.error("Ignoring invalid monitor configuration: services is not a list")
        return []
    if len(raw_services) > 32:
        LOG.error("Ignoring monitor definitions after the maximum of 32 entries")
        raw_services = raw_services[:32]
    existing = {
        str(item.get("id")): item
        for item in raw_services
        if isinstance(item, dict) and item.get("id") is not None
    }
    clean_services: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw_services:
        try:
            clean = _validate_service(item, existing)
            if clean["id"] in seen_ids:
                raise ValueError("duplicate monitor id")
            seen_ids.add(clean["id"])
            clean_services.append(clean)
        except (TypeError, ValueError, KeyError) as error:
            raw_id = item.get("id") if isinstance(item, dict) else None
            LOG.warning("Ignoring invalid persisted monitor definition (id=%s): %s", str(raw_id)[:40], str(error)[:160])
    return clean_services


MONITOR_LINE_KEYS = {
    "id", "name", "description", "desc", "url", "icon", "icon_url",
    "target", "host", "port", "unit", "value_path", "status_path",
    "expected_value", "value_unit", "value_label", "api_token",
    "kuma_id", "kuma_name", "uptime_monitor_id", "uptime_monitor_name",
}


def parse_monitor_line(line: str, existing: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Parse one safe, shell-like monitor declaration. Nothing is executed."""
    if not isinstance(line, str) or len(line) > 4096:
        raise ValueError("Строка монитора слишком длинная")
    try:
        tokens = shlex.split(line, posix=True)
    except ValueError as error:
        raise ValueError(f"Ошибка кавычек в строке: {error}") from error
    if not tokens:
        raise ValueError("Введи строку монитора")
    kind_aliases = {"http": "http", "tcp": "tcp", "systemd": "systemd", "json": "json_api", "api": "json_api", "json_api": "json_api"}
    requested_kind = tokens[0].casefold()
    if requested_kind not in kind_aliases:
        raise ValueError("Тип должен быть http, tcp, systemd или json_api")
    kind = kind_aliases[requested_kind]
    values: dict[str, str] = {}
    for token in tokens[1:]:
        key, separator, value = token.partition("=")
        if not separator or not key or not value:
            raise ValueError(f"Ожидается параметр key=value, получено: {token[:60]}")
        key = key.strip().casefold()
        if key not in MONITOR_LINE_KEYS:
            raise ValueError(f"Неизвестный параметр: {key}")
        if key in values:
            raise ValueError(f"Параметр {key} указан дважды")
        values[key] = value

    aliases = {
        "desc": "description", "icon": "icon_url", "kuma_id": "uptime_monitor_id",
        "kuma_name": "uptime_monitor_name",
    }
    for old_key, new_key in aliases.items():
        if old_key in values:
            if new_key in values:
                raise ValueError(f"Нельзя одновременно указывать {old_key} и {new_key}")
            values[new_key] = values.pop(old_key)

    monitor_id = values.pop("id", "").strip() or "monitor-" + secrets.token_hex(4)
    service: dict[str, Any] = {
        "id": monitor_id,
        "kind": kind,
        "name": values.pop("name", "").strip(),
        "description": values.pop("description", "").strip(),
        "url": values.pop("url", "").strip() or None,
        "icon_url": values.pop("icon_url", "").strip() or None,
    }
    if kind == "http":
        service["target"] = values.pop("target", "")
    elif kind == "tcp":
        service["host"] = values.pop("host", "")
        service["port"] = values.pop("port", "")
    elif kind == "systemd":
        service["unit"] = values.pop("unit", "")
    elif kind == "json_api":
        service["target"] = values.pop("target", "")
        service["value_path"] = values.pop("value_path", "")
        service["status_path"] = values.pop("status_path", "")
        service["expected_value"] = values.pop("expected_value", "true")
        service["value_unit"] = values.pop("value_unit", "")
        service["value_label"] = values.pop("value_label", "Показатель")
        service["api_token"] = values.pop("api_token", "")
    for key in ("uptime_monitor_id", "uptime_monitor_name"):
        if key in values:
            service[key] = values.pop(key)
    if values:
        raise ValueError("Параметры не подходят для этого типа монитора: " + ", ".join(sorted(values)))
    old_by_id = {str(item.get("id")): item for item in existing.values()}
    return _validate_service(service, old_by_id)

def validate_settings_payload(payload: dict[str, Any]) -> dict[str, Any]:
    raw_interval = payload.get("refresh_interval_seconds", CONFIG.get("refresh_interval_seconds", 12))
    if type(raw_interval) is int:
        interval = raw_interval
    elif isinstance(raw_interval, str) and re.fullmatch(r"[0-9]{1,3}", raw_interval.strip()):
        interval = int(raw_interval.strip())
    else:
        raise ValueError("Интервал обновления должен быть целым числом")
    if not 5 <= interval <= 300:
        raise ValueError("Интервал обновления должен быть от 5 до 300 секунд")

    current_services = _configured_services()
    existing = {str(item.get("id")): item for item in current_services}
    raw_services = payload.get("services", current_services)
    if not isinstance(raw_services, list) or len(raw_services) > 32:
        raise ValueError("Можно настроить не более 32 мониторов")
    services: list[dict[str, Any]] = []
    ids: set[str] = set()
    for item in raw_services:
        clean = _validate_service(item, existing)
        if clean["id"] in ids:
            raise ValueError("ID мониторов должны быть уникальными")
        ids.add(clean["id"])
        services.append(clean)

    kuma = payload.get("uptime_kuma", CONFIG.get("uptime_kuma", {}))
    if not isinstance(kuma, dict):
        raise ValueError("Настройки Uptime Kuma имеют неверный формат")
    old_kuma = CONFIG.get("uptime_kuma", {})
    slug = str(kuma.get("status_page_slug", old_kuma.get("status_page_slug", ""))).strip()
    if slug and (len(slug) > 80 or not re.fullmatch(r"[A-Za-z0-9_-]+", slug)):
        raise ValueError("Slug Status Page: только латинские буквы, цифры, дефис и подчёркивание")
    base_url = str(kuma.get("base_url", old_kuma.get("base_url", "http://127.0.0.1:3001"))).strip().rstrip("/")
    if len(base_url) > 256 or any(ord(char) < 0x20 or ord(char) == 0x7f for char in base_url):
        raise ValueError("Адрес Uptime Kuma имеет недопустимый формат")
    parsed_kuma = urlsplit(base_url)
    if (parsed_kuma.scheme != "http" or parsed_kuma.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed_kuma.username is not None or parsed_kuma.password is not None or parsed_kuma.path not in {"", "/"}
            or parsed_kuma.query or parsed_kuma.fragment):
        raise ValueError("Uptime Kuma должна быть указана локальным HTTP-адресом, например http://127.0.0.1:3001")
    try:
        kuma_port = parsed_kuma.port if parsed_kuma.port is not None else 3001
    except ValueError as error:
        raise ValueError("Некорректный порт Uptime Kuma") from error
    if not 1 <= kuma_port <= 65535:
        raise ValueError("Порт Uptime Kuma должен быть от 1 до 65535")
    kuma_host = "[::1]" if parsed_kuma.hostname == "::1" else parsed_kuma.hostname
    base_url = f"http://{kuma_host}:{kuma_port}"

    updated = dict(CONFIG)
    updated["refresh_interval_seconds"] = interval
    updated["services"] = services
    updated["uptime_kuma"] = {"base_url": base_url, "status_page_slug": slug}
    updated.setdefault("port", 8088)
    updated.setdefault("bind_host", "auto")
    updated.setdefault("network_interface", "auto")
    return updated


def public_settings() -> dict[str, Any]:
    services: list[dict[str, Any]] = []
    for original in _configured_services():
        item = {key: value for key, value in original.items() if key != "api_token"}
        item["has_api_token"] = bool(original.get("api_token"))
        services.append(item)
    return {
        "refresh_interval_seconds": int(CONFIG.get("refresh_interval_seconds", 12)),
        "uptime_kuma": {
            "base_url": CONFIG.get("uptime_kuma", {}).get("base_url", "http://127.0.0.1:3001"),
            "status_page_slug": CONFIG.get("uptime_kuma", {}).get("status_page_slug", ""),
        },
        "services": services,
    }


def _json_path_value(payload: Any, path_value: str) -> Any:
    """Read a dotted JSON path with optional numeric array indexes safely."""
    if not path_value or len(path_value) > 180:
        return None
    tokens: list[str] = []
    position = 0
    while position < len(path_value):
        if path_value[position] == ".":
            position += 1
            continue
        if path_value[position] == "[":
            match = re.match(r"\[(\d+)\]", path_value[position:])
            if not match:
                return None
            tokens.append(match.group(1))
            position += len(match.group(0))
            continue
        match = re.match(r"[A-Za-z0-9_$-]+", path_value[position:])
        if not match:
            return None
        tokens.append(match.group(0))
        position += len(match.group(0))
    if not tokens:
        return None

    current = payload
    for key in tokens:
        if isinstance(current, dict):
            current = current.get(key)
        elif isinstance(current, list) and key.isdigit():
            index = int(key)
            current = current[index] if 0 <= index < len(current) else None
        else:
            return None
        if current is None:
            return None
    return current


_previous_network: tuple[float, int, int] | None = None
_network_lock = Lock()


def read_cpu_model() -> str:
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
        match = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.MULTILINE)
        if match:
            return match.group(1).strip()
    except OSError:
        pass
    return platform.processor() or "Неизвестный процессор"


def read_sysfs_text(path: str) -> str | None:
    try:
        value = Path(path).read_text(encoding="utf-8", errors="replace").strip()
        return value or None
    except OSError:
        return None


def _interface_ipv4(interface: str, addresses: dict[str, list[Any]]) -> str | None:
    for address in addresses.get(interface, []):
        raw = getattr(address, "address", "")
        try:
            parsed = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if isinstance(parsed, ipaddress.IPv4Address) and _is_safe_private_host(str(parsed)) and not parsed.is_loopback:
            return str(parsed)
    return None


def _interface_ipv4_ioctl(interface: str) -> str | None:
    """Read an interface IPv4 address using AF_INET only as a psutil fallback."""
    if not interface or len(interface.encode("utf-8")) > 15:
        return None
    request = struct.pack("256s", interface.encode("utf-8"))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            response = fcntl.ioctl(sock.fileno(), 0x8915, request)  # SIOCGIFADDR
        value = socket.inet_ntoa(response[20:24])
        parsed = ipaddress.ip_address(value)
        if isinstance(parsed, ipaddress.IPv4Address) and _is_safe_private_host(str(parsed)) and not parsed.is_loopback:
            return str(parsed)
    except (OSError, ValueError):
        return None
    return None


def _available_interfaces() -> list[str]:
    """List interface names from sysfs without opening AF_PACKET/NETLINK sockets."""
    try:
        return sorted(item.name for item in Path("/sys/class/net").iterdir() if item.is_dir())
    except OSError as error:
        LOG.warning("Could not enumerate /sys/class/net: %s", error)
        return []


def _interface_operstate(interface: str) -> str | None:
    """Read an interface state from sysfs; unknown/missing is not fatal."""
    if not interface or "/" in interface or interface in {".", ".."}:
        return None
    return read_sysfs_text(f"/sys/class/net/{interface}/operstate")


def _default_route_interface() -> str | None:
    """Return the lowest-metric IPv4 default-route interface on Linux."""
    routes: list[tuple[int, str]] = []
    try:
        lines = Path("/proc/net/route").read_text(encoding="ascii", errors="replace").splitlines()[1:]
        for line in lines:
            fields = line.split()
            if len(fields) < 7 or fields[1] != "00000000":
                continue
            try:
                flags = int(fields[3], 16)
                metric = int(fields[6], 10)
            except ValueError:
                continue
            if flags & 1:
                routes.append((metric, fields[0]))
    except OSError:
        return None
    return min(routes)[1] if routes else None


def detect_network_environment() -> dict[str, str | None]:
    """Detect the primary LAN interface using /proc, /sys and AF_INET only.

    This deliberately avoids psutil.net_if_addrs()/net_if_stats(): on some
    Debian systemd sandbox combinations psutil opens a socket family that is
    denied by RestrictAddressFamilies, raising EAFNOSUPPORT during startup.
    """
    interfaces = set(_available_interfaces())
    configured = str(CONFIG.get("network_interface", "") or "").strip()
    default_iface = _default_route_interface()

    candidates: list[str] = []
    if configured and configured.lower() != "auto" and configured in interfaces:
        candidates.append(configured)
    if default_iface and default_iface in interfaces and default_iface not in candidates:
        candidates.append(default_iface)
    for name in sorted(interfaces):
        if name not in candidates:
            candidates.append(name)

    excluded_prefixes = ("lo", "docker", "br-", "veth", "virbr", "wt", "wg", "tun", "tap")
    for interface in candidates:
        if interface.startswith(excluded_prefixes):
            continue
        state = _interface_operstate(interface)
        if state == "down":
            continue
        ipv4 = _interface_ipv4_ioctl(interface)
        if ipv4:
            return {"interface": interface, "ipv4": ipv4}

    return {"interface": None, "ipv4": None}


def detect_host_profile() -> dict[str, Any]:
    """Capture host identity once when the systemd service starts."""
    try:
        release = platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
    except (AttributeError, OSError):
        release = "Linux"
    network = detect_network_environment()
    vendor = read_sysfs_text("/sys/class/dmi/id/sys_vendor")
    product = read_sysfs_text("/sys/class/dmi/id/product_name")
    board_vendor = read_sysfs_text("/sys/class/dmi/id/board_vendor")
    board_name = read_sysfs_text("/sys/class/dmi/id/board_name")
    platform_parts = [part for part in (vendor, product, board_vendor, board_name) if part]
    platform_model = " / ".join(dict.fromkeys(platform_parts)) if platform_parts else None
    return {
        "cpu_model": read_cpu_model(),
        "cpu_cores": psutil.cpu_count(logical=False) or psutil.cpu_count() or 1,
        "cpu_threads": psutil.cpu_count(logical=True) or 1,
        "memory_total": int(psutil.virtual_memory().total),
        "os": release,
        "kernel": platform.release(),
        "platform_model": platform_model,
        "network_interface": network["interface"],
        "primary_ipv4": network["ipv4"],
    }


# Rebuilt on every service start, including every host reboot after moving the disk.
HOST_PROFILE = detect_host_profile()


def _safe_int_file(path: Path, default: int = 0) -> int:
    try:
        return int(path.read_text(encoding="utf-8", errors="replace").strip())
    except (OSError, ValueError):
        return default


def _pci_name_lookup(vendor_id: str, device_id: str) -> str | None:
    """Best-effort lookup from the locally installed pci.ids database."""
    candidates = (Path("/usr/share/misc/pci.ids"), Path("/usr/share/hwdata/pci.ids"))
    for db in candidates:
        try:
            lines = db.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        active_vendor = False
        for line in lines:
            if not line or line.startswith("#"):
                continue
            if not line.startswith("\t") and not line.startswith(" "):
                active_vendor = line[:4].lower() == vendor_id.lower()
                continue
            if active_vendor and line.startswith("\t") and not line.startswith("\t\t"):
                if line[:4].lower() == device_id.lower():
                    return line[6:].strip() or None
    return None


def _pci_class_name(class_id: str) -> str:
    try:
        base = int(class_id[:2], 16)
    except (ValueError, TypeError):
        return "PCI-устройство"
    return {
        0x01: "Контроллер хранения",
        0x02: "Сетевой контроллер",
        0x03: "Графика",
        0x04: "Мультимедиа",
        0x05: "Память",
        0x06: "Мост / чипсет",
        0x07: "Контроллер связи",
        0x08: "Системная периферия",
        0x0C: "Последовательная шина",
    }.get(base, "PCI-устройство")


def get_pcie_devices() -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    root = Path("/sys/bus/pci/devices")
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return devices
    for entry in entries[:64]:
        vendor = read_sysfs_text(str(entry / "vendor")) or ""
        device = read_sysfs_text(str(entry / "device")) or ""
        class_id = (read_sysfs_text(str(entry / "class")) or "0x000000").removeprefix("0x")
        vendor_id = vendor.removeprefix("0x").lower()
        device_id = device.removeprefix("0x").lower()
        if len(vendor_id) != 4 or len(device_id) != 4:
            continue
        try:
            driver = (entry / "driver").resolve().name
        except OSError:
            driver = None
        def link_value(name: str) -> str | None:
            return read_sysfs_text(str(entry / name))
        speed = link_value("current_link_speed")
        width = link_value("current_link_width")
        max_speed = link_value("max_link_speed")
        max_width = link_value("max_link_width")
        display_name = _pci_name_lookup(vendor_id, device_id)
        devices.append({
            "address": entry.name,
            "vendor_id": vendor_id,
            "device_id": device_id,
            "name": display_name or f"PCI {vendor_id}:{device_id}",
            "category": _pci_class_name(class_id),
            "driver": driver,
            "link": f"{speed} ×{width}" if speed and width else None,
            "max_link": f"{max_speed} ×{max_width}" if max_speed and max_width else None,
        })
    return devices


def _partition_parent_name(device: str) -> str:
    name = Path(device).name
    match = re.match(r"^(nvme\d+n\d+|mmcblk\d+)p\d+$", name)
    if match:
        return match.group(1)
    return re.sub(r"\d+$", "", name)


def get_storage_devices() -> list[dict[str, Any]]:
    """Return basic block-device inventory and mounted filesystem usage."""
    result: list[dict[str, Any]] = []
    root = Path("/sys/block")
    io = psutil.disk_io_counters(perdisk=True) or {}
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return result
    mounts: dict[str, list[dict[str, Any]]] = {}
    try:
        partitions = psutil.disk_partitions(all=False)
    except (OSError, AttributeError):
        partitions = []
    for part in partitions:
        device_name = Path(part.device).name
        parent = _partition_parent_name(part.device)
        if not parent:
            continue
        item: dict[str, Any] = {"name": device_name, "mountpoint": part.mountpoint}
        try:
            usage = psutil.disk_usage(part.mountpoint)
            item.update({
                "total_bytes": int(usage.total),
                "used_bytes": int(usage.used),
                "free_bytes": int(usage.free),
                "percent": round(usage.percent, 1),
            })
        except (OSError, PermissionError):
            pass
        mounts.setdefault(parent, []).append(item)

    for entry in entries[:32]:
        name = entry.name
        if name.startswith(("loop", "ram", "zram", "fd")):
            continue
        if not (entry / "device").exists() and not name.startswith(("nvme", "mmcblk")):
            # Keep dm/MD virtual devices out of the physical-drive list.
            continue
        sectors = _safe_int_file(entry / "size")
        size_bytes = sectors * 512
        rotational_value = _safe_int_file(entry / "queue" / "rotational", -1)
        media_type = "HDD" if rotational_value == 1 else ("SSD / Flash" if rotational_value == 0 else "Не определён")
        model = read_sysfs_text(str(entry / "device" / "model"))
        vendor = read_sysfs_text(str(entry / "device" / "vendor"))
        stats = io.get(name)
        result.append({
            "name": name,
            "model": model or "Модель не сообщается",
            "vendor": vendor,
            "size_bytes": size_bytes,
            "media_type": media_type,
            "removable": _safe_int_file(entry / "removable") == 1,
            "read_bytes": int(getattr(stats, "read_bytes", 0)) if stats else 0,
            "write_bytes": int(getattr(stats, "write_bytes", 0)) if stats else 0,
            "partitions": mounts.get(name, []),
        })
    return result


def get_cpu_detail(per_core: list[float]) -> dict[str, Any]:
    cpuinfo = ""
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    first = {}
    if cpuinfo:
        first_block = cpuinfo.split("\n\n", 1)[0]
        for line in first_block.splitlines():
            key, sep, value = line.partition(":")
            if sep:
                first[key.strip()] = value.strip()
    try:
        frequencies = psutil.cpu_freq(percpu=True) or []
    except (AttributeError, OSError):
        frequencies = []
    cores: list[dict[str, Any]] = []
    for index, percent in enumerate(per_core[:64]):
        base = Path(f"/sys/devices/system/cpu/cpu{index}")
        core_id = read_sysfs_text(str(base / "topology" / "core_id"))
        package_id = read_sysfs_text(str(base / "topology" / "physical_package_id"))
        governor = read_sysfs_text(str(base / "cpufreq" / "scaling_governor"))
        freq = frequencies[index].current if index < len(frequencies) and frequencies[index] else None
        cores.append({
            "logical_id": index,
            "core_id": core_id,
            "package_id": package_id,
            "usage_percent": round(float(percent), 1),
            "frequency_mhz": round(float(freq), 0) if freq else None,
            "governor": governor,
        })
    features = str(first.get("flags") or first.get("Features") or "").split()
    cache = first.get("cache size") or first.get("Cache Size")
    return {
        "model": HOST_PROFILE.get("cpu_model"),
        "physical_cores": HOST_PROFILE.get("cpu_cores"),
        "logical_threads": HOST_PROFILE.get("cpu_threads"),
        "vendor": first.get("vendor_id"),
        "family": first.get("cpu family"),
        "model_number": first.get("model"),
        "stepping": first.get("stepping"),
        "cache": cache,
        "microcode": first.get("microcode"),
        "cores": cores,
        "features": features[:48],
    }


def get_temperature_readings() -> list[dict[str, Any]]:
    readings: list[dict[str, Any]] = []
    seen: set[tuple[str, float]] = set()
    try:
        sensors = psutil.sensors_temperatures(fahrenheit=False)
    except (AttributeError, NotImplementedError, OSError):
        sensors = {}
    for sensor_name, entries in (sensors or {}).items():
        for entry in entries:
            try:
                value = float(getattr(entry, "current", None))
            except (TypeError, ValueError):
                continue
            if not -20.0 <= value <= 150.0:
                continue
            label = (getattr(entry, "label", "") or sensor_name or "Sensor").strip()
            key = (label.casefold(), round(value, 1))
            if key in seen:
                continue
            seen.add(key)
            readings.append({"label": label, "sensor": sensor_name, "celsius": round(value, 1)})
    if not readings:
        for zone in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
            raw = _safe_int_file(zone / "temp", -1)
            if raw < -20000 or raw > 150000:
                continue
            label = read_sysfs_text(str(zone / "type")) or zone.name
            readings.append({"label": label, "sensor": "thermal", "celsius": round(raw / 1000, 1)})
    return readings


def get_temperature() -> dict[str, Any] | None:
    readings = get_temperature_readings()
    if not readings:
        return None
    cpu_readings = [item for item in readings if any(
        token in f"{item['label']} {item['sensor']}".lower()
        for token in ("core", "package", "cpu", "текущ")
    )]
    candidates = cpu_readings or readings
    hottest = max(candidates, key=lambda item: item["celsius"])
    cpu_labels = [item["label"] for item in cpu_readings]
    label = " · ".join(cpu_labels[:4]) if cpu_labels else hottest["label"]
    return {
        "celsius": hottest["celsius"],
        "label": label,
        "sensors": readings,
        "cpu_sensor_count": len(cpu_readings),
    }


def get_network_rates() -> dict[str, Any]:
    global _previous_network
    counters = psutil.net_io_counters(pernic=True)
    iface = HOST_PROFILE.get("network_interface") or ""
    if not iface or iface not in counters:
        network = detect_network_environment()
        iface = str(network.get("interface") or "")
    if not iface or iface not in counters:
        candidates = [name for name in counters if name != "lo" and not name.startswith(("docker", "br-", "veth", "wt", "wg"))]
        iface = candidates[0] if candidates else ""

    now = time.monotonic()
    if not iface or iface not in counters:
        with _network_lock:
            _previous_network = None
        return {"interface": None, "rx_mbps": 0.0, "tx_mbps": 0.0}

    current = counters[iface]
    rx = int(current.bytes_recv)
    tx = int(current.bytes_sent)
    rx_mbps = tx_mbps = 0.0
    with _network_lock:
        if _previous_network is not None:
            old_time, old_rx, old_tx = _previous_network
            elapsed = max(now - old_time, 0.001)
            rx_mbps = max(0.0, (rx - old_rx) * 8 / elapsed / 1_000_000)
            tx_mbps = max(0.0, (tx - old_tx) * 8 / elapsed / 1_000_000)
        _previous_network = (now, rx, tx)
    return {
        "interface": iface,
        "rx_mbps": round(rx_mbps, 2),
        "tx_mbps": round(tx_mbps, 2),
    }


def get_systemd_status(unit: str) -> tuple[str, str | None, float]:
    started = time.monotonic()
    try:
        result = subprocess.run(
            ["/usr/bin/systemctl", "is-active", unit],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        state = (result.stdout or result.stderr).strip().splitlines()
        value = state[0] if state else "unknown"
        status = "up" if result.returncode == 0 and value == "active" else "down"
        return status, value, round((time.monotonic() - started) * 1000, 1)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown", "systemctl недоступен", round((time.monotonic() - started) * 1000, 1)


def get_tcp_status(host: str, port: int) -> tuple[str, str | None, float]:
    started = time.monotonic()
    try:
        with socket.create_connection((host, int(port)), timeout=1.0):
            return "up", f"TCP {port}", round((time.monotonic() - started) * 1000, 1)
    except (OSError, ValueError):
        return "down", f"TCP {port}", round((time.monotonic() - started) * 1000, 1)



class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def _build_safe_url_opener() -> urllib.request.OpenerDirector:
    # Never use HTTP_PROXY/HTTPS_PROXY from the service environment for local
    # monitor checks. A proxy could otherwise receive private URLs and Bearer tokens.
    # Also refuse redirects so a local endpoint cannot forward a request elsewhere.
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirectHandler(),
    )


def _safe_urlopen(request: urllib.request.Request, timeout: float):
    return _build_safe_url_opener().open(request, timeout=timeout)

def get_http_status(target: str) -> tuple[str, str | None, float]:
    started = time.monotonic()
    request = urllib.request.Request(
        target,
        headers={"User-Agent": "VALMAC-Sentinel-Light/0.3.2"},
        method="GET",
    )
    try:
        with _safe_urlopen(request, timeout=1.5) as response:
            code = int(response.status)
            status = "up" if 200 <= code < 500 else "down"
            return status, f"HTTP {code}", round((time.monotonic() - started) * 1000, 1)
    except urllib.error.HTTPError as error:
        try:
            code = int(error.code)
        finally:
            error.close()
        status = "up" if 200 <= code < 500 else "down"
        return status, f"HTTP {code}", round((time.monotonic() - started) * 1000, 1)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return "down", "Нет ответа", round((time.monotonic() - started) * 1000, 1)


def get_json_api_status(service: dict[str, Any]) -> tuple[str, str, float, str | None]:
    started = time.monotonic()
    headers = {"User-Agent": "VALMAC-Sentinel-Light/0.3.2", "Accept": "application/json"}
    token = str(service.get("api_token") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(str(service.get("target", "")), headers=headers, method="GET")
    try:
        with _safe_urlopen(request, timeout=2.0) as response:
            if not 200 <= int(response.status) < 300:
                return "down", f"HTTP {response.status}", round((time.monotonic() - started) * 1000, 1), None
            raw = response.read(262145)
        if len(raw) > 262144:
            return "down", "JSON-ответ больше 256 КБ", round((time.monotonic() - started) * 1000, 1), None
        payload = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
        status_path = str(service.get("status_path") or "")
        status = "up"
        detail = f"HTTP {response.status}"
        if status_path:
            actual = _json_path_value(payload, status_path)
            expected = str(service.get("expected_value", "true")).casefold()
            is_up = str(actual).casefold() == expected if actual is not None else False
            status = "up" if is_up else "down"
            detail = f"{status_path}: {_sanitize_external_text(actual, 50) if actual is not None else 'нет поля'}"
        value_path = str(service.get("value_path") or "")
        value = _json_path_value(payload, value_path) if value_path else None
        reading = None
        if isinstance(value, (str, int, float, bool)):
            reading = f"{service.get('value_label') or 'Показатель'}: {_sanitize_external_text(value, 64)}{service.get('value_unit') or ''}"
        elif value is not None:
            reading = f"{service.get('value_label') or 'Показатель'}: получен JSON"
        return status, detail, round((time.monotonic() - started) * 1000, 1), reading
    except urllib.error.HTTPError as error:
        try:
            code = int(error.code)
        finally:
            error.close()
        return "down", f"HTTP {code}", round((time.monotonic() - started) * 1000, 1), None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return "down", "API не отвечает или вернула неверный JSON", round((time.monotonic() - started) * 1000, 1), None


def check_service(service: dict[str, Any]) -> dict[str, Any]:
    kind = service.get("kind")
    if kind == "systemd":
        status, detail, latency = get_systemd_status(str(service.get("unit", "")))
    elif kind == "tcp":
        status, detail, latency = get_tcp_status(
            str(service.get("host", "127.0.0.1")), int(service.get("port", 0))
        )
    elif kind == "http":
        status, detail, latency = get_http_status(str(service.get("target", "")))
    elif kind == "json_api":
        status, detail, latency, reading = get_json_api_status(service)
    else:
        status, detail, latency = "unknown", "Неизвестный тип проверки", 0.0
        reading = None

    return {
        "id": str(service.get("id", "service")),
        "name": str(service.get("name", "Сервис")),
        "description": str(service.get("description", "")),
        "status": status,
        "detail": detail,
        "latency_ms": latency,
        "url": service.get("url"),
        "icon_url": service.get("icon_url"),
        "reading": locals().get("reading"),
    }


def _normalize_monitor_name(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _heartbeat_timestamp(value: Any) -> float:
    if not value:
        return 0.0
    try:
        raw = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _fetch_kuma_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "VALMAC-Sentinel-Light/0.3.2", "Accept": "application/json"},
        method="GET",
    )
    try:
        with _safe_urlopen(request, timeout=1.0) as response:
            raw = response.read((2 * 1024 * 1024) + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("Uptime Kuma JSON response exceeds 2 MiB")
        payload = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except urllib.error.HTTPError as error:
        error.close()
        raise
    if not isinstance(payload, dict):
        raise ValueError("Uptime Kuma вернула неожиданный JSON")
    return payload


def _empty_uptime_data(slug: str, message: str) -> dict[str, Any]:
    return {
        "ready": False,
        "configured": bool(slug),
        "slug": slug,
        "period_hours": 24,
        "message": message,
        "monitors": {},
    }


def get_kuma_uptime_data(service_config: list[dict[str, Any]]) -> dict[str, Any]:
    """Read uptime ratios and latest heartbeat from a published local Kuma status page.

    Public status-page endpoints avoid storing Uptime Kuma credentials or tokens in
    this read-only dashboard. The configured base URL is deliberately restricted
    to loopback to prevent this feature becoming an SSRF proxy.
    """
    global _kuma_cache_at, _kuma_cache_key, _kuma_cache_value

    settings = CONFIG.get("uptime_kuma", {})
    base_url = str(settings.get("base_url", "http://127.0.0.1:3002")).rstrip("/")
    slug = str(settings.get("status_page_slug", "")).strip()
    if not slug:
        return _empty_uptime_data("", "Интеграция Uptime Kuma отключена в config.json.")
    if len(slug) > 80 or not re.fullmatch(r"[A-Za-z0-9_-]+", slug):
        return _empty_uptime_data(slug, "Некорректный slug Status Page в config.json.")

    try:
        parsed = urlsplit(base_url)
        safe_kuma_url = (
            len(base_url) <= 256
            and parsed.scheme == "http"
            and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
            and parsed.username is None
            and parsed.password is None
            and parsed.path in {"", "/"}
            and not parsed.query
            and not parsed.fragment
            and (parsed.port is None or 1 <= parsed.port <= 65535)
        )
    except ValueError:
        safe_kuma_url = False
    if not safe_kuma_url:
        return _empty_uptime_data(slug, "Uptime Kuma должна быть локальным HTTP loopback-адресом без учётных данных, пути или параметров.")
    base_url = f"http://{parsed.hostname}" + (f":{parsed.port}" if parsed.port else "")

    cache_key = f"{base_url}/{slug}"
    now = time.monotonic()
    with _kuma_cache_lock:
        if _kuma_cache_value is not None and _kuma_cache_key == cache_key and now - _kuma_cache_at < KUMA_CACHE_TTL_SECONDS:
            cached = json.loads(json.dumps(_kuma_cache_value))
        else:
            escaped_slug = quote(slug, safe="")
            try:
                page = _fetch_kuma_json(f"{base_url}/api/status-page/{escaped_slug}")
                heartbeat = _fetch_kuma_json(f"{base_url}/api/status-page/heartbeat/{escaped_slug}")
                groups = page.get("publicGroupList", [])
                if not page.get("config", {}).get("published", False):
                    raise ValueError("Status Page не опубликована")

                public_monitors: list[dict[str, Any]] = []
                for group in groups if isinstance(groups, list) else []:
                    monitor_list = group.get("monitorList", []) if isinstance(group, dict) else []
                    if isinstance(monitor_list, list):
                        public_monitors.extend(m for m in monitor_list if isinstance(m, dict))

                by_name: dict[str, list[dict[str, Any]]] = {}
                by_id: dict[str, dict[str, Any]] = {}
                for monitor in public_monitors:
                    monitor_id = str(monitor.get("id", ""))
                    name_key = _normalize_monitor_name(monitor.get("name"))
                    if monitor_id:
                        by_id[monitor_id] = monitor
                    if name_key:
                        by_name.setdefault(name_key, []).append(monitor)

                heartbeat_list = heartbeat.get("heartbeatList", {})
                uptime_list = heartbeat.get("uptimeList", {})
                mapped: dict[str, Any] = {}
                for service in service_config:
                    service_id = str(service.get("id", "service"))
                    requested_id = service.get("uptime_monitor_id")
                    requested_name = service.get("uptime_monitor_name") or service.get("name", "")
                    monitor = by_id.get(str(requested_id)) if requested_id is not None else None
                    if monitor is None:
                        matches = by_name.get(_normalize_monitor_name(requested_name), [])
                        if len(matches) == 1:
                            monitor = matches[0]

                    if monitor is None:
                        mapped[service_id] = {
                            "percent": None,
                            "period_hours": 24,
                            "status": "not_added",
                            "monitor_name": str(requested_name),
                        }
                        continue

                    monitor_id = str(monitor.get("id", ""))
                    beat_values = heartbeat_list.get(monitor_id, []) if isinstance(heartbeat_list, dict) else []
                    beats = [b for b in beat_values if isinstance(b, dict)] if isinstance(beat_values, list) else []
                    latest = max(beats, key=lambda item: _heartbeat_timestamp(item.get("time")), default={})
                    status_value = latest.get("status")
                    status_map = {0: "down", 1: "up", 2: "pending", 3: "maintenance"}
                    try:
                        status_value = int(status_value)
                    except (TypeError, ValueError):
                        status_value = -1
                    uptime_ratio = uptime_list.get(f"{monitor_id}_24") if isinstance(uptime_list, dict) else None
                    try:
                        uptime_ratio = float(uptime_ratio)
                    except (TypeError, ValueError):
                        uptime_ratio = None
                    percent = round(uptime_ratio * 100, 2) if uptime_ratio is not None and 0 <= uptime_ratio <= 1 else None
                    mapped[service_id] = {
                        "percent": percent,
                        "period_hours": 24,
                        "status": status_map.get(status_value, "unknown"),
                        "monitor_name": str(monitor.get("name", requested_name)),
                        "last_check": latest.get("time"),
                        "last_message": str(latest.get("msg", ""))[:160] if latest else "",
                    }

                message = (
                    "Данные доступности за 24 часа из Uptime Kuma. Последняя проверка показана отдельно."
                    if public_monitors else
                    f"Status Page «{slug}» опубликована, но в её публичную группу ещё не добавлены мониторы."
                )
                cached = {
                    "ready": bool(public_monitors),
                    "configured": True,
                    "slug": slug,
                    "period_hours": 24,
                    "message": message,
                    "monitors": mapped,
                }
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError, json.JSONDecodeError, RecursionError) as error:
                detail = "Status Page не найдена или не опубликована." if isinstance(error, urllib.error.HTTPError) and error.code == 404 else str(error)
                cached = _empty_uptime_data(slug, f"Опубликуй в Uptime Kuma Status Page со slug «{slug}». {detail}")

            _kuma_cache_key = cache_key
            _kuma_cache_at = now
            _kuma_cache_value = json.loads(json.dumps(cached))

    return cached


def get_hardware_details() -> dict[str, Any]:
    """Expensive inventory is requested only when the user expands details.

    Disk inventory and PCI enumeration are cached briefly rather than repeated
    on every lightweight telemetry poll.
    """
    global _hardware_cache_at, _hardware_cache_value
    now = time.monotonic()
    with _hardware_cache_lock:
        if _hardware_cache_value is not None and now - _hardware_cache_at < _HARDWARE_CACHE_TTL_SECONDS:
            return json.loads(json.dumps(_hardware_cache_value))
        memory = psutil.virtual_memory()
        try:
            per_core = psutil.cpu_percent(interval=None, percpu=True)
        except (AttributeError, OSError):
            per_core = [psutil.cpu_percent(interval=None)]
        swap = psutil.swap_memory()
        temperature_readings = get_temperature_readings()
        value = {
            "cpu": get_cpu_detail(per_core),
            "memory": {
                "total_bytes": int(memory.total),
                "used_bytes": int(memory.used),
                "available_bytes": int(memory.available),
                "percent": round(memory.percent, 1),
                "swap_total_bytes": int(swap.total),
                "swap_used_bytes": int(swap.used),
                "swap_percent": round(swap.percent, 1),
            },
            "disks": get_storage_devices(),
            "temperatures": temperature_readings,
            "pcie": get_pcie_devices(),
        }
        _hardware_cache_value = json.loads(json.dumps(value))
        _hardware_cache_at = now
        return value


def get_overview() -> dict[str, Any]:
    memory = psutil.virtual_memory()
    disk = shutil.disk_usage("/")
    cpu_freq = psutil.cpu_freq()
    uptime_seconds = max(0, int(time.time() - psutil.boot_time()))
    try:
        load_1, load_5, load_15 = os.getloadavg()
    except (AttributeError, OSError):
        load_1 = load_5 = load_15 = 0.0

    cpu_percent = round(psutil.cpu_percent(interval=None), 1)
    temperature = get_temperature()
    service_config = _configured_services()
    if service_config:
        # Check independent endpoints concurrently so one offline service cannot
        # stall the dashboard refresh cycle behind several sequential timeouts.
        with ThreadPoolExecutor(max_workers=min(8, len(service_config))) as pool:
            services = list(pool.map(check_service, service_config))
    else:
        services = []
    online = sum(1 for item in services if item["status"] == "up")
    kuma_data = get_kuma_uptime_data(service_config)
    kuma_monitors = kuma_data.get("monitors", {})
    for service in services:
        service["uptime"] = kuma_monitors.get(service["id"], {
            "percent": None, "period_hours": 24, "status": "unknown", "monitor_name": service["name"]
        })

    try:
        root_fs = psutil.disk_partitions(all=False)
        root_device = next((p.device for p in root_fs if p.mountpoint == "/"), "unknown")
    except Exception:
        root_device = "unknown"

    os_name = str(HOST_PROFILE.get("os") or "Linux")

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "host": {
            "hostname": platform.node(),
            "os": os_name,
            "kernel": str(HOST_PROFILE.get("kernel") or platform.release()),
            "cpu_model": str(HOST_PROFILE.get("cpu_model") or "Неизвестный процессор"),
            "cpu_cores": int(HOST_PROFILE.get("cpu_cores") or 1),
            "cpu_threads": int(HOST_PROFILE.get("cpu_threads") or 1),
            "platform_model": HOST_PROFILE.get("platform_model"),
            "primary_ipv4": HOST_PROFILE.get("primary_ipv4"),
            "network_interface": HOST_PROFILE.get("network_interface"),
            "memory_total_at_boot": int(HOST_PROFILE.get("memory_total") or memory.total),
            "uptime_seconds": uptime_seconds,
        },
        "metrics": {
            "cpu_percent": cpu_percent,
            "cpu_mhz": round(cpu_freq.current, 0) if cpu_freq else None,
            "memory_percent": round(memory.percent, 1),
            "memory_used": int(memory.used),
            "memory_total": int(memory.total),
            "swap_percent": round(psutil.swap_memory().percent, 1),
            "disk_percent": round(disk.used / disk.total * 100, 1) if disk.total else 0,
            "disk_used": int(disk.used),
            "disk_total": int(disk.total),
            "disk_free": int(disk.free),
            "disk_device": root_device,
            "temperature": temperature,
            "network": get_network_rates(),
            "load_average": [round(load_1, 2), round(load_5, 2), round(load_15, 2)],
        },
        "services": services,
        "uptime_kuma": {
            **{k: v for k, v in kuma_data.items() if k != "monitors"},
            "base_url": CONFIG.get("uptime_kuma", {}).get("base_url", "http://127.0.0.1:3001"),
        },
        "service_summary": {"online": online, "total": len(services)},
        "refresh_interval_seconds": int(CONFIG.get("refresh_interval_seconds", 12)),
    }


CUSTOM_LOGO_NAMES = ("custom-logo.png", "custom-logo.jpg", "custom-logo.webp")


def _atomic_write_data_file(name: str, content: bytes, mode: int = 0o640) -> None:
    if name not in CUSTOM_LOGO_NAMES:
        raise ValueError("Недопустимое имя файла")
    target = CONFIG_PATH.parent / name
    _reject_config_path_symlinks(target)
    if target.exists():
        current = target.lstat()
        if not stat.S_ISREG(current.st_mode) or current.st_nlink != 1:
            raise ValueError("Файл логотипа должен быть обычным файлом без hardlink")
    fd, temp_name = tempfile.mkstemp(prefix=".logo-", suffix=".tmp", dir=str(CONFIG_PATH.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
        directory_fd = os.open(CONFIG_PATH.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _remove_custom_logo() -> None:
    for name in CUSTOM_LOGO_NAMES:
        try:
            (CONFIG_PATH.parent / name).unlink()
        except FileNotFoundError:
            pass



def _normalize_host_header(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw or len(raw) > 255 or any(char in raw for char in "\r\n\t /\\"):
        return None
    try:
        direct_ip = ipaddress.ip_address(raw.strip("[]"))
        return str(direct_ip).casefold()
    except ValueError:
        pass
    try:
        parsed = urlsplit("//" + raw)
        if not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.path or parsed.query or parsed.fragment:
            return None
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            return None
        hostname = parsed.hostname.rstrip(".").casefold()
        if not hostname or any(not part for part in hostname.split(".")):
            return None
        return hostname
    except ValueError:
        return None


def _request_host_is_allowed(handler: BaseHTTPRequestHandler) -> bool:
    """Reject unknown Host headers to reduce DNS-rebinding exposure."""
    allowed = {"localhost", "127.0.0.1", "::1"}
    for value in (
        HOST_PROFILE.get("primary_ipv4"),
        handler.server.server_address[0],
    ):
        normalized = _normalize_host_header(value)
        if normalized:
            allowed.add(normalized)
    configured = CONFIG.get("allowed_hosts", [])
    if isinstance(configured, list):
        for value in configured:
            normalized = _normalize_host_header(value)
            if normalized:
                allowed.add(normalized)
    host_headers = _header_values(handler.headers, "Host")
    if len(host_headers) != 1:
        return False
    requested = _normalize_host_header(host_headers[0])
    return requested in allowed if requested else False


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "VALMAC-Sentinel-Light"
    sys_version = ""

    def log_message(self, fmt: str, *args: Any) -> None:
        # Request lines and header-derived format arguments are attacker-controlled.
        # Keep terminal/journal output single-line and prevent bidi/control spoofing.
        message = _sanitize_external_text(fmt % args, 512)
        LOG.info("%s - %s", self.client_address[0], message)

    def _security_headers(self, content_type: str, length: int, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' https:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()

    def _send_json(self, payload: dict[str, Any], status: int = 200, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' https:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json_response(self, payload: dict[str, Any], status: int = 200, cookie: str | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' https:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message: str, status: int = 400) -> None:
        self._json_response({"ok": False, "error": message}, status)

    def _require_admin(self, csrf: bool = False) -> dict[str, Any] | None:
        if not _same_origin_request(self):
            self._send_error_json("Запрос отклонён: источник не совпадает с адресом панели", 403)
            return None
        session = _request_session(self)
        if not session:
            self._send_error_json("Требуется вход администратора", 401)
            return None
        csrf_headers = _header_values(self.headers, "X-CSRF-Token")
        if csrf and (len(csrf_headers) != 1 or not _csrf_matches(session, csrf_headers[0])):
            self._send_error_json("CSRF-проверка не пройдена. Обновите страницу и войдите снова.", 403)
            return None
        return session

    def do_GET(self) -> None:  # noqa: N802
        if not _request_host_is_allowed(self):
            self._send_error_json("Запрос отклонён: Host не входит в список локальных адресов", 421)
            self.close_connection = True
            return
        path = _parse_origin_request_path(self.path)
        if path is None:
            self._send_error_json("Некорректный формат адреса запроса", 400)
            self.close_connection = True
            return
        if path == "/api/health":
            self._json_response({"ok": True, "app": "VALMAC Sentinel Light", "version": APP_VERSION})
            return
        if path == "/custom-logo":
            self._send_custom_logo()
            return
        if path == "/api/hardware":
            if not _request_session(self):
                self._send_error_json("Требуется вход администратора", 401)
                return
            if not _HARDWARE_REQUEST_SLOT.acquire(blocking=False):
                self._json_response({"ok": False, "error": "Инвентаризация уже выполняется. Повторите запрос позже."}, 503)
                return
            try:
                self._json_response(get_hardware_details())
            except Exception:
                LOG.exception("Failed to build hardware inventory")
                self._send_error_json("Не удалось получить сведения об оборудовании", 500)
            finally:
                _HARDWARE_REQUEST_SLOT.release()
            return
        if path == "/api/auth/status":
            session = _request_session(self)
            try:
                credentials_configured = _load_admin_auth() is not None
            except ValueError:
                LOG.exception("Administrator credential file is invalid")
                self._send_error_json("Файл авторизации повреждён или имеет небезопасные права доступа", 503)
                return
            auth_status = {
                "authenticated": bool(session),
                "csrf_token": session.get("csrf") if session else None,
                "password_configured": credentials_configured,
            }
            if session:
                auth_status["username"] = session.get("username")
            self._json_response(auth_status)
            return
        if path == "/api/settings":
            session = _request_session(self)
            if not session:
                self._send_error_json("Войдите в настройки администратора", 401)
                return
            self._json_response(public_settings())
            return
        if path == "/api/auth/sessions":
            session = _request_session(self)
            if not session:
                self._send_error_json("Требуется вход администратора", 401)
                return
            try:
                self._json_response({"sessions": SESSION_STORE.list(str(session.get("id", "")))})
            except SessionStoreError:
                LOG.exception("Unable to list administrator sessions")
                self._send_error_json("Не удалось получить список сессий", 500)
            return
        if path == "/api/overview":
            if not _request_session(self):
                self._send_error_json("Требуется вход администратора", 401)
                return
            if not _OVERVIEW_REQUEST_SLOT.acquire(blocking=False):
                self._json_response({"ok": False, "error": "Обновление уже выполняется. Повторите запрос позже."}, 503)
                return
            try:
                self._json_response(get_overview())
            except Exception:
                LOG.exception("Failed to build system overview")
                self._send_error_json("Не удалось получить показатели сервера", 500)
            finally:
                _OVERVIEW_REQUEST_SLOT.release()
            return
        if path == "/":
            path = "/index.html"
        self._send_static(path)

    def _handle_login(self, payload: dict[str, Any]) -> None:
        try:
            with exclusive_auth_transition(AUTH_TRANSITION_LOCK_PATH):
                ip = self.client_address[0]
                now = time.time()
                with _login_lock:
                    failures, blocked_until, last_attempt = _login_failures.get(ip, (0, 0.0, 0.0))
                    if now - last_attempt > _LOGIN_FAILURE_TTL_SECONDS:
                        failures, blocked_until = 0, 0.0
                    if blocked_until > now:
                        self._send_error_json("Слишком много попыток. Подождите несколько минут.", 429)
                        return
                    if ip not in _login_failures and len(_login_failures) >= _MAX_LOGIN_TRACKED_IPS:
                        stale = [key for key, (_count, _blocked, last) in _login_failures.items() if now - last > _LOGIN_FAILURE_TTL_SECONDS]
                        for key in stale:
                            _login_failures.pop(key, None)
                        if len(_login_failures) >= _MAX_LOGIN_TRACKED_IPS:
                            self._send_error_json("Временно достигнут лимит попыток входа с разных адресов. Попробуйте позже.", 429)
                            return
                credentials = _load_admin_auth()
                valid_login = verify_credentials(credentials, payload.get("username"), payload.get("password"))
                if not valid_login:
                    with _login_lock:
                        failures, blocked_until, last_attempt = _login_failures.get(ip, (0, 0.0, 0.0))
                        if now - last_attempt > _LOGIN_FAILURE_TTL_SECONDS:
                            failures, blocked_until = 0, 0.0
                        failures += 1
                        _login_failures[ip] = (0, now + 300, now) if failures >= 5 else (failures, 0.0, now)
                    self._send_error_json("Неверный логин или пароль администратора", 401)
                    return
                with _login_lock:
                    _login_failures.pop(ip, None)
                remember_value = payload.get("remember_me", False)
                if not isinstance(remember_value, bool):
                    self._send_error_json("Параметр запоминания сессии должен быть логическим значением", 400)
                    return
                session_token, csrf, _session_record = _create_session(
                    self, credentials["username"], remember_value
                )
                cookie_age = 30 * 24 * 60 * 60 if remember_value else None
                cookie = _session_cookie(session_token, cookie_age)
                self._json_response({"ok": True, "csrf_token": csrf, "username": credentials["username"]}, 200, cookie)
        except SessionLimitError:
            self._send_error_json("Достигнут лимит активных сессий. Завершите одну из сессий в настройках безопасности.", 429)
        except HashingBusyError:
            self._send_error_json("Сервер занят проверкой пароля. Попробуйте ещё раз.", 429)
        except (AuthLockError, SessionStoreError):
            LOG.exception("Unable to safely complete administrator login")
            self._send_error_json("Не удалось безопасно создать сессию администратора", 503)
        except (OSError, ValueError):
            LOG.exception("Administrator authentication data could not be loaded")
            self._send_error_json("Авторизация временно недоступна из-за ошибки файла учётной записи", 503)

    def _handle_credential_change(self, payload: dict[str, Any], session: dict[str, Any]) -> None:
        try:
            credentials = _load_admin_auth()
            current_password = payload.get("current_password")
            if not verify_credentials(credentials, session.get("username"), current_password):
                self._send_error_json("Текущий пароль неверен", 401)
                return
            new_username = payload.get("new_username") or session.get("username")
            requested_new_password = payload.get("new_password")
            if requested_new_password:
                new_password = validate_password(requested_new_password)
                enforce_password_policy = True
            else:
                new_password = current_password
                enforce_password_policy = False
            new_record = create_record(new_username, new_password, enforce_password_policy=enforce_password_policy)

            # The caller holds AUTH_TRANSITION_LOCK_PATH. Session revocation and
            # credential replacement are serialized against logins, CLI reset,
            # and every other protected mutation.
            SESSION_STORE.revoke_all()
            save_record(ADMIN_AUTH_PATH, new_record)
            session_token, csrf, new_session = _create_session(
                self, new_record["username"], bool(session.get("persistent"))
            )
            with _login_lock:
                _login_failures.clear()
            cookie_age = 30 * 24 * 60 * 60 if new_session["persistent"] else None
            cookie = _session_cookie(session_token, cookie_age)
            self._json_response({"ok": True, "csrf_token": csrf, "username": new_record["username"]}, 200, cookie)
        except HashingBusyError:
            self._send_error_json("Сервер занят проверкой пароля. Попробуйте ещё раз.", 429)
        except SessionStoreError:
            LOG.exception("Unable to revoke sessions while changing administrator credentials")
            self._send_error_json("Не удалось безопасно изменить учётные данные", 503)
        except (OSError, ValueError) as error:
            LOG.exception("Unable to commit new credentials")
            self._send_error_json("Не удалось завершить изменение учётных данных. При необходимости выполните локальный сброс.", 400 if isinstance(error, ValueError) else 500)

    def do_POST(self) -> None:  # noqa: N802
        if not _request_host_is_allowed(self):
            self._send_error_json("Запрос отклонён: Host не входит в список локальных адресов", 421)
            self.close_connection = True
            return
        path = _parse_origin_request_path(self.path)
        if path is None:
            self._send_error_json("Некорректный формат адреса запроса", 400)
            self.close_connection = True
            return
        if not _same_origin_request(self):
            self._send_error_json("Запрос отклонён: источник не совпадает с адресом панели", 403)
            self.close_connection = True
            return

        if path == "/api/auth/login":
            maximum_body = 65536
            session = None
        elif path in {
            "/api/auth/credentials",
            "/api/auth/logout",
            "/api/auth/sessions/revoke",
            "/api/auth/sessions/revoke-others",
            "/api/monitor-line",
            "/api/logo",
            "/api/settings",
            "/api/test-monitor",
        }:
            # Authenticate and verify CSRF before reading request bodies. In
            # particular, unauthenticated clients cannot force a large logo upload.
            session = self._require_admin(csrf=True)
            if not session:
                self.close_connection = True
                return
            maximum_body = 3 * 1024 * 1024 if path == "/api/logo" else 65536
        else:
            self._send_error_json("Неизвестный API endpoint", 404)
            self.close_connection = True
            return

        try:
            payload = _read_json_body(self, maximum=maximum_body)
        except ValueError as error:
            self.close_connection = True
            self._send_error_json(str(error), 400)
            return

        if path == "/api/auth/login":
            self._handle_login(payload)
            return

        try:
            # Revalidate the session after the body has been read and while
            # holding the same inter-process lock used by logout, revocation,
            # credential changes, and local password recovery. A request that
            # started before a session was revoked cannot mutate state afterward.
            with exclusive_auth_transition(AUTH_TRANSITION_LOCK_PATH):
                active_session = _request_session(self)
                if not active_session:
                    self._send_error_json("Сессия истекла или была завершена", 401)
                    return
                if not _csrf_matches(active_session, self.headers.get("X-CSRF-Token", "")):
                    self._send_error_json("CSRF-проверка не пройдена. Обновите страницу и войдите снова.", 403)
                    return
                self._dispatch_admin_post(path, payload, active_session)
        except AuthLockError:
            self._send_error_json("Операция авторизации занята. Повторите запрос позже.", 503)

    def _dispatch_admin_post(self, path: str, payload: dict[str, Any], session: dict[str, Any]) -> None:
        if path == "/api/auth/credentials":
            self._handle_credential_change(payload, session)
            return

        if path == "/api/auth/logout":
            try:
                SESSION_STORE.revoke(str(session.get("id", "")))
            except SessionStoreError:
                LOG.exception("Unable to revoke administrator session")
                self._send_error_json("Не удалось завершить текущую сессию", 500)
                return
            self._json_response({"ok": True}, 200, _session_cookie("", 0))
            return

        if path == "/api/auth/sessions/revoke":
            target_id = payload.get("session_id")
            if not isinstance(target_id, str) or not target_id or len(target_id) > 128:
                self._send_error_json("Некорректный идентификатор сессии", 400)
                return
            try:
                revoked = SESSION_STORE.revoke(target_id)
            except SessionStoreError:
                LOG.exception("Unable to revoke selected administrator session")
                self._send_error_json("Не удалось завершить выбранную сессию", 500)
                return
            if not revoked:
                self._send_error_json("Сессия уже завершена или не найдена", 404)
                return
            is_current = hmac.compare_digest(target_id, str(session.get("id", "")))
            extra_cookie = _session_cookie("", 0) if is_current else None
            self._json_response({"ok": True, "current_revoked": is_current}, 200, extra_cookie)
            return

        if path == "/api/auth/sessions/revoke-others":
            try:
                revoked_count = SESSION_STORE.revoke_others(str(session.get("id", "")))
            except SessionStoreError:
                LOG.exception("Unable to revoke other administrator sessions")
                self._send_error_json("Не удалось завершить остальные сессии", 500)
                return
            self._json_response({"ok": True, "revoked": revoked_count})
            return

        if path == "/api/monitor-line":
            try:
                current = _configured_services()
                existing = {str(item.get("id")): item for item in current}
                service = parse_monitor_line(str(payload.get("line") or ""), existing)
                updated_services = []
                found = False
                for item in current:
                    if str(item.get("id")) == service["id"]:
                        updated_services.append(service)
                        found = True
                    else:
                        updated_services.append(item)
                if not found:
                    updated_services.append(service)
                updated = validate_settings_payload({
                    "refresh_interval_seconds": CONFIG.get("refresh_interval_seconds", 12),
                    "uptime_kuma": CONFIG.get("uptime_kuma", {}),
                    "services": updated_services,
                })
                save_config_atomic(updated)
                CONFIG.clear()
                CONFIG.update(updated)
                self._json_response({"ok": True, "settings": public_settings(), "monitor_id": service["id"]})
            except (ValueError, OSError) as error:
                self._send_error_json(str(error), 400)
            return

        if path == "/api/logo":
            try:
                if payload.get("reset") is True:
                    _remove_custom_logo()
                    self._json_response({"ok": True, "logo_url": "/custom-logo"})
                    return
                mime = str(payload.get("mime") or "").lower().strip()
                encoded = str(payload.get("data") or "")
                if not encoded or len(encoded) > ((MAX_LOGO_BYTES * 4 // 3) + 16):
                    raise ValueError("Изображение отсутствует или слишком большое (максимум 2 МБ)")
                try:
                    image_bytes = base64.b64decode(encoded, validate=True)
                except (binascii.Error, ValueError) as error:
                    raise ValueError("Некорректные данные изображения") from error
                if len(image_bytes) > MAX_LOGO_BYTES:
                    raise ValueError("Логотип больше 2 МБ")
                signatures = {
                    "image/png": ("png", image_bytes.startswith(b"\x89PNG\r\n\x1a\n")),
                    "image/jpeg": ("jpg", image_bytes.startswith(b"\xff\xd8\xff")),
                    "image/webp": ("webp", len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP"),
                }
                item = signatures.get(mime)
                if not item or not item[1]:
                    raise ValueError("Поддерживаются только PNG, JPEG и WebP")
                _remove_custom_logo()
                _atomic_write_data_file(f"custom-logo.{item[0]}", image_bytes, 0o640)
                self._json_response({"ok": True, "logo_url": "/custom-logo"})
            except (ValueError, OSError) as error:
                self._send_error_json(str(error), 400)
            return

        if path == "/api/settings":
            try:
                updated = validate_settings_payload(payload)
                save_config_atomic(updated)
                CONFIG.clear()
                CONFIG.update(updated)
                global _kuma_cache_at, _kuma_cache_key, _kuma_cache_value
                with _kuma_cache_lock:
                    _kuma_cache_at = 0.0
                    _kuma_cache_key = ""
                    _kuma_cache_value = None
                self._json_response({"ok": True, "settings": public_settings()})
            except (ValueError, OSError) as error:
                self._send_error_json(str(error), 400)
            return

        if path == "/api/test-monitor":
            try:
                service = _validate_service(payload, {str(item.get("id")): item for item in _configured_services()})
                result = check_service(service)
                self._json_response({"ok": True, "result": result})
            except ValueError as error:
                self._send_error_json(str(error), 400)
            return

        self._send_error_json("Неизвестный API endpoint", 404)

    def do_PUT(self) -> None:  # noqa: N802
        self._send_error_json("Метод не поддерживается", 405)

    def do_DELETE(self) -> None:  # noqa: N802
        self._send_error_json("Метод не поддерживается", 405)

    def _send_custom_logo(self) -> None:
        body: bytes | None = None
        content_type = "image/svg+xml"
        # User-provided assets are intentionally public, but must be a small,
        # regular file owned by the service account. Never follow DATA symlinks.
        for name in CUSTOM_LOGO_NAMES:
            candidate = CONFIG_PATH.parent / name
            descriptor = -1
            try:
                _reject_config_path_symlinks(candidate)
                descriptor = os.open(
                    candidate,
                    os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
                )
                info = os.fstat(descriptor)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or info.st_uid != os.geteuid()
                    or info.st_size > MAX_LOGO_BYTES
                    or stat.S_IMODE(info.st_mode) & 0o027
                ):
                    LOG.warning("Ignoring unsafe custom logo file: %s", name)
                    continue
                with os.fdopen(descriptor, "rb") as handle:
                    descriptor = -1
                    body = handle.read(MAX_LOGO_BYTES + 1)
                if len(body) > MAX_LOGO_BYTES:
                    body = None
                    LOG.warning("Ignoring oversized custom logo file: %s", name)
                    continue
                content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
                break
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                LOG.warning("Ignoring unreadable or linked custom logo file: %s", name)
                continue
            finally:
                if descriptor >= 0:
                    os.close(descriptor)

        if body is None:
            fallback = ASSET_DIR / "default-logo.svg"
            descriptor = -1
            try:
                descriptor = os.open(
                    fallback,
                    os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
                )
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_STATIC_FILE_SIZE:
                    raise OSError("Unsafe default logo file")
                with os.fdopen(descriptor, "rb") as handle:
                    descriptor = -1
                    body = handle.read(MAX_STATIC_FILE_SIZE + 1)
                if len(body) > MAX_STATIC_FILE_SIZE:
                    raise OSError("Default logo is oversized")
            except OSError:
                self._send_error_json("Логотип недоступен", 404)
                return
            finally:
                if descriptor >= 0:
                    os.close(descriptor)

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, url_path: str) -> None:
        relative = url_path.lstrip("/")
        if relative not in ALLOWED_STATIC_FILES:
            self._send_error_json("Файл не найден", 404)
            return
        candidate = (APP_DIR / relative).resolve()
        try:
            candidate.relative_to(APP_DIR.resolve())
        except ValueError:
            self._send_error_json("Файл не найден", 404)
            return
        try:
            info = candidate.stat()
            if not candidate.is_file() or info.st_size > MAX_STATIC_FILE_SIZE:
                self._send_error_json("Файл не найден", 404)
                return
            body = candidate.read_bytes()
        except OSError:
            self._send_error_json("Файл не найден", 404)
            return
        content_type = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' https:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def log_error(self, fmt: str, *args: Any) -> None:
        # BaseHTTPRequestHandler error formats may include malformed, attacker-
        # controlled request lines. Never pass raw control/bidi characters to logs.
        try:
            message = _sanitize_external_text(fmt % args, 512)
        except (TypeError, ValueError):
            message = "HTTP request parsing error"
        LOG.warning("%s", message)


def resolve_bind_host(preferred: str) -> str:
    """Use configured LAN IP when it exists; otherwise bind to detected LAN IP.

    Never silently fall back to 0.0.0.0: authenticated routes and private host data
    should remain bound to an explicitly detected local interface.
    """
    local_addresses: set[str] = set()
    # Use AF_INET ioctl over sysfs interface names. This is compatible with
    # the systemd socket allow-list and avoids psutil's AF_PACKET enumeration.
    for interface in _available_interfaces():
        if interface.startswith(("lo", "docker", "br-", "veth", "virbr", "wt", "wg", "tun", "tap")):
            continue
        address = _interface_ipv4_ioctl(interface)
        if address:
            local_addresses.add(address)

    preferred = str(preferred or "auto").strip()
    if preferred in {"127.0.0.1", "::1"}:
        return preferred
    if preferred not in {"", "auto", "0.0.0.0", "::"}:
        try:
            requested = str(ipaddress.ip_address(preferred))
        except ValueError:
            requested = ""
        if requested and requested in local_addresses:
            return requested
        LOG.warning("Configured bind address %s is not assigned to this host; using detected LAN address", preferred)

    detected = HOST_PROFILE.get("primary_ipv4")
    # HOST_PROFILE is freshly detected at service startup from /proc, /sys
    # and AF_INET ioctls, so it remains usable under a restricted socket policy.
    if detected:
        try:
            parsed_detected = ipaddress.ip_address(str(detected))
        except ValueError:
            parsed_detected = None
        if parsed_detected and isinstance(parsed_detected, ipaddress.IPv4Address) and _is_safe_private_host(str(parsed_detected)):
            return str(detected)

    LOG.warning("No LAN IPv4 address detected; binding to 127.0.0.1 only")
    return "127.0.0.1"


class LimitedThreadingHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server with a hard connection-worker cap and read timeout."""

    daemon_threads = True
    request_queue_size = 32
    max_request_threads = MAX_HTTP_REQUEST_THREADS

    def __init__(self, server_address: Any, RequestHandlerClass: Any, bind_and_activate: bool = True):
        self._request_slots = BoundedSemaphore(value=self.max_request_threads)
        super().__init__(server_address, RequestHandlerClass, bind_and_activate=bind_and_activate)

    def get_request(self):
        request, client_address = super().get_request()
        request.settimeout(REQUEST_SOCKET_TIMEOUT_SECONDS)
        return request, client_address

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._request_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._request_slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


class IPv6LimitedThreadingHTTPServer(LimitedThreadingHTTPServer):
    address_family = socket.AF_INET6


def main() -> None:
    parser = argparse.ArgumentParser(description="VALMAC Sentinel Light read-only web server")
    parser.add_argument("--host", default=str(CONFIG.get("bind_host", "127.0.0.1")))
    parser.add_argument("--port", type=int, default=int(CONFIG.get("port", 8088)))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    bind_host = resolve_bind_host(args.host)
    server_class = IPv6LimitedThreadingHTTPServer if ":" in bind_host else LimitedThreadingHTTPServer
    server = server_class((bind_host, args.port), DashboardHandler)
    LOG.info("Detected host: CPU=%s; platform=%s; interface=%s; LAN IPv4=%s", HOST_PROFILE.get("cpu_model"), HOST_PROFILE.get("platform_model") or "unknown", HOST_PROFILE.get("network_interface") or "unknown", HOST_PROFILE.get("primary_ipv4") or "unknown")
    LOG.info("VALMAC Sentinel Light listening on http://%s:%s", bind_host, args.port)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
