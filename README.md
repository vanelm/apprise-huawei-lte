# Apprise Huawei LTE SMS Plugin

Custom Apprise plugin that sends SMS messages through a Huawei HiLink LTE modem (for example E3372).

This plugin was created to mirror the practical behavior of Home Assistant `notify.huawei_lte`: send a text notification to one or more phone numbers via the modem.

## Features

- Send SMS through Huawei HiLink API endpoint: `/api/sms/send-sms`
- Optional modem login (`user` / `password`)
- Multiple target numbers in one URL
- Supports both HTTP and HTTPS schemas:
  - `huawei_lte://` (HTTP)
  - `huawei_ltes://` (HTTPS)

## File

- Plugin file: `huawei_lte.py`
- Main class: `NotifyHuaweiLTE`

## URL Formats

### Basic (no login)

`huawei_lte://192.168.8.1/+1234567890`

### With login

`huawei_lte://admin:password@192.168.8.1/+1234567890`

### Multiple targets in path

`huawei_lte://admin:password@192.168.8.1/+1234567890/+10987654321`

### Multiple targets via query

`huawei_lte://admin:password@192.168.8.1?to=+1234567890,+10987654321`

### Optional explicit port

`huawei_lte://admin:password@192.168.8.1:80/+1234567890`

### Disable TLS certificate verification (HTTPS)

`huawei_ltes://admin:password@192.168.8.1/+1234567890?verify=no`

## How to Load in Apprise

You can load this plugin as an external custom plugin.

### CLI example

```bash
apprise \
  --plugin-path /path/to/huawei_lte.py \
  --title "LTE Alert" \
  --body "Internet connection is down" \
  "huawei_lte://admin:password@192.168.8.1/+1234567890"
```

### Python API example

```python
from apprise import Apprise, AppriseAsset

asset = AppriseAsset(plugin_paths="/path/to/huawei_lte.py")
apobj = Apprise(asset=asset)

apobj.add("huawei_lte://admin:password@192.168.8.1/+1234567890")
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
