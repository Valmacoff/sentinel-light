#!/bin/sh
set -eu

APP_SOURCE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
APP_DEST=/opt/valmac-dashboard
STATE_DIR=/var/lib/valmac-dashboard
CONFIG_FILE=$STATE_DIR/config.json
LEGACY_CONFIG=$APP_DEST/config.json
LEGACY_LOGO=$APP_DEST/assets/valmac-logo.jpg
PASSWORD_DIR=/etc/valmac-dashboard
PASSWORD_FILE=$PASSWORD_DIR/admin-password
ADMIN_AUTH_FILE=$STATE_DIR/admin-auth.json
SESSION_DB_FILE=$STATE_DIR/sentinel.db
AUTH_LOCK_FILE=$STATE_DIR/auth-transition.lock
SERVICE=valmac-dashboard.service
SERVICE_FILE=/etc/systemd/system/$SERVICE

if [ "$(id -u)" -ne 0 ]; then
  echo "Нужны права root. Запусти: sudo ./update.sh" >&2
  exit 1
fi

if [ ! -f "$APP_DEST/server.py" ] || ! systemctl cat "$SERVICE" >/dev/null 2>&1; then
  echo "VALMAC Sentinel Light не найдена в $APP_DEST. Для первой установки используйте install.sh." >&2
  exit 1
fi

if [ ! -d "$APP_DEST" ]; then
  echo "Каталог приложения отсутствует или имеет неверный тип. Обновление остановлено." >&2
  exit 1
fi
for application_directory in "$APP_DEST" "$APP_DEST/assets" "$APP_DEST/tools"; do
  if [ -d "$application_directory" ]; then
    DIRECTORY_META=$(stat -c '%u:%g:%a' "$application_directory" 2>/dev/null || true)
    if [ "$DIRECTORY_META" != "0:0:755" ]; then
      echo "Каталог приложения имеет неожиданные права или владельца: $application_directory. Обновление остановлено." >&2
      exit 1
    fi
  fi
done
UNSAFE_APP_ENTRY=$(find "$APP_DEST" -xdev \( -type l -o \( -type f ! -links 1 \) \) -print -quit)
if [ -n "$UNSAFE_APP_ENTRY" ]; then
  echo "В каталоге приложения найден symlink или hardlink: $UNSAFE_APP_ENTRY. Обновление остановлено." >&2
  exit 1
fi
if [ ! -f "$SERVICE_FILE" ] || [ "$(stat -c '%u:%g:%a:%h' "$SERVICE_FILE" 2>/dev/null || true)" != "0:0:644:1" ]; then
  echo "Systemd unit должен быть обычным root-owned файлом с правами 0644. Обновление остановлено." >&2
  exit 1
fi
UNIT_FRAGMENT=$(systemctl show -p FragmentPath --value "$SERVICE" 2>/dev/null || true)
UNIT_DROP_INS=$(systemctl show -p DropInPaths --value "$SERVICE" 2>/dev/null || true)
if [ "$UNIT_FRAGMENT" != "$SERVICE_FILE" ] || [ -n "$UNIT_DROP_INS" ]; then
  echo "Systemd использует другой unit или drop-in override. Обновление остановлено, чтобы не перезаписывать неизвестную конфигурацию службы." >&2
  exit 1
fi
if [ "$(grep -c '^ExecStart=' "$SERVICE_FILE" 2>/dev/null || true)" != "1" ] \
  || ! grep -Fx 'ExecStart=/usr/bin/python3 /opt/valmac-dashboard/server.py' "$SERVICE_FILE" >/dev/null 2>&1 \
  || ! grep -Fx 'User=valmacdash' "$SERVICE_FILE" >/dev/null 2>&1 \
  || ! grep -Fx 'Group=valmacdash' "$SERVICE_FILE" >/dev/null 2>&1 \
  || ! grep -Fx 'WorkingDirectory=/opt/valmac-dashboard' "$SERVICE_FILE" >/dev/null 2>&1; then
  echo "Systemd unit не соответствует ожидаемой конфигурации Sentinel. Обновление остановлено." >&2
  exit 1
fi

if [ ! -f "$APP_SOURCE/app/config.example.json" ] || [ ! -f "$APP_SOURCE/app/i18n.js" ] || [ ! -f "$APP_SOURCE/app/server.py" ] || [ ! -f "$APP_SOURCE/app/admin_auth.py" ] || [ ! -f "$APP_SOURCE/app/auth_lock.py" ] || [ ! -f "$APP_SOURCE/app/session_store.py" ] || [ ! -f "$APP_SOURCE/tools/manage_admin.py" ] || [ ! -f "$APP_SOURCE/reset-admin.sh" ]; then
  echo "Архив неполный: отсутствуют файлы приложения." >&2
  exit 1
fi

if ! id valmacdash >/dev/null 2>&1; then
  echo "Не найдена системная учётная запись valmacdash. Обновление остановлено; автоматически создавать или подменять учётную запись небезопасно." >&2
  exit 1
fi
ACCOUNT_MARKER=$PASSWORD_DIR/service-account-created-by-sentinel
if [ ! -f "$ACCOUNT_MARKER" ] || [ -L "$ACCOUNT_MARKER" ]; then
  echo "Нет безопасного маркера владения учётной записью valmacdash. Обновление остановлено." >&2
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
  echo "Учётная запись valmacdash или её root-only маркер изменены. Обновление остановлено." >&2
  exit 1
fi
if [ -d "$PASSWORD_DIR" ]; then
  PASSWORD_DIR_META=$(stat -c '%u:%g:%a' "$PASSWORD_DIR" 2>/dev/null || true)
  if [ "$PASSWORD_DIR_META" != "0:$CURRENT_GID:750" ]; then
    echo "Каталог авторизации должен принадлежать root:valmacdash и иметь права 0750. Обновление остановлено." >&2
    exit 1
  fi
  UNSAFE_PASSWORD_ENTRY=$(find "$PASSWORD_DIR" -xdev \( -type l -o \( -type f ! -links 1 \) \) -print -quit)
  UNKNOWN_PASSWORD_ENTRY=$(find "$PASSWORD_DIR" -mindepth 1 ! -name service-account-created-by-sentinel ! -name admin-password -print -quit)
  if [ -n "$UNSAFE_PASSWORD_ENTRY" ] || [ -n "$UNKNOWN_PASSWORD_ENTRY" ]; then
    echo "В каталоге авторизации найден symlink, hardlink или неизвестный файл. Обновление остановлено без изменения данных." >&2
    exit 1
  fi
  if [ -e "$PASSWORD_FILE" ]; then
    PASSWORD_FILE_META=$(stat -c '%u:%a:%h' "$PASSWORD_FILE" 2>/dev/null || true)
    if [ ! -f "$PASSWORD_FILE" ] || { [ "$PASSWORD_FILE_META" != "0:600:1" ] && [ "$PASSWORD_FILE_META" != "0:640:1" ]; }; then
      echo "Старый файл пароля имеет неожиданный тип, владельца или права. Обновление остановлено." >&2
      exit 1
    fi
  fi
fi
for protected_path in "$APP_DEST" "$APP_DEST/assets" "$APP_DEST/tools" "$STATE_DIR" "$PASSWORD_DIR" "$SERVICE_FILE"; do
  if [ -L "$protected_path" ]; then
    echo "Обнаружена символическая ссылка на системном пути: $protected_path. Обновление остановлено." >&2
    exit 1
  fi
done
if ! command -v mountpoint >/dev/null 2>&1; then
  echo "Не удалось проверить точки монтирования (нет mountpoint). Обновление остановлено." >&2
  exit 1
fi
for guarded_path in "$APP_DEST" "$APP_DEST/assets" "$APP_DEST/tools" "$PASSWORD_DIR"; do
  if [ -d "$guarded_path" ] && mountpoint -q "$guarded_path"; then
    echo "Обнаружена точка монтирования на системном пути: $guarded_path. Обновление остановлено." >&2
    exit 1
  fi
done
for protected_file in "$ACCOUNT_MARKER" "$CONFIG_FILE" "$PASSWORD_FILE" "$ADMIN_AUTH_FILE" "$STATE_DIR/custom-logo.png" "$STATE_DIR/custom-logo.jpg" "$STATE_DIR/custom-logo.webp" "$LEGACY_CONFIG" "$LEGACY_LOGO"; do
  if [ -L "$protected_file" ]; then
    echo "Обнаружена символическая ссылка на файле данных: $protected_file. Обновление остановлено." >&2
    exit 1
  fi
done
if [ -e "$STATE_DIR" ]; then
  if [ ! -d "$STATE_DIR" ]; then
    echo "DATA существует, но не является каталогом. Обновление остановлено." >&2
    exit 1
  fi
  STATE_META=$(stat -c '%u:%a' "$STATE_DIR" 2>/dev/null || true)
  if [ "$STATE_META" != "$CURRENT_UID:750" ]; then
    echo "DATA должна принадлежать valmacdash и иметь права 0750. Обновление остановлено без изменения прав." >&2
    exit 1
  fi
  if ! command -v mountpoint >/dev/null 2>&1; then
    echo "Не удалось проверить точки монтирования DATA (нет mountpoint). Обновление остановлено." >&2
    exit 1
  fi
  MOUNTED_DATA_PATH=$(find "$STATE_DIR" -xdev -type d -exec mountpoint -q {} \; -print -quit)
  if [ -n "$MOUNTED_DATA_PATH" ]; then
    echo "Внутри DATA обнаружена точка монтирования: $MOUNTED_DATA_PATH. Обновление остановлено без изменения данных." >&2
    exit 1
  fi
  UNSAFE_DATA_ENTRY=$(find "$STATE_DIR" -xdev \( -type l -o \( -type f ! -links 1 \) \) -print -quit)
  if [ -n "$UNSAFE_DATA_ENTRY" ]; then
    echo "В DATA найден symlink или hardlink: $UNSAFE_DATA_ENTRY. Обновление остановлено." >&2
    exit 1
  fi
  # Do not silently chown/chmod credential or database files during update.
  for private_file in "$CONFIG_FILE" "$ADMIN_AUTH_FILE" "$SESSION_DB_FILE" "$SESSION_DB_FILE-wal" "$SESSION_DB_FILE-shm" "$AUTH_LOCK_FILE"; do
    if [ -e "$private_file" ]; then
      PRIVATE_META=$(stat -c '%u:%g:%a:%h' "$private_file" 2>/dev/null || true)
      if [ ! -f "$private_file" ] || [ "$PRIVATE_META" != "$CURRENT_UID:$CURRENT_GID:600:1" ]; then
        echo "Защищённый файл DATA имеет неожиданный тип, владельца или права: $private_file. Обновление остановлено." >&2
        exit 1
      fi
    fi
  done
  for logo_path in "$STATE_DIR/custom-logo.png" "$STATE_DIR/custom-logo.jpg" "$STATE_DIR/custom-logo.webp"; do
    if [ -e "$logo_path" ]; then
      LOGO_META=$(stat -c '%u:%g:%a:%h' "$logo_path" 2>/dev/null || true)
      if [ ! -f "$logo_path" ] || [ "$LOGO_META" != "$CURRENT_UID:$CURRENT_GID:640:1" ]; then
        echo "Файл пользовательского логотипа имеет неожиданный тип, владельца или права: $logo_path. Обновление остановлено." >&2
        exit 1
      fi
    fi
  done
else
  install -d -o valmacdash -g valmacdash -m 0750 "$STATE_DIR"
fi

# Move legacy per-install config into DATA once. Never replace an existing DATA config.
if [ ! -s "$CONFIG_FILE" ]; then
  if [ -s "$LEGACY_CONFIG" ]; then
    install -o valmacdash -g valmacdash -m 0600 "$LEGACY_CONFIG" "$CONFIG_FILE"
    rm -f "$LEGACY_CONFIG"
  else
    install -o valmacdash -g valmacdash -m 0600 "$APP_SOURCE/app/config.example.json" "$CONFIG_FILE"
  fi
fi
if [ ! -f "$CONFIG_FILE" ]; then
  echo "config.json не был создан или перенесён. Обновление остановлено." >&2
  exit 1
fi

# Migrate the previous release's bundled personal logo to persistent DATA.
if [ ! -e "$STATE_DIR/custom-logo.jpg" ] && [ ! -e "$STATE_DIR/custom-logo.png" ] && [ ! -e "$STATE_DIR/custom-logo.webp" ] && [ -f "$LEGACY_LOGO" ]; then
  install -o valmacdash -g valmacdash -m 0640 "$LEGACY_LOGO" "$STATE_DIR/custom-logo.jpg"
  rm -f "$LEGACY_LOGO"
fi

if [ -e "$PASSWORD_DIR" ]; then
  PASSWORD_DIR_META=$(stat -c '%u:%g:%a' "$PASSWORD_DIR" 2>/dev/null || true)
  if [ "$PASSWORD_DIR_META" != "0:$CURRENT_GID:750" ]; then
    echo "Каталог авторизации должен принадлежать root:valmacdash и иметь права 0750. Обновление остановлено." >&2
    exit 1
  fi
else
  install -d -o root -g valmacdash -m 0750 "$PASSWORD_DIR"
fi
# Import legacy credentials once; preserve the existing account on later updates.
python3 "$APP_SOURCE/tools/manage_admin.py" migrate \
  --auth-file "$ADMIN_AUTH_FILE" \
  --legacy-password-file "$PASSWORD_FILE" \
  --username admin \
  --owner valmacdash \
  --keep-legacy

# Replace only application code. User config, API tokens, status mappings and logos stay in DATA.
install -d -o root -g root -m 0755 "$APP_DEST" "$APP_DEST/assets" "$APP_DEST/tools"
install -o root -g root -m 0644 "$APP_SOURCE/app/admin_auth.py" "$APP_DEST/admin_auth.py"
install -o root -g root -m 0644 "$APP_SOURCE/app/auth_lock.py" "$APP_DEST/auth_lock.py"
install -o root -g root -m 0644 "$APP_SOURCE/app/session_store.py" "$APP_DEST/session_store.py"
install -o root -g root -m 0644 "$APP_SOURCE/tools/manage_admin.py" "$APP_DEST/tools/manage_admin.py"
install -o root -g root -m 0755 "$APP_SOURCE/reset-admin.sh" "$APP_DEST/reset-admin.sh"
install -o root -g root -m 0644 "$APP_SOURCE/app/server.py" "$APP_DEST/server.py"
install -o root -g root -m 0644 "$APP_SOURCE/app/index.html" "$APP_DEST/index.html"
install -o root -g root -m 0644 "$APP_SOURCE/app/app.js" "$APP_DEST/app.js"
install -o root -g root -m 0644 "$APP_SOURCE/app/i18n.js" "$APP_DEST/i18n.js"
install -o root -g root -m 0644 "$APP_SOURCE/app/styles.css" "$APP_DEST/styles.css"
install -o root -g root -m 0644 "$APP_SOURCE/app/assets/default-logo.svg" "$APP_DEST/assets/default-logo.svg"
chmod 0755 "$APP_DEST/server.py"
install -o root -g root -m 0644 "$APP_SOURCE/valmac-dashboard.service" "/etc/systemd/system/$SERVICE"

systemctl daemon-reload
systemctl restart "$SERVICE"
sleep 1
if ! systemctl is-active --quiet "$SERVICE"; then
  echo "Служба не запустилась. Последние логи:" >&2
  journalctl -u "$SERVICE" -n 50 --no-pager || true
  exit 1
fi

if command -v ss >/dev/null 2>&1 && ! ss -H -ltn 2>/dev/null | grep -Eq '(:|\])8088[[:space:]]'; then
  echo "Служба активна, но порт 8088 не слушается. Проверь журнал службы." >&2
  journalctl -u "$SERVICE" -n 40 --no-pager || true
  exit 1
fi

# The new process is running with the hashed credential file. Remove the old
# plaintext credential only after the new service has passed its startup checks.
if [ -e "$PASSWORD_FILE" ]; then
  LEGACY_PASSWORD_META=$(stat -c '%u:%h' "$PASSWORD_FILE" 2>/dev/null || true)
  if [ -f "$PASSWORD_FILE" ] && [ ! -L "$PASSWORD_FILE" ] && [ "$LEGACY_PASSWORD_META" = "0:1" ]; then
    chmod 0600 "$PASSWORD_FILE"
    rm -f "$PASSWORD_FILE"
  else
    echo "Старый файл пароля имеет неожиданный тип или hardlink. Он не удалён; проверь $PASSWORD_FILE." >&2
  fi
fi
echo "VALMAC Sentinel Light обновлена. Номер версии задаётся приложением."
echo "DATA сохранена: $STATE_DIR"
journalctl -u "$SERVICE" -n 10 --no-pager | grep -E 'Detected host|listening on http' || true
echo "Обнови браузер сочетанием Ctrl+F5."
