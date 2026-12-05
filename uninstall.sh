#!/bin/sh
set -eu

APP_DEST=/opt/valmac-dashboard
STATE_DIR=/var/lib/valmac-dashboard
PASSWORD_DIR=/etc/valmac-dashboard
SERVICE_FILE=/etc/systemd/system/valmac-dashboard.service
APP_ACCOUNT_MARKER=$APP_DEST/.sentinel-installed
ACCOUNT_MARKER=$PASSWORD_DIR/service-account-created-by-sentinel

if [ "$(id -u)" -ne 0 ]; then
  echo "Нужны права root. Запусти: sudo ./uninstall.sh" >&2
  exit 1
fi

printf 'Удалить DATA вместе с мониторами, API-токенами и логотипом? [y/N]: '
read -r answer || answer=""
case "$answer" in
  y|Y|yes|YES|да|ДА) REMOVE_DATA=1 ;;
  *) REMOVE_DATA=0 ;;
esac

if [ -L "$APP_DEST" ] || [ -L "$STATE_DIR" ] || [ -L "$PASSWORD_DIR" ] || [ -L "$SERVICE_FILE" ] || [ -L "$APP_ACCOUNT_MARKER" ]; then
  echo "DATA, каталог пароля или systemd unit является символической ссылкой. Деинсталлятор остановлен, чтобы не менять чужие данные." >&2
  exit 1
fi
if ! command -v mountpoint >/dev/null 2>&1; then
  echo "Не удалось проверить точки монтирования (нет mountpoint). Деинсталлятор остановлен." >&2
  exit 1
fi
for guarded_path in "$APP_DEST" "$APP_DEST/assets" "$APP_DEST/tools" "$PASSWORD_DIR"; do
  if [ -d "$guarded_path" ] && mountpoint -q "$guarded_path"; then
    echo "Обнаружена точка монтирования на системном пути: $guarded_path. Деинсталлятор остановлен." >&2
    exit 1
  fi
done
if [ -e "$APP_DEST" ] && [ ! -d "$APP_DEST" ]; then
  echo "$APP_DEST существует, но не является каталогом. Деинсталлятор остановлен." >&2
  exit 1
fi
if [ -e "$STATE_DIR" ] && [ ! -d "$STATE_DIR" ]; then
  echo "$STATE_DIR существует, но не является каталогом. Деинсталлятор остановлен." >&2
  exit 1
fi
if [ -e "$PASSWORD_DIR" ] && [ ! -d "$PASSWORD_DIR" ]; then
  echo "$PASSWORD_DIR существует, но не является каталогом. Деинсталлятор остановлен." >&2
  exit 1
fi
if [ -d "$APP_DEST" ]; then
  APP_DIR_META=$(stat -c '%u:%g:%a' "$APP_DEST" 2>/dev/null || true)
  if [ "$APP_DIR_META" != "0:0:755" ]; then
    echo "Каталог приложения должен принадлежать root:root и иметь права 0755. Деинсталлятор остановлен." >&2
    exit 1
  fi
  for app_subdir in "$APP_DEST/assets" "$APP_DEST/tools"; do
    if [ -d "$app_subdir" ]; then
      SUBDIR_META=$(stat -c '%u:%g:%a' "$app_subdir" 2>/dev/null || true)
      if [ "$SUBDIR_META" != "0:0:755" ]; then
        echo "Каталог приложения имеет неожиданные права или владельца: $app_subdir. Деинсталлятор остановлен." >&2
        exit 1
      fi
    fi
  done
  UNSAFE_APP_ENTRY=$(find "$APP_DEST" -xdev \( -type l -o \( -type f ! -links 1 \) \) -print -quit)
  if [ -n "$UNSAFE_APP_ENTRY" ]; then
    echo "В каталоге приложения найден symlink или hardlink: $UNSAFE_APP_ENTRY. Деинсталлятор остановлен до остановки службы." >&2
    exit 1
  fi
fi
if [ -d "$PASSWORD_DIR" ]; then
  PASSWORD_DIR_OWNER_MODE=$(stat -c '%u:%a' "$PASSWORD_DIR" 2>/dev/null || true)
  case "$PASSWORD_DIR_OWNER_MODE" in
    0:700|0:750) ;;
    *) echo "Каталог авторизации должен принадлежать root и иметь права 0700 или 0750. Деинсталлятор остановлен." >&2; exit 1 ;;
  esac
fi
if [ -d "$STATE_DIR" ]; then
  if ! command -v mountpoint >/dev/null 2>&1; then
    echo "Не удалось проверить точки монтирования DATA (нет mountpoint). Деинсталлятор остановлен без изменения системы." >&2
    exit 1
  fi
  MOUNTED_DATA_PATH=$(find "$STATE_DIR" -xdev -type d -exec mountpoint -q {} \; -print -quit)
  if [ -n "$MOUNTED_DATA_PATH" ]; then
    echo "Внутри DATA обнаружена точка монтирования: $MOUNTED_DATA_PATH. Деинсталлятор остановлен, чтобы не затронуть внешний диск или bind-mount." >&2
    exit 1
  fi
fi
if [ -e "$SERVICE_FILE" ]; then
  SERVICE_META=$(stat -c '%u:%g:%a:%h' "$SERVICE_FILE" 2>/dev/null || true)
  if [ "$SERVICE_META" != "0:0:644:1" ] || ! grep -Fx 'ExecStart=/usr/bin/python3 /opt/valmac-dashboard/server.py' "$SERVICE_FILE" >/dev/null 2>&1; then
    echo "Systemd unit не подтверждён как файл VALMAC Sentinel. Деинсталлятор остановлен, чтобы не затронуть чужую службу." >&2
    exit 1
  fi
  UNIT_FRAGMENT=$(systemctl show -p FragmentPath --value valmac-dashboard.service 2>/dev/null || true)
  if [ -n "$UNIT_FRAGMENT" ] && [ "$UNIT_FRAGMENT" != "$SERVICE_FILE" ]; then
    echo "Systemd использует другой unit-файл ($UNIT_FRAGMENT). Деинсталлятор остановлен." >&2
    exit 1
  fi
else
  UNIT_FRAGMENT=$(systemctl show -p FragmentPath --value valmac-dashboard.service 2>/dev/null || true)
  if [ -n "$UNIT_FRAGMENT" ] && [ "$UNIT_FRAGMENT" != "/dev/null" ]; then
    echo "Обнаружен systemd unit с таким именем вне ожидаемого пути ($UNIT_FRAGMENT). Деинсталлятор остановлен." >&2
    exit 1
  fi
  if systemctl is-active --quiet valmac-dashboard.service 2>/dev/null; then
    echo "Служба активна, но её unit-файл отсутствует. Деинсталлятор остановлен." >&2
    exit 1
  fi
fi

# Stop the exact verified unit before removing any executable files.
if [ -e "$SERVICE_FILE" ]; then
  if ! systemctl disable --now valmac-dashboard.service; then
    echo "Не удалось остановить VALMAC Sentinel. Файлы и учётная запись не удалялись." >&2
    exit 1
  fi
fi
if systemctl is-active --quiet valmac-dashboard.service 2>/dev/null; then
  echo "Служба VALMAC всё ещё активна. Деинсталлятор остановлен без удаления файлов." >&2
  exit 1
fi

# Only delete the dedicated account if a root-owned marker proves this
# installer created the exact current UID/GID. Existing/repurposed accounts stay.
REMOVE_SERVICE_ACCOUNT=0
if [ -f "$ACCOUNT_MARKER" ] && [ ! -L "$ACCOUNT_MARKER" ]; then
  MARKER_META=$(stat -c '%u:%g:%a:%h' "$ACCOUNT_MARKER" 2>/dev/null || true)
  MARKER_VALUE=$(cat "$ACCOUNT_MARKER" 2>/dev/null || true)
  if [ "$MARKER_META" = "0:0:600:1" ] && id valmacdash >/dev/null 2>&1; then
    CURRENT_UID=$(id -u valmacdash)
    CURRENT_GID=$(id -g valmacdash)
    ACCOUNT_RECORD=$(getent passwd valmacdash || true)
    ACCOUNT_HOME=$(printf '%s\n' "$ACCOUNT_RECORD" | awk -F: 'NR == 1 {print $6}')
    ACCOUNT_SHELL=$(printf '%s\n' "$ACCOUNT_RECORD" | awk -F: 'NR == 1 {print $7}')
    if [ "$MARKER_VALUE" = "$CURRENT_UID:$CURRENT_GID" ] && [ "$ACCOUNT_HOME" = "/nonexistent" ] && [ "$ACCOUNT_SHELL" = "/usr/sbin/nologin" ]; then
      if ps -eo uid= 2>/dev/null | awk -v uid="$CURRENT_UID" '$1 == uid {found=1} END {exit !found}'; then
        echo "Учётная запись valmacdash всё ещё используется процессом; оставляю её без изменений." >&2
      else
        REMOVE_SERVICE_ACCOUNT=1
      fi
    fi
  fi
fi

if [ -e "$SERVICE_FILE" ]; then
  rm -f "$SERVICE_FILE"
fi
systemctl daemon-reload
systemctl reset-failed valmac-dashboard.service 2>/dev/null || true

# Remove only files installed by Sentinel. Unknown files, legacy config and
# legacy custom logos are preserved rather than recursively deleted.
for app_file in \
  "$APP_DEST/server.py" "$APP_DEST/index.html" "$APP_DEST/app.js" \
  "$APP_DEST/i18n.js" "$APP_DEST/styles.css" "$APP_DEST/admin_auth.py" \
  "$APP_DEST/session_store.py" "$APP_DEST/reset-admin.sh" \
  "$APP_DEST/tools/manage_admin.py" "$APP_DEST/auth_lock.py" "$APP_DEST/assets/default-logo.svg" \
  "$APP_ACCOUNT_MARKER"; do
  if [ -L "$app_file" ]; then
    echo "Найден symlink в файлах приложения: $app_file. Оставляю его без изменения." >&2
    continue
  fi
  if [ -f "$app_file" ]; then
    FILE_META=$(stat -c '%u:%g:%h' "$app_file" 2>/dev/null || true)
    if [ "$FILE_META" = "0:0:1" ]; then
      rm -f "$app_file"
    else
      echo "Файл приложения имеет неожиданный владелец или hardlink: $app_file. Сохраняю." >&2
    fi
  fi
done
if [ -d "$APP_DEST/assets" ]; then rmdir "$APP_DEST/assets" 2>/dev/null || true; fi
if [ -d "$APP_DEST/tools" ]; then rmdir "$APP_DEST/tools" 2>/dev/null || true; fi
if [ -d "$APP_DEST" ]; then
  rmdir "$APP_DEST" 2>/dev/null || echo "В $APP_DEST остались неизвестные файлы. Каталог сохранён." >&2
fi

DATA_SAFE_TO_REOWN=1
if [ "$REMOVE_DATA" -eq 1 ]; then
  rm -rf "$STATE_DIR"
  echo "DATA удалена: $STATE_DIR"
else
  if [ -d "$STATE_DIR" ]; then
    UNSAFE_DATA_ENTRY=$(find "$STATE_DIR" -xdev \( -type l -o \( -type f ! -links 1 \) \) -print -quit)
    if [ -n "$UNSAFE_DATA_ENTRY" ]; then
      echo "В DATA найден symlink или hardlink: $UNSAFE_DATA_ENTRY. Сохраняю дерево без изменения владельца и прав; системную учётную запись оставляю." >&2
      DATA_SAFE_TO_REOWN=0
    else
      find "$STATE_DIR" -xdev -type d -exec chown root:root {} \; -exec chmod 0700 {} \;
      find "$STATE_DIR" -xdev -type f -exec chown root:root {} \; -exec chmod 0600 {} \;
      chown root:root "$STATE_DIR"
      chmod 0700 "$STATE_DIR"
    fi
  fi
  echo "DATA сохранена: $STATE_DIR"
  echo "При повторной установке она будет подключена автоматически."
fi

PASSWORD_DIR_SAFE_TO_REMOVE=1
if [ -e "$PASSWORD_DIR/admin-password" ]; then
  if [ -L "$PASSWORD_DIR/admin-password" ]; then
    echo "Старый admin-password является символической ссылкой. Сохраняю каталог пароля и учётную запись." >&2
    PASSWORD_DIR_SAFE_TO_REMOVE=0
  elif [ -f "$PASSWORD_DIR/admin-password" ]; then
    LEGACY_META=$(stat -c '%u:%h' "$PASSWORD_DIR/admin-password" 2>/dev/null || true)
    if [ "$LEGACY_META" = "0:1" ]; then
      chmod 0600 "$PASSWORD_DIR/admin-password"
      rm -f "$PASSWORD_DIR/admin-password"
    else
      echo "Старый admin-password имеет неожиданный владелец или hardlink. Оставляю его без изменений." >&2
      PASSWORD_DIR_SAFE_TO_REMOVE=0
    fi
  else
    echo "Неизвестный объект на месте admin-password. Сохраняю каталог пароля." >&2
    PASSWORD_DIR_SAFE_TO_REMOVE=0
  fi
fi

if [ -d "$PASSWORD_DIR" ]; then
  EXTRA_PASSWORD_ENTRY=$(find "$PASSWORD_DIR" -mindepth 1 ! -path "$ACCOUNT_MARKER" -print -quit)
  if [ -n "$EXTRA_PASSWORD_ENTRY" ]; then
    echo "В $PASSWORD_DIR остались дополнительные файлы. Сохраняю каталог и системную учётную запись." >&2
    PASSWORD_DIR_SAFE_TO_REMOVE=0
  fi
fi

if [ -d "$APP_DEST" ]; then
  echo "В каталоге приложения остались неизвестные файлы. Системная учётная запись будет сохранена вместе с ними." >&2
  REMOVE_SERVICE_ACCOUNT=0
fi
if [ "$DATA_SAFE_TO_REOWN" -eq 0 ] || [ "$PASSWORD_DIR_SAFE_TO_REMOVE" -eq 0 ]; then
  REMOVE_SERVICE_ACCOUNT=0
fi

if [ "$REMOVE_SERVICE_ACCOUNT" -eq 1 ]; then
  if userdel valmacdash; then
    if [ -f "$ACCOUNT_MARKER" ] && [ ! -L "$ACCOUNT_MARKER" ]; then
      rm -f "$ACCOUNT_MARKER"
    fi
    if [ -d "$PASSWORD_DIR" ]; then
      rmdir "$PASSWORD_DIR" 2>/dev/null || echo "Не удалось удалить пустой $PASSWORD_DIR; каталог оставлен." >&2
    fi
    GROUP_RECORD=$(getent group valmacdash || true)
    GROUP_MEMBERS=$(printf '%s\n' "$GROUP_RECORD" | awk -F: 'NR == 1 {print $4}')
    if [ -n "$GROUP_RECORD" ] && [ -z "$GROUP_MEMBERS" ]; then
      groupdel valmacdash || echo "Группа valmacdash осталась в системе; проверь её вручную." >&2
    fi
  else
    echo "Не удалось удалить созданную VALMAC учётную запись; маркер оставлен для безопасного повторного удаления." >&2
  fi
else
  echo "Системная учётная запись valmacdash и её маркер оставлены без изменений." >&2
fi

echo "VALMAC Sentinel Light удалена."
echo "Другие приложения, контейнеры, данные и Python-пакеты не удалялись."
