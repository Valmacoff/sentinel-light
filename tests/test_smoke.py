import json
import os
import pathlib
import sys
import subprocess
import tempfile
import unittest
import zipfile
import threading
import time
import urllib.error
import urllib.request
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / "app"
TEST_STATE = tempfile.TemporaryDirectory(prefix="valmac-test-")
CONFIG_PATH = pathlib.Path(TEST_STATE.name) / "config.json"
CONFIG_PATH.write_text(json.dumps({
    "bind_host": "127.0.0.1",
    "port": 18088,
    "network_interface": "auto",
    "refresh_interval_seconds": 12,
    "uptime_kuma": {"base_url": "http://127.0.0.1:3001", "status_page_slug": ""},
    "services": [],
}), encoding="utf-8")
CONFIG_PATH.chmod(0o600)
os.environ["VALMAC_CONFIG_PATH"] = str(CONFIG_PATH)
os.environ["VALMAC_ADMIN_AUTH_PATH"] = str(pathlib.Path(TEST_STATE.name) / "admin-auth.json")
os.environ["VALMAC_SESSION_DB_PATH"] = str(pathlib.Path(TEST_STATE.name) / "sentinel-test.db")
sys.path.insert(0, str(APP))
import server  # noqa: E402


class DashboardSmokeTests(unittest.TestCase):
    def test_missing_kuma_status_slug_does_not_default_to_personal_host(self):
        original = dict(server.CONFIG.get("uptime_kuma", {}))
        try:
            server.CONFIG["uptime_kuma"] = {"base_url": "http://127.0.0.1:3001"}
            result = server.get_kuma_uptime_data([])
            self.assertFalse(result["ready"])
            self.assertEqual(result["slug"], "")
        finally:
            server.CONFIG["uptime_kuma"] = original

    def test_default_brand_asset_is_generic_not_private_triangle_logo(self):
        asset = (APP / "assets" / "default-logo.svg").read_text(encoding="utf-8")
        self.assertIn("Sentinel Light default icon", asset)
        self.assertNotIn("triangle", asset.casefold())
        self.assertNotIn("VALMAC", asset)

    def test_public_template_is_generic_and_contains_no_user_monitors(self):
        template = json.loads((APP / "config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(template["services"], [])
        self.assertEqual(template["refresh_interval_seconds"], 12)
        self.assertEqual(template["network_interface"], "auto")
        self.assertNotIn("192.0.2.44", json.dumps(template))
        self.assertNotIn("DemoHost", json.dumps(template))

    def test_release_version_is_consistent_across_backend_html_and_version_file(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        html = (APP / "index.html").read_text(encoding="utf-8")
        self.assertEqual(server.APP_VERSION, version)
        self.assertIn(f"v{version}", html)
        self.assertIn(f"/styles.css?v={version}", html)
        self.assertIn(f"/app.js?v={version}", html)
        self.assertIn(f"/i18n.js?v={version}", html)

    def test_ui_source_avoids_emoji_and_em_dash_decoration(self):
        for path in (APP / "index.html", APP / "app.js", APP / "i18n.js", APP / "styles.css"):
            source = path.read_text(encoding="utf-8")
            for char in source:
                codepoint = ord(char)
                self.assertNotIn(codepoint, (0x2013, 0x2014), f"Long dash in {path}")
                self.assertFalse(0x1F300 <= codepoint <= 0x1FAFF, f"Emoji in {path}")
                self.assertFalse(0x2600 <= codepoint <= 0x27BF, f"Symbol emoji in {path}")

    def test_frontend_default_interval_is_12_seconds_and_user_configurable(self):
        source = (APP / "app.js").read_text(encoding="utf-8")
        html = (APP / "index.html").read_text(encoding="utf-8")
        self.assertIn("let refreshIntervalMs = 12000;", source)
        self.assertIn('id="refresh-interval"', html)
        self.assertIn('id="kuma-base-url"', html)

    def test_bilingual_ui_defaults_to_english_and_has_selectors_before_and_after_sign_in(self):
        html = (APP / "index.html").read_text(encoding="utf-8")
        i18n = (APP / "i18n.js").read_text(encoding="utf-8")
        self.assertIn('<html lang="en">', html)
        self.assertIn('id="language-select"', html)
        self.assertIn('id="settings-language-select"', html)
        self.assertIn('let language = "en";', i18n)
        self.assertIn('localStorage.getItem("valmac-sentinel-language") || "en"', i18n)
        self.assertIn('"Язык интерфейса": "Interface language"', i18n)

    def test_optional_kuma_is_hidden_when_no_status_page_slug_is_configured(self):
        original = dict(server.CONFIG.get("uptime_kuma", {}))
        try:
            server.CONFIG["uptime_kuma"] = {"base_url": "http://127.0.0.1:3001", "status_page_slug": ""}
            data = server.get_kuma_uptime_data([])
            self.assertFalse(data["configured"])
            html = (APP / "index.html").read_text(encoding="utf-8")
            styles = (APP / "styles.css").read_text(encoding="utf-8")
            self.assertIn('id="kuma-link"', html)
            self.assertRegex(html, r'id="kuma-link"[^>]*hidden')
            self.assertIn('body:not(.kuma-enabled) #kuma-info', styles)
            self.assertRegex(html, r'<details[^>]*class="[^"]*optional-integration-settings')
        finally:
            server.CONFIG["uptime_kuma"] = original

    def test_dynamic_localization_patterns_work_in_both_directions(self):
        script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const controls = new Map();
function makeSelect(value) {
  return { value, listeners: {}, addEventListener(type, callback) { this.listeners[type] = callback; } };
}
controls.set('language-select', makeSelect('ru'));
controls.set('settings-language-select', makeSelect('ru'));
const document = {
  readyState: 'complete', body: null,
  documentElement: { lang: '' },
  addEventListener() {},
  getElementById(id) { return controls.get(id) || null; },
  querySelector() { return { content: '' }; }
};
const store = new Map();
const window = { dispatchEvent() {} };
const context = {
  window, document,
  localStorage: { getItem: key => store.get(key) || null, setItem: (key, value) => store.set(key, value) },
  CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
  MutationObserver: class { observe() {} }
};
vm.runInNewContext(fs.readFileSync('app/i18n.js', 'utf8'), context);
const i18n = window.VALMAC_I18N;
assert.strictEqual(i18n.language, 'en');
assert.strictEqual(controls.get('language-select').value, 'en');
assert.strictEqual(controls.get('settings-language-select').value, 'en');
assert.strictEqual(i18n.t('Обзор'), 'Overview');
assert.strictEqual(i18n.t('API вернул HTTP 502'), 'The API returned HTTP 502');
assert.strictEqual(i18n.t('Доступность за 24 часа: 99.50%. Последний статус: ОЖИДАНИЕ.'), '24-hour uptime: 99.50%. Last status: PENDING.');
controls.get('settings-language-select').value = 'ru';
controls.get('settings-language-select').listeners.change();
assert.strictEqual(i18n.locale, 'ru-RU');
assert.strictEqual(controls.get('language-select').value, 'ru');
assert.strictEqual(controls.get('settings-language-select').value, 'ru');
assert.strictEqual(i18n.t('Overview'), 'Обзор');
assert.strictEqual(i18n.t('The API returned HTTP 502'), 'API вернул HTTP 502');
assert.strictEqual(i18n.t('24-hour uptime: 99.50%. Last status: PENDING.'), 'Доступность за 24 часа: 99.50%. Последний статус: ОЖИДАНИЕ.');
controls.get('language-select').value = 'en';
controls.get('language-select').listeners.change();
assert.strictEqual(i18n.locale, 'en-US');
assert.strictEqual(controls.get('settings-language-select').value, 'en');
assert.strictEqual(store.get('valmac-sentinel-language'), 'en');
"""
        subprocess.run(["node", "-e", script], cwd=ROOT, check=True, capture_output=True, text=True)

    def test_localization_bundle_is_allowlisted_and_served_by_backend(self):
        from tools.package_release import RELEASE_FILES
        self.assertIn("app/i18n.js", RELEASE_FILES)
        self.assertIn("README.ru.md", RELEASE_FILES)
        self.assertIn("i18n.js", server.ALLOWED_STATIC_FILES)
        self.assertTrue((ROOT / "README.ru.md").is_file())

    def test_public_settings_do_not_expose_api_token(self):
        original = list(server.CONFIG.get("services", []))
        try:
            server.CONFIG["services"] = [{
                "id": "esp32", "name": "ESP32", "kind": "json_api",
                "target": "http://192.168.1.50/api/status", "api_token": "secret-token",
                "value_path": "temperature", "status_path": "online",
            }]
            result = server.public_settings()
            self.assertNotIn("api_token", result["services"][0])
            self.assertTrue(result["services"][0]["has_api_token"])
        finally:
            server.CONFIG["services"] = original

    def test_validate_settings_keeps_existing_api_token_when_not_resubmitted(self):
        original = list(server.CONFIG.get("services", []))
        try:
            server.CONFIG["services"] = [{
                "id": "esp32", "name": "ESP32", "description": "", "kind": "json_api",
                "target": "http://192.168.1.50/api/status", "value_path": "temperature",
                "status_path": "online", "expected_value": "true", "value_label": "Temperature",
                "value_unit": "C", "api_token": "keep-this-token", "icon_url": None, "url": None,
            }]
            updated = server.validate_settings_payload({
                "refresh_interval_seconds": 12,
                "uptime_kuma": {"base_url": "http://127.0.0.1:3002", "status_page_slug": "status"},
                "services": [{
                    "id": "esp32", "name": "ESP32", "description": "", "kind": "json_api",
                    "target": "http://192.168.1.50/api/status", "value_path": "temperature",
                    "status_path": "online", "expected_value": "true", "value_label": "Temperature",
                    "value_unit": "C", "api_token": "", "icon_url": None, "url": None,
                }],
            })
            self.assertEqual(updated["services"][0]["api_token"], "keep-this-token")
        finally:
            server.CONFIG["services"] = original

    def test_validate_kuma_url_is_loopback_only_and_port_configurable(self):
        original = dict(server.CONFIG.get("uptime_kuma", {}))
        try:
            server.CONFIG["uptime_kuma"] = {"base_url": "http://127.0.0.1:3001", "status_page_slug": ""}
            updated = server.validate_settings_payload({
                "refresh_interval_seconds": 12,
                "uptime_kuma": {"base_url": "http://127.0.0.1:3002", "status_page_slug": "my_status"},
                "services": [],
            })
            self.assertEqual(updated["uptime_kuma"]["base_url"], "http://127.0.0.1:3002")
            self.assertEqual(updated["uptime_kuma"]["status_page_slug"], "my_status")
            with self.assertRaises(ValueError):
                server.validate_settings_payload({
                    "refresh_interval_seconds": 12,
                    "uptime_kuma": {"base_url": "http://192.168.1.20:3001", "status_page_slug": ""},
                    "services": [],
                })
        finally:
            server.CONFIG["uptime_kuma"] = original



    def test_api_tokens_reject_header_control_characters(self):
        with self.assertRaises(ValueError):
            server._validate_service({
                "id": "esp001", "name": "ESP", "kind": "json_api",
                "target": "http://192.168.1.50/api/status",
                "value_path": "temperature", "api_token": "secret\x00token",
            }, {})

    def test_display_fields_reject_bidi_and_control_characters(self):
        invalid_values = ("VALMAC\u202eevil", "line\nbreak", "zero\x00byte")
        for value in invalid_values:
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValueError):
                    server._validate_service({
                        "id": "monitor01", "name": value, "kind": "http",
                        "target": "http://192.168.1.50/health",
                    }, {})
        with self.assertRaises(ValueError):
            server._validate_service({
                "id": "esp001", "name": "ESP", "kind": "json_api",
                "target": "http://192.168.1.50/api/status",
                "value_path": "temperature", "api_token": "token with space",
            }, {})
        self.assertEqual(server._sanitize_external_text("A\u202eB\nC", 32), "A B C")
        for token in ('token\"quoted', "token:with:colon", "token\\slash"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                server._validate_service({
                    "id": "esp001", "name": "ESP", "kind": "json_api",
                    "target": "http://192.168.1.50/api/status",
                    "value_path": "temperature", "api_token": token,
                }, {})
        self.assertFalse(server._is_safe_private_host("fd00::1%eth0"))

    def test_http_error_log_strips_control_and_bidi_characters(self):
        from types import SimpleNamespace
        handler = object.__new__(server.DashboardHandler)
        with patch.object(server.LOG, "warning") as warning:
            server.DashboardHandler.log_error(handler, "Bad request %r", "/bad\n\x1b[31m\u202e forged")
        logged = warning.call_args.args[-1]
        self.assertNotIn("\n", logged)
        self.assertNotIn("\x1b", logged)
        self.assertNotIn("\u202e", logged)

    def test_http_request_log_strips_control_and_bidi_characters(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        handler = SimpleNamespace(client_address=("192.0.2.10", 12345))
        with patch.object(server.LOG, "info") as log_info:
            server.DashboardHandler.log_message(handler, '"%s"', "/path\nVALMAC\u202eadmin")
        logged = log_info.call_args.args[2]
        self.assertNotIn("\n", logged)
        self.assertNotIn("\u202e", logged)
        self.assertEqual(logged, '"/path VALMAC admin"')

    def test_admin_csrf_rejects_duplicate_header_fields(self):
        from email.message import Message
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        headers = Message()
        headers["Origin"] = "http://127.0.0.1:8088"
        headers["Host"] = "127.0.0.1:8088"
        headers["X-CSRF-Token"] = "expected-token"
        headers["X-CSRF-Token"] = "attacker-token"
        fake = SimpleNamespace(headers=headers, _send_error_json=Mock())
        with patch.object(server, "_same_origin_request", return_value=True), patch.object(
            server, "_request_session", return_value={"csrf": "expected-token"}
        ):
            self.assertIsNone(server.DashboardHandler._require_admin(fake, csrf=True))
        fake._send_error_json.assert_called_once()

    def test_settings_interval_rejects_float_and_boolean_values(self):
        original = dict(server.CONFIG)
        try:
            for value in (12.5, True, "12.5", "1e2"):
                with self.subTest(value=value):
                    with self.assertRaises(ValueError):
                        server.validate_settings_payload({
                            "refresh_interval_seconds": value,
                            "uptime_kuma": {"base_url": "http://127.0.0.1:3001", "status_page_slug": ""},
                            "services": [],
                        })
        finally:
            server.CONFIG.clear()
            server.CONFIG.update(original)

    def test_config_api_rejects_duplicate_json_keys(self):
        from types import SimpleNamespace
        import io
        from email.message import Message
        body = b'{"refresh_interval_seconds":12,"refresh_interval_seconds":300}'
        headers = Message()
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(body))
        handler = SimpleNamespace(headers=headers, rfile=io.BytesIO(body))
        with self.assertRaises(ValueError):
            server._read_json_body(handler)

    def test_json_body_rejects_ambiguous_http_framing(self):
        import io
        from email.message import Message
        from types import SimpleNamespace
        cases = []
        duplicate_length = Message()
        duplicate_length["Content-Type"] = "application/json"
        duplicate_length["Content-Length"] = "2"
        duplicate_length["Content-Length"] = "2"
        cases.append(duplicate_length)
        transfer_encoded = Message()
        transfer_encoded["Content-Type"] = "application/json"
        transfer_encoded["Content-Length"] = "2"
        transfer_encoded["Transfer-Encoding"] = "chunked"
        cases.append(transfer_encoded)
        duplicate_type = Message()
        duplicate_type["Content-Type"] = "application/json"
        duplicate_type["Content-Type"] = "application/json"
        duplicate_type["Content-Length"] = "2"
        cases.append(duplicate_type)
        for headers in cases:
            with self.subTest(headers=str(headers)):
                handler = SimpleNamespace(headers=headers, rfile=io.BytesIO(b"{}"))
                with self.assertRaises(ValueError):
                    server._read_json_body(handler)

    def test_tcp_monitor_rejects_non_integer_ports(self):
        for value in (True, 80.5, 0, 65536, "80x", "1.5"):
            with self.subTest(port=value):
                with self.assertRaises(ValueError):
                    server._validate_service({
                        "id": "tcp001", "name": "TCP", "kind": "tcp",
                        "host": "192.168.1.20", "port": value,
                    }, {})

    def test_kuma_base_url_rejects_userinfo_paths_and_query(self):
        original = dict(server.CONFIG.get("uptime_kuma", {}))
        old_cache = (server._kuma_cache_at, server._kuma_cache_key, server._kuma_cache_value)
        try:
            for value in (
                "http://user:password@127.0.0.1:3001",
                "http://127.0.0.1:3001/proxy",
                "http://127.0.0.1:3001/?target=example.com",
                "http://127.0.0.1:3001/#fragment",
                "http://127.0.0.1:3001@evil.example",
                "http://@127.0.0.1:3001",
            ):
                with self.subTest(url=value):
                    server.CONFIG["uptime_kuma"] = {"base_url": value, "status_page_slug": "demo"}
                    result = server.get_kuma_uptime_data([])
                    self.assertFalse(result["ready"])
                    self.assertIn("локальным HTTP", result["message"])
        finally:
            server.CONFIG["uptime_kuma"] = original
            server._kuma_cache_at, server._kuma_cache_key, server._kuma_cache_value = old_cache

    def test_parse_monitor_line_http_and_icon(self):
        item = server.parse_monitor_line(
            'http id=jellyfin name="Media Server" desc="Home media" target=http://127.0.0.1:8096 url=http://127.0.0.1:8096 icon=https://example.com/jellyfin.png',
            {},
        )
        self.assertEqual(item["id"], "jellyfin")
        self.assertEqual(item["name"], "Media Server")
        self.assertEqual(item["kind"], "http")
        self.assertEqual(item["icon_url"], "https://example.com/jellyfin.png")

    def test_parse_monitor_line_json_api_for_esp(self):
        item = server.parse_monitor_line(
            'json_api name="ESP32" target=http://192.168.1.50/api/status value_path=temperature value_label=Температура value_unit=°C status_path=online expected_value=true api_token=sample-token',
            {},
        )
        self.assertEqual(item["kind"], "json_api")
        self.assertEqual(item["value_path"], "temperature")
        self.assertEqual(item["status_path"], "online")
        self.assertEqual(item["api_token"], "sample-token")

    def test_parse_monitor_line_rejects_shell_like_unknown_parameter(self):
        with self.assertRaises(ValueError):
            server.parse_monitor_line('http name=x target=http://127.0.0.1:80 exec=touch', {})

    def test_monitor_target_rejects_public_http_and_dns_names(self):
        with self.assertRaises(ValueError):
            server._validate_service({"id": "public", "name": "bad", "kind": "http", "target": "http://example.com"}, {})
        with self.assertRaises(ValueError):
            server._validate_service({"id": "dnsname", "name": "bad", "kind": "tcp", "host": "router.local", "port": 80}, {})
        with self.assertRaises(ValueError):
            server._validate_service({"id": "systemd-opt", "name": "bad", "kind": "systemd", "unit": "--host=evil.example"}, {})

    def test_external_icon_requires_https(self):
        self.assertEqual(server._validate_icon_url("https://example.com/icon.png"), "https://example.com/icon.png")
        for value in (
            "http://example.com/icon.png",
            "https://example.com:99999/icon.png",
            "https://example.com/icon.png#fragment",
            "https://example.com/icon name.png",
            "https://@example.com/icon.png",
        ):
            with self.subTest(url=value):
                with self.assertRaises(ValueError):
                    server._validate_icon_url(value)

    def test_service_link_rejects_invalid_ports_and_whitespace(self):
        for value in ("https://example.com:99999/", "https://example.com/path with space"):
            with self.subTest(url=value):
                with self.assertRaises(ValueError):
                    server._validate_link_url(value)

    def test_json_path_supports_dotted_keys_and_array_indexes(self):
        value = {"sensors": [{"temperature": 44.5}], "online": True}
        self.assertEqual(server._json_path_value(value, "sensors[0].temperature"), 44.5)
        self.assertIs(server._json_path_value(value, "online"), True)

    def test_network_detection_falls_back_when_configured_nic_missing(self):
        interface_names = ["enp7s0", "lo"]
        addresses = {"enp7s0": "10.77.0.44", "lo": None}
        with patch.object(server, "_available_interfaces", return_value=interface_names), \
             patch.object(server, "_default_route_interface", return_value="enp7s0"), \
             patch.object(server, "_interface_operstate", return_value="up"), \
             patch.object(server, "_interface_ipv4_ioctl", side_effect=lambda name: addresses.get(name)), \
             patch.dict(server.CONFIG, {"network_interface": "ens18"}):
            result = server.detect_network_environment()
        self.assertEqual(result, {"interface": "enp7s0", "ipv4": "10.77.0.44"})

    def test_network_detection_does_not_call_psutil_socket_enumeration(self):
        with patch.object(server, "_available_interfaces", return_value=["ens18"]), \
             patch.object(server, "_default_route_interface", return_value="ens18"), \
             patch.object(server, "_interface_operstate", return_value="up"), \
             patch.object(server, "_interface_ipv4_ioctl", return_value="10.77.0.44"), \
             patch.object(server.psutil, "net_if_addrs", side_effect=OSError(97, "Address family not supported by protocol")) as net_if_addrs, \
             patch.object(server.psutil, "net_if_stats", side_effect=OSError(97, "Address family not supported by protocol")) as net_if_stats:
            result = server.detect_network_environment()
        self.assertEqual(result, {"interface": "ens18", "ipv4": "10.77.0.44"})
        net_if_addrs.assert_not_called()
        net_if_stats.assert_not_called()

    def test_explicit_loopback_bind_is_respected(self):
        self.assertEqual(server.resolve_bind_host("127.0.0.1"), "127.0.0.1")
        self.assertEqual(server.resolve_bind_host("::1"), "::1")

    def test_host_profile_has_dynamic_cpu_and_network_fields(self):
        self.assertTrue(server.HOST_PROFILE.get("cpu_model"))
        self.assertGreaterEqual(server.HOST_PROFILE.get("cpu_cores", 0), 1)
        self.assertGreaterEqual(server.HOST_PROFILE.get("cpu_threads", 0), 1)

    def test_redirect_handler_does_not_follow_redirects(self):
        handler = server._NoRedirectHandler()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "http://127.0.0.1/next"))

    def test_uptime_kuma_public_data_maps_percent_and_pending_status(self):
        page = {
            "config": {"published": True},
            "publicGroupList": [{"monitorList": [{"id": 3, "name": "Example Sensor"}]}],
        }
        heartbeat = {
            "heartbeatList": {"3": [{"status": 2, "time": "2026-12-05T12:00:00Z", "msg": "Pending"}]},
            "uptimeList": {"3_24": 0.6711},
        }
        old_settings = dict(server.CONFIG.get("uptime_kuma", {}))
        old_cache = (server._kuma_cache_at, server._kuma_cache_key, server._kuma_cache_value)
        try:
            server.CONFIG["uptime_kuma"] = {"base_url": "http://127.0.0.1:3002", "status_page_slug": "demo_status"}
            server._kuma_cache_at = 0.0
            server._kuma_cache_key = ""
            server._kuma_cache_value = None
            with patch.object(server, "_fetch_kuma_json", side_effect=[page, heartbeat]):
                result = server.get_kuma_uptime_data([{"id": "example-sensor", "name": "Example Sensor"}])
            self.assertTrue(result["ready"])
            self.assertEqual(result["monitors"]["example-sensor"]["percent"], 67.11)
            self.assertEqual(result["monitors"]["example-sensor"]["status"], "pending")
        finally:
            server.CONFIG["uptime_kuma"] = old_settings
            server._kuma_cache_at, server._kuma_cache_key, server._kuma_cache_value = old_cache

    def test_json_api_rejects_duplicate_keys_and_nonstandard_numbers(self):
        class FakeResponse:
            status = 200
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return self.body
        monitor = {
            "id": "esp32", "name": "ESP32", "kind": "json_api",
            "target": "http://192.168.1.50/api/status",
            "status_path": "online", "expected_value": "true",
        }
        for body in (b'{"online":true,"online":false}', b'{"online":true,"value":NaN}'):
            with self.subTest(body=body):
                with patch.object(server, "_safe_urlopen", return_value=FakeResponse(body)):
                    status, detail, _latency, reading = server.get_json_api_status(monitor)
                self.assertEqual(status, "down")
                self.assertEqual(detail, "API не отвечает или вернула неверный JSON")
                self.assertIsNone(reading)

    def test_json_api_reads_body_once_and_returns_value(self):
        class FakeResponse:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return b'{"online":true,"temperature":42.5}'
        monitor = {
            "id": "esp32", "name": "ESP32", "kind": "json_api",
            "target": "http://192.168.1.50/api/status", "api_token": "secret",
            "status_path": "online", "expected_value": "true",
            "value_path": "temperature", "value_label": "Temperature", "value_unit": "C",
        }
        with patch.object(server, "_safe_urlopen", return_value=FakeResponse()) as urlopen:
            status, detail, _latency, reading = server.get_json_api_status(monitor)
        self.assertEqual(status, "up")
        self.assertEqual(detail, "online: True")
        self.assertEqual(reading, "Temperature: 42.5C")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")

    def test_overview_shape(self):
        data = server.get_overview()
        self.assertIn("host", data)
        self.assertIn("metrics", data)
        self.assertIn("services", data)
        self.assertEqual(data["services"], [])
        self.assertIn("cpu_model", data["host"])
        self.assertIn("primary_ipv4", data["host"])
        self.assertGreaterEqual(data["metrics"]["memory_total"], 0)
        self.assertGreaterEqual(data["metrics"]["disk_total"], 0)

    def test_same_origin_rejects_non_origin_path_userinfo_and_port_mismatch(self):
        from types import SimpleNamespace
        cases = [
            ("http://127.0.0.1:8088", "127.0.0.1:8088", True),
            ("http://127.0.0.1:8088/", "127.0.0.1:8088", False),
            ("http://127.0.0.1:8088/path", "127.0.0.1:8088", False),
            ("http://user@127.0.0.1:8088", "127.0.0.1:8088", False),
            ("http://127.0.0.1:8089", "127.0.0.1:8088", False),
            ("https://127.0.0.1:444", "127.0.0.1", False),
            ("http://127.0.0.1:8088?x=1", "127.0.0.1:8088", False),
        ]
        for origin, host, expected in cases:
            with self.subTest(origin=origin, host=host):
                request = SimpleNamespace(headers={"Origin": origin, "Host": host})
                self.assertEqual(server._same_origin_request(request), expected)

    def test_origin_and_host_reject_duplicate_http_headers(self):
        from email.message import Message
        from types import SimpleNamespace
        headers = Message()
        headers["Origin"] = "http://127.0.0.1:8088"
        headers["Origin"] = "http://attacker.example"
        headers["Host"] = "127.0.0.1:8088"
        request = SimpleNamespace(headers=headers, server=SimpleNamespace(server_address=("127.0.0.1", 8088)))
        self.assertFalse(server._same_origin_request(request))
        self.assertTrue(server._request_host_is_allowed(request))
        headers = Message()
        headers["Origin"] = "http://127.0.0.1:8088"
        headers["Host"] = "127.0.0.1:8088"
        headers["Host"] = "attacker.example"
        request.headers = headers
        self.assertFalse(server._same_origin_request(request))
        self.assertFalse(server._request_host_is_allowed(request))

    def test_custom_logo_writer_rejects_hardlinked_targets(self):
        with tempfile.TemporaryDirectory(prefix="sentinel-logo-hardlink-") as temp:
            root = pathlib.Path(temp)
            config_path = root / "config.json"
            config_path.write_text("{}", encoding="utf-8")
            config_path.chmod(0o600)
            external = root / "outside.bin"
            external.write_bytes(b"outside")
            linked = root / "custom-logo.png"
            os.link(external, linked)
            old = server.CONFIG_PATH
            try:
                server.CONFIG_PATH = config_path
                with self.assertRaises(ValueError):
                    server._atomic_write_data_file("custom-logo.png", b"new-logo")
                self.assertEqual(external.read_bytes(), b"outside")
                self.assertEqual(linked.stat().st_ino, external.stat().st_ino)
            finally:
                server.CONFIG_PATH = old

    def test_request_host_allowlist_blocks_dns_rebinding_hostnames(self):
        from types import SimpleNamespace
        request = SimpleNamespace(
            headers={"Host": "127.0.0.1:8088"},
            server=SimpleNamespace(server_address=("127.0.0.1", 8088)),
        )
        self.assertTrue(server._request_host_is_allowed(request))
        request.headers["Host"] = "attacker.example:8088"
        self.assertFalse(server._request_host_is_allowed(request))
        request.headers["Host"] = "127.0.0.1.attacker.example:8088"
        self.assertFalse(server._request_host_is_allowed(request))
        request.headers["Host"] = "[::1]:8088"
        self.assertTrue(server._request_host_is_allowed(request))
        original_allowed = server.CONFIG.get("allowed_hosts", [])
        try:
            server.CONFIG["allowed_hosts"] = []
            request.headers["Host"] = "rebind.example:8088"
            with patch.object(server.socket, "gethostname", return_value="rebind.example"):
                self.assertFalse(server._request_host_is_allowed(request))
            server.CONFIG["allowed_hosts"] = ["rebind.example"]
            self.assertTrue(server._request_host_is_allowed(request))
        finally:
            server.CONFIG["allowed_hosts"] = original_allowed

    def test_session_store_persists_only_token_hashes_and_supports_revocation(self):
        from session_store import SessionStore
        with tempfile.TemporaryDirectory(prefix="sentinel-session-store-") as temp:
            path = pathlib.Path(temp) / "sentinel.db"
            store = SessionStore(path)
            token = "cookie-secret-value"
            created = store.create(token, "admin", True, "Mozilla/5.0 Chrome/123", now=1000)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            database_bytes = path.read_bytes()
            self.assertNotIn(token.encode(), database_bytes)
            restarted = SessionStore(path)
            restored = restarted.get(token, now=1001)
            self.assertIsNotNone(restored)
            self.assertEqual(restored["id"], created["session_id"])
            self.assertEqual(restored["username"], "admin")
            self.assertTrue(restored["persistent"])
            listed = restarted.list(restored["id"], now=1001)
            self.assertEqual(len(listed), 1)
            self.assertTrue(listed[0]["current"])
            self.assertTrue(restarted.revoke(restored["id"]))
            self.assertIsNone(restarted.get(token, now=1002))

    def test_session_user_agent_strips_control_and_bidi_characters(self):
        from session_store import _safe_user_agent
        value = _safe_user_agent("Chrome\u202e/123\x00\nLinux")
        self.assertNotIn("\u202e", value)
        self.assertNotIn("\x00", value)
        self.assertNotIn("\n", value)
        self.assertEqual(value, "Chrome /123 Linux")

    def test_session_store_rejects_symlink_hardlink_and_broad_permissions(self):
        from session_store import SessionStore, SessionStoreError
        with tempfile.TemporaryDirectory(prefix="sentinel-session-protection-") as temp:
            root = pathlib.Path(temp)
            path = root / "sentinel.db"
            SessionStore(path)
            path.chmod(0o644)
            with self.assertRaises(SessionStoreError):
                SessionStore(path)
            path.chmod(0o600)
            hardlink = root / "hardlinked.db"
            os.link(path, hardlink)
            with self.assertRaises(SessionStoreError):
                SessionStore(path)
            hardlink.unlink()
            linked = root / "linked.db"
            linked.symlink_to(path)
            with self.assertRaises(SessionStoreError):
                SessionStore(linked)

    def test_session_store_enforces_idle_and_absolute_expiry(self):
        from session_store import SessionStore
        with tempfile.TemporaryDirectory(prefix="sentinel-session-expiry-") as temp:
            store = SessionStore(pathlib.Path(temp) / "sentinel.db")
            short_token = "short-session-token"
            store.create(short_token, "admin", False, "Test Browser", now=100)
            self.assertIsNotNone(store.get(short_token, now=100 + 60))
            self.assertIsNone(store.get(short_token, now=100 + 8 * 60 * 60 + 1))
            long_token = "remembered-session-token"
            store.create(long_token, "admin", True, "Test Browser", now=200)
            self.assertIsNotNone(store.get(long_token, now=200 + 6 * 24 * 60 * 60))
            self.assertIsNone(store.get(long_token, now=200 + 30 * 24 * 60 * 60 + 1))

    def test_admin_api_requires_session_csrf_and_supports_credential_change(self):
        auth_path = pathlib.Path(os.environ["VALMAC_ADMIN_AUTH_PATH"])
        password = "test-password-for-http-integration"
        server.save_record(auth_path, server.create_record("testadmin", password))
        original_secure = server.CONFIG.get("cookie_secure", False)
        original_services = list(server.CONFIG.get("services", []))
        server.CONFIG["cookie_secure"] = False
        server.SESSION_STORE.revoke_all()
        server._login_failures.clear()
        httpd = server.LimitedThreadingHTTPServer(("127.0.0.1", 0), server.DashboardHandler)
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        host, port = httpd.server_address
        base = f"http://{host}:{port}"
        common = {"Host": f"{host}:{port}"}
        try:
            # Public frontend assets are served locally with restrictive response headers.
            for asset_path, expected_type in (
                ("/", "text/html"),
                ("/styles.css", "text/css"),
                ("/app.js", "javascript"),
                ("/i18n.js", "javascript"),
            ):
                with urllib.request.urlopen(urllib.request.Request(base + asset_path, headers=common), timeout=3) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn(expected_type, response.headers.get("Content-Type", ""))
                    self.assertEqual(response.headers.get("Cache-Control"), "no-store")
                    self.assertIn("frame-ancestors 'none'", response.headers.get("Content-Security-Policy", ""))

            # System overview and hardware inventory are private administrator data.
            for private_path in ("/api/overview", "/api/hardware"):
                with self.assertRaises(urllib.error.HTTPError) as private_error:
                    urllib.request.urlopen(urllib.request.Request(base + private_path, headers=common), timeout=3)
                self.assertEqual(private_error.exception.code, 401)
            with urllib.request.urlopen(urllib.request.Request(base + "/api/auth/status", headers=common), timeout=3) as response:
                status = json.loads(response.read().decode("utf-8"))
                self.assertFalse(status["authenticated"])
                self.assertTrue(status["password_configured"])
                self.assertNotIn("username", status)
            with self.assertRaises(urllib.error.HTTPError) as unauthenticated:
                urllib.request.urlopen(urllib.request.Request(base + "/api/settings", headers=common), timeout=3)
            self.assertEqual(unauthenticated.exception.code, 401)
            with self.assertRaises(urllib.error.HTTPError) as unauthenticated_sessions:
                urllib.request.urlopen(urllib.request.Request(base + "/api/auth/sessions", headers=common), timeout=3)
            self.assertEqual(unauthenticated_sessions.exception.code, 401)

            # Protected endpoints reject unauthenticated requests before reading
            # or decoding attacker-controlled request bodies.
            unauthenticated_logo_post = urllib.request.Request(
                base + "/api/logo",
                data=b"not-json",
                headers={**common, "Origin": base, "Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as unauthenticated_logo_error:
                urllib.request.urlopen(unauthenticated_logo_post, timeout=3)
            self.assertEqual(unauthenticated_logo_error.exception.code, 401)

            headers = {**common, "Origin": base, "Content-Type": "application/json"}
            invalid_remember = urllib.request.Request(
                base + "/api/auth/login",
                data=json.dumps({"username": "testadmin", "password": password, "remember_me": "yes"}).encode("utf-8"),
                headers=headers, method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as invalid_remember_error:
                urllib.request.urlopen(invalid_remember, timeout=3)
            self.assertEqual(invalid_remember_error.exception.code, 400)

            bad_login = urllib.request.Request(
                base + "/api/auth/login",
                data=json.dumps({"username": "wronguser", "password": password}).encode("utf-8"),
                headers=headers, method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as bad_login_error:
                urllib.request.urlopen(bad_login, timeout=3)
            self.assertEqual(bad_login_error.exception.code, 401)

            body = json.dumps({"username": "TESTADMIN", "password": password, "remember_me": True}).encode("utf-8")
            login = urllib.request.Request(base + "/api/auth/login", data=body, headers=headers, method="POST")
            with urllib.request.urlopen(login, timeout=3) as response:
                self.assertEqual(response.status, 200)
                login_data = json.loads(response.read().decode("utf-8"))
                csrf = login_data["csrf_token"]
                self.assertEqual(login_data["username"], "testadmin")
                cookie_header = response.headers.get("Set-Cookie", "")
                cookie = cookie_header.split(";", 1)[0]
                self.assertIn("Max-Age=2592000", cookie_header)
            self.assertTrue(cookie.startswith(server.SESSION_COOKIE + "="))

            auth_headers = {**common, "Cookie": cookie}
            with urllib.request.urlopen(urllib.request.Request(base + "/api/auth/status", headers=auth_headers), timeout=3) as response:
                status = json.loads(response.read().decode("utf-8"))
                self.assertTrue(status["authenticated"])
                self.assertEqual(status["username"], "testadmin")
            with urllib.request.urlopen(urllib.request.Request(base + "/api/settings", headers=auth_headers), timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertNotIn("api_token", response.read().decode("utf-8"))
            with urllib.request.urlopen(urllib.request.Request(base + "/api/overview", headers=auth_headers), timeout=3) as response:
                self.assertEqual(response.status, 200)
            with urllib.request.urlopen(urllib.request.Request(base + "/api/hardware", headers=auth_headers), timeout=3) as response:
                self.assertEqual(response.status, 200)
            slot_acquired = False
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if server._HARDWARE_REQUEST_SLOT.acquire(blocking=False):
                    slot_acquired = True
                    break
                time.sleep(0.01)
            self.assertTrue(slot_acquired, "hardware single-flight slot was not released")
            try:
                with self.assertRaises(urllib.error.HTTPError) as hardware_busy:
                    urllib.request.urlopen(urllib.request.Request(base + "/api/hardware", headers=auth_headers), timeout=3)
                self.assertEqual(hardware_busy.exception.code, 503)
            finally:
                server._HARDWARE_REQUEST_SLOT.release()
            with urllib.request.urlopen(urllib.request.Request(base + "/api/auth/sessions", headers=auth_headers), timeout=3) as response:
                session_data = json.loads(response.read().decode("utf-8"))
                self.assertEqual(len(session_data["sessions"]), 1)
                self.assertTrue(session_data["sessions"][0]["current"])
                self.assertTrue(session_data["sessions"][0]["persistent"])
                self.assertNotIn("token", json.dumps(session_data).casefold())

            # A second browser creates an independent non-persistent session.
            second_headers = {**headers, "User-Agent": "Sentinel-Session-Test/1.0"}
            second_login = urllib.request.Request(
                base + "/api/auth/login",
                data=json.dumps({"username": "testadmin", "password": password, "remember_me": False}).encode("utf-8"),
                headers=second_headers, method="POST",
            )
            with urllib.request.urlopen(second_login, timeout=3) as response:
                second_cookie_header = response.headers.get("Set-Cookie", "")
                second_cookie = second_cookie_header.split(";", 1)[0]
                self.assertNotIn("Max-Age=", second_cookie_header)
            with urllib.request.urlopen(urllib.request.Request(base + "/api/auth/sessions", headers=auth_headers), timeout=3) as response:
                session_data = json.loads(response.read().decode("utf-8"))
            self.assertEqual(len(session_data["sessions"]), 2)
            other_session = next(item for item in session_data["sessions"] if not item["current"])
            revoke_selected = urllib.request.Request(
                base + "/api/auth/sessions/revoke",
                data=json.dumps({"session_id": other_session["id"]}).encode("utf-8"),
                headers={**headers, "Cookie": cookie, "X-CSRF-Token": csrf}, method="POST",
            )
            with urllib.request.urlopen(revoke_selected, timeout=3) as response:
                self.assertTrue(json.loads(response.read().decode("utf-8"))["ok"])
            with self.assertRaises(urllib.error.HTTPError) as selected_revoked:
                urllib.request.urlopen(urllib.request.Request(base + "/api/settings", headers={**common, "Cookie": second_cookie}), timeout=3)
            self.assertEqual(selected_revoked.exception.code, 401)

            post_body = json.dumps({"refresh_interval_seconds": 12, "services": []}).encode("utf-8")
            missing_csrf_headers = {**headers, "Cookie": cookie}
            request = urllib.request.Request(base + "/api/settings", data=post_body, headers=missing_csrf_headers, method="POST")
            with self.assertRaises(urllib.error.HTTPError) as csrf_error:
                urllib.request.urlopen(request, timeout=3)
            self.assertEqual(csrf_error.exception.code, 403)

            valid_csrf_headers = {**missing_csrf_headers, "X-CSRF-Token": csrf}
            request = urllib.request.Request(base + "/api/settings", data=post_body, headers=valid_csrf_headers, method="POST")
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertEqual(response.status, 200)

            revoke_others = urllib.request.Request(
                base + "/api/auth/sessions/revoke-others",
                data=b"{}", headers={**valid_csrf_headers, "Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(revoke_others, timeout=3) as response:
                self.assertEqual(json.loads(response.read().decode("utf-8"))["revoked"], 0)

            change_body = json.dumps({
                "current_password": password,
                "new_username": "newadmin",
                "new_password": "a-much-better-password-2026",
            }).encode("utf-8")
            change_headers = {**headers, "Cookie": cookie, "X-CSRF-Token": csrf}
            change = urllib.request.Request(base + "/api/auth/credentials", data=change_body, headers=change_headers, method="POST")
            with urllib.request.urlopen(change, timeout=3) as response:
                changed = json.loads(response.read().decode("utf-8"))
                self.assertEqual(changed["username"], "newadmin")
                new_csrf = changed["csrf_token"]
                new_cookie = response.headers.get("Set-Cookie", "").split(";", 1)[0]

            # The old cookie is revoked and the new account credentials work.
            with self.assertRaises(urllib.error.HTTPError) as revoked:
                urllib.request.urlopen(urllib.request.Request(base + "/api/settings", headers=auth_headers), timeout=3)
            self.assertEqual(revoked.exception.code, 401)
            new_headers = {**common, "Cookie": new_cookie}
            with urllib.request.urlopen(urllib.request.Request(base + "/api/auth/status", headers=new_headers), timeout=3) as response:
                self.assertEqual(json.loads(response.read().decode("utf-8"))["username"], "newadmin")
            new_login = urllib.request.Request(
                base + "/api/auth/login",
                data=json.dumps({"username": "newadmin", "password": "a-much-better-password-2026"}).encode("utf-8"),
                headers=headers, method="POST",
            )
            with urllib.request.urlopen(new_login, timeout=3) as response:
                self.assertEqual(response.status, 200)
            bad_change = urllib.request.Request(
                base + "/api/auth/credentials",
                data=json.dumps({"current_password": "wrong-current-password", "new_username": "attacker", "new_password": "another-password-123"}).encode("utf-8"),
                headers={**headers, "Cookie": new_cookie, "X-CSRF-Token": new_csrf}, method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as bad_change_error:
                urllib.request.urlopen(bad_change, timeout=3)
            self.assertEqual(bad_change_error.exception.code, 401)

            # Five wrong passwords trigger a temporary per-IP lock, even if the next attempt is valid.
            for _ in range(5):
                throttled_login = urllib.request.Request(
                    base + "/api/auth/login",
                    data=json.dumps({"username": "newadmin", "password": "wrong-password-attempt"}).encode("utf-8"),
                    headers=headers, method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as throttled_error:
                    urllib.request.urlopen(throttled_login, timeout=3)
                self.assertEqual(throttled_error.exception.code, 401)
            locked_login = urllib.request.Request(
                base + "/api/auth/login",
                data=json.dumps({"username": "newadmin", "password": "a-much-better-password-2026"}).encode("utf-8"),
                headers=headers, method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as locked_error:
                urllib.request.urlopen(locked_login, timeout=3)
            self.assertEqual(locked_error.exception.code, 429)
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=2)
            server.SESSION_STORE.revoke_all()
            server.CONFIG["cookie_secure"] = original_secure
            server.CONFIG["services"] = original_services
            try:
                auth_path.unlink()
            except FileNotFoundError:
                pass

    def test_auth_transition_lock_serializes_processes_and_rejects_linked_files(self):
        import select
        import time
        from auth_lock import AuthLockError, exclusive_auth_transition
        with tempfile.TemporaryDirectory(prefix="sentinel-auth-lock-") as temp:
            root = pathlib.Path(temp)
            lock_path = root / "auth-transition.lock"
            child_code = "\n".join((
                "import pathlib, sys",
                "from auth_lock import exclusive_auth_transition",
                "with exclusive_auth_transition(pathlib.Path(sys.argv[1])):",
                "    print('acquired', flush=True)",
            ))
            with self.assertRaises(AuthLockError):
                with exclusive_auth_transition(lock_path, timeout_seconds=float("nan")):
                    pass
            with exclusive_auth_transition(lock_path):
                with self.assertRaises(AuthLockError):
                    with exclusive_auth_transition(lock_path, timeout_seconds=0.1):
                        pass
                process = subprocess.Popen(
                    [sys.executable, "-c", child_code, str(lock_path)],
                    cwd=APP,
                    env={**os.environ, "PYTHONPATH": str(APP)},
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                time.sleep(0.15)
                ready, _, _ = select.select([process.stdout], [], [], 0)
                self.assertFalse(ready, "second process acquired the lock while it was held")
            stdout, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, stderr)
            self.assertEqual(stdout.strip(), "acquired")
            self.assertEqual(lock_path.stat().st_mode & 0o777, 0o600)

            link_path = root / "linked.lock"
            link_path.symlink_to(lock_path)
            with self.assertRaises(AuthLockError):
                with exclusive_auth_transition(link_path):
                    pass
            hardlink_path = root / "hardlinked.lock"
            os.link(lock_path, hardlink_path)
            with self.assertRaises(AuthLockError):
                with exclusive_auth_transition(lock_path):
                    pass

    def test_password_hash_is_salted_and_never_stored_in_plaintext(self):
        from admin_auth import create_record, load_record, save_record, verify_credentials
        path = pathlib.Path(os.environ["VALMAC_ADMIN_AUTH_PATH"])
        password = "correct-horse-battery-2026"
        first = create_record("adminuser", password)
        second = create_record("adminuser", password)
        self.assertNotEqual(first["salt"], second["salt"])
        self.assertNotEqual(first["password_hash"], second["password_hash"])
        save_record(path, first)
        stored = path.read_text(encoding="utf-8")
        self.assertNotIn(password, stored)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        loaded = load_record(path)
        self.assertTrue(verify_credentials(loaded, "ADMINUSER", password))
        self.assertFalse(verify_credentials(loaded, "wrong-user", password))
        self.assertFalse(verify_credentials(loaded, "adminuser", "wrong-password"))
        try:
            path.unlink()
        except FileNotFoundError:
            pass

    def test_password_policy_and_tampered_kdf_parameters_are_rejected(self):
        from admin_auth import create_record, validate_password, validate_record, verify_credentials
        with self.assertRaises(ValueError):
            create_record("admin", "short")
        with self.assertRaises(ValueError):
            validate_password("long-enough-password-\ud800")
        record = create_record("admin", "long-enough-password")
        self.assertFalse(verify_credentials(record, "admin", "bad-surrogate-\ud800"))
        record["scrypt_n"] = 1
        with self.assertRaises(ValueError):
            validate_record(record)
        record = create_record("admin", "long-enough-password")
        record["unexpected"] = "must-not-be-accepted"
        with self.assertRaises(ValueError):
            validate_record(record)

    def test_auth_record_rejects_duplicate_json_keys(self):
        from admin_auth import create_record, load_record
        with tempfile.TemporaryDirectory(prefix="sentinel-auth-duplicate-json-") as temp:
            path = pathlib.Path(temp) / "admin-auth.json"
            record = create_record("admin", "long-enough-password")
            valid = json.dumps(record, separators=(",", ":"))
            path.write_text(valid[:-1] + ',"version":1}\n', encoding="utf-8")
            path.chmod(0o600)
            with self.assertRaises(ValueError):
                load_record(path)

    def test_legacy_plaintext_password_is_migrated_and_removed(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory(prefix="sentinel-auth-migration-") as temp:
            root = pathlib.Path(temp)
            auth_path = root / "admin-auth.json"
            legacy_path = root / "admin-password"
            legacy_password = "legacy-random-password-0123456789"
            legacy_path.write_text(legacy_password + "\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "manage_admin.py"), "migrate",
                 "--auth-file", str(auth_path), "--legacy-password-file", str(legacy_path),
                 "--username", "admin"],
                check=True, capture_output=True, text=True, timeout=10,
            )
            self.assertIn("migrated to a salted scrypt hash", result.stdout)
            self.assertFalse(legacy_path.exists())
            from admin_auth import load_record, verify_credentials
            record = load_record(auth_path)
            self.assertTrue(verify_credentials(record, "admin", legacy_password))
            self.assertEqual(auth_path.stat().st_mode & 0o777, 0o600)

    def test_legacy_password_hardlink_is_not_migrated_or_unlinked(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory(prefix="sentinel-auth-legacy-hardlink-") as temp:
            root = pathlib.Path(temp)
            auth_path = root / "admin-auth.json"
            legacy_path = root / "admin-password"
            external = root / "elsewhere.txt"
            external.write_text("legacy-random-password-0123456789\n", encoding="utf-8")
            os.link(external, legacy_path)
            result = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "manage_admin.py"), "migrate",
                 "--auth-file", str(auth_path), "--legacy-password-file", str(legacy_path),
                 "--username", "admin"],
                capture_output=True, text=True, timeout=10,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(auth_path.exists())
            self.assertTrue(legacy_path.exists())
            self.assertEqual(external.read_text(encoding="utf-8"), "legacy-random-password-0123456789\n")

    def test_update_style_migration_keeps_legacy_until_explicit_cleanup(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory(prefix="sentinel-auth-staged-migration-") as temp:
            root = pathlib.Path(temp)
            auth_path = root / "admin-auth.json"
            legacy_path = root / "admin-password"
            legacy_password = "legacy-random-password-0123456789"
            legacy_path.write_text(legacy_password + "\n", encoding="utf-8")
            command = [sys.executable, str(ROOT / "tools" / "manage_admin.py"), "migrate",
                       "--auth-file", str(auth_path), "--legacy-password-file", str(legacy_path),
                       "--username", "serveradmin", "--keep-legacy"]
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=10)
            self.assertTrue(legacy_path.exists())
            from admin_auth import load_record, verify_credentials
            self.assertTrue(verify_credentials(load_record(auth_path), "serveradmin", legacy_password))
            command.remove("--keep-legacy")
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=10)
            self.assertFalse(legacy_path.exists())
            self.assertTrue(verify_credentials(load_record(auth_path), "serveradmin", legacy_password))

    def test_admin_reset_cli_replaces_credentials_without_echoing_password(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory(prefix="sentinel-auth-reset-") as temp:
            root = pathlib.Path(temp)
            auth_path = root / "admin-auth.json"
            legacy_path = root / "admin-password"
            legacy_path.write_text("old-legacy-password-0123456789\n", encoding="utf-8")
            from admin_auth import create_record, save_record
            from session_store import SessionStore
            save_record(auth_path, create_record("admin", "old-legacy-password-0123456789"))
            session_db = root / "sentinel.db"
            sessions = SessionStore(session_db)
            sessions.create("reset-me-token", "admin", True, "Test Browser")
            new_password = "new-password-that-is-long-enough-2026"
            result = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "manage_admin.py"), "reset",
                 "--auth-file", str(auth_path), "--legacy-password-file", str(legacy_path),
                 "--session-db", str(session_db)],
                input=f"serveradmin\n{new_password}\n{new_password}\n",
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(new_password, result.stdout)
            self.assertFalse(legacy_path.exists())
            self.assertIsNone(sessions.get("reset-me-token"))
            from admin_auth import load_record, verify_credentials
            record = load_record(auth_path)
            self.assertTrue(verify_credentials(record, "serveradmin", new_password))
            self.assertFalse(verify_credentials(record, "admin", "old-legacy-password-0123456789"))

    def test_auth_store_rejects_world_writable_parent_directory(self):
        from admin_auth import create_record, load_record, save_record
        with tempfile.TemporaryDirectory(prefix="sentinel-auth-parent-mode-") as temp:
            parent = pathlib.Path(temp) / "unsafe"
            parent.mkdir(mode=0o700)
            path = parent / "admin-auth.json"
            original = create_record("admin", "long-enough-password")
            save_record(path, original)
            parent.chmod(0o777)
            with self.assertRaises(ValueError):
                load_record(path)
            with self.assertRaises(ValueError):
                save_record(path, original)

    def test_auth_store_rejects_broad_file_permissions_symlinks_and_hardlinks(self):
        from admin_auth import create_record, load_record, save_record
        with tempfile.TemporaryDirectory(prefix="sentinel-auth-permissions-") as temp:
            root = pathlib.Path(temp)
            auth_path = root / "admin-auth.json"
            save_record(auth_path, create_record("admin", "long-enough-password"))
            auth_path.chmod(0o644)
            with self.assertRaises(ValueError):
                load_record(auth_path)
            auth_path.chmod(0o600)
            link_path = root / "linked-auth.json"
            link_path.symlink_to(auth_path)
            with self.assertRaises(ValueError):
                load_record(link_path)
            hardlink_path = root / "hardlinked-auth.json"
            os.link(auth_path, hardlink_path)
            with self.assertRaises(ValueError):
                load_record(auth_path)

            auth_path.unlink()
            save_record(auth_path, create_record("admin", "long-enough-password"))
            oversized_path = root / "oversized-auth.json"
            oversized_path.write_text("x" * 4097, encoding="ascii")
            oversized_path.chmod(0o600)
            with self.assertRaises(ValueError):
                load_record(oversized_path)

            real_directory = root / "real"
            real_directory.mkdir()
            linked_directory = root / "linked-directory"
            linked_directory.symlink_to(real_directory, target_is_directory=True)
            with self.assertRaises(ValueError):
                save_record(linked_directory / "new-auth.json", create_record("admin", "long-enough-password"))

    def test_oversized_or_invalid_unicode_password_cannot_match_internal_fallback(self):
        from admin_auth import create_record, verify_credentials
        record = create_record("admin", "invalid-password-input")
        self.assertTrue(verify_credentials(record, "admin", "invalid-password-input"))
        self.assertFalse(verify_credentials(record, "admin", "x" * 1025))
        self.assertFalse(verify_credentials(record, "admin", "malformed-\ud800"))

    def test_password_hashing_fails_fast_when_capacity_is_full(self):
        from admin_auth import HashingBusyError, _HASH_SLOTS, create_record, verify_credentials
        record = create_record("admin", "long-enough-password")
        self.assertTrue(_HASH_SLOTS.acquire(blocking=False))
        self.assertTrue(_HASH_SLOTS.acquire(blocking=False))
        try:
            with self.assertRaises(HashingBusyError):
                verify_credentials(record, "admin", "long-enough-password")
        finally:
            _HASH_SLOTS.release()
            _HASH_SLOTS.release()

    def test_usernames_reject_unicode_and_malformed_values(self):
        from admin_auth import normalize_username
        self.assertEqual(normalize_username(" Admin_01 "), "admin_01")
        for value in ("ab", "contains space", "Kelvin", "admin/../root", "ad\nmin"):
            with self.assertRaises(ValueError):
                normalize_username(value)

    def test_request_target_parser_accepts_only_origin_form_paths(self):
        parse_path = server._parse_origin_request_path
        self.assertEqual(parse_path("/api/health"), "/api/health")
        self.assertEqual(parse_path("/api/health?probe=1"), "/api/health")
        for target in (
            "http://127.0.0.1:8088/api/health",
            "//127.0.0.1/api/health",
            "/bad%ZZ",
            "/bad%0Apath",
            "/bad%FF",
            "/encoded%2Fslash",
            "/\\host/path",
            "/" + ("a" * 8200),
        ):
            with self.subTest(target=target[:50]):
                self.assertIsNone(parse_path(target))

    def test_http_server_rejects_absolute_form_request_target(self):
        import http.client
        httpd = server.LimitedThreadingHTTPServer(("127.0.0.1", 0), server.DashboardHandler)
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        host, port = httpd.server_address
        try:
            connection = http.client.HTTPConnection(host, port, timeout=2)
            connection.request("GET", f"http://{host}:{port}/api/health", headers={"Host": f"{host}:{port}"})
            response = connection.getresponse()
            self.assertEqual(response.status, 400)
            connection.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=2)

    def test_http_server_rejects_untrusted_host_header(self):
        from http.server import ThreadingHTTPServer
        httpd = server.LimitedThreadingHTTPServer(("127.0.0.1", 0), server.DashboardHandler)
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        host, port = httpd.server_address
        try:
            request = urllib.request.Request(f"http://{host}:{port}/api/health", headers={"Host": f"{host}:{port}"})
            with urllib.request.urlopen(request, timeout=2) as response:
                self.assertEqual(response.status, 200)
            request = urllib.request.Request(f"http://{host}:{port}/api/health", headers={"Host": f"attacker.example:{port}"})
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=2)
            self.assertEqual(error.exception.code, 421)
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=2)

    def test_local_monitor_targets_use_explicit_private_ranges(self):
        allowed = (
            "10.20.30.40", "172.16.0.10", "172.31.255.254", "192.168.1.10",
            "100.64.0.10", "127.0.0.1", "localhost", "::1", "fc00::1234",
        )
        denied = (
            "192.0.2.10", "198.51.100.10", "203.0.113.10", "169.254.1.2",
            "0.0.0.0", "224.0.0.1", "8.8.8.8", "2001:db8::1", "fe80::1",
        )
        for host in allowed:
            with self.subTest(host=host):
                self.assertTrue(server._is_safe_private_host(host))
        for host in denied:
            with self.subTest(host=host):
                self.assertFalse(server._is_safe_private_host(host))

    def test_internal_http_client_ignores_environment_proxies(self):
        from urllib.request import ProxyHandler
        with patch.dict(os.environ, {
            "HTTP_PROXY": "http://127.0.0.1:8999",
            "HTTPS_PROXY": "http://127.0.0.1:8999",
            "ALL_PROXY": "http://127.0.0.1:8999",
        }, clear=False):
            opener = server._build_safe_url_opener()
        handlers = [item for item in opener.handlers if isinstance(item, ProxyHandler)]
        # urllib omits an empty ProxyHandler entirely. This is intentional: no
        # default environment-aware ProxyHandler is installed in this opener.
        self.assertEqual(handlers, [])

    def test_duplicate_session_cookies_are_rejected(self):
        from types import SimpleNamespace
        fake = SimpleNamespace(headers={
            "Cookie": f"{server.SESSION_COOKIE}={'A' * 43}; {server.SESSION_COOKIE}={'B' * 43}"
        })
        with patch.object(server.SESSION_STORE, "get") as get_session:
            self.assertIsNone(server._request_session(fake))
            get_session.assert_not_called()

    def test_duplicate_cookie_header_fields_are_rejected(self):
        from email.message import Message
        from types import SimpleNamespace
        headers = Message()
        headers["Cookie"] = f"{server.SESSION_COOKIE}=first-token-value"
        headers["Cookie"] = f"{server.SESSION_COOKIE}=second-token-value"
        handler = SimpleNamespace(headers=headers)
        self.assertIsNone(server._request_session(handler))

    def test_session_store_caps_active_sessions_and_cleans_expired_records(self):
        from session_store import MAX_ACTIVE_SESSIONS, SessionLimitError, SessionStore
        with tempfile.TemporaryDirectory(prefix="sentinel-session-cap-") as temp:
            store = SessionStore(pathlib.Path(temp) / "sentinel.db")
            store.create("expired-session-token", "admin", False, "Test", now=-100000)
            for index in range(MAX_ACTIVE_SESSIONS):
                store.create(f"active-session-token-{index}", "admin", True, "Test", now=1000)
            with self.assertRaises(SessionLimitError):
                store.create("overflow-session-token", "admin", True, "Test", now=1001)
            self.assertEqual(len(store.list("none", now=1001)), MAX_ACTIVE_SESSIONS)

    def test_persisted_invalid_monitor_is_not_used_for_outbound_checks(self):
        original = server.CONFIG.get("services")
        try:
            server.CONFIG["services"] = [
                {"id": "unsafe1", "name": "metadata", "kind": "http", "target": "http://169.254.169.254/latest/meta-data"},
                {"id": "safe001", "name": "Local", "kind": "http", "target": "http://192.168.1.10:8080/health"},
            ]
            clean = server._configured_services()
            self.assertEqual([item["id"] for item in clean], ["safe001"])
            self.assertEqual(clean[0]["target"], "http://192.168.1.10:8080/health")
        finally:
            server.CONFIG["services"] = original

    def test_config_loader_rejects_symlink_hardlink_and_weak_permissions(self):
        with tempfile.TemporaryDirectory(prefix="sentinel-config-security-") as temp:
            root = pathlib.Path(temp)
            source = root / "config.json"
            source.write_text('{"services": []}', encoding="utf-8")
            source.chmod(0o600)
            original_path = server.CONFIG_PATH
            try:
                server.CONFIG_PATH = source
                self.assertEqual(server.load_config()["services"], [])
                source.chmod(0o644)
                with self.assertRaises(ValueError):
                    server.load_config()
                source.chmod(0o600)
                hardlink = root / "config-hardlink.json"
                os.link(source, hardlink)
                with self.assertRaises(ValueError):
                    server.load_config()
                hardlink.unlink()
                source.unlink()
                symlink = root / "config.json"
                symlink.symlink_to(hardlink)
                with self.assertRaises(ValueError):
                    server.load_config()
            finally:
                server.CONFIG_PATH = original_path

    def test_config_loader_rejects_duplicate_keys_and_nonstandard_numbers(self):
        with tempfile.TemporaryDirectory(prefix="sentinel-config-json-") as temp:
            source = pathlib.Path(temp) / "config.json"
            original_path = server.CONFIG_PATH
            try:
                server.CONFIG_PATH = source
                for content in ('{"port":8088,"port":8089}', '{"refresh_interval_seconds":NaN}'):
                    source.write_text(content, encoding="utf-8")
                    source.chmod(0o600)
                    with self.assertRaises(ValueError):
                        server.load_config()
            finally:
                server.CONFIG_PATH = original_path

    def test_secure_cookie_flag_is_opt_in_for_tls_proxy_deployments(self):
        original = server.CONFIG.get("cookie_secure", False)
        try:
            server.CONFIG["cookie_secure"] = False
            plain_cookie = server._session_cookie("session-token", 300)
            self.assertIn("HttpOnly", plain_cookie)
            self.assertIn("SameSite=Strict", plain_cookie)
            self.assertNotIn("Secure", plain_cookie)
            server.CONFIG["cookie_secure"] = "false"
            self.assertNotIn("; Secure", server._session_cookie("session-token", 300))
            server.CONFIG["cookie_secure"] = True
            secure_cookie = server._session_cookie("session-token", 300)
            self.assertIn("; Secure", secure_cookie)
        finally:
            server.CONFIG["cookie_secure"] = original


class ReleasePackagingTests(unittest.TestCase):
    def test_ci_actions_are_pinned_to_full_verified_commit_shas(self):
        import re
        workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", workflow)
        references = re.findall(r"uses:\s+([^\s]+)", workflow)
        self.assertEqual(len(references), 3)
        for reference in references:
            with self.subTest(reference=reference):
                self.assertRegex(reference, r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}(?:\s+#\s+v[0-9.]+)?$")

    def test_release_shell_entrypoints_are_executable_and_keep_mode_in_zip(self):
        import stat
        executable_scripts = ("install.sh", "update.sh", "uninstall.sh", "reset-admin.sh", "package.sh")
        for name in executable_scripts:
            path = ROOT / name
            with self.subTest(script=name):
                self.assertTrue(path.stat().st_mode & stat.S_IXUSR, f"{name} must be executable")
        from tools.package_release import build_release
        with tempfile.TemporaryDirectory(prefix="sentinel-exec-mode-") as temp:
            output = pathlib.Path(temp) / "release.zip"
            build_release(ROOT, output)
            with zipfile.ZipFile(output) as archive:
                for name in executable_scripts:
                    info = archive.getinfo(f"sentinel-light/{name}")
                    mode = (info.external_attr >> 16) & 0xFFFF
                    with self.subTest(archive_member=name):
                        self.assertTrue(mode & stat.S_IXUSR, f"{name} lost executable bit in ZIP")

    def test_lifecycle_scripts_refuse_data_mountpoints_before_mutating(self):
        for name in ("install.sh", "update.sh", "uninstall.sh"):
            source = (ROOT / name).read_text(encoding="utf-8")
            with self.subTest(script=name):
                self.assertIn("command -v mountpoint", source)
                self.assertIn(r'find "$STATE_DIR" -xdev -type d -exec mountpoint -q {} \; -print -quit', source)
                self.assertIn("MOUNTED_DATA_PATH", source)

    def test_installer_refuses_unknown_data_entries_before_recursive_chown(self):
        source = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn('UNKNOWN_DATA_ENTRY=$(find "$STATE_DIR" -mindepth 1 -maxdepth 1', source)
        self.assertIn('! -name auth-transition.lock ! -name custom-logo.png', source)
        self.assertIn('Ожидаемый файл DATA имеет неожиданный тип', source)
        self.assertLess(source.index('UNKNOWN_DATA_ENTRY='), source.index('find "$STATE_DIR" -xdev -type d -exec chown'))

    def test_install_and_reset_refuse_systemd_unit_symlinks(self):
        install = (ROOT / "install.sh").read_text(encoding="utf-8")
        reset = (ROOT / "reset-admin.sh").read_text(encoding="utf-8")
        self.assertIn('[ -L "$SERVICE_FILE" ]', install)
        self.assertIn('[ -L "/etc/systemd/system/$SERVICE" ]', reset)

    def test_reset_script_verifies_its_systemd_unit_and_critical_files(self):
        source = (ROOT / "reset-admin.sh").read_text(encoding="utf-8")
        self.assertIn('UNIT_FRAGMENT=$(systemctl show -p FragmentPath --value "$SERVICE"', source)
        self.assertIn('UNIT_DROP_INS=$(systemctl show -p DropInPaths --value "$SERVICE"', source)
        self.assertIn("ExecStart=/usr/bin/python3 /opt/valmac-dashboard/server.py", source)
        self.assertIn('/usr/bin/python3 "$APP_DIR/tools/manage_admin.py" reset', source)

    def test_lifecycle_scripts_guard_application_and_auth_mountpoints(self):
        for name in ("install.sh", "update.sh", "uninstall.sh"):
            source = (ROOT / name).read_text(encoding="utf-8")
            with self.subTest(script=name):
                self.assertIn('for guarded_path in "$APP_DEST" "$APP_DEST/assets" "$APP_DEST/tools" "$PASSWORD_DIR"', source)
                self.assertIn('mountpoint -q "$guarded_path"', source)

    def test_update_refuses_data_ownership_drift_instead_of_chowning(self):
        source = (ROOT / "update.sh").read_text(encoding="utf-8")
        self.assertIn('"$CURRENT_UID:$CURRENT_GID:600:1"', source)
        self.assertIn('"$CURRENT_UID:$CURRENT_GID:640:1"', source)
        self.assertNotIn('chown valmacdash:valmacdash "$CONFIG_FILE"', source)

    def test_uninstaller_stops_before_removing_files_if_service_wont_stop(self):
        source = (ROOT / "uninstall.sh").read_text(encoding="utf-8")
        self.assertIn('if ! systemctl disable --now valmac-dashboard.service; then', source)
        self.assertIn('if systemctl is-active --quiet valmac-dashboard.service 2>/dev/null; then', source)
        self.assertIn('systemctl show -p FragmentPath --value valmac-dashboard.service', source)

    def test_update_refuses_unexpected_systemd_unit_and_dropins(self):
        source = (ROOT / "update.sh").read_text(encoding="utf-8")
        self.assertIn('UNIT_FRAGMENT=$(systemctl show -p FragmentPath --value "$SERVICE"', source)
        self.assertIn('UNIT_DROP_INS=$(systemctl show -p DropInPaths --value "$SERVICE"', source)
        self.assertIn('[ "$UNIT_FRAGMENT" != "$SERVICE_FILE" ] || [ -n "$UNIT_DROP_INS" ]', source)
        self.assertIn("ExecStart=/usr/bin/python3 /opt/valmac-dashboard/server.py", source)
        self.assertIn("User=valmacdash", source)
        self.assertIn("Group=valmacdash", source)

    def test_uninstaller_refuses_inactive_unit_from_unexpected_location(self):
        source = (ROOT / "uninstall.sh").read_text(encoding="utf-8")
        self.assertIn('UNIT_FRAGMENT=$(systemctl show -p FragmentPath --value valmac-dashboard.service', source)
        self.assertIn('[ -n "$UNIT_FRAGMENT" ] && [ "$UNIT_FRAGMENT" != "/dev/null" ]', source)

    def test_release_builder_ignores_unlisted_secret_files_and_dirs(self):
        from tools.package_release import RELEASE_FILES, build_release
        with tempfile.TemporaryDirectory(prefix="sentinel-package-test-") as temp:
            root = pathlib.Path(temp) / "project"
            root.mkdir()
            for relative in RELEASE_FILES:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("public test fixture\n", encoding="utf-8")
            (root / "DATA").mkdir()
            (root / "DATA" / "config.json").write_text("TEST_ONLY_DATA_MARKER", encoding="utf-8")
            (root / "data").mkdir()
            (root / "data" / "admin-password").write_text("TEST_ONLY_PASSWORD_MARKER", encoding="utf-8")
            (root / ".env.production").write_text("TEST_ONLY_ENV_MARKER", encoding="utf-8")
            (root / "admin-password").write_text("TEST_ONLY_ROOT_MARKER", encoding="utf-8")
            (root / "custom-logo.png").write_bytes(b"PRIVATE_LOGO_CANARY")
            (root / "dist").mkdir()
            (root / "dist" / "old.zip").write_bytes(b"OLD_ARCHIVE_CANARY")
            (root / ".git").mkdir()
            (root / ".git" / "config").write_text("PRIVATE_GIT_CONFIG_CANARY", encoding="utf-8")
            output = pathlib.Path(temp) / "release.zip"
            build_release(root, output)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(set(archive.namelist()), {
                    (pathlib.PurePosixPath("sentinel-light") / name).as_posix()
                    for name in RELEASE_FILES
                })
                content = b"".join(archive.read(name) for name in archive.namelist())
                for canary in (b"TEST_ONLY_DATA_MARKER", b"TEST_ONLY_PASSWORD_MARKER", b"TEST_ONLY_ENV_MARKER",
                               b"TEST_ONLY_ROOT_MARKER", b"PRIVATE_LOGO_CANARY", b"OLD_ARCHIVE_CANARY",
                               b"PRIVATE_GIT_CONFIG_CANARY"):
                    self.assertNotIn(canary, content)

    def test_release_builder_rejects_hardlink_at_allowlisted_path(self):
        from tools.package_release import RELEASE_FILES, build_release
        with tempfile.TemporaryDirectory(prefix="sentinel-release-hardlink-") as temp:
            root = pathlib.Path(temp) / "src"
            root.mkdir()
            for relative in RELEASE_FILES:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("safe placeholder", encoding="utf-8")
            secret = pathlib.Path(temp) / "secret.txt"
            secret.write_text("private release canary", encoding="utf-8")
            (root / "README.md").unlink()
            os.link(secret, root / "README.md")
            with self.assertRaises(ValueError):
                build_release(root, pathlib.Path(temp) / "release.zip")
            self.assertEqual(secret.read_text(encoding="utf-8"), "private release canary")

    def test_release_builder_rejects_symlink_at_allowlisted_path(self):
        from tools.package_release import RELEASE_FILES, build_release
        with tempfile.TemporaryDirectory(prefix="sentinel-package-symlink-") as temp:
            root = pathlib.Path(temp) / "project"
            root.mkdir()
            for relative in RELEASE_FILES:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("public test fixture\n", encoding="utf-8")
            outside = pathlib.Path(temp) / "outside-secret"
            outside.write_text("OUTSIDE_FILE_MARKER", encoding="utf-8")
            target = root / "README.md"
            target.unlink()
            target.symlink_to(outside)
            with self.assertRaises(ValueError):
                build_release(root, pathlib.Path(temp) / "release.zip")

    def test_release_builder_rejects_symlinked_output_parent(self):
        from tools.package_release import RELEASE_FILES, build_release
        with tempfile.TemporaryDirectory(prefix="sentinel-package-output-link-") as temp:
            base = pathlib.Path(temp)
            root = base / "project"
            root.mkdir()
            for relative in RELEASE_FILES:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("public test fixture\n", encoding="utf-8")
            outside = base / "outside"
            outside.mkdir()
            link = base / "linked-output"
            link.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                build_release(root, link / "release.zip")
            self.assertFalse((outside / "release.zip").exists())

    def test_release_builder_never_overwrites_an_allowlisted_source(self):
        from tools.package_release import RELEASE_FILES, build_release
        with tempfile.TemporaryDirectory(prefix="sentinel-package-source-output-") as temp:
            root = pathlib.Path(temp) / "project"
            root.mkdir()
            for relative in RELEASE_FILES:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("source fixture", encoding="utf-8")
            readme = root / "README.md"
            original = readme.read_text(encoding="utf-8")
            with self.assertRaises(ValueError):
                build_release(root, readme)
            self.assertEqual(readme.read_text(encoding="utf-8"), original)

    def test_release_builder_refuses_hardlinked_existing_output(self):
        from tools.package_release import RELEASE_FILES, build_release
        with tempfile.TemporaryDirectory(prefix="sentinel-package-output-hardlink-") as temp:
            base = pathlib.Path(temp)
            root = base / "project"
            root.mkdir()
            for relative in RELEASE_FILES:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("public test fixture\n", encoding="utf-8")
            sensitive = base / "sensitive.txt"
            sensitive.write_text("never overwrite a linked file", encoding="utf-8")
            output = base / "release.zip"
            os.link(sensitive, output)
            with self.assertRaises(ValueError):
                build_release(root, output)
            self.assertEqual(sensitive.read_text(encoding="utf-8"), "never overwrite a linked file")


if __name__ == "__main__":
    unittest.main()
