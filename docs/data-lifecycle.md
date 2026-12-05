# DATA lifecycle

VALMAC separates application code from each installation's state.

## Paths

- Application code: `/opt/valmac-dashboard`
- Persistent DATA: `/var/lib/valmac-dashboard`
- Administrator credential hash: `/var/lib/valmac-dashboard/admin-auth.json` (salted scrypt hash; mode `0600`)
- systemd unit: `/etc/systemd/system/valmac-dashboard.service`

DATA contains `config.json` (monitor definitions, interval, Uptime Kuma mapping and API tokens), `admin-auth.json` (administrator username plus salted scrypt (`N=2^15, r=8, p=3`) password hash), `sentinel.db` (hashed session tokens and session metadata), and optional `custom-logo.png`, `custom-logo.jpg` or `custom-logo.webp`. The password and raw session tokens are never written to DATA. Keep DATA backups private because they contain API tokens and authentication/session metadata. After restoring an older backup, review active sessions and revoke any that should no longer remain valid.

## Install

`sudo ./install.sh` creates DATA only if no existing DATA config is present. The example config starts with an empty monitor list and neutral default logo. The installer does not create monitor definitions for the developer's machine.

## Update

`sudo ./update.sh` updates code and the systemd unit. Existing DATA files are not overwritten. If upgrading from the first 0.1.x prototype and the DATA config does not exist, the updater imports `/opt/valmac-dashboard/config.json`. It also migrates the former bundled logo to DATA if no custom logo already exists. On the first update from a release that stored a plaintext password under `/etc/valmac-dashboard/admin-password`, the password is migrated to a salted scrypt hash in DATA and the old file is removed.

## Uninstall

`sudo ./uninstall.sh` stops and removes the VALMAC service and app files, then asks whether DATA should be removed. The default is to keep DATA. When kept, it is changed to root-only filesystem permissions. Reinstalling VALMAC restores ownership to the dedicated service account and preserves the administrator account unless DATA is deleted. Use `sudo /opt/valmac-dashboard/reset-admin.sh` to replace lost administrator credentials.

No Docker containers, images, volumes, or unrelated system packages are removed by these scripts.


## Service account ownership

The installer refuses to adopt an existing `valmacdash` account. When it creates the account, it stores a root-owned marker containing the assigned UID/GID under `/etc/valmac-dashboard/`. The uninstaller removes the account only when the marker is valid, the account identity still matches, and no process is using it. Existing or repurposed accounts are left untouched.
