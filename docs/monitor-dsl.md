# Monitor declaration format

The Settings page accepts one monitor declaration per line. The line is parsed with a shell-like tokenizer, but **is never executed as a command**.

## Grammar

```text
<type> key=value key="value with spaces"
```

IP addresses such as `192.168.1.50` in examples are placeholders, not default targets. Replace them with addresses from your own network.

Supported types:

- `http`
- `tcp`
- `systemd`
- `json_api` (aliases: `json`, `api`)

Supported common keys: `id`, `name`, `description`/`desc`, `url`, `icon`/`icon_url`, `uptime_monitor_id`/`kuma_id`, `uptime_monitor_name`/`kuma_name`.

### HTTP

```text
http id=web name="Web application" target=http://127.0.0.1:8080/health url=http://127.0.0.1:8080 icon=https://example.net/web.png
```

`target` is the address checked from the server. `url` is the optional link opened from the UI. `icon` must be HTTPS. HTTP monitor targets are restricted to private/local hosts and VALMAC does not follow redirects.

### TCP

```text
tcp id=ssh name=SSH host=127.0.0.1 port=22
```

Only local/private IPs and `localhost` are allowed. DNS hostnames are intentionally rejected to avoid turning the monitor into a network scanning or proxy feature.

### systemd

```text
systemd id=docker name="Docker Engine" unit=docker.service
```

VALMAC only runs `systemctl is-active <unit>` as the unprivileged service account. It does not start, stop, restart, or change the unit.

### JSON API / ESP32 / ESP8266

```text
json_api id=esp-office name="ESP32 Office" target=http://192.168.1.50/api/status value_path=sensors[0].temperature value_label=Температура value_unit=°C status_path=online expected_value=true api_token="YOUR_TOKEN"
```

Example response:

```json
{
  "online": true,
  "sensors": [
    {"temperature": 24.7}
  ]
}
```

- `target`: local HTTP(S) URL returning JSON, max response 256 KiB.
- `status_path`: optional path to the status value. If omitted, a valid HTTP 2xx JSON response is treated as UP.
- `expected_value`: string representation expected at `status_path`, compared case-insensitively. Default: `true`.
- `value_path`: optional path to a displayed reading.
- `value_label` and `value_unit`: text shown next to the reading.
- `api_token`: optional ASCII Bearer token. It is stored in DATA and is not included in settings API responses.

Paths support object keys separated by dots and numeric array indexes, e.g. `sensors[0].temperature`. For an API requiring a different authentication scheme or a non-JSON response, expose a small local adapter endpoint that returns this format.

### Editing an existing monitor from one line

A new declaration without `id` gets a generated ID. To update an existing monitor, include its exact ID:

```text
json_api id=esp-office name="ESP32 Office" target=http://192.168.1.50/api/status value_path=temperature value_label=Температура value_unit=°C status_path=online
```

If the `id` matches an existing JSON API monitor and `api_token` is omitted, the previous token is retained. The form editor has an explicit checkbox for clearing it.

## Limits

- Maximum 32 monitors.
- Names up to 60 characters; descriptions up to 120.
- Monitor declaration up to 4096 characters.
- JSON response max 256 KiB; API token max 512 ASCII characters.
- Icon URL must use HTTPS. User logo uploads accept PNG/JPEG/WebP up to 2 MiB; SVG is rejected.
