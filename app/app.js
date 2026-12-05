(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const history = { cpu: [], ram: [] };
  const REQUEST_TIMEOUT_MS = 8000;
  let refreshIntervalMs = 12000;
  let firstLoad = true;
  let refreshTimer = null;
  let refreshInFlight = false;
  let lastSuccessfulUpdate = 0;
  let toastTimer = null;
  let csrfToken = "";
  let isAuthenticated = false;
  let savedSettings = null;
  let hardwareLoadedAt = 0;
  let hardwareLoading = false;

  const formatBytes = (bytes) => {
    if (!Number.isFinite(Number(bytes))) return "Нет данных";
    const units = ["B", "KB", "MB", "GB", "TB", "PB"];
    let value = Number(bytes);
    let index = 0;
    while (value >= 1024 && index < units.length - 1) {
      value /= 1024;
      index += 1;
    }
    return `${value.toFixed(index >= 3 ? 1 : 0)} ${units[index]}`;
  };

  const formatUptime = (seconds) => {
    const value = Math.max(0, Number(seconds) || 0);
    const days = Math.floor(value / 86400);
    const hours = Math.floor((value % 86400) / 3600);
    const minutes = Math.floor((value % 3600) / 60);
    return `${days} д ${hours} ч ${minutes} мин`;
  };

  const setText = (id, value) => {
    const element = $(id);
    if (element) element.textContent = String(value ?? "");
  };

  const setBar = (id, value) => {
    const element = $(id);
    if (element) element.style.width = `${Math.max(0, Math.min(100, Number(value) || 0))}%`;
  };

  const drawSpark = (id, values) => {
    const element = $(id);
    if (!element || values.length < 2) return;
    const max = Math.max(100, ...values);
    const min = Math.min(0, ...values);
    const range = Math.max(1, max - min);
    const points = values.map((value, index) => {
      const x = (index / (values.length - 1)) * 280;
      const y = 31 - ((value - min) / range) * 27;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    element.setAttribute("points", points);
  };

  const showError = (message) => {
    const toast = $("error-toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("visible"), 6000);
  };

  const setConnectionState = (state, label) => {
    const indicator = $("live-indicator");
    const text = $("live-label");
    if (indicator) indicator.className = `live-pill ${state}`;
    if (text) text.textContent = label;
  };

  const statusLabel = (status) => ({
    up: "ONLINE", down: "OFFLINE", pending: "ОЖИДАНИЕ",
    maintenance: "ОБСЛУЖИВАНИЕ", not_added: "НЕ ДОБАВЛЕН", unknown: "НЕТ ДАННЫХ"
  }[status] || "НЕТ ДАННЫХ");

  const fallbackIcon = (id) => ({
    jellyfin: "J", "uptime-kuma": "U", adguard: "A", ssh: "S",
    samba: "S", docker: "D", netbird: "N", esp32: "E"
  }[id] || "S");

  const create = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
  };

  const safeImage = (url, alt, className) => {
    if (!url || typeof url !== "string") return null;
    try {
      const parsed = new URL(url, window.location.origin);
      if (!(parsed.protocol === "https:" || parsed.origin === window.location.origin)) return null;
      const image = create("img", className);
      image.src = parsed.href;
      image.alt = alt || "";
      image.loading = "lazy";
      image.referrerPolicy = "no-referrer";
      return image;
    } catch (_error) {
      return null;
    }
  };

  const resolveServiceUrl = (rawUrl, host) => {
    if (!rawUrl) return null;
    try {
      const target = new URL(rawUrl, window.location.origin);
      const localHosts = new Set(["127.0.0.1", "localhost", "::1"]);
      const browserHost = window.location.hostname;
      const detectedHost = host.primary_ipv4 || (browserHost && !localHosts.has(browserHost) ? browserHost : "");
      if (detectedHost && localHosts.has(target.hostname)) target.hostname = detectedHost;
      if (localHosts.has(target.hostname) && !detectedHost) return null;
      return target.href;
    } catch (_error) {
      return null;
    }
  };

  const renderServices = (services, host) => {
    const list = $("service-list");
    if (!list) return;
    list.replaceChildren();
    if (!Array.isArray(services) || services.length === 0) {
      list.appendChild(create("div", "service-loading", "Мониторы ещё не настроены. Откройте «Настройки» → «Мониторы»."));
      return;
    }

    for (const service of services) {
      const row = create("div", "service-row");
      const main = create("div", "service-main");
      const icon = create("span", "service-icon");
      const serviceImage = safeImage(service.icon_url, service.name, "");
      if (serviceImage) icon.appendChild(serviceImage);
      else icon.textContent = fallbackIcon(service.id);

      const titleWrap = create("div", "service-title");
      titleWrap.appendChild(create("strong", "", service.name || "Сервис"));
      titleWrap.appendChild(create("small", "", service.description || service.kind || ""));
      if (service.reading) titleWrap.appendChild(create("div", "service-reading", service.reading));
      main.append(icon, titleWrap);

      const status = create("span", `service-status ${service.status || "unknown"}`, statusLabel(service.status));
      const latency = create("span", "service-latency", Number.isFinite(service.latency_ms) ? `${service.latency_ms.toFixed(0)} ms` : "Нет данных");

      const uptime = service.uptime || {};
      const uptimeState = ["up", "down", "pending", "maintenance"].includes(uptime.status) ? uptime.status : "unknown";
      const uptimeCell = create("div", `service-uptime ${uptimeState}`);
      const uptimeTop = create("div", "service-uptime-top");
      const hasPercent = typeof uptime.percent === "number" && Number.isFinite(uptime.percent) && uptime.percent >= 0 && uptime.percent <= 100;
      uptimeTop.append(
        create("strong", "", hasPercent ? `${uptime.percent.toFixed(2)}%` : "Нет данных"),
        create("small", "", statusLabel(uptimeState))
      );
      const track = create("div", "service-uptime-track");
      track.setAttribute("role", "meter");
      track.setAttribute("aria-label", `Доступность ${service.name || "сервиса"} за 24 часа`);
      track.setAttribute("aria-valuemin", "0");
      track.setAttribute("aria-valuemax", "100");
      track.setAttribute("aria-valuenow", hasPercent ? String(uptime.percent) : "0");
      const fill = create("span", "service-uptime-fill");
      fill.style.width = hasPercent ? `${uptime.percent}%` : "0%";
      track.appendChild(fill);
      uptimeCell.append(uptimeTop, track);
      uptimeCell.title = hasPercent
        ? `Доступность за 24 часа: ${uptime.percent.toFixed(2)}%. Последний статус: ${statusLabel(uptimeState)}.`
        : "Нет данных Uptime Kuma. Добавьте этот монитор в опубликованную Status Page.";

      const serviceUrl = resolveServiceUrl(service.url, host || {});
      const openCell = serviceUrl ? create("a", "service-open", translate("Открыть")) : create("span", "service-open", "");
      if (serviceUrl) {
        openCell.href = serviceUrl;
        openCell.target = "_blank";
        openCell.rel = "noopener noreferrer";
        openCell.setAttribute("aria-label", `Открыть ${service.name}`);
      } else {
        openCell.setAttribute("aria-hidden", "true");
      }
      row.append(main, status, latency, uptimeCell, openCell);
      list.appendChild(row);
    }
  };

  const addKV = (container, label, value, wide = false) => {
    const item = create("div", `hardware-kv${wide ? " hardware-detail-wide" : ""}`);
    item.append(create("small", "", label), create("strong", "", value ?? "Нет данных"));
    container.appendChild(item);
  };

  const renderHardware = (data) => {
    const cpu = data.cpu || {};
    const cpuBox = $("hardware-cpu");
    cpuBox.replaceChildren();
    const cpuSummary = create("div", "hardware-detail-content hardware-detail-wide");
    addKV(cpuSummary, "Модель", cpu.model || "Не определена", true);
    addKV(cpuSummary, "Физические ядра", cpu.physical_cores ?? "Нет данных");
    addKV(cpuSummary, "Логические потоки", cpu.logical_threads ?? "Нет данных");
    addKV(cpuSummary, "Производитель", cpu.vendor || "Нет данных");
    addKV(cpuSummary, "Семейство / модель", [cpu.family, cpu.model_number, cpu.stepping].filter(Boolean).join(" / ") || "Нет данных");
    addKV(cpuSummary, "Кэш", cpu.cache || "Нет данных");
    addKV(cpuSummary, "Microcode", cpu.microcode || "Нет данных");
    cpuBox.appendChild(cpuSummary);

    const cores = Array.isArray(cpu.cores) ? cpu.cores : [];
    if (cores.length) {
      const wrap = create("div", "hardware-table-wrap");
      const table = create("table", "hardware-table");
      const head = create("thead");
      const headRow = create("tr");
      ["Поток", "Физическое ядро", "Загрузка", "Частота", "Governor"].forEach((label) => headRow.appendChild(create("th", "", label)));
      head.appendChild(headRow);
      const body = create("tbody");
      cores.forEach((core) => {
        const row = create("tr");
        [
          `CPU ${core.logical_id}`, core.core_id ?? "Нет данных",
          Number.isFinite(core.usage_percent) ? `${core.usage_percent.toFixed(1)}%` : "Нет данных",
          core.frequency_mhz ? `${Math.round(core.frequency_mhz)} MHz` : "Нет данных",
          core.governor || "Нет данных"
        ].forEach((value) => row.appendChild(create("td", "", value)));
        body.appendChild(row);
      });
      table.append(head, body);
      wrap.appendChild(table);
      cpuBox.appendChild(wrap);
    } else {
      cpuBox.appendChild(create("div", "hardware-empty", "Данные по отдельным потокам недоступны на этой платформе."));
    }

    const temperatures = Array.isArray(data.temperatures) ? data.temperatures : [];
    const tempBox = $("hardware-temps");
    tempBox.replaceChildren();
    if (!temperatures.length) tempBox.appendChild(create("div", "hardware-empty", "Температурные датчики не экспортируются системой."));
    temperatures.forEach((sensor) => {
      const item = create("div", "hardware-item");
      item.append(create("small", "", `${sensor.sensor || "SENSOR"} · ${sensor.label || "датчик"}`));
      item.appendChild(create("strong", "", `${Number(sensor.celsius).toFixed(1)} °C`));
      tempBox.appendChild(item);
    });

    const disks = Array.isArray(data.disks) ? data.disks : [];
    const diskBox = $("hardware-disks");
    diskBox.replaceChildren();
    if (!disks.length) diskBox.appendChild(create("div", "hardware-empty", "Физические накопители не обнаружены или недоступны."));
    disks.forEach((disk) => {
      const item = create("article", "hardware-item");
      item.append(create("small", "", `${disk.name || "DISK"} · ${disk.media_type || "тип не определён"}`));
      item.appendChild(create("strong", "", disk.model || "Модель не сообщается"));
      const metadata = [disk.vendor, formatBytes(disk.size_bytes), disk.removable ? "Съёмный" : "Внутренний"].filter(Boolean).join(" · ");
      item.appendChild(create("div", "hardware-partitions", metadata || "Нет данных"));
      const partitions = Array.isArray(disk.partitions) ? disk.partitions : [];
      if (partitions.length) {
        const partitionBox = create("div", "hardware-partitions");
        partitions.forEach((part) => {
          const usage = Number.isFinite(part.percent) ? ` · ${part.percent.toFixed(1)}%` : "";
          partitionBox.appendChild(create("div", "", `${part.name || "Раздел"} → ${part.mountpoint || "Нет данных"}${usage}`));
        });
        item.appendChild(partitionBox);
      }
      item.appendChild(create("div", "hardware-partitions", `Прочитано ${formatBytes(disk.read_bytes || 0)} · записано ${formatBytes(disk.write_bytes || 0)}`));
      diskBox.appendChild(item);
    });

    const devices = Array.isArray(data.pcie) ? data.pcie : [];
    const pcieBox = $("hardware-pcie");
    pcieBox.replaceChildren();
    if (!devices.length) pcieBox.appendChild(create("div", "hardware-empty", "PCI/PCIe устройства не обнаружены или сведения недоступны."));
    devices.forEach((device) => {
      const item = create("div", "hardware-item");
      item.append(create("small", "", `${device.address || "PCI"} · ${device.category || "Устройство"}`));
      item.appendChild(create("strong", "", device.name || `${device.vendor_id}:${device.device_id}`));
      item.appendChild(create("div", "hardware-partitions", `ID ${device.vendor_id || "Нет данных"}:${device.device_id || "Нет данных"} · драйвер ${device.driver || "не определён"}`));
      const link = create("div", "hardware-partitions", `Текущий link: ${device.link || "не сообщается"} · максимум: ${device.max_link || "не сообщается"}`);
      item.appendChild(link);
      pcieBox.appendChild(item);
    });
    setText("hardware-detail-status", `Инвентаризация обновлена ${new Date().toLocaleTimeString(window.VALMAC_I18N?.locale || "ru-RU")}. Часть характеристик зависит от того, что экспортирует ядро.`);
  };

  const loadHardwareDetails = async (force = false) => {
    if (hardwareLoading) return;
    if (!force && hardwareLoadedAt && Date.now() - hardwareLoadedAt < 20000) return;
    hardwareLoading = true;
    setText("hardware-detail-status", "Читаю сведения из /sys, /proc и системных датчиков…");
    try {
      const response = await fetch(`/api/hardware?_=${Date.now()}`, { cache: "no-store", credentials: "same-origin" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      renderHardware(data);
      hardwareLoadedAt = Date.now();
    } catch (error) {
      setText("hardware-detail-status", `Не удалось получить сведения: ${error.message}`);
      showError("Не удалось получить подробности оборудования.");
    } finally {
      hardwareLoading = false;
    }
  };

  const render = (data) => {
    const host = data.host || {};
    const metrics = data.metrics || {};
    const network = metrics.network || {};
    const hostname = host.hostname || "SERVER";
    setText("host-subtitle", `${host.os || "Linux"} · ${host.kernel || ""} · ${host.cpu_model || ""}`);
    setText("hero-hostname", hostname.toUpperCase());
    setText("sidebar-hostname", hostname.toUpperCase());
    setText("node-address", host.primary_ipv4 || "LAN IP не определён");
    setText("platform-model", host.platform_model || "Не определено");
    setText("cpu-value", Number(metrics.cpu_percent || 0).toFixed(1));
    setBar("cpu-bar", metrics.cpu_percent);
    setText("cpu-model", (host.cpu_model || "CPU").replace(/^Intel\(R\) /, "").replace(/^Intel /, ""));
    setText("cpu-cores", `${host.cpu_cores || "Нет данных"}C / ${host.cpu_threads || "Нет данных"}T`);
    setText("ram-value", Number(metrics.memory_percent || 0).toFixed(1));
    setBar("ram-bar", metrics.memory_percent);
    setText("ram-detail", `${formatBytes(metrics.memory_used)} / ${formatBytes(metrics.memory_total)}`);
    setText("disk-value", Number(metrics.disk_percent || 0).toFixed(1));
    setBar("disk-bar", metrics.disk_percent);
    setText("disk-detail", `${formatBytes(metrics.disk_used)} / ${formatBytes(metrics.disk_total)}`);
    setText("disk-device", metrics.disk_device || "/");
    setText("disk-free", `Свободно: ${formatBytes(metrics.disk_free)}`);

    const temperature = metrics.temperature;
    if (temperature && Number.isFinite(temperature.celsius)) {
      setText("temp-value", temperature.celsius.toFixed(1));
      setText("temp-detail", temperature.label || "Датчик обнаружен");
      setText("temp-state", temperature.celsius >= 80 ? "HIGH" : "NORMAL");
      $("temp-detail").className = `temp-status ${temperature.celsius >= 80 ? "warning" : "ok"}`;
    } else {
      setText("temp-value", "Нет данных");
      setText("temp-detail", "Датчик не обнаружен");
      setText("temp-state", "N/A");
      $("temp-detail").className = "temp-status";
    }

    const activeInterface = network.interface || host.network_interface || "нет интерфейса";
    setText("network-iface", activeInterface);
    setText("network-iface-foot", activeInterface);
    setText("rx-rate", `${Number(network.rx_mbps || 0).toFixed(2)} Mbps`);
    setText("tx-rate", `${Number(network.tx_mbps || 0).toFixed(2)} Mbps`);
    setText("hostname", hostname);
    setText("os-name", host.os || "Linux");
    setText("kernel", host.kernel || "Нет данных");
    setText("uptime", formatUptime(Number(host.uptime_seconds || 0)));
    setText("load-average", (metrics.load_average || []).map((value) => Number(value).toFixed(2)).join(" / ") || "Нет данных");

    history.cpu.push(Number(metrics.cpu_percent || 0));
    history.ram.push(Number(metrics.memory_percent || 0));
    if (history.cpu.length > 32) history.cpu.shift();
    if (history.ram.length > 32) history.ram.shift();
    drawSpark("cpu-spark", history.cpu);
    drawSpark("ram-spark", history.ram);

    const kumaInfo = data.uptime_kuma || {};
    const kumaConfigured = Boolean(kumaInfo.configured);
    document.body.classList.toggle("kuma-enabled", kumaConfigured);
    renderServices(data.services || [], host);
    const kumaLink = $("kuma-link");
    if (kumaLink) {
      const browserHost = window.location.hostname;
      const localHosts = new Set(["127.0.0.1", "localhost", "::1"]);
      const dashboardHost = host.primary_ipv4 || (browserHost && !localHosts.has(browserHost) ? browserHost : "");
      if (kumaConfigured && dashboardHost) {
        const kumaPort = (() => { try { return new URL(kumaInfo.base_url || "http://127.0.0.1:3001").port || "3001"; } catch (_error) { return "3001"; } })();
        kumaLink.href = `http://${dashboardHost}:${kumaPort}/dashboard`;
        kumaLink.hidden = false;
      } else {
        kumaLink.hidden = true;
      }
    }
    if (kumaConfigured) {
      setText("kuma-info", kumaInfo.ready
        ? "Показатели доступности за 24 часа. Status Page может кешировать данные до 5 минут."
        : (kumaInfo.message || "Не удалось получить данные необязательной интеграции."));
    }
    const summary = data.service_summary || {};
    const allUp = summary.total > 0 && summary.online === summary.total;
    const nodeDot = $("node-dot");
    if (nodeDot) nodeDot.style.background = allUp ? "var(--green)" : "var(--amber)";
    const hostStatus = $("host-status");
    if (hostStatus) {
      const statusText = hostStatus.querySelector("strong");
      const statusHint = hostStatus.querySelector("small");
      statusText.textContent = summary.total === 0 ? "МОНИТОРЫ НЕ НАСТРОЕНЫ" : (allUp ? "ВСЕ СЕРВИСЫ ДОСТУПНЫ" : `${summary.online || 0} / ${summary.total || 0} СЕРВИСОВ ONLINE`);
      statusText.style.color = allUp ? "var(--green)" : "var(--amber)";
      statusHint.textContent = "Состояния проверяются локально; история доступности доступна через необязательную интеграцию.";
    }

    refreshIntervalMs = Math.max(5000, Math.min(300000, Number(data.refresh_interval_seconds || 12) * 1000));
    setText("refresh-note", `АВТООБНОВЛЕНИЕ · ${Math.round(refreshIntervalMs / 1000)} СЕК`);
    const serverTime = data.timestamp ? new Date(data.timestamp) : new Date();
    const now = Number.isNaN(serverTime.getTime()) ? new Date() : serverTime;
    setText("updated-at", now.toLocaleTimeString(window.VALMAC_I18N?.locale || "ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
    setText("footer-time", now.toLocaleDateString(window.VALMAC_I18N?.locale || "ru-RU", { day: "2-digit", month: "short", year: "numeric" }));
    if (firstLoad) firstLoad = false;
  };

  const setAuthenticatedUI = (authenticated) => {
    isAuthenticated = Boolean(authenticated);
    document.body.classList.toggle("auth-required", !isAuthenticated);
    if ($("auth-gate")) $("auth-gate").hidden = isAuthenticated;
    if (!isAuthenticated) {
      window.clearTimeout(refreshTimer);
      if ($("settings-view")) $("settings-view").hidden = true;
      if ($("overview-view")) $("overview-view").hidden = true;
      csrfToken = "";
    } else {
      if ($("overview-view")) $("overview-view").hidden = false;
      if ($("settings-view")) $("settings-view").hidden = false;
    }
  };

  const requireLogin = () => {
    setAuthenticatedUI(false);
    setSettingsAuth(false);
    setConnectionState("stale", "SIGN IN");
    window.setTimeout(() => $("admin-username")?.focus(), 40);
  };

  const scheduleRefresh = (delay = refreshIntervalMs) => {
    window.clearTimeout(refreshTimer);
    refreshTimer = window.setTimeout(refresh, delay);
  };

  const refresh = async () => {
    if (refreshInFlight) return;
    refreshInFlight = true;
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    try {
      const response = await fetch(`/api/overview?_=${Date.now()}`, {
        cache: "no-store", credentials: "same-origin",
        headers: { "Cache-Control": "no-cache", "Pragma": "no-cache" }, signal: controller.signal
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error(`API вернул HTTP ${response.status}`);
      const data = await response.json();
      if (!data || !data.timestamp || !data.metrics || !data.host) throw new Error("API вернул неполные данные");
      render(data);
      lastSuccessfulUpdate = Date.now();
      setConnectionState("connected", "LIVE");
      $("error-toast")?.classList.remove("visible");
    } catch (error) {
      setConnectionState("stale", lastSuccessfulUpdate ? "STALE" : "OFFLINE");
      showError(`Нет свежих данных от сервера. Повторная попытка через ${Math.round(refreshIntervalMs / 1000)} секунд.`);
      console.error("VALMAC Sentinel Light refresh failed:", error);
      if (firstLoad) {
        setText("host-subtitle", "Нет соединения с API мониторинга");
        const status = $("host-status");
        if (status) status.querySelector("strong").textContent = "НЕТ ДАННЫХ";
      }
    } finally {
      window.clearTimeout(timeoutId);
      refreshInFlight = false;
      if (isAuthenticated) scheduleRefresh(refreshIntervalMs);
    }
  };

  const requestJSON = async (url, options = {}) => {
    const response = await fetch(url, { cache: "no-store", credentials: "same-origin", ...options });
    let data = {};
    try { data = await response.json(); } catch (_error) { /* response may be empty */ }
    if (response.status === 401 && url !== "/api/auth/login" && url !== "/api/auth/status") {
      requireLogin();
    }
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  };

  const postAdmin = (url, payload) => requestJSON(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
    body: JSON.stringify(payload)
  });

  const showView = (view) => {
    if (!isAuthenticated) {
      requireLogin();
      return;
    }
    const showSettings = view === "settings";
    $("overview-view").hidden = showSettings;
    $("settings-view").hidden = !showSettings;
    document.querySelectorAll(".nav-link").forEach((link) => {
      link.classList.toggle("active", (link.getAttribute("href") || "").slice(1) === view);
    });
    if (showSettings) checkAuthStatus();
    else if (view === "services" || view === "system") {
      const target = $(view);
      target?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  const setSettingsAuth = (authenticated) => {
    if ($("settings-auth")) $("settings-auth").hidden = authenticated;
    if ($("settings-content")) $("settings-content").hidden = !authenticated;
  };

  const checkAuthStatus = async () => {
    try {
      const status = await requestJSON("/api/auth/status");
      csrfToken = status.csrf_token || "";
      setAuthenticatedUI(Boolean(status.authenticated));
      setSettingsAuth(Boolean(status.authenticated));
      if (status.authenticated) {
        setAdminAccount(status.username || "");
        await loadSettings();
        await loadSessions();
      } else {
        window.setTimeout(() => $("admin-username")?.focus(), 40);
      }
      return Boolean(status.authenticated);
    } catch (error) {
      requireLogin();
      showError(`Не удалось проверить вход: ${error.message}`);
      return false;
    }
  };

  const translate = (value) => window.VALMAC_I18N?.t(value) || value;

  const formatSessionDate = (timestamp) => {
    const date = new Date(Number(timestamp) * 1000);
    if (Number.isNaN(date.getTime())) return translate("Нет данных");
    return date.toLocaleString(window.VALMAC_I18N?.locale || "en-US", {
      year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit"
    });
  };

  const describeSessionAgent = (userAgent) => {
    const value = String(userAgent || "");
    const browser = /Edg\//.test(value) ? "Microsoft Edge"
      : /Firefox\//.test(value) ? "Firefox"
      : /Chrome\//.test(value) ? "Google Chrome"
      : /Safari\//.test(value) && !/Chrome\//.test(value) ? "Safari"
      : translate("Неизвестный браузер");
    const platform = /Windows NT/i.test(value) ? "Windows"
      : /Android/i.test(value) ? "Android"
      : /iPhone|iPad|iPod/i.test(value) ? "iOS"
      : /Macintosh|Mac OS/i.test(value) ? "macOS"
      : /Linux/i.test(value) ? "Linux"
      : translate("Неизвестное устройство");
    const browserName = browser === "Google Chrome" ? "Google Chrome" : browser;
    return `${browserName} · ${platform}`;
  };

  const renderSessions = (sessions) => {
    const container = $("sessions-list");
    if (!container) return;
    container.replaceChildren();
    if (!Array.isArray(sessions) || sessions.length === 0) {
      container.appendChild(create("div", "sessions-empty", translate("Активных сессий нет.")));
      return;
    }
    sessions.forEach((session) => {
      const item = create("article", "session-item");
      const primary = create("div", "session-primary");
      const titleRow = create("div", "session-title-row");
      titleRow.appendChild(create("strong", "session-title", describeSessionAgent(session.user_agent)));
      if (session.current) titleRow.appendChild(create("span", "session-badge", translate("Это устройство")));
      if (session.persistent) titleRow.appendChild(create("span", "session-badge", translate("Запомненная сессия")));
      const metadata = create("div", "session-meta",
        `${translate("Создана")}: ${formatSessionDate(session.created_at)} · ${translate("Последняя активность")}: ${formatSessionDate(session.last_seen_at)}`);
      const expiry = create("div", "session-meta", `${translate("Истекает при бездействии")}: ${formatSessionDate(session.expires_at)} · ${translate("Предельный срок")}: ${formatSessionDate(session.absolute_expires_at)}`);
      primary.append(titleRow, metadata, expiry);
      const actions = create("div", "session-actions");
      if (!session.current) {
        const revoke = create("button", "session-revoke", translate("Завершить"));
        revoke.type = "button";
        revoke.addEventListener("click", async () => {
          revoke.disabled = true;
          try {
            await postAdmin("/api/auth/sessions/revoke", { session_id: session.id });
            await loadSessions();
            showFormResult("sessions-result", translate("Сессия завершена."), true);
          } catch (error) {
            revoke.disabled = false;
            showFormResult("sessions-result", error.message, false);
          }
        });
        actions.appendChild(revoke);
      }
      item.append(primary, actions);
      container.appendChild(item);
    });
  };

  const loadSessions = async () => {
    try {
      const result = await requestJSON("/api/auth/sessions");
      renderSessions(result.sessions || []);
    } catch (error) {
      if (error.message.includes("Требуется")) requireLogin();
      else showFormResult("sessions-result", `Не удалось загрузить сессии: ${error.message}`, false);
    }
  };

  const setAdminAccount = (username) => {
    $("current-admin-username").value = username;
    $("new-admin-username").value = username;
  };

  const loadSettings = async () => {
    try {
      savedSettings = await requestJSON("/api/settings");
      const currentLanguage = window.VALMAC_I18N?.language || "en";
      $("settings-language-select").value = currentLanguage;
      $("refresh-interval").value = String(savedSettings.refresh_interval_seconds || 12);
      $("kuma-base-url").value = savedSettings.uptime_kuma?.base_url || "http://127.0.0.1:3001";
      $("kuma-slug").value = savedSettings.uptime_kuma?.status_page_slug || "";
      renderMonitorSettings();
    } catch (error) {
      if (error.message.includes("Войдите") || error.message.includes("Требуется")) setSettingsAuth(false);
      else showError(`Не удалось загрузить настройки: ${error.message}`);
    }
  };

  const renderMonitorSettings = () => {
    const container = $("settings-monitor-list");
    container.replaceChildren();
    const services = savedSettings?.services || [];
    if (!services.length) {
      container.appendChild(create("div", "service-loading", "Мониторов пока нет. Используйте форму или поле добавления одной строкой выше."));
      return;
    }
    services.forEach((service) => {
      const item = create("div", "settings-monitor-item");
      const summary = create("div", "settings-monitor-summary");
      const image = safeImage(service.icon_url, service.name, "");
      if (image) summary.appendChild(image);
      const text = create("div");
      text.append(create("strong", "", service.name), create("small", "", `${service.kind.toUpperCase()} · ${service.description || "без описания"}${service.has_api_token ? " · API TOKEN СОХРАНЁН" : ""}`));
      summary.appendChild(text);
      const edit = create("button", "quiet-button", "Изменить");
      edit.type = "button";
      edit.addEventListener("click", () => openMonitorEditor(service));
      const remove = create("button", "quiet-button monitor-delete", "Удалить");
      remove.type = "button";
      remove.addEventListener("click", () => deleteMonitor(service.id, service.name));
      item.append(summary, edit, remove);
      container.appendChild(item);
    });
  };

  const resetMonitorForm = () => {
    $("monitor-form").reset();
    $("monitor-id").value = "";
    $("monitor-expected-value").value = "true";
    $("monitor-editor-title").textContent = "Новый монитор";
    $("monitor-clear-token").checked = false;
    $("token-hint").textContent = "Токен хранится только на сервере и не возвращается в браузер.";
    $("icon-preview").replaceChildren();
    updateMonitorKindFields();
    $("monitor-editor").hidden = false;
    $("monitor-test-result").textContent = "";
    $("monitor-editor").scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const updateMonitorKindFields = () => {
    const selected = $("monitor-kind").value;
    document.querySelectorAll(".kind-fields").forEach((field) => {
      field.hidden = field.dataset.kind !== selected;
    });
  };

  const openMonitorEditor = (service = null) => {
    resetMonitorForm();
    if (!service) return;
    $("monitor-editor-title").textContent = `Изменить: ${service.name}`;
    $("monitor-id").value = service.id || "";
    $("monitor-name").value = service.name || "";
    $("monitor-kind").value = service.kind || "http";
    $("monitor-description").value = service.description || "";
    $("monitor-icon").value = service.icon_url || "";
    $("monitor-link").value = service.url || "";
    $("monitor-kuma-id").value = service.uptime_monitor_id || "";
    $("monitor-kuma-name").value = service.uptime_monitor_name || "";
    $("monitor-target").value = service.kind === "http" ? (service.target || "") : "";
    $("monitor-host").value = service.host || "";
    $("monitor-port").value = service.port || "";
    $("monitor-unit").value = service.unit || "";
    $("monitor-api-target").value = service.kind === "json_api" ? (service.target || "") : "";
    $("monitor-value-path").value = service.value_path || "";
    $("monitor-value-label").value = service.value_label || "Показатель";
    $("monitor-value-unit").value = service.value_unit || "";
    $("monitor-status-path").value = service.status_path || "";
    $("monitor-expected-value").value = service.expected_value || "true";
    $("monitor-api-token").value = "";
    $("monitor-clear-token").checked = false;
    $("token-hint").textContent = service.has_api_token ? "Токен уже сохранён. Оставьте поле пустым, чтобы сохранить его без изменений." : "Токен хранится только на сервере и не возвращается в браузер.";
    updateMonitorKindFields();
    updateIconPreview();
  };

  const buildMonitorFromForm = () => {
    const kind = $("monitor-kind").value;
    const service = {
      id: $("monitor-id").value || undefined,
      name: $("monitor-name").value.trim(),
      description: $("monitor-description").value.trim(),
      kind,
      icon_url: $("monitor-icon").value.trim() || null,
      url: $("monitor-link").value.trim() || null,
      uptime_monitor_id: $("monitor-kuma-id").value.trim() || undefined,
      uptime_monitor_name: $("monitor-kuma-name").value.trim() || undefined
    };
    if (kind === "http") service.target = $("monitor-target").value.trim();
    if (kind === "tcp") {
      service.host = $("monitor-host").value.trim();
      service.port = Number($("monitor-port").value);
    }
    if (kind === "systemd") service.unit = $("monitor-unit").value.trim();
    if (kind === "json_api") {
      service.target = $("monitor-api-target").value.trim();
      service.value_path = $("monitor-value-path").value.trim();
      service.value_label = $("monitor-value-label").value.trim();
      service.value_unit = $("monitor-value-unit").value.trim();
      service.status_path = $("monitor-status-path").value.trim();
      service.expected_value = $("monitor-expected-value").value.trim() || "true";
      service.api_token = $("monitor-api-token").value;
      service.clear_api_token = $("monitor-clear-token").checked;
    }
    return service;
  };

  const saveMonitor = async (service) => {
    const services = [...(savedSettings?.services || [])];
    const index = services.findIndex((item) => item.id === service.id);
    if (index >= 0) services[index] = service;
    else services.push(service);
    await saveSettings({ services });
    $("monitor-editor").hidden = true;
    showFormResult("monitor-test-result", "Монитор сохранён.", true);
  };

  const deleteMonitor = async (id, name) => {
    if (!window.confirm(`Удалить монитор «${name}» из VALMAC? История в Uptime Kuma не удаляется.`)) return;
    const services = (savedSettings?.services || []).filter((item) => item.id !== id);
    try {
      await saveSettings({ services });
    } catch (error) { showError(`Не удалось удалить монитор: ${error.message}`); }
  };

  const saveSettings = async (overrides = {}) => {
    const payload = {
      refresh_interval_seconds: Number($("refresh-interval").value || savedSettings?.refresh_interval_seconds || 12),
      uptime_kuma: {
        base_url: $("kuma-base-url").value.trim(),
        status_page_slug: $("kuma-slug").value.trim()
      },
      services: savedSettings?.services || [],
      ...overrides
    };
    const result = await postAdmin("/api/settings", payload);
    savedSettings = result.settings;
    renderMonitorSettings();
    refreshIntervalMs = Number(savedSettings.refresh_interval_seconds || 12) * 1000;
    setText("refresh-note", `АВТООБНОВЛЕНИЕ · ${Math.round(refreshIntervalMs / 1000)} СЕК`);
    scheduleRefresh(0);
    return result;
  };

  const showFormResult = (id, message, success = false) => {
    const element = $(id);
    if (!element) return;
    element.textContent = message;
    element.className = `form-result ${success ? "success" : "error"}`;
  };

  const updateIconPreview = () => {
    const preview = $("icon-preview");
    preview.replaceChildren();
    const image = safeImage($("monitor-icon").value.trim(), "Предпросмотр иконки", "");
    if (image) preview.appendChild(image);
    else if ($("monitor-icon").value.trim()) preview.textContent = "Нужна HTTPS-ссылка на изображение.";
  };

  const updateBrandLogo = () => {
    const url = `/custom-logo?_=${Date.now()}`;
    [$("brand-logo"), $("settings-logo-preview")].filter(Boolean).forEach((image) => { image.src = url; });
    const favicon = document.querySelector('link[rel="icon"]');
    if (favicon) favicon.href = url;
  };

  const uploadBrandLogo = async (reset = false) => {
    const button = reset ? $("reset-logo-button") : $("upload-logo-button");
    button.disabled = true;
    try {
      let payload = { reset: true };
      if (!reset) {
        const file = $("logo-file").files?.[0];
        if (!file) throw new Error("Сначала выберите файл логотипа.");
        if (file.size > 2 * 1024 * 1024) throw new Error("Файл больше 2 МБ.");
        if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) throw new Error("Поддерживаются PNG, JPEG и WebP.");
        const dataUrl = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || ""));
          reader.onerror = () => reject(new Error("Не удалось прочитать файл."));
          reader.readAsDataURL(file);
        });
        payload = { mime: file.type, data: dataUrl.split(",", 2)[1] || "" };
      }
      await postAdmin("/api/logo", payload);
      updateBrandLogo();
      $("logo-file").value = "";
      showFormResult("logo-result", reset ? "Установлен логотип по умолчанию." : "Логотип сохранён в DATA.", true);
    } catch (error) {
      showFormResult("logo-result", error.message, false);
    } finally {
      button.disabled = false;
    }
  };

  // Navigation
  document.querySelectorAll(".nav-link").forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      const view = (link.getAttribute("href") || "#overview").slice(1);
      if (view === "settings") {
        showView("settings");
      } else {
        showView("overview");
        document.querySelectorAll(".nav-link").forEach((item) => {
          item.classList.toggle("active", (item.getAttribute("href") || "").slice(1) === view);
        });
        if (view === "services" || view === "system") {
          window.setTimeout(() => $(view)?.scrollIntoView({ behavior: "smooth", block: "start" }), 30);
        } else {
          window.scrollTo({ top: 0, behavior: "smooth" });
        }
      }
    });
  });

  // Auth and settings wiring
  $("login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const result = await requestJSON("/api/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: $("admin-username").value,
          password: $("admin-password").value,
          remember_me: $("remember-session").checked
        })
      });
      csrfToken = result.csrf_token || "";
      $("admin-password").value = "";
      setAuthenticatedUI(true);
      setSettingsAuth(true);
      setAdminAccount(result.username || $("admin-username").value);
      await loadSettings();
      await loadSessions();
      scheduleRefresh(0);
    } catch (error) { showFormResult("login-result", error.message, false); }
  });

  $("credentials-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const newPassword = $("new-admin-password").value;
    const confirmation = $("confirm-admin-password").value;
    if (newPassword !== confirmation) {
      setText("credentials-result", "Новые пароли не совпадают.");
      return;
    }
    if (newPassword && newPassword.length < 12) {
      setText("credentials-result", "Новый пароль должен содержать не менее 12 символов.");
      return;
    }
    try {
      const result = await postAdmin("/api/auth/credentials", {
        current_password: $("current-admin-password").value,
        new_username: $("new-admin-username").value,
        new_password: newPassword
      });
      csrfToken = result.csrf_token || "";
      setAdminAccount(result.username || $("new-admin-username").value);
      $("current-admin-password").value = "";
      $("new-admin-password").value = "";
      $("confirm-admin-password").value = "";
      setText("credentials-result", "Учётные данные обновлены. Остальные сессии завершены.");
      await loadSessions();
    } catch (error) {
      setText("credentials-result", `Не удалось обновить учётные данные: ${error.message}`);
    }
  });

  $("settings-login-button")?.addEventListener("click", () => requireLogin());

  $("refresh-sessions-button")?.addEventListener("click", () => loadSessions());
  $("revoke-other-sessions-button")?.addEventListener("click", async () => {
    const button = $("revoke-other-sessions-button");
    button.disabled = true;
    try {
      const result = await postAdmin("/api/auth/sessions/revoke-others", {});
      await loadSessions();
      showFormResult("sessions-result", `Завершено сессий: ${result.revoked}.`, true);
    } catch (error) {
      showFormResult("sessions-result", error.message, false);
    } finally {
      button.disabled = false;
    }
  });

  $("logout-button").addEventListener("click", async () => {
    try {
      await postAdmin("/api/auth/logout", {});
      csrfToken = "";
      requireLogin();
    } catch (error) { showError(`Не удалось выйти: ${error.message}`); }
  });

  $("general-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await saveSettings();
      showError("Настройки сохранены.");
    } catch (error) { showError(`Не удалось сохранить настройки: ${error.message}`); }
  });

  $("save-kuma-settings").addEventListener("click", async () => {
    const button = $("save-kuma-settings");
    button.disabled = true;
    try {
      await saveSettings();
      showFormResult("kuma-settings-result", "Настройки необязательной интеграции сохранены.", true);
    } catch (error) {
      showFormResult("kuma-settings-result", `Не удалось сохранить интеграцию: ${error.message}`, false);
    } finally {
      button.disabled = false;
    }
  });

  $("add-monitor-button").addEventListener("click", () => openMonitorEditor());
  $("cancel-monitor-edit").addEventListener("click", () => { $("monitor-editor").hidden = true; });
  $("monitor-kind").addEventListener("change", updateMonitorKindFields);
  $("monitor-icon").addEventListener("input", updateIconPreview);
  $("monitor-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await saveMonitor(buildMonitorFromForm());
    } catch (error) { showFormResult("monitor-test-result", error.message, false); }
  });

  $("test-monitor-button").addEventListener("click", async () => {
    const button = $("test-monitor-button");
    button.disabled = true;
    try {
      const result = await postAdmin("/api/test-monitor", buildMonitorFromForm());
      const item = result.result || {};
      const reading = item.reading ? ` · ${item.reading}` : "";
      showFormResult("monitor-test-result", `${statusLabel(item.status)} · ${item.detail || ""} · ${Number(item.latency_ms || 0).toFixed(0)} ms${reading}`, item.status === "up");
    } catch (error) { showFormResult("monitor-test-result", error.message, false); }
    finally { button.disabled = false; }
  });

  $("add-monitor-line-button").addEventListener("click", async () => {
    const button = $("add-monitor-line-button");
    button.disabled = true;
    try {
      const result = await postAdmin("/api/monitor-line", { line: $("monitor-line-input").value });
      savedSettings = result.settings;
      renderMonitorSettings();
      $("monitor-line-input").value = "";
      showFormResult("monitor-line-result", `Монитор сохранён: ${result.monitor_id}`, true);
    } catch (error) { showFormResult("monitor-line-result", error.message, false); }
    finally { button.disabled = false; }
  });

  $("upload-logo-button").addEventListener("click", () => uploadBrandLogo(false));
  $("reset-logo-button").addEventListener("click", () => uploadBrandLogo(true));

  // Hardware inventory is lazy-loaded only when the details expander is opened.
  $("hardware-details").addEventListener("toggle", () => {
    if ($("hardware-details").open) loadHardwareDetails(false);
  });
  $("hardware-refresh").addEventListener("click", () => loadHardwareDetails(true));

  // Refresh immediately when the page opens, returns from bfcache, or becomes visible.
  window.addEventListener("pageshow", () => {
    if (isAuthenticated) scheduleRefresh(0);
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && isAuthenticated) scheduleRefresh(0);
  });

  const bootstrap = async () => {
    updateBrandLogo();
    const authenticated = await checkAuthStatus();
    if (authenticated) scheduleRefresh(0);
  };
  bootstrap();
})();
