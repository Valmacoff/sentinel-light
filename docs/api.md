# Local JSON API integration

VALMAC can poll a small JSON endpoint exposed by another local device, such as an ESP32 sensor node.

## Recommended response

```json
{
  "online": true,
  "temperature": 24.7,
  "humidity": 41,
  "uptime_seconds": 123456
}
```

The `192.168.1.50` address in examples is a placeholder. Replace it with the address of your own device; never commit real LAN targets or tokens into a public repository.

Add a monitor:

```text
json_api id=room-sensor name="Room sensor" target=http://192.168.1.50/api/status status_path=online expected_value=true value_path=temperature value_label=Temperature value_unit=°C
```

If the device requires a Bearer token:

```text
json_api id=room-sensor name="Room sensor" target=http://192.168.1.50/api/status status_path=online expected_value=true value_path=temperature value_label=Temperature value_unit=°C api_token="PASTE_TOKEN_HERE"
```

The token is stored in `/var/lib/valmac-dashboard/config.json`, which is readable only by the service user and root. It is omitted from `GET /api/settings`; the UI displays only whether a token is saved. Because a local ESP often uses plain HTTP, the token is visible to anyone able to capture traffic on that LAN segment. Prefer a trusted isolated network and a narrowly scoped token. VALMAC does not support arbitrary headers, OAuth, or TLS certificate bypass in this version.

## Endpoint behavior

- GET only.
- Maximum 2 second connection/response timeout.
- Maximum 256 KiB response.
- Only loopback and explicitly permitted local-use literal IP ranges are accepted. Public, documentation, link-local, multicast, reserved and DNS hostnames are rejected.
- Stored monitor definitions are revalidated before every outbound check.
- Environment HTTP proxy variables are ignored; HTTP redirects are not followed. A local Bearer token is sent only to the configured endpoint.
- JSON responses with duplicate object keys or non-standard numeric constants (`NaN`, `Infinity`) are rejected.
- Bearer authentication is optional. Tokens must be printable ASCII without whitespace and are limited to 512 characters.
- `status_path` is compared to `expected_value`; missing/mismatched values count as DOWN.
- `value_path` reads an optional scalar or structured value to display in the service card.

## Dashboard API

Read endpoints:

- `GET /api/health` — public app/version health check. It contains no host inventory or monitor data.
- `GET /api/auth/status` — reports whether the current browser session is authenticated and returns a CSRF token for that session.
- `GET /api/overview` — administrator session required; returns host metrics and configured monitor status.
- `GET /api/hardware` — administrator session required; returns hardware inventory. Call only when the hardware section is expanded. Concurrent inventory requests are limited to one; excess requests receive HTTP 503.
- `GET /api/settings` — administrator session required.
- `GET /api/auth/sessions` — administrator session required; lists active sessions without exposing session tokens.

Authentication endpoints:

- `POST /api/auth/login` — requires `{ "username": "...", "password": "..." }`; optional `remember_me` boolean enables a remembered session.
- `POST /api/auth/credentials` — requires an authenticated session, same-origin request, CSRF token and the current password. Updates the username and optionally the password. All prior sessions are revoked.
- `POST /api/auth/logout` — closes the current session.
- `POST /api/auth/sessions/revoke` — revokes one session by its opaque record ID.
- `POST /api/auth/sessions/revoke-others` — revokes all sessions except the current one.

`/api/overview`, `/api/hardware`, and `/api/settings` require a valid administrator session. The hardware endpoint is strictly private and is not included in public or integration responses. Before sign-in, only `/api/health` and `/api/auth/status` are available; the health endpoint returns no host inventory or monitor data.

Normal sessions use a 2-hour idle timeout and an 8-hour absolute lifetime. Remembered sessions use a 7-day idle timeout and a 30-day absolute lifetime. Session cookies are `HttpOnly` and `SameSite=Strict`, and are marked `Secure` when `cookie_secure` is enabled behind HTTPS. Raw session tokens are not stored: `DATA/sentinel.db` contains token hashes and minimal session metadata with file mode `0600`. Session revocation takes effect server-side.

The built-in listener is plain HTTP, not HTTPS. A password login over HTTP and its session cookie can be observed by someone able to capture traffic on that network. Do not use it over untrusted Wi-Fi. For TLS termination, bind the backend to `127.0.0.1`, expose only a trusted HTTPS reverse proxy, set `cookie_secure: true` in `/var/lib/valmac-dashboard/config.json`, then restart the service. This setting adds the `Secure` attribute to the session cookie; it does not enable TLS on the built-in server.

Login and all authenticated write endpoints require a strictly parsed same-origin request. Origin values containing a path, user information, query, or fragment are rejected. Duplicate `Host`, `Origin`, `Cookie`, or `X-CSRF-Token` header fields are rejected rather than interpreted ambiguously. Authenticated writes additionally require an admin session and exactly one valid CSRF token. Login attempts are rate-limited per source IP (five failures trigger a five-minute block); the in-memory tracker expires stale entries and has a fixed size cap. Concurrent scrypt operations are capped so excess hashing requests fail fast instead of accumulating memory-heavy waiting threads. Passwords are stored as salted scrypt hashes (`N=2^15, r=8, p=3`) with fixed KDF parameters; the hash file is mode `0600`. The installer generates a one-time random password. The administrator can change the login/password in Settings, or reset them locally as root with `sudo /opt/valmac-dashboard/reset-admin.sh`.

Authenticated write endpoints include:

- `POST /api/auth/credentials`
- `POST /api/auth/logout`
- `POST /api/settings`
- `POST /api/test-monitor`
- `POST /api/monitor-line`
- `POST /api/logo`

VALMAC's API is intended for its own frontend and local admin interaction, not as a general remote management API. It does not expose a Docker socket or arbitrary command execution.


Protected POST routes require a valid same-origin request, administrator session and CSRF token before the request body is read. After parsing the bounded body, the server revalidates the session while holding the same inter-process authorization lock used by login, logout, session revocation, credential changes and local recovery. This prevents a request whose session was revoked during upload from performing a later mutation. The lock wait is limited to five seconds and fails closed. The server rejects duplicate `Content-Length` or `Content-Type` headers and any `Transfer-Encoding`; chunked requests are not supported.

The session database is SQLite in DATA. Session token values are random, opaque and stored only as SHA-256 hashes. The local authorization transition lock is `DATA/auth-transition.lock`, a regular single-link file with mode `0600`. The service fails closed if database or lock paths are linked or have unsafe permissions.
