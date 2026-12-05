#!/bin/sh
set -eu

APP_SOURCE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
APP_DEST=/opt/valmac-dashboard
STATE_DIR=/var/lib/valmac-dashboard
CONFIG_FILE=$STATE_DIR/config.json
PASSWORD_DIR=/etc/valmac-dashboard
PASSWORD_FILE=$PASSWORD_DIR/admin-password
ADMIN_AUTH_FILE=$STATE_DIR/admin-auth.json
SERVICE_FILE=/etc/systemd/system/valmac-dashboard.service

if [ "$(id -u)" -ne 0 ]; then
  echo "Нужны права root. Запусти: sudo ./install.sh" >&2
  exit 1
fi

for command_name in apt-get systemctl install python3; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "Не найдена обязательная команда: $command_name" >&2
    exit 1
  fi
done

if [ -L "$SERVICE_FILE" ]; then
  echo "Systemd unit является символической ссылкой. Установка остановлена." >&2
  exit 1
fi
if systemctl cat valmac-dashboard.service >/dev/null 2>&1; then
  echo "VALMAC Sentinel Light уже установлена. Для неё используйте sudo ./update.sh" >&2
  exit 1
fi
if [ -e "$APP_DEST" ]; then
  echo "Каталог $APP_DEST уже существует, но служба Sentinel не зарегистрирована. Установку остановил, чтобы не перезаписывать неизвестные файлы. Проверь каталог вручную." >&2
  exit 1
fi

if command -v ss >/dev/null 2>&1 && ss -H -ltn 2>/dev/null | grep -Eq ':[0-9]+[[:space:]]'; then
  if ss -H -ltn 2>/dev/null | grep -Eq '(:|\])8088[[:space:]]'; then
    echo "Порт 8088 уже занят. Установку остановил, чтобы не перезаписывать чужой сервис." >&2
    exit 1
  fi
fi

if [ ! -f "$APP_SOURCE/app/config.example.json" ] || [ ! -f "$APP_SOURCE/app/i18n.js" ] || [ ! -f "$APP_SOURCE/app/server.py" ] || [ ! -f "$APP_SOURCE/app/admin_auth.py" ] || [ ! -f "$APP_SOURCE/app/auth_lock.py" ] || [ ! -f "$APP_SOURCE/app/session_store.py" ] || [ ! -f "$APP_SOURCE/tools/manage_admin.py" ] || [ ! -f "$APP_SOURCE/reset-admin.sh" ]; then
  echo "Не найдены файлы приложения. Распакуй полный архив VALMAC Sentinel Light." >&2
  exit 1
fi

if id valmacdash >/dev/null 2>&1; then
  echo "Системный пользователь valmacdash уже существует, но служба VALMAC не установлена.
Установку остановил, чтобы не использовать чужую учётную запись." >&2
  exit 1
fi

printf 'Имя администратора [admin]: '
if ! IFS= read -r ADMIN_USERNAME; then ADMIN_USERNAME=; fi
ADMIN_USERNAME=${ADMIN_USERNAME:-admin}
if ! python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from admin_auth import normalize_username; normalize_username(sys.argv[2])' "$APP_SOURCE/app" "$ADMIN_USERNAME"; then
  echo "Недопустимое имя администратора. Установка остановлена." >&2
  exit 1
fi

for protected_path in "$APP_DEST" "$APP_DEST/assets" "$APP_DEST/tools" "$STATE_DIR" "$PASSWORD_DIR"; do
  if [ -L "$protected_path" ]; then
    echo "Обнаружена символическая ссылка на системном пути: $protected_path. Установку остановил." >&2
    exit 1
  fi
done
if ! command -v mountpoint >/dev/null 2>&1; then
  echo "Не удалось проверить точки монтирования (нет mountpoint). Установка остановлена." >&2
  exit 1
fi
for guarded_path in "$APP_DEST" "$APP_DEST/assets" "$APP_DEST/tools" "$PASSWORD_DIR"; do
  if [ -d "$guarded_path" ] && mountpoint -q "$guarded_path"; then
    echo "Обнаружена точка монтирования на системном пути: $guarded_path. Установка остановлена." >&2
    exit 1
  fi
done
if [ -e "$PASSWORD_DIR/service-account-created-by-sentinel" ]; then
  echo "Найден старый маркер учётной записи Sentinel без установленной службы. Установку остановил, чтобы не перезаписывать его." >&2
  exit 1
fi
if [ -d "$PASSWORD_DIR" ]; then
  UNSAFE_PASSWORD_ENTRY=$(find "$PASSWORD_DIR" -xdev \( -type l -o \( -type f ! -links 1 \) \) -print -quit)
  if [ -n "$UNSAFE_PASSWORD_ENTRY" ]; then
    echo "В каталоге авторизации найден symlink или hardlink: $UNSAFE_PASSWORD_ENTRY. Установка остановлена." >&2
    exit 1
  fi
  UNKNOWN_PASSWORD_ENTRY=$(find "$PASSWORD_DIR" -mindepth 1 ! -name admin-password -print -quit)
  if [ -n "$UNKNOWN_PASSWORD_ENTRY" ]; then
    echo "В каталоге авторизации найден неизвестный файл: $UNKNOWN_PASSWORD_ENTRY. Установка остановлена, чтобы не менять чужие данные." >&2
    exit 1
  fi
  if [ -e "$PASSWORD_DIR/admin-password" ]; then
    PASSWORD_META=$(stat -c '%u:%a:%h' "$PASSWORD_DIR/admin-password" 2>/dev/null || true)
    if [ ! -f "$PASSWORD_DIR/admin-password" ] || [ "$PASSWORD_META" != "0:600:1" ] && [ "$PASSWORD_META" != "0:640:1" ]; then
      echo "Старый пароль администратора имеет неожиданный тип, владельца или права. Установка остановлена." >&2
      exit 1
    fi
  fi
fi
for protected_file in "$CONFIG_FILE" "$PASSWORD_FILE" "$ADMIN_AUTH_FILE" "$PASSWORD_DIR/service-account-created-by-sentinel" "$STATE_DIR/custom-logo.png" "$STATE_DIR/custom-logo.jpg" "$STATE_DIR/custom-logo.webp" /opt/valmac-dashboard/config.json /opt/valmac-dashboard/assets/valmac-logo.jpg; do
  if [ -L "$protected_file" ]; then
    echo "Обнаружена символическая ссылка на файле данных: $protected_file. Установку остановил." >&2
    exit 1
  fi
done
if [ -d "$STATE_DIR" ]; then
  if ! command -v mountpoint >/dev/null 2>&1; then
    echo "Не удалось проверить точки монтирования DATA (нет mountpoint). Установка остановлена." >&2
    exit 1
  fi
  MOUNTED_DATA_PATH=$(find "$STATE_DIR" -xdev -type d -exec mountpoint -q {} \; -print -quit)
  if [ -n "$MOUNTED_DATA_PATH" ]; then
    echo "Внутри DATA обнаружена точка монтирования: $MOUNTED_DATA_PATH. Установка остановлена без изменения данных." >&2
    exit 1
  fi
  UNSAFE_DATA_ENTRY=$(find "$STATE_DIR" -xdev \( -type l -o \( -type f ! -links 1 \) \) -print -quit)
  if [ -n "$UNSAFE_DATA_ENTRY" ]; then
    echo "В DATA найдена символическая ссылка или файл с hardlink: $UNSAFE_DATA_ENTRY. Установка остановлена, чтобы не менять файлы за пределами DATA." >&2
    exit 1
  fi
  UNKNOWN_DATA_ENTRY=$(find "$STATE_DIR" -mindepth 1 -maxdepth 1 \
    ! -name config.json ! -name admin-auth.json ! -name sentinel.db \
    ! -name sentinel.db-wal ! -name sentinel.db-shm ! -name sentinel.db-journal \
    ! -name auth-transition.lock ! -name custom-logo.png ! -name custom-logo.jpg \
    ! -name custom-logo.webp -print -quit)
  if [ -n "$UNKNOWN_DATA_ENTRY" ]; then
    echo "В DATA найден неизвестный файл или каталог: $UNKNOWN_DATA_ENTRY. Установка остановлена, чтобы не менять владельца и права посторонних данных." >&2
    exit 1
  fi
  for data_file in "$CONFIG_FILE" "$ADMIN_AUTH_FILE" "$STATE_DIR/sentinel.db" \
    "$STATE_DIR/sentinel.db-wal" "$STATE_DIR/sentinel.db-shm" "$STATE_DIR/sentinel.db-journal" \
    "$STATE_DIR/auth-transition.lock" "$STATE_DIR/custom-logo.png" "$STATE_DIR/custom-logo.jpg" \
    "$STATE_DIR/custom-logo.webp"; do
    if [ -e "$data_file" ] && [ ! -f "$data_file" ]; then
      echo "Ожидаемый файл DATA имеет неожиданный тип: $data_file. Установка остановлена." >&2
      exit 1
    fi
  done
fi

echo "Установка системной зависимости Python…"
apt-get update
apt-get install -y python3-psutil

# Record ownership before using the dedicated account. The marker is root-only
# and is later required before the uninstaller may remove this account.
install -d -o root -g root -m 0700 "$PASSWORD_DIR"
useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin valmacdash
SERVICE_ACCOUNT_UID=$(id -u valmacdash)
SERVICE_ACCOUNT_GID=$(id -g valmacdash)
printf '%s:%s\n' "$SERVICE_ACCOUNT_UID" "$SERVICE_ACCOUNT_GID" > "$PASSWORD_DIR/service-account-created-by-sentinel"
chown root:root "$PASSWORD_DIR/service-account-created-by-sentinel"
chmod 0600 "$PASSWORD_DIR/service-account-created-by-sentinel"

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

install -d -o valmacdash -g valmacdash -m 0750 "$STATE_DIR"
# A previous uninstall may have preserved DATA as root:root. Reassign only
# after rejecting symlinks and hardlinks, so a link cannot redirect chown.
find "$STATE_DIR" -xdev -type d -exec chown valmacdash:valmacdash {} \; -exec chmod 0750 {} \;
find "$STATE_DIR" -xdev -type f -exec chown valmacdash:valmacdash {} \; -exec chmod 0600 {} \;
if [ ! -s "$CONFIG_FILE" ]; then
  if [ -s /opt/valmac-dashboard/config.json ]; then
    install -o valmacdash -g valmacdash -m 0600 /opt/valmac-dashboard/config.json "$CONFIG_FILE"
    rm -f /opt/valmac-dashboard/config.json
  else
    install -o valmacdash -g valmacdash -m 0600 "$APP_SOURCE/app/config.example.json" "$CONFIG_FILE"
  fi
fi
chown valmacdash:valmacdash "$CONFIG_FILE"
chmod 0600 "$CONFIG_FILE"
for logo_path in "$STATE_DIR/custom-logo.png" "$STATE_DIR/custom-logo.jpg" "$STATE_DIR/custom-logo.webp"; do
  if [ -f "$logo_path" ]; then
    chown valmacdash:valmacdash "$logo_path"
    chmod 0640 "$logo_path"
  fi
done

# Preserve the old built-in Valmac logo when installing over a pre-DATA release.
if [ ! -e "$STATE_DIR/custom-logo.jpg" ] && [ ! -e "$STATE_DIR/custom-logo.png" ] && [ ! -e "$STATE_DIR/custom-logo.webp" ] && [ -f /opt/valmac-dashboard/assets/valmac-logo.jpg ]; then
  install -o valmacdash -g valmacdash -m 0640 /opt/valmac-dashboard/assets/valmac-logo.jpg "$STATE_DIR/custom-logo.jpg"
  rm -f /opt/valmac-dashboard/assets/valmac-logo.jpg
fi

install -d -o root -g valmacdash -m 0750 "$PASSWORD_DIR"
# Create a scrypt credential record or migrate the previous plaintext password.
# The hashed record lives in persistent DATA and is owned by the unprivileged service account.
python3 "$APP_SOURCE/tools/manage_admin.py" migrate \
  --auth-file "$ADMIN_AUTH_FILE" \
  --legacy-password-file "$PASSWORD_FILE" \
  --username "$ADMIN_USERNAME" \
  --owner valmacdash

install -o root -g root -m 0644 "$APP_SOURCE/valmac-dashboard.service" "$SERVICE_FILE"
systemctl daemon-reload
systemctl enable --now valmac-dashboard.service
sleep 1
if ! systemctl is-active --quiet valmac-dashboard.service; then
  echo "Служба не запустилась. Последние логи:" >&2
  journalctl -u valmac-dashboard.service -n 40 --no-pager || true
  exit 1
fi

if command -v ss >/dev/null 2>&1 && ! ss -H -ltn 2>/dev/null | grep -Eq '(:|\])8088[[:space:]]'; then
  echo "Служба активна, но порт 8088 пока не виден в LISTEN. Проверь журнал." >&2
  journalctl -u valmac-dashboard.service -n 30 --no-pager || true
  exit 1
fi

echo
echo "VALMAC Sentinel Light установлена."
echo "Открой адрес, показанный в журнале службы:"
journalctl -u valmac-dashboard.service -n 10 --no-pager | grep -E 'Detected host|listening on http' || true
echo "DATA и настройки: $STATE_DIR"
echo "Статус: sudo systemctl status valmac-dashboard --no-pager"
echo "Логи:   sudo journalctl -u valmac-dashboard -n 40 --no-pager"
echo "Установка не изменяет другие приложения, контейнеры, данные или сетевые службы."
