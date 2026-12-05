(() => {
  "use strict";

  const translations = {
    "Обзор": "Overview",
    "Сервисы": "Services",
    "Система": "System",
    "Настройки": "Settings",
    "Открыть": "Open",
    "Вход в панель": "Sign in to Sentinel",
    "Авторизуйтесь, чтобы открыть мониторинг и настройки этого экземпляра Sentinel.": "Sign in to access monitoring and settings for this Sentinel instance.",
    "Оставаться в системе на этом устройстве": "Keep me signed in on this device",
    "Сессию можно завершить в настройках безопасности.": "You can revoke this session from Security settings.",
    "Доступ предназначен для администратора этого экземпляра.": "Access is restricted to this instance administrator.",
    "Требуется повторный вход": "Sign in again",
    "Сессия завершена. Войдите снова, чтобы продолжить работу с настройками.": "Your session has ended. Sign in again to continue.",
    "Активные сессии": "Active sessions",
    "Просматривайте устройства, на которых выполнен вход, и завершайте ненужные сессии.": "Review signed-in devices and revoke sessions you no longer need.",
    "Обновить список": "Refresh list",
    "Загрузка сессий...": "Loading sessions...",
    "Токены сессий не отображаются. Срок действия ограничен автоматически.": "Session tokens are never displayed. Sessions expire automatically.",
    "Завершить остальные сессии": "Sign out other sessions",
    "Это устройство": "This device",
    "Запомненная сессия": "Remembered session",
    "Активных сессий нет.": "No active sessions.",
    "Завершить": "Revoke",
    "Сессия завершена.": "Session revoked.",
    "Создана": "Created",
    "Последняя активность": "Last activity",
    "Истекает при бездействии": "Idle expiry",
    "Предельный срок": "Absolute expiry",
    "Неизвестный браузер": "Unknown browser",
    "Неизвестное устройство": "Unknown device",
    "нет данных": "No data",
    "Временная сессия": "Temporary session",
    "Определение LAN IP…": "Detecting LAN IP…",
    "ОБНОВЛЕНО": "UPDATED",
    "Debian Server · собираю данные о системе": "Debian server · collecting system data",
    "СИСТЕМА НА СВЯЗИ": "SYSTEM ONLINE",
    "Панель получает данные": "Dashboard is receiving data",
    "Ресурсы сервера": "Server resources",
    "АВТООБНОВЛЕНИЕ · 12 СЕК": "AUTO-REFRESH · 12 SEC",
    "Процессор": "Processor",
    "Свободно: Нет данных": "Free: No data",
    "Датчик не обнаружен": "No sensor detected",
    "РАСШИРЕННЫЕ СВЕДЕНИЯ ОБ ОБОРУДОВАНИИ": "HARDWARE DETAILS",
    "Подробности загружаются только при раскрытии этого блока.": "Details are loaded only when this section is expanded.",
    "Обновить детали": "Refresh details",
    "Раскройте этот раздел, чтобы просмотреть ядра и потоки.": "Expand this section to inspect cores and threads.",
    "Температурные датчики": "Temperature sensors",
    "Накопители и разделы": "Drives and partitions",
    "PCI / PCIe устройства": "PCI / PCIe devices",
    "Сеть": "Network",
    "автоопределение": "automatic detection",
    "DOWNLOAD": "DOWNLOAD",
    "UPLOAD": "UPLOAD",
    "Интерфейс сервера": "Server interface",
    "Имя узла": "Host name",
    "Операционная система": "Operating system",
    "Платформа": "Platform",
    "Ядро": "Kernel",
    "Время работы": "Uptime",
    "Открыть Uptime Kuma": "Open Uptime Kuma",
    "СЕРВИС": "SERVICE",
    "СОСТОЯНИЕ": "STATUS",
    "ОТВЕТ": "LATENCY",
    "ДОСТУПНОСТЬ · 24 Ч": "UPTIME · 24 H",
    "Получение статусов сервисов…": "Loading service statuses…",
    "История доступности загружается из Uptime Kuma.": "Uptime history is being loaded from Uptime Kuma.",
    "Последняя проверка Kuma:": "Latest Kuma status:",
    "Нет данных": "No data",
    "Настройки VALMAC": "VALMAC settings",
    "ЛОКАЛЬНАЯ КОНФИГУРАЦИЯ": "LOCAL CONFIGURATION",
    "Вход в настройки": "Sign in to settings",
    "При первой установке создаётся учётная запись": "A new administrator account is created during the first installation",
    "со случайным паролем, который показывается один раз. Потерянный доступ можно восстановить с консоли сервера командой": "with a randomly generated password shown once. Access can be recovered locally from the server console using",
    "Логин администратора": "Administrator username",
    "Пароль администратора": "Administrator password",
    "Войти": "Sign in",
    "Настройки доступны только администратору. Не публикуйте порт 8088 в интернете. Используйте доверенную локальную сеть или защищённую overlay-сеть.": "Settings are available to the administrator only. Do not expose port 8088 to the internet. Use a trusted LAN or a secured overlay network.",
    "Учётная запись администратора": "Administrator account",
    "Для смены данных потребуется текущий пароль. После сохранения все остальные активные сессии будут закрыты.": "Enter the current password to change the account. All other active sessions will be revoked after saving.",
    "Текущий логин": "Current username",
    "Текущий пароль": "Current password",
    "Новый логин": "New username",
    "Новый пароль": "New password",
    "Подтвердите новый пароль": "Confirm new password",
    "Сохранить учётные данные": "Save credentials",
    "Пароль хранится в виде salted scrypt-хеша. Восстановление возможно только локально через root-команду на сервере.": "The password is stored as a salted scrypt hash. Account recovery is available locally through a root command on the server.",
    "Изменения применяются сразу и сохраняются после перезагрузки.": "Changes take effect immediately and persist after a restart.",
    "Выйти": "Sign out",
    "Логотип панели": "Dashboard logo",
    "Загрузите изображение. Оно будет храниться в DATA и сохранится при обновлении.": "Upload an image. It is stored in DATA and preserved during updates.",
    "Текущий логотип": "Current logo",
    "Файл логотипа": "Logo file",
    "PNG, JPEG или WebP · до 2 МБ. SVG намеренно не принимается.": "PNG, JPEG or WebP · up to 2 MB. SVG is not supported.",
    "Загрузить логотип": "Upload logo",
    "Вернуть логотип по умолчанию": "Restore default logo",
    "Общие настройки": "General settings",
    "Интервал обновления": "Refresh interval",
    "5 секунд": "5 seconds",
    "10 секунд": "10 seconds",
    "12 секунд": "12 seconds",
    "15 секунд": "15 seconds",
    "20 секунд": "20 seconds",
    "30 секунд": "30 seconds",
    "60 секунд": "60 seconds",
    "2 минуты": "2 minutes",
    "5 минут": "5 minutes",
    "Локальный адрес Uptime Kuma": "Local Uptime Kuma address",
    "Адрес доступен только на самом сервере, чтобы Sentinel Light не стала прокси к произвольным сайтам.": "This address is restricted to the local server. Sentinel Light must not become an open proxy.",
    "Slug Status Page Uptime Kuma": "Uptime Kuma status page slug",
    "Мониторы должны быть добавлены в опубликованную Status Page.": "Monitors must be included on the published status page.",
    "Сохранить настройки": "Save settings",
    "Мониторы служб и устройств": "Service and device monitors",
    "HTTP, TCP, systemd и JSON API для ESP32/ESP8266 и других локальных устройств.": "HTTP, TCP, systemd and JSON API checks for ESP32/ESP8266 and other local devices.",
    "＋ Добавить монитор": "＋ Add monitor",
    "ДОБАВИТЬ МОНИТОР ОДНОЙ СТРОКОЙ": "ADD A MONITOR IN ONE LINE",
    "Формат: тип key=value. Для значений с пробелами используйте кавычки. Строка разбирается как данные и не исполняется.": "Format: type key=value. Use quotes for values containing spaces. The input is parsed as data and is never executed.",
    "Добавить строку": "Add line",
    "Загрузка конфигурации…": "Loading configuration…",
    "Новый монитор": "New monitor",
    "Закрыть": "Close",
    "Название": "Name",
    "Тип проверки": "Check type",
    "HTTP(s)": "HTTP(S)",
    "TCP-порт": "TCP port",
    "Systemd-служба": "systemd service",
    "JSON API / ESP": "JSON API / ESP",
    "Описание": "Description",
    "Иконка · HTTPS URL": "Icon · HTTPS URL",
    "Можно оставить пустым: будет системная иконка. Только HTTPS.": "Leave blank to use the default icon. HTTPS URLs only.",
    "Ссылка для открытия (необязательно)": "Link to open (optional)",
    "ID монитора Uptime Kuma (необязательно)": "Uptime Kuma monitor ID (optional)",
    "Имя монитора в Kuma": "Kuma monitor name",
    "HTTP URL для проверки": "HTTP URL to check",
    "IP / localhost": "IP address / localhost",
    "Имя systemd-службы": "systemd unit name",
    "Локальный API endpoint": "Local API endpoint",
    "Допускаются только локальные IP-адреса или localhost. JSON-ответ до 256 КБ.": "Only local IP addresses or localhost are allowed. JSON responses are limited to 256 KB.",
    "JSON-путь значения": "JSON value path",
    "Название показателя": "Metric label",
    "Единица": "Unit",
    "JSON-путь статуса (необязательно)": "JSON status path (optional)",
    "Ожидаемое значение статуса": "Expected status value",
    "Bearer API token (необязательно)": "Bearer API token (optional)",
    "Удалить сохранённый API token": "Remove saved API token",
    "Проверить endpoint": "Test endpoint",
    "Сохранить монитор": "Save monitor",
    "Безопасность API:": "API security:",
    "VALMAC делает запросы к локальным IP-адресам, не предоставляет произвольный прокси и не открывает Docker API. Для ESP можно хранить Bearer token; он не отображается повторно после сохранения.": "VALMAC sends requests only to local IP addresses, does not provide an arbitrary proxy and does not expose the Docker API. ESP bearer tokens are stored server-side and are never shown again after saving.",
    "Сервис": "Service",
    "Модель": "Model",
    "Не определена": "Not detected",
    "Физические ядра": "Physical cores",
    "Логические потоки": "Logical threads",
    "Производитель": "Vendor",
    "Семейство / модель": "Family / model",
    "Кэш": "Cache",
    "Поток": "Thread",
    "Физическое ядро": "Physical core",
    "Загрузка": "Usage",
    "Частота": "Frequency",
    "Данные по отдельным потокам недоступны на этой платформе.": "Per-thread data is not available on this platform.",
    "Температурные датчики не экспортируются системой.": "The system does not expose temperature sensors.",
    "датчик": "sensor",
    "тип не определён": "type not identified",
    "Модель не сообщается": "Model not reported",
    "Съёмный": "Removable",
    "Внутренний": "Internal",
    "Раздел": "Partition",
    "Прочитано": "Read",
    "записано": "written",
    "Устройство": "Device",
    "не определён": "not identified",
    "не сообщается": "not reported",
    "МОНИТОРЫ НЕ НАСТРОЕНЫ": "NO MONITORS CONFIGURED",
    "ВСЕ СЕРВИСЫ ДОСТУПНЫ": "ALL SERVICES ONLINE",
    "Мониторы ещё не настроены. Откройте «Настройки» → «Мониторы».": "No monitors configured yet. Open Settings → Monitors.",
    "Мониторов пока нет. Используйте форму или поле добавления одной строкой выше.": "There are no monitors yet. Use the form or the one-line input above.",
    "Изменить": "Edit",
    "Удалить": "Delete",
    "Токен хранится только на сервере и не возвращается в браузер.": "The token is stored on the server and is not returned to the browser.",
    "Токен уже сохранён. Оставьте поле пустым, чтобы сохранить его без изменений.": "A token is already saved. Leave this field blank to keep it unchanged.",
    "Показатель": "Metric",
    "Монитор сохранён.": "Monitor saved.",
    "Предпросмотр иконки": "Icon preview",
    "Нужна HTTPS-ссылка на изображение.": "An HTTPS image URL is required.",
    "Сначала выберите файл логотипа.": "Select a logo file first.",
    "Файл больше 2 МБ.": "The file exceeds 2 MB.",
    "Поддерживаются PNG, JPEG и WebP.": "PNG, JPEG and WebP are supported.",
    "Не удалось прочитать файл.": "Could not read the file.",
    "Установлен логотип по умолчанию.": "The default logo has been restored.",
    "Логотип сохранён в DATA.": "The logo has been saved to DATA.",
    "Вход не выполнен": "Sign-in failed",
    "Новые пароли не совпадают.": "The new passwords do not match.",
    "Новый пароль должен содержать не менее 12 символов.": "The new password must contain at least 12 characters.",
    "Учётные данные обновлены. Остальные сессии завершены.": "Credentials updated. Other sessions have been revoked.",
    "Настройки сохранены.": "Settings saved.",
    "LAN IP не определён": "LAN IP not detected",
    "Нет соединения с API мониторинга": "No connection to the monitoring API",
    "Датчик обнаружен": "Sensor detected",
    "Интеграция Uptime Kuma не настроена.": "The optional Uptime Kuma integration is not configured.",
    "НЕ ДОБАВЛЕН": "NOT ADDED",
    "НЕТ ДАННЫХ": "NO DATA",
    "ОЖИДАНИЕ": "PENDING",
    "ОБСЛУЖИВАНИЕ": "MAINTENANCE",
    "без описания": "no description",
    "авто": "auto",
    "нет интерфейса": "no interface",
    "API вернул неполные данные": "The API returned incomplete data.",
    "API вернул HTTP": "The API returned HTTP",
    "API TOKEN СОХРАНЁН": "API TOKEN SAVED",
    "PCI/PCIe устройства не обнаружены или сведения недоступны.": "No PCI/PCIe devices were detected or the information is unavailable.",
    "Не удалось получить подробности оборудования.": "Could not load hardware details.",
    "Читаю сведения из /sys, /proc и системных датчиков…": "Reading data from /sys, /proc and system sensors…",
    "Состояния проверены локально; история берётся из Uptime Kuma": "Statuses are checked locally; history is provided by the optional Uptime Kuma integration.",
    "Показатели Uptime Kuma: доступность за 24 часа. Status Page может кешировать данные до 5 минут.": "Uptime Kuma metrics: 24-hour availability. The status page may cache data for up to 5 minutes.",
    "Нет данных Uptime Kuma. Добавьте этот монитор в опубликованную Status Page.": "No Uptime Kuma data. Add this monitor to a published status page.",
    "Не определено": "Not identified",
    "Значения с пробелами заключайте в кавычки. Строка не исполняется.": "Quote values containing spaces. The input is parsed as data and is never executed.",
    "Язык интерфейса": "Interface language",
    "ЯЗЫК": "LANGUAGE",
    "Этот выбор сохраняется в текущем браузере и не меняет язык других пользователей.": "This preference is saved in this browser and does not change the language for other users.",
    "Сопоставление с Uptime Kuma (необязательно)": "Uptime Kuma mapping (optional)",
    "ID монитора": "Monitor ID",
    "Имя монитора": "Monitor name",
    "Необязательная интеграция для отображения истории доступности.": "Optional integration for availability history.",
    "Допускается только loopback-адрес. Интеграция не требуется для работы Sentinel Light.": "Only a loopback address is allowed. Sentinel Light does not require this integration.",
    "Slug опубликованной Status Page": "Published status page slug",
    "Укажите slug публичной Status Page. Если поле пустое, интеграция отключена.": "Enter the public status page slug. Leave it empty to disable the integration.",
    "Сохранить интеграцию": "Save integration",
    "Настройки необязательной интеграции сохранены.": "Optional integration settings saved.",
    "Не удалось сохранить интеграцию: ": "Could not save integration: ",
    "Состояния проверяются локально; история доступности доступна через необязательную интеграцию.": "Service checks run locally; uptime history is available through the optional integration.",
    "Показатели доступности за 24 часа. Status Page может кешировать данные до 5 минут.": "24-hour availability metrics. The status page may cache data for up to 5 minutes.",
    "Не удалось получить данные необязательной интеграции.": "Unable to retrieve optional integration data.",
    "Монитор ID": "Monitor ID",
    "Основная навигация": "Main navigation",
    "Оставьте пустым, если пароль менять не требуется": "Leave blank to keep the current password",
    "Совпадает с названием": "Same as the monitor name",
    "Датчик температуры в комнате": "Room temperature sensor",
    "ESP32 температура": "ESP32 temperature",
    "Температура": "Temperature",
    "ID в Kuma": "ID in Kuma",
    "История загрузки CPU": "CPU usage history",
    "История использования памяти": "Memory usage history",
    "Оставьте пустым, чтобы сохранить текущий токен": "Leave blank to keep the saved token",
    "Физические накопители не обнаружены или недоступны.": "No physical drives were detected or the information is unavailable.",
    "Неверный логин или пароль администратора": "Invalid administrator username or password.",
    "Слишком много попыток. Подождите несколько минут.": "Too many attempts. Wait a few minutes before trying again.",
    "Временно достигнут лимит попыток входа с разных адресов. Попробуйте позже.": "The temporary login-attempt limit has been reached. Try again later.",
    "Сервер занят проверкой пароля. Попробуйте ещё раз.": "The server is busy verifying the password. Try again.",
    "Текущий пароль неверен": "The current password is incorrect.",
    "Запрос отклонён: источник не совпадает с адресом панели": "Request rejected: the request origin does not match the dashboard origin.",
    "Запрос отклонён: Host не входит в список локальных адресов": "Request rejected: the Host header is not an allowed local address.",
    "Требуется вход администратора": "Administrator sign-in is required.",
    "Войдите в настройки администратора": "Sign in to administrator settings.",
    "CSRF-проверка не пройдена. Обновите страницу и войдите снова.": "CSRF validation failed. Refresh the page and sign in again.",
    "Интервал обновления должен быть от 5 до 300 секунд": "The refresh interval must be between 5 and 300 seconds.",
    "Можно настроить не более 32 мониторов": "A maximum of 32 monitors can be configured.",
    "ID мониторов должны быть уникальными": "Monitor IDs must be unique.",
    "Название монитора обязательно и должно быть короче 60 символов": "A monitor name is required and must be shorter than 60 characters.",
    "Тип должен быть http, tcp, systemd или json_api": "The monitor type must be http, tcp, systemd, or json_api.",
    "Введи строку монитора": "Enter a monitor definition.",
    "Строка монитора слишком длинная": "The monitor definition is too long.",
    "Поддерживаются только PNG, JPEG и WebP": "Only PNG, JPEG, and WebP are supported.",
    "Изображение отсутствует или слишком большое (максимум 2 МБ)": "The image is missing or too large (maximum 2 MB).",
    "Некорректные данные изображения": "The image data is invalid.",
    "Иконка должна быть HTTPS-ссылкой на изображение": "The icon must be an HTTPS image URL.",
    "Внешние ссылки должны использовать HTTPS": "External links must use HTTPS.",
    "Неизвестный тип проверки": "Unknown check type.",
  };

  const patterns = [
    [/^Доступность за 24 часа: (.+?)%. Последний статус: (.+?)\.$/, (_m, percent, status) => `24-hour uptime: ${percent}%. Last status: ${convert(status, "en")}.`],
    [/^Доступность (.+?) за 24 часа$/, (_m, name) => `24-hour uptime for ${name}`],
    [/^Открыть (.+)$/, (_m, name) => `Open ${name}`],
    [/^Изменить: (.+)$/, (_m, name) => `Edit: ${name}`],
    [/^Не удалось получить сведения: (.+)$/, (_m, error) => `Could not retrieve system details: ${error}`],
    [/^Не удалось удалить монитор: (.+)$/, (_m, error) => `Could not delete monitor: ${error}`],
    [/^Не удалось загрузить настройки: (.+)$/, (_m, error) => `Could not load settings: ${error}`],
    [/^Не удалось обновить учётные данные: (.+)$/, (_m, error) => `Could not update credentials: ${error}`],
    [/^Не удалось сохранить настройки: (.+)$/, (_m, error) => `Could not save settings: ${error}`],
    [/^Не удалось выйти: (.+)$/, (_m, error) => `Could not sign out: ${error}`],
    [/^Не удалось проверить вход: (.+)$/, (_m, error) => `Could not verify sign-in: ${error}`],
    [/^Вход не выполнен: (.+)$/, (_m, error) => `Sign-in failed: ${error}`],
    [/^Нет свежих данных от сервера\. Повторная попытка через (.+) секунд\.$/, (_m, delay) => `No recent data from the server. Retrying in ${delay} seconds.`],
    [/^Свободно: (.+)$/, (_m, value) => `Free: ${value}`],
    [/^Монитор сохранён: (.+)$/, (_m, value) => `Monitor saved: ${value}`],
    [/^Удалить монитор «(.+)» из VALMAC\? История в Uptime Kuma не удаляется\.$/, (_m, name) => `Delete monitor “${name}” from VALMAC? Uptime Kuma history will not be affected.`],
    [/^Прочитано (.+) · записано (.+)$/, (_m, read, written) => `Read ${read} · written ${written}`],
    [/^Инвентаризация обновлена (.+)\. Часть характеристик зависит от того, что экспортирует ядро\.$/, (_m, time) => `Inventory refreshed at ${time}. Some details depend on kernel support.`],
    [/^ID (.+) · драйвер (.+)$/, (_m, id, driver) => `ID ${id} · driver ${driver}`],
    [/^Текущий link: (.+) · максимум: (.+)$/, (_m, current, maximum) => `Current link: ${current} · maximum: ${maximum}`],
    [/^(\d+) д (\d+) ч (\d+) мин$/, (_m, days, hours, minutes) => `${days} d ${hours} h ${minutes} min`],
    [/^АВТООБНОВЛЕНИЕ · (\d+) СЕК$/, (_m, seconds) => `AUTO-REFRESH · ${seconds} SEC`],
    [/^(\d+) \/ (\d+) СЕРВИСОВ ONLINE$/, (_m, online, total) => `${online} / ${total} SERVICES ONLINE`],
    [/^Не удалось сохранить интеграцию: (.+)$/, (_m, error) => `Could not save integration: ${error}`],
    [/^API вернул HTTP (\d+)$/, (_m, status) => `The API returned HTTP ${status}`],
    [/^(.+) · датчик$/, (_m, sensor) => `${sensor} · sensor`],
    [/^(.+) · тип не определён$/, (_m, name) => `${name} · type not identified`],
    [/^Раздел → (.+)$/, (_m, mountpoint) => `Partition → ${mountpoint}`],
    [/^(.+) · Устройство$/, (_m, address) => `${address} · Device`],
    [/^(.+) · без описания(?: · API TOKEN СОХРАНЁН)?$/, (_m, kind) => `${kind} · no description${_m.endsWith("API TOKEN СОХРАНЁН") ? " · API TOKEN SAVED" : ""}`],
    [/^(.+) · API TOKEN СОХРАНЁН$/, (_m, value) => `${value} · API TOKEN SAVED`]
  ];

  const reversePatterns = [
    [/^24-hour uptime: (.+?)%. Last status: (.+?)\.$/, (_m, percent, status) => `Доступность за 24 часа: ${percent}%. Последний статус: ${convert(status, "ru")}.`],
    [/^24-hour uptime for (.+)$/, (_m, name) => `Доступность ${name} за 24 часа`],
    [/^Open (.+)$/, (_m, name) => `Открыть ${name}`],
    [/^Edit: (.+)$/, (_m, name) => `Изменить: ${name}`],
    [/^Could not retrieve system details: (.+)$/, (_m, error) => `Не удалось получить сведения: ${error}`],
    [/^Could not delete monitor: (.+)$/, (_m, error) => `Не удалось удалить монитор: ${error}`],
    [/^Could not load settings: (.+)$/, (_m, error) => `Не удалось загрузить настройки: ${error}`],
    [/^Could not update credentials: (.+)$/, (_m, error) => `Не удалось обновить учётные данные: ${error}`],
    [/^Could not save settings: (.+)$/, (_m, error) => `Не удалось сохранить настройки: ${error}`],
    [/^Could not sign out: (.+)$/, (_m, error) => `Не удалось выйти: ${error}`],
    [/^Could not verify sign-in: (.+)$/, (_m, error) => `Не удалось проверить вход: ${error}`],
    [/^Sign-in failed: (.+)$/, (_m, error) => `Вход не выполнен: ${error}`],
    [/^No recent data from the server. Retrying in (.+) seconds\.$/, (_m, delay) => `Нет свежих данных от сервера. Повторная попытка через ${delay} секунд.`],
    [/^Free: (.+)$/, (_m, value) => `Свободно: ${value}`],
    [/^Monitor saved: (.+)$/, (_m, value) => `Монитор сохранён: ${value}`],
    [/^Could not save integration: (.+)$/, (_m, error) => `Не удалось сохранить интеграцию: ${error}`],
    [/^Delete monitor “(.+)” from VALMAC\? Uptime Kuma history will not be affected\.$/, (_m, name) => `Удалить монитор «${name}» из VALMAC? История в Uptime Kuma не удаляется.`],
    [/^Read (.+) · written (.+)$/, (_m, read, written) => `Прочитано ${read} · записано ${written}`],
    [/^Inventory refreshed at (.+)\. Some details depend on kernel support\.$/, (_m, time) => `Инвентаризация обновлена ${time}. Часть характеристик зависит от того, что экспортирует ядро.`],
    [/^ID (.+) · driver (.+)$/, (_m, id, driver) => `ID ${id} · драйвер ${driver}`],
    [/^Current link: (.+) · maximum: (.+)$/, (_m, current, maximum) => `Текущий link: ${current} · максимум: ${maximum}`],
    [/^(\d+) d (\d+) h (\d+) min$/, (_m, days, hours, minutes) => `${days} д ${hours} ч ${minutes} мин`],
    [/^AUTO-REFRESH · (\d+) SEC$/, (_m, seconds) => `АВТООБНОВЛЕНИЕ · ${seconds} СЕК`],
    [/^(\d+) \/ (\d+) SERVICES ONLINE$/, (_m, online, total) => `${online} / ${total} СЕРВИСОВ ONLINE`],
    [/^The API returned HTTP (\d+)$/, (_m, status) => `API вернул HTTP ${status}`],
    [/^(.+) · sensor$/, (_m, sensor) => `${sensor} · датчик`],
    [/^(.+) · type not identified$/, (_m, name) => `${name} · тип не определён`],
    [/^Partition → (.+)$/, (_m, mountpoint) => `Раздел → ${mountpoint}`],
    [/^(.+) · Device$/, (_m, address) => `${address} · Устройство`],
    [/^(.+) · no description(?: · API TOKEN SAVED)?$/, (_m, kind) => `${kind} · без описания${_m.endsWith("API TOKEN SAVED") ? " · API TOKEN СОХРАНЁН" : ""}`],
    [/^(.+) · API TOKEN SAVED$/, (_m, value) => `${value} · API TOKEN СОХРАНЁН`]
  ];

  const reverse = Object.fromEntries(Object.entries(translations).map(([ru, en]) => [en, ru]));
  let language = "en";

  const convert = (value, target) => {
    if (typeof value !== "string") return value;
    if (target === "en") {
      if (Object.prototype.hasOwnProperty.call(translations, value)) return translations[value];
      for (const [pattern, render] of patterns) {
        const match = value.match(pattern);
        if (match) return render(...match);
      }
      return value;
    }
    if (Object.prototype.hasOwnProperty.call(reverse, value)) return reverse[value];
    for (const [pattern, render] of reversePatterns) {
      const match = value.match(pattern);
      if (match) return render(...match);
    }
    return value;
  };

  const attributes = ["placeholder", "aria-label", "title", "alt", "content"];
  const translateTree = (root, target = language) => {
    if (!root) return;
    const doc = root.ownerDocument || document;
    const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const parent = node.parentElement;
        if (!parent || parent.closest("script,style,code,pre,textarea")) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const node of nodes) {
      const raw = node.nodeValue || "";
      const trimmed = raw.trim();
      if (!trimmed) continue;
      const converted = convert(trimmed, target);
      if (converted !== trimmed) node.nodeValue = raw.replace(trimmed, converted);
    }

    const elements = root.nodeType === Node.ELEMENT_NODE ? [root, ...root.querySelectorAll("*")] : [...root.querySelectorAll("*")];
    for (const element of elements) {
      for (const attribute of attributes) {
        if (!element.hasAttribute?.(attribute)) continue;
        const current = element.getAttribute(attribute);
        const converted = convert(current, target);
        if (converted !== current) element.setAttribute(attribute, converted);
      }
    }
  };

  const languageSelectIds = ["language-select", "settings-language-select"];

  const applyLanguage = (next) => {
    language = next === "ru" ? "ru" : "en";
    document.documentElement.lang = language;
    translateTree(document.body, language);
    for (const id of languageSelectIds) {
      const select = document.getElementById(id);
      if (select && select.value !== language) select.value = language;
    }
    const description = document.querySelector('meta[name="description"]');
    if (description) description.content = language === "ru"
      ? "VALMAC Sentinel Light - локальная панель мониторинга Linux-хостов и сервисов"
      : "VALMAC Sentinel Light - self-hosted Linux host and service monitoring";
    try { localStorage.setItem("valmac-sentinel-language", language); } catch (_error) { /* storage may be disabled */ }
    window.dispatchEvent(new CustomEvent("valmac-language-change", { detail: { language } }));
  };

  const init = () => {
    let preferred = "en";
    try { preferred = localStorage.getItem("valmac-sentinel-language") || "en"; } catch (_error) { preferred = "en"; }
    language = preferred === "ru" ? "ru" : "en";
    translateTree(document.body, language);
    for (const id of languageSelectIds) {
      const select = document.getElementById(id);
      if (select) {
        select.value = language;
        select.addEventListener("change", () => applyLanguage(select.value));
      }
    }
    applyLanguage(language);

    const observer = new MutationObserver((records) => {
      for (const record of records) {
        if (record.type === "childList") {
          record.addedNodes.forEach((node) => {
            if (node.nodeType === Node.TEXT_NODE) {
              const raw = node.nodeValue || "";
              const trimmed = raw.trim();
              const converted = convert(trimmed, language);
              if (trimmed && converted !== trimmed) node.nodeValue = raw.replace(trimmed, converted);
            } else if (node.nodeType === Node.ELEMENT_NODE) translateTree(node, language);
          });
        } else if (record.type === "attributes") {
          const element = record.target;
          const current = element.getAttribute(record.attributeName);
          const converted = convert(current, language);
          if (converted !== current) element.setAttribute(record.attributeName, converted);
        }
      }
    });
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: attributes });
  };

  window.VALMAC_I18N = {
    get language() { return language; },
    get locale() { return language === "ru" ? "ru-RU" : "en-US"; },
    t: (value) => convert(value, language),
    setLanguage: applyLanguage
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();
