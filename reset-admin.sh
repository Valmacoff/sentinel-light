#!/bin/sh
set -eu

APP_DIR=/opt/valmac-dashboard
STATE_DIR=/var/lib/valmac-dashboard
AUTH_FILE=$STATE_DIR/admin-auth.json
SESSION_DB=$STATE_DIR/sentinel.db
PASSWORD_DIR=/etc/valmac-dashboard
LEGACY_PASSWORD_FILE=$PASSWORD_DIR/admin-password
ACCOUNT_MARKER=$PASSWORD_DIR/service-account-created-by-sentinel
SERVICE=valmac-dashboard.service

if [ "$(id -u)" -ne 0 ]; then
  echo "Нужны права root. Запусти: sudo /opt/valmac-dashboard/reset-admin.sh" >&2
  exit 1
fi
if [ -L "$APP_DIR" ] || [ -L "$STATE_DIR" ] || [ -L "$PASSWORD_DIR" ] || [ -L "/etc/systemd/system/$SERVICE" ] || [ -L "$AUTH_FILE" ] || [ -L "$SESSION_DB" ] || [ -L "$SESSION_DB-wal" ] || [ -L "$SESSION_DB-shm" ] || [ -L "$LEGACY_PASSWORD_FILE" ] || [ -L "$ACCOUNT_MARKER" ] || [ -L "$APP_DIR/tools" ] || [ -L "$APP_DIR/tools/manage_admin.py" ]; then
  echo "Обнаружена символическая ссылка на защищённом пути. Сброс остановлен." >&2
  exit 1
fi
if [ ! -f "$APP_DIR/tools/manage_admin.py" ] || ! id valmacdash >/dev/null 2>&1 || ! systemctl cat "$SERVICE" >/dev/null 2>&1; then
  echo "Не найдены компоненты Sentinel Light или системная учётная запись." >&2
  exit 1
fi
APP_META=$(stat -c '%u:%g:%a' "$APP_DIR" 2>/dev/null || true)
TOOLS_META=$(stat -c '%u:%g:%a' "$APP_DIR/tools" 2>/dev/null || true)
MANAGER_META=$(stat -c '%u:%g:%a:%h' "$APP_DIR/tools/manage_admin.py" 2>/dev/null || true)
STATE_META=$(stat -c '%u:%g:%a' "$STATE_DIR" 2>/dev/null || true)
PASSWORD_DIR_META=$(stat -c '%u:%g:%a' "$PASSWORD_DIR" 2>/dev/null || true)
SERVICE_FILE=/etc/systemd/system/$SERVICE
SERVICE_META=$(stat -c '%u:%g:%a:%h' "$SERVICE_FILE" 2>/dev/null || true)
UNIT_FRAGMENT=$(systemctl show -p FragmentPath --value "$SERVICE" 2>/dev/null || true)
UNIT_DROP_INS=$(systemctl show -p DropInPaths --value "$SERVICE" 2>/dev/null || true)
if [ "$APP_META" != "0:0:755" ] || [ "$TOOLS_META" != "0:0:755" ] \
  || [ "$MANAGER_META" != "0:0:644:1" ] || [ "$STATE_META" != "$CURRENT_UID:$CURRENT_GID:750" ] \
  || [ "$PASSWORD_DIR_META" != "0:$CURRENT_GID:750" ] || [ "$SERVICE_META" != "0:0:644:1" ] \
  || [ "$UNIT_FRAGMENT" != "$SERVICE_FILE" ] || [ -n "$UNIT_DROP_INS" ] \
  || [ "$(grep -c '^ExecStart=' "$SERVICE_FILE" 2>/dev/null || true)" != "1" ] \
  || ! grep -Fx 'ExecStart=/usr/bin/python3 /opt/valmac-dashboard/server.py' "$SERVICE_FILE" >/dev/null 2>&1 \
  || ! grep -Fx 'User=valmacdash' "$SERVICE_FILE" >/dev/null 2>&1 \
  || ! grep -Fx 'Group=valmacdash' "$SERVICE_FILE" >/dev/null 2>&1 \
  || ! grep -Fx 'WorkingDirectory=/opt/valmac-dashboard' "$SERVICE_FILE" >/dev/null 2>&1; then
  echo "Не удалось подтвердить целостность файлов и службы Sentinel. Сброс остановлен." >&2
  exit 1
fi
if ! command -v mountpoint >/dev/null 2>&1; then
  echo "Не удалось проверить точки монтирования. Сброс остановлен." >&2
  exit 1
fi
for guarded_path in "$APP_DIR" "$APP_DIR/tools" "$STATE_DIR" "$PASSWORD_DIR"; do
  if [ -d "$guarded_path" ] && mountpoint -q "$guarded_path"; then
    echo "Обнаружена точка монтирования на защищённом пути: $guarded_path. Сброс остановлен." >&2
    exit 1
  fi
done
MOUNTED_DATA_PATH=$(find "$STATE_DIR" -xdev -type d -exec mountpoint -q {} \; -print -quit)
if [ -n "$MOUNTED_DATA_PATH" ]; then
  echo "Внутри DATA обнаружена точка монтирования: $MOUNTED_DATA_PATH. Сброс остановлен." >&2
  exit 1
fi
MARKER_META=$(stat -c '%u:%g:%a:%h' "$ACCOUNT_MARKER" 2>/dev/null || true)
MARKER_VALUE=$(cat "$ACCOUNT_MARKER" 2>/dev/null || true)
CURRENT_UID=$(id -u valmacdash)
CURRENT_GID=$(id -g valmacdash)
ACCOUNT_RECORD=$(getent passwd valmacdash || true)
ACCOUNT_HOME=$(printf '%s\n' "$ACCOUNT_RECORD" | awk -F: 'NR == 1 {print $6}')
ACCOUNT_SHELL=$(printf '%s\n' "$ACCOUNT_RECORD" | awk -F: 'NR == 1 {print $7}')
if [ "$MARKER_META" != "0:0:600:1" ] || [ "$MARKER_VALUE" != "$CURRENT_UID:$CURRENT_GID" ] || [ "$ACCOUNT_HOME" != "/nonexistent" ] || [ "$ACCOUNT_SHELL" != "/usr/sbin/nologin" ]; then
  echo "Не удалось подтвердить, что valmacdash является системной учётной записью Sentinel. Сброс остановлен." >&2
  exit 1
fi

/usr/bin/python3 "$APP_DIR/tools/manage_admin.py" reset \
  --auth-file "$AUTH_FILE" \
  --legacy-password-file "$LEGACY_PASSWORD_FILE" \
  --session-db "$SESSION_DB" \
  --owner valmacdash
systemctl restart "$SERVICE"
if ! systemctl is-active --quiet "$SERVICE"; then
  echo "Учётные данные сохранены, но служба не запустилась. Проверь: sudo journalctl -u $SERVICE -n 50" >&2
  exit 1
fi
echo "Пароль и логин обновлены. Старые браузерные сессии завершены."
