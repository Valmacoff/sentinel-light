# VALMAC Sentinel Light 0.3.2

A lightweight, self-hosted dashboard for Linux host telemetry, service checks, and local-device monitoring. It is designed to run independently of CasaOS and container platforms, including on modest Debian systems.

> **Project status:** security-hardening beta candidate. The automated regression suite and local HTTP checks pass. A clean Debian 12/13 install/update/uninstall cycle, full browser verification, and an independent external security review are still required before production deployment.

[Русская версия](README.ru.md)

## Overview

VALMAC Sentinel Light provides:

- **Host telemetry:** CPU usage and model, memory, root filesystem capacity, available temperatures, network traffic, uptime, kernel, and platform information.
- **On-demand hardware inventory:** CPU cores and threads, storage devices and partitions, thermal sensors, and PCI/PCIe devices where the operating system exposes this information.
- **Local service checks:** HTTP(S), TCP, systemd units, and JSON API endpoints for ESP32/ESP8266 or other local devices.
- **Administrator controls:** username and password authentication, credential changes, session revocation, and local recovery from the server console.
- **Persistent configuration:** monitors, settings, API tokens, and a custom logo are stored outside the application code and are preserved by updates.
- **Bilingual interface:** English is selected by default; Russian is available from the compact language selector in the header and in Settings → General. The preference is stored in the current browser and does not change other users' language.

The interface uses HTML, CSS, and vanilla JavaScript. The backend is Python 3 with `psutil`. No Node.js, npm build step, external frontend CDN, or Docker installation is required.

## Requirements

- Debian 12/13 or a compatible Linux distribution using systemd and `apt`.
- Python 3.
- `python3-psutil` from the operating-system package repository.
- A Linux network interface with IPv4 for automatic LAN address detection. If no suitable address is available, the application binds to `127.0.0.1`.

The dashboard does not expose the Docker socket, control containers, or execute shell commands from monitor definitions.

## Security notes

- Host telemetry and hardware inventory require an administrator session. Before sign-in, only minimal health and authentication-status endpoints are available.
- Local monitor checks accept only explicit local-use address ranges. Public, documentation, reserved, link-local, and multicast addresses are rejected. Local HTTP requests do not use environment proxy variables and do not follow redirects.
- The built-in web server uses plain HTTP. For use across an untrusted network, bind it to `127.0.0.1`, use a trusted HTTPS reverse proxy, close direct access to port `8088`, and set `cookie_secure: true` in DATA. See [SECURITY.md](SECURITY.md).

## Installation

```bash
git clone https://github.com/Valmacoff/sentinel-light.git
cd sentinel-light
sudo ./install.sh
```

The installer:

1. Installs `python3-psutil` from the distribution package repository.
2. Creates a dedicated, unprivileged `valmacdash` service account.
3. Installs the application under `/opt/valmac-dashboard`.
4. Creates persistent state under `/var/lib/valmac-dashboard` without overwriting existing state.
5. Prompts for the administrator username (default: `admin`), generates a random password, and displays it once in the terminal.
6. Stores a salted scrypt password verifier in `DATA/admin-auth.json` with mode `0600`; the plaintext password is not stored there.
7. Installs and enables the `valmac-dashboard` systemd service. The dashboard starts with an administrator sign-in screen; host telemetry and hardware details are available only after authentication.

If the system account `valmacdash` already exists before installation, the installer stops rather than reusing an account it does not own.

After installation, open the address reported by the service journal. The default port is `8088`.

```bash
sudo systemctl status valmac-dashboard --no-pager
sudo journalctl -u valmac-dashboard -n 40 --no-pager
```

The interface starts in English. The language can be changed before administrator sign-in from the header selector, and later from Settings → General. The setting is per browser. Dates and times use the selected language's formatting and the browser's current time zone; no separate region or time-zone override is provided.

## Configuration

Open **Settings** and sign in with the administrator credentials. The settings page provides:

- Refresh interval from 5 to 300 seconds.
- Monitor creation, editing, testing, and deletion. Up to 32 monitors are supported.
- Optional HTTPS service icons and links.
- A custom PNG, JPEG, or WebP logo up to 2 MB. SVG uploads are intentionally rejected.
- Administrator username and password changes. The current password must be confirmed; changing credentials revokes other active sessions.

Lost administrator credentials can be reset locally:

```bash
sudo /opt/valmac-dashboard/reset-admin.sh
```

The reset utility requires root and reads the new password without echoing it to the terminal.

### Monitor types

| Type | Purpose |
| --- | --- |
| `http` | Check a local HTTP or HTTPS endpoint. |
| `tcp` | Check a local IP address and TCP port. |
| `systemd` | Check the state of a systemd unit. |
| `json_api` | Read a local JSON endpoint, optionally extract a value or status, and optionally send a Bearer token. |

Monitor definitions are data declarations, not executable scripts. See [docs/monitor-dsl.md](docs/monitor-dsl.md) for the one-line format and [docs/api.md](docs/api.md) for the JSON API and ESP integration.

Example:

```text
json_api name="ESP32 Office" target=http://192.168.1.50/api/status value_path=temperature value_label=Temperature value_unit=°C status_path=online expected_value=true
```

Only local IP addresses and loopback targets are accepted for monitor checks. HTTP redirects are not followed. Bearer tokens are stored in the protected DATA directory and are not returned by the settings API.

### Optional Uptime Kuma integration

Uptime Kuma is **not a dependency** and is not required for the dashboard or local monitor checks. It can optionally provide 24-hour availability history and the latest heartbeat state from a published local Status Page. The integration is disabled when its status-page slug is empty and is hidden from the main dashboard until configured.

The configured base URL must be a loopback HTTP address. No Uptime Kuma credentials or API tokens are stored by this integration; it reads the published Status Page endpoints. Status Page data may be cached by Uptime Kuma.

## Persistent data and updates

Persistent state is stored in `/var/lib/valmac-dashboard/`:

```text
config.json          # settings, monitor definitions, and monitor Bearer tokens
admin-auth.json      # administrator username and salted password verifier
sentinel.db          # hashed administrator session tokens and session metadata
custom-logo.png      # optional uploaded logo (or .jpg / .webp)
```

The DATA directory contains sensitive information. `config.json` may contain local monitor URLs and Bearer API tokens. Its access is restricted to the service account and root. Keep backups private.

To update, extract the new source or release package and run:

```bash
sudo ./update.sh
```

The updater replaces application code and the systemd unit but does not replace existing configuration, monitor definitions, API tokens, or the custom logo. The installer and updater retain the legacy `/opt/valmac-dashboard` and `/var/lib/valmac-dashboard` paths for compatibility with earlier VALMAC Dashboard installations.

## Security notes

- The built-in web server uses plain HTTP. It does not encrypt credentials, cookies, or API requests in transit. Use the dashboard only on a trusted LAN or VPN, or place it behind a TLS reverse proxy and block direct access to port `8088`.
- `GET /api/overview`, `GET /api/hardware`, and `GET /api/settings` require an authenticated administrator session. Only the minimal `/api/health` and `/api/auth/status` endpoints are available before sign-in.
- Session cookies are `HttpOnly` and `SameSite=Strict`. Normal sessions have a 2-hour idle timeout and an 8-hour absolute lifetime. “Keep me signed in” enables a 7-day idle timeout with a 30-day absolute lifetime. Sessions can be listed and revoked in Settings → Security → Sessions. A local administrator credential reset revokes stored sessions as well.
- Raw session tokens are never stored. `DATA/sentinel.db` stores token hashes and non-secret session metadata with mode `0600`. CSRF tokens are derived from the random session token and are not persisted.
- Administrative writes use CSRF validation and same-origin checks. Passwords are stored as salted scrypt verifiers (`N=2^15, r=8, p=3`) in `DATA/admin-auth.json` with mode `0600`.
- Five invalid login attempts from one client address trigger a temporary five-minute block.
- The service runs as the unprivileged `valmacdash` account with systemd sandbox restrictions.
- Local monitor targets are validated to reduce SSRF exposure. The optional Uptime Kuma URL is restricted to loopback.
- Bearer tokens for JSON API monitors are stored in `config.json` in plaintext, protected by filesystem permissions. Use narrowly scoped tokens and keep DATA backups private.
- Do not expose the dashboard directly to the public internet.

See [SECURITY.md](SECURITY.md) for the security reporting policy and deployment guidance.

## Development and tests

```bash
python3 -m pip install psutil
python3 -m unittest discover -s tests -v
python3 -m py_compile app/server.py app/admin_auth.py tools/manage_admin.py tools/package_release.py
node --check app/app.js
node --check app/i18n.js
sh -n install.sh update.sh uninstall.sh reset-admin.sh package.sh
```

Build a release archive with:

```bash
./package.sh
```

The release packager uses an explicit allow-list and rejects symlinks at packaged paths. It excludes DATA, `.git`, local configuration, secrets, and custom logos.

Hardware details depend on the platform, kernel, firmware, and available system interfaces. A missing temperature or PCIe field does not necessarily indicate a fault.

## License

MIT. See [LICENSE](LICENSE).
