#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
VERSION=$(cat "$ROOT/VERSION")
OUT_DIR="$ROOT/dist"
OUT_FILE="$OUT_DIR/sentinel-light-$VERSION.zip"

cd "$ROOT"
python3 -m unittest discover -s tests -v
python3 -m py_compile app/server.py app/admin_auth.py app/auth_lock.py app/session_store.py tools/manage_admin.py tools/package_release.py
node --check app/app.js
node --check app/i18n.js
sh -n install.sh update.sh uninstall.sh reset-admin.sh package.sh
python3 tools/package_release.py --root "$ROOT" --output "$OUT_FILE"
