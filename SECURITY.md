# Security Policy

## Supported version

Security fixes are applied to the latest release. Older prototypes may not receive fixes.

## Reporting a vulnerability

Please do not publish secrets, API tokens, private monitor URLs, or working exploit details in public issues. Report a suspected vulnerability privately to the repository maintainer using GitHub's private vulnerability reporting feature when available.

Include the affected release, deployment environment, impact, and a minimal reproduction that does not expose real credentials or other people's devices.

## Deployment guidance

- The built-in web server uses plain HTTP only. Never enter the admin password over an untrusted network. For remote/untrusted access, use a TLS reverse proxy, close direct access to port 8088, bind VALMAC to `127.0.0.1`, and set `cookie_secure: true` in the persistent config.
- `GET /api/overview`, `GET /api/hardware`, and `GET /api/settings` require an authenticated administrator session. Only minimal health and authentication-status endpoints are available before sign-in.
- Administrator sessions are stored in `DATA/sentinel.db`; only token hashes are persisted. The database and SQLite sidecar files are restricted to mode `0600`. Normal and remembered sessions have both idle and absolute expirations, and can be individually revoked from the Settings interface. A local credential reset also revokes all persistent sessions.
- The backend checks the `Host` header against loopback, the detected local address, and explicitly configured `allowed_hosts`. The machine's short hostname is not automatically trusted. Do not populate `allowed_hosts` with untrusted names.
- Local monitor and Uptime Kuma requests bypass environment proxy variables and do not follow redirects. Monitor checks are limited to explicit local-use address ranges; public, documentation, link-local, multicast, reserved and DNS targets are rejected. Persisted monitor definitions are revalidated before use. JSON responses with duplicate object keys or non-standard numeric constants are rejected.
- The HTTP request worker pool, monitor check pool, hardware-inventory endpoint, active sessions, and password hashing concurrency are bounded to reduce resource-exhaustion risk.
- The release builder uses a fixed file allow-list and rejects symlinks and hardlinks at packaged source paths. Install/update/uninstall scripts fail closed on linked DATA, unexpected account markers, unsafe ownership, or unknown application files.
- Do not expose the dashboard or Uptime Kuma to the public internet without a separately reviewed authentication and network-access layer.
- Keep `/var/lib/valmac-dashboard` and `/etc/valmac-dashboard` restricted to root and the service account. DATA includes API tokens and the salted administrator-password verifier; the auth file is mode `0600`.
- Use limited-scope API tokens for JSON API monitors. Tokens are stored in the local configuration file and are not encrypted at rest by the application.
- Use trusted HTTPS origins for service icons.
- Use a unique password of at least 12 characters. Passwords are stored with scrypt (`N=2^15, r=8, p=3`) and a random salt; concurrent hashing is bounded and excess attempts fail fast; lost credentials must be reset locally with `sudo /opt/valmac-dashboard/reset-admin.sh`.
- Keep the system and `python3-psutil` updated.


### Authorization transition serialization

Login/session creation, password changes, and local password recovery share a private inter-process lock in DATA. This prevents a login checked against the old credential record from creating a valid session after a password reset has revoked prior sessions. The lock file must be a regular single-link file with mode 0600 and the service account as owner.

### Request and authorization handling

Protected POST routes authenticate and validate CSRF before reading request bodies, then revalidate the session under the inter-process authorization lock immediately before mutation. The lock is also used by login, logout, session revocation, password changes and local password recovery. A lock wait timeout fails closed.

The built-in HTTP server accepts one `Host`, `Origin`, `Cookie`, `X-CSRF-Token`, `Content-Length`, and `Content-Type` header where applicable, and rejects duplicate or ambiguous values. `Transfer-Encoding` and chunked request bodies are not supported. Session IDs, CSRF headers, and request cookies are not logged.
