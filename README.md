# Apprise Huawei LTE SMS Plugin

Custom Apprise plugin that sends SMS messages through a Huawei HiLink LTE modem (for example E3372).

This plugin was created to mirror the practical behavior of Home Assistant `notify.huawei_lte`: send a text notification to one or more phone numbers via the modem.

## Features

- Send SMS through Huawei HiLink API endpoint: `/api/sms/send-sms`
- Optional modem login (`user` / `password`)
- Multiple target numbers in one URL
- E.164 normalization using `phonenumbers`
- Modem host and country rules configured via **container env**
- Supports both HTTP and HTTPS schemas:
  - `huaweilte://` (HTTP)
  - `huaweiltes://` (HTTPS)

## File

- Plugin file: `huawei_lte.py`
- Main class: `NotifyHuaweiLTE`

## Server settings (env)

Set these once on the Apprise container:

| Variable | Default | Description |
|---|---|---|
| `HUAWEI_LTE_HOST` | `192.168.8.1` | Huawei HiLink modem address |
| `HUAWEI_LTE_DEFAULT_COUNTRY` | `CZ` | ISO country for national numbers without country code |
| `HUAWEI_LTE_ALLOWED_COUNTRIES` | *(empty)* | Extra allowed ISO countries (comma-separated). Default country is always allowed. |

Example:

```yaml
environment:
  - HUAWEI_LTE_HOST=192.168.8.1
  - HUAWEI_LTE_DEFAULT_COUNTRY=CZ
  - HUAWEI_LTE_ALLOWED_COUNTRIES=RU
```

Effective allow-list becomes: `CZ,RU`.

Then these numbers are all valid:

| Input | Result |
|---|---|
| `+79001234567` | `+79001234567` |
| `79001234567` | `+79001234567` |
| `+420777123456` | `+420777123456` |
| `420777123456` | `+420777123456` |
| `777123456` | `+420777123456` (national, via default `CZ`) |

Clean URLs (modem host comes from env):

```text
huaweilte://777123456
huaweilte://79001234567
huaweilte://+420777123456
```

## URL Formats

### Basic (no login)

`huaweilte://777123456`

### With login

`huaweilte://admin:password@777123456`

### Multiple targets in path

`huaweilte://777123456/79001234567`

### Multiple targets via query

`huaweilte://?to=777123456,79001234567`

### Optional explicit modem host override

`huaweilte://192.168.8.1/777123456`

### Optional explicit port

`huaweilte://admin:password@192.168.8.1:80/777123456`

### Disable TLS certificate verification (HTTPS)

`huaweiltes://777123456?verify=no`

## Dependency: `phonenumbers`

The plugin needs the Python package `phonenumbers`.

A one-off install inside a running container is temporary and disappears on recreate/update:

```bash
docker exec -it apprise pip install phonenumbers
```

### Recommended: custom image (survives updates)

```dockerfile
FROM caronc/apprise:latest
RUN pip install --no-cache-dir phonenumbers
```

```yaml
services:
  apprise:
    build: .
    # keep your existing env/volumes
```

Then:

```bash
docker compose build --no-cache apprise
docker compose up -d apprise
```

### Alternative: install on every container start

Only if you do not want a custom image. Do **not** call `/entrypoint.sh` (it does not exist in this image):

```yaml
command: >
  sh -c "pip install --no-cache-dir phonenumbers && exec apprise-api"
```

Slower startups; needs network access to PyPI.

## How to Load in Apprise API

```yaml
environment:
  - APPRISE_PLUGIN_PATHS=/plugin
  - HUAWEI_LTE_HOST=192.168.8.1
  - HUAWEI_LTE_DEFAULT_COUNTRY=CZ
  - HUAWEI_LTE_ALLOWED_COUNTRIES=RU
volumes:
  - /path/to/huawei_lte.py:/plugin/huawei_lte.py:ro
```

Mount the plugin into `/plugin` and set `APPRISE_PLUGIN_PATHS` (Apprise API).  
CLI Apprise uses `APPRISE_PLUGIN_PATH` / `--plugin-path` instead.

### CLI example

```bash
apprise \
  --plugin-path /path/to/huawei_lte.py \
  --title "LTE Alert" \
  --body "Internet connection is down" \
  "huaweilte://777123456"
```

### Python API example

```python
from apprise import Apprise, AppriseAsset

asset = AppriseAsset(plugin_paths="/path/to/huawei_lte.py")
apobj = Apprise(asset=asset)

apobj.add("huaweilte://777123456")
ok = apobj.notify(
    title="LTE Alert",
    body="Internet connection is down",
)
print("Sent:", ok)
```

## Message Composition

The plugin composes SMS text as:

- `title + "\n" + body` if a title is present
- `body` if title is empty

## Notes

- Some Huawei firmware variants may differ in authentication/token behavior.
- If sending fails, verify:
  - modem IP/port
  - user/password
  - that SMS is enabled and SIM can send SMS
  - that your firmware supports `/api/user/login` and `/api/sms/send-sms`

## Troubleshooting Tips

- Start with a single phone target first.
- Try the same modem account from the web UI to confirm credentials.
- If HTTPS fails due to certificate issues, test with `?verify=no`.
- If login is not required by your modem, try URL without credentials.
