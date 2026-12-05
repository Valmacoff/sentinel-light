# Changelog

## 0.3.2 — security hardening candidate

- Защищённые POST-маршруты проверяют сессию и CSRF до чтения тела запроса и повторно проверяют сессию непосредственно перед изменением данных.
- Login, logout, отзыв сессий, смена/сброс пароля и административные изменения сериализуются межпроцессной блокировкой с ограниченным временем ожидания.
- Отклоняются дублирующиеся `Host`, `Origin`, `Cookie`, `X-CSRF-Token`, `Content-Length` и `Content-Type`, а также `Transfer-Encoding`.
- JSON API и Uptime Kuma отклоняют дублирующиеся JSON-ключи и нестандартные числовые константы.
- Усилена фильтрация пользовательского и внешнего текста от управляющих и bidi-символов; Bearer-токены должны быть видимым ASCII без пробелов.
- Продолжена защита локальных HTTP-проверок от proxy-переменных, редиректов и недопустимых сетевых диапазонов.
- Установщик, обновлятор, деинсталлятор и сборщик релизов fail closed при подозрительных ссылках, hardlink, точках монтирования или небезопасных правах.
- Расширен набор регрессионных тестов для обработки заголовков, JSON, CSRF, пользовательского текста и жизненного цикла файлов.
- Это локальный beta candidate. Чистая Debian VM-проверка, полноценный браузерный E2E и независимый внешний аудит ещё не выполнены.


## 0.3.1

- Moved the administrator sign-in screen to the application entry point; dashboard telemetry is no longer requested before authentication.
- Protected `/api/overview` and `/api/hardware` with an administrator session.
- Added optional remembered sessions with idle and absolute expiration limits.
- Added persistent server-side session registry using SQLite; only SHA-256 token hashes are stored.
- Local administrator credential reset now revokes all remembered sessions immediately.
- Tightened first-create permissions and file checks for the SQLite session database.
- Added Settings → Security → Sessions with current-device labels and individual or bulk revocation.
- Refined interface typography, spacing, navigation icons, form controls and sign-in layout. Replaced decorative text glyphs with consistent line icons.

## 0.3.0

- Added English and Russian interface localization. English is the default on first visit; the compact language selector is available before sign-in and in Settings → General. Each browser stores its own preference.
- Added `README.ru.md` and rewrote the primary README in English with formal, release-oriented documentation.
- Made Uptime Kuma an optional integration: its dashboard indicators and columns remain hidden unless a public Status Page slug is configured; configuration is kept in a collapsed optional-integration section.
- Kept Uptime Kuma monitor mapping optional and collapsed in each monitor editor; local HTTP, TCP, systemd and JSON API checks work without Kuma.

## 0.2.3

- Administrator login now requires a username and password.
- Passwords are stored as salted scrypt hashes (`N=2^15, r=8, p=3`) in DATA with file mode `0600`; plaintext legacy password files are migrated and removed during install/update.
- Added authenticated username/password changes in the settings UI; changing credentials revokes all other active sessions.
- Added root-only `reset-admin.sh` recovery workflow with hidden password input and confirmation.
- Added validation for usernames and new passwords, generic login errors, and API regression coverage for credential changes and session revocation.


## 0.2.2

- Release builder now uses a strict allow-list and rejects symlinks at packaged paths; unknown files, DATA, secrets, logos, and `.git` are not copied.
- Added regression tests with secret canaries and a symlink escape case.
- Installer refuses to adopt an existing `valmacdash` account; uninstaller only removes the exact account it created when no process is using it.
- Updater no longer creates/reuses an unexpected `valmacdash` account.
- Replaced a stale test LAN address with a documentation-only TEST-NET address.
- Added optional `cookie_secure` setting for deployments behind a trusted HTTPS reverse proxy.
- Added Host-header allow-list checks on GET/POST requests to reduce DNS-rebinding access through attacker-controlled hostnames.
- Added guards against symlinked config/state/logo paths in install/update/uninstall scripts.
- Clarified that read-only telemetry endpoints are public to clients that can reach the dashboard and that the built-in server uses unencrypted HTTP.


## 0.2.1

- Переименование публичного проекта в VALMAC Sentinel Light.
- Пакет и корневая папка архива используют имя `sentinel-light`.
- Стандартная иконка заменена нейтральной; личный логотип пользователя не входит в репозиторий.
- Удалён неперсонализированный fallback для slug Status Page Uptime Kuma.
- Сохранены legacy systemd/path identifiers для обновления установок 0.1.x.


## 0.2.0 — Community foundation

- Добавлена авторизованная панель настроек.
- Добавлены CRUD мониторов и однострочный декларативный формат.
- Добавлены HTTP, TCP, systemd и JSON API мониторы для локальных устройств/ESP.
- Добавлены HTTPS иконки, загрузка пользовательского логотипа.
- Добавлена раскрываемая аппаратная инвентаризация CPU, датчиков, дисков/разделов и PCI/PCIe.
- Добавлены DATA, перенос legacy config/logo, безопасный updater и деинсталлятор с выбором удаления DATA.
- Публичные настройки по умолчанию пустые, без устройств автора проекта.
- Uptime Kuma integration base URL can be configured locally.
- Добавлены тесты и GitHub Actions workflow.

## 0.1.4

- Initial private-use prototype. Per-install configuration is migrated during update and must not be copied into public repository defaults.
