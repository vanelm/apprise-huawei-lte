"""
Apprise custom plugin for Huawei LTE HiLink SMS sending.

Example:
  huaweilte://777123456
  huaweilte://admin:password@/777123456
"""

from __future__ import annotations

import base64
import hashlib
import os
from html import escape
from datetime import datetime
from xml.etree import ElementTree

import requests
from apprise.decorators import notify
try:
    import phonenumbers
except ImportError:  # pragma: no cover
    phonenumbers = None


# Server-side defaults (set in Docker Compose / container env)
ENV_HOST = "HUAWEI_LTE_HOST"
ENV_DEFAULT_COUNTRY = "HUAWEI_LTE_DEFAULT_COUNTRY"
ENV_ALLOWED_COUNTRIES = "HUAWEI_LTE_ALLOWED_COUNTRIES"
DEFAULT_HOST = "192.168.8.1"

try:
    # In-tree import when bundled inside apprise/plugins
    from .base import NotifyBase
    from ..common import NotifyType
    from ..locale import gettext_lazy as _
except ImportError:  # pragma: no cover
    # External plugin import path (loaded via --plugin-path or APPRISE_PLUGIN_PATH)
    from apprise.plugins.base import NotifyBase

    try:
        from apprise.common import NotifyType
    except ImportError:
        class NotifyType:
            INFO = "info"

    try:
        from apprise.locale import gettext_lazy as _
    except ImportError:
        _ = lambda x: x


def _csv_values(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw = []
        for item in value:
            raw.extend(str(item).split(","))
    else:
        raw = str(value).split(",")
    return [part.strip() for part in raw if part and str(part).strip()]


def _default_host():
    return (os.environ.get(ENV_HOST) or DEFAULT_HOST).strip() or DEFAULT_HOST


def _looks_like_phone(value):
    """True if value is a phone-like token, not an IP/hostname."""
    s = str(value or "").strip()
    if not s:
        return False
    parts = s.split(".")
    if len(parts) == 4:
        try:
            if all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
                return False
        except ValueError:
            pass
    if any(ch.isalpha() for ch in s):
        return False
    digits = "".join(ch for ch in s if ch.isdigit())
    return len(digits) >= 6


def _resolve_host_and_targets(url_host, targets):
    """
    Modem host comes from HUAWEI_LTE_HOST (default 192.168.8.1).

    If the URL "host" looks like a phone number (huaweilte://777123456),
    treat it as the first target and use the env modem host.
    """
    env_host = _default_host()
    targets = [str(t).strip() for t in (targets or []) if str(t).strip()]
    host = (url_host or "").strip()
    if not host:
        return env_host, targets
    if _looks_like_phone(host):
        return env_host, list(dict.fromkeys([host] + targets))
    return host, targets


def _country_calling_code(region):
    if phonenumbers is None:
        return ""
    code = phonenumbers.country_code_for_region((region or "").upper())
    return str(code) if code else ""


def _normalize_allowed_countries(default_country, allowed_countries):
    countries = [c.upper() for c in _csv_values(allowed_countries)]
    # Default country is always allowed (for national numbers without country code)
    countries = [default_country.upper()] + countries
    return list(dict.fromkeys(countries))


def _phone_settings(qsd=None):
    """
    Resolve phone normalization settings from container env.

      - HUAWEI_LTE_DEFAULT_COUNTRY (default: CZ)
      - HUAWEI_LTE_ALLOWED_COUNTRIES (ISO codes, default: only default country)
    """
    qsd = qsd or {}
    default_country = str(
        qsd.get("default_country")
        or os.environ.get(ENV_DEFAULT_COUNTRY)
        or "CZ"
    ).upper()
    allowed_raw = qsd.get("allowed_countries")
    if allowed_raw in (None, ""):
        allowed_raw = os.environ.get(ENV_ALLOWED_COUNTRIES)
    allowed_countries = _normalize_allowed_countries(default_country, allowed_raw)
    return default_country, allowed_countries


def _normalize_phone_e164(raw_phone, default_country, allowed_countries):
    if phonenumbers is None:
        raise RuntimeError(
            "phonenumbers library is required (pip install phonenumbers)"
        )
    phone = str(raw_phone).strip()
    if not phone:
        raise ValueError("Empty phone number")

    has_plus = phone.startswith("+")
    digits = "".join(ch for ch in phone if ch.isdigit())
    if not digits:
        raise ValueError(f"Phone number has no digits: {raw_phone}")

    parsed = None
    if has_plus:
        parsed = phonenumbers.parse(f"+{digits}", None)
    else:
        # Digits may already include a country calling code of an allowed country
        # e.g. 420777123456 (CZ) or 79001234567 (RU)
        prefix_map = []
        for region in allowed_countries:
            code = _country_calling_code(region)
            if code:
                prefix_map.append((code, region))
        for code, _region in sorted(prefix_map, key=lambda x: len(x[0]), reverse=True):
            if digits.startswith(code) and len(digits) > len(code):
                parsed = phonenumbers.parse(f"+{digits}", None)
                break

        # Otherwise treat as national number in default country
        # e.g. 777123456 with DEFAULT_COUNTRY=CZ
        if parsed is None:
            parsed = phonenumbers.parse(digits, default_country)

    if not phonenumbers.is_possible_number(parsed):
        raise ValueError(f"Impossible phone number for region rules: {raw_phone}")

    region = phonenumbers.region_code_for_number(parsed)
    if not region or region.upper() not in {c.upper() for c in allowed_countries}:
        raise ValueError(
            f"Country not allowed ({region or 'unknown'} for {raw_phone}); "
            f"allowed: {allowed_countries}"
        )

    e164 = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    if not e164.startswith("+"):
        raise ValueError(f"Could not convert number to E.164: {raw_phone}")

    return e164


class NotifyHuaweiLTE(NotifyBase):
    """
    Send SMS notifications through Huawei HiLink LTE modems.
    """

    service_name = _("Huawei LTE SMS")
    service_url = "https://www.huawei.com"
    protocol = "huaweilte"
    secure_protocol = "huaweiltes"
    setup_url = "https://github.com/caronc/apprise/wiki/Notify_Custom"

    # HiLink is local-only, so disable warning-level throttling
    request_rate_per_sec = 0

    templates = (
        "{schema}://{targets}",
        "{schema}://{host}/{targets}",
        "{schema}://{user}:{password}@{targets}",
        "{schema}://{user}:{password}@{host}/{targets}",
        "{schema}://{user}:{password}@{host}:{port}/{targets}",
    )

    template_kwargs = {
        "to": {
            "name": _("Target phone number"),
            "prefix": "+",
        },
    }

    def __init__(
        self,
        host,
        user=None,
        password=None,
        port=None,
        targets=None,
        verify=True,
        default_country=None,
        allowed_countries=None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.user = user
        self.password = password
        self.port = port
        self.verify = self.parse_bool(verify, True)
        env_country, env_countries = _phone_settings()
        self.default_country = (default_country or env_country).upper()
        self.allowed_countries = (
            _normalize_allowed_countries(self.default_country, allowed_countries)
            if allowed_countries not in (None, "")
            else env_countries
        )
        self.host, self.targets = _resolve_host_and_targets(host, targets)

    def _xml_text(self, xml_text, *tags):
        root = ElementTree.fromstring(xml_text)
        for tag in tags:
            node = root.find(tag)
            if node is not None and node.text is not None:
                return node.text
        return None

    def _build_base_url(self):
        schema = "https" if self.protocol == self.secure_protocol else "http"
        if self.port:
            return f"{schema}://{self.host}:{self.port}"
        return f"{schema}://{self.host}"

    def _token_and_session(self, session, base_url):
        response = session.get(
            f"{base_url}/api/webserver/SesTokInfo",
            timeout=10,
            verify=self.verify,
        )
        response.raise_for_status()
        token = self._xml_text(response.text, "TokInfo")
        session_id = self._xml_text(response.text, "SesInfo")
        if not token or not session_id:
            raise RuntimeError("Missing token/session from /api/webserver/SesTokInfo")
        return token, session_id

    def _login(self, session, base_url, token):
        if not self.user or not self.password:
            return token

        pwd_b64_sha = base64.b64encode(
            hashlib.sha256(self.password.encode("utf-8")).digest()
        ).decode("ascii")
        login_digest = base64.b64encode(
            hashlib.sha256(f"{self.user}{pwd_b64_sha}{token}".encode("utf-8")).digest()
        ).decode("ascii")

        payload = (
            "<?xml version='1.0' encoding='UTF-8'?>"
            "<request>"
            f"<Username>{self.user}</Username>"
            f"<Password>{login_digest}</Password>"
            "<password_type>4</password_type>"
            "</request>"
        )

        response = session.post(
            f"{base_url}/api/user/login",
            data=payload.encode("utf-8"),
            headers={
                "Content-Type": "application/xml",
                "__RequestVerificationToken": token,
            },
            timeout=10,
            verify=self.verify,
        )
        response.raise_for_status()

        # Huawei typically rotates token after login
        new_token = (
            response.headers.get("__RequestVerificationTokenone")
            or response.headers.get("__RequestVerificationToken")
            or token
        )

        body = response.text.strip().lower()
        if "<error>" in body:
            raise RuntimeError(f"Login rejected by modem: {response.text}")

        return new_token

    def _send_sms(self, session, base_url, token, phone, text):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payload = (
            "<?xml version='1.0' encoding='UTF-8'?>"
            "<request>"
            "<Index>-1</Index>"
            f"<Phones><Phone>{phone}</Phone></Phones>"
            "<Sca></Sca>"
            f"<Content>{escape(text)}</Content>"
            f"<Length>{len(text)}</Length>"
            "<Reserved>1</Reserved>"
            f"<Date>{now}</Date>"
            "</request>"
        )

        response = session.post(
            f"{base_url}/api/sms/send-sms",
            data=payload.encode("utf-8"),
            headers={
                "Content-Type": "application/xml",
                "__RequestVerificationToken": token,
            },
            timeout=10,
            verify=self.verify,
        )
        response.raise_for_status()
        body = response.text.strip().lower()
        return "<ok" in body or "<response>ok</response>" in body or "<success>0</success>" in body

    def send(self, body, title="", notify_type=NotifyType.INFO, **kwargs):
        self.throttle()

        if not self.targets:
            self.logger.warning("Huawei LTE plugin: no target phone numbers specified")
            return False

        message = body if not title else f"{title}\n{body}"
        base_url = self._build_base_url()

        try:
            with requests.Session() as session:
                token, session_cookie = self._token_and_session(session, base_url)
                session.headers.update({"Cookie": session_cookie})
                token = self._login(session, base_url, token)

                failures = 0
                for raw_phone in self.targets:
                    try:
                        phone = _normalize_phone_e164(
                            raw_phone,
                            default_country=self.default_country,
                            allowed_countries=self.allowed_countries,
                        )
                    except Exception as exc:
                        failures += 1
                        self.logger.warning(
                            "Huawei LTE plugin: invalid phone '%s': %s",
                            raw_phone,
                            exc,
                        )
                        continue

                    if not self._send_sms(session, base_url, token, phone, message):
                        failures += 1
                        self.logger.warning(
                            "Huawei LTE plugin: failed to send SMS to %s", phone
                        )

                return failures == 0

        except Exception as exc:  # pragma: no cover
            self.logger.warning("Huawei LTE plugin error: %s", exc)
            return False

    def url(self, privacy=False, *args, **kwargs):
        params = self.url_parameters(privacy=privacy, *args, **kwargs)
        params.update({"verify": "yes" if self.verify else "no"})

        auth = ""
        if self.user:
            auth += self.pprint(self.user, privacy, safe="")
            if self.password is not None:
                auth += ":" + self.pprint(self.password, privacy, safe="")
            auth += "@"

        targets = "/".join(self.quote(t, safe="+") for t in self.targets)
        host = self.host if not self.port else f"{self.host}:{self.port}"
        suffix = f"/{targets}" if targets else ""

        return f"{self.protocol}://{auth}{host}{suffix}?{self.urlencode(params)}"

    @staticmethod
    def parse_url(url):
        results = NotifyBase.parse_url(url, verify_host=False)
        if not results:
            return results

        results["user"] = NotifyHuaweiLTE.unquote(results.get("user"))
        results["password"] = NotifyHuaweiLTE.unquote(results.get("password"))
        results["port"] = results.get("port")

        # targets can be passed as path parts: .../num1/num2
        targets = []
        path = results.get("fullpath", "").strip("/")
        if path:
            targets.extend([NotifyHuaweiLTE.unquote(x) for x in path.split("/") if x])

        # and/or query arg(s): ?to=+123,+456
        qsd = results.get("qsd", {})
        to_entries = qsd.get("to")
        if to_entries:
            if isinstance(to_entries, str):
                to_entries = [to_entries]
            for entry in to_entries:
                targets.extend(
                    [
                        NotifyHuaweiLTE.unquote(x.strip())
                        for x in str(entry).split(",")
                        if x.strip()
                    ]
                )

        host, targets = _resolve_host_and_targets(
            NotifyHuaweiLTE.unquote(results.get("host")),
            targets,
        )
        results["host"] = host
        results["targets"] = targets
        results["verify"] = NotifyHuaweiLTE.parse_bool(qsd.get("verify"), True)
        default_country, allowed_countries = _phone_settings(qsd)
        results["default_country"] = default_country
        results["allowed_countries"] = allowed_countries

        return results

    @property
    def url_identifier(self):
        return (
            self.protocol,
            self.host,
            self.port,
            tuple(self.targets),
        )

    def __len__(self):
        return max(1, len(self.targets))


# Compatibility aliases for Apprise custom plugin loaders that derive
# class names from module names differently.
class NotifyHuaweiLte(NotifyHuaweiLTE):
    pass


class NotifyHuawei_lte(NotifyHuaweiLTE):
    pass


class NotifyHuaweilte(NotifyHuaweiLTE):
    pass


def _meta_targets(meta):
    targets = []
    fullpath = (meta or {}).get("fullpath") or ""
    path = fullpath.strip("/")
    if path:
        targets.extend([part for part in path.split("/") if part])

    qsd = (meta or {}).get("qsd") or {}
    to_entries = qsd.get("to")
    if to_entries:
        if isinstance(to_entries, str):
            to_entries = [to_entries]
        for entry in to_entries:
            targets.extend([p.strip() for p in str(entry).split(",") if p.strip()])

    # keep order, remove duplicates
    return list(dict.fromkeys(targets))


def _post_sms(host, user, password, port, secure, verify, phone, text):
    scheme = "https" if secure else "http"
    base_url = f"{scheme}://{host}:{port}" if port else f"{scheme}://{host}"

    with requests.Session() as session:
        tok_resp = session.get(
            f"{base_url}/api/webserver/SesTokInfo", timeout=10, verify=verify
        )
        tok_resp.raise_for_status()

        root = ElementTree.fromstring(tok_resp.text)
        token = root.findtext("TokInfo")
        ses = root.findtext("SesInfo")
        if not token or not ses:
            raise RuntimeError("Missing TokInfo/SesInfo")
        session.headers.update({"Cookie": ses})

        if user and password:
            pwd_b64_sha = base64.b64encode(
                hashlib.sha256(password.encode("utf-8")).digest()
            ).decode("ascii")
            login_digest = base64.b64encode(
                hashlib.sha256(f"{user}{pwd_b64_sha}{token}".encode("utf-8")).digest()
            ).decode("ascii")
            login_payload = (
                "<?xml version='1.0' encoding='UTF-8'?>"
                "<request>"
                f"<Username>{user}</Username>"
                f"<Password>{login_digest}</Password>"
                "<password_type>4</password_type>"
                "</request>"
            )
            login_resp = session.post(
                f"{base_url}/api/user/login",
                data=login_payload.encode("utf-8"),
                headers={
                    "Content-Type": "application/xml",
                    "__RequestVerificationToken": token,
                },
                timeout=10,
                verify=verify,
            )
            login_resp.raise_for_status()
            token = (
                login_resp.headers.get("__RequestVerificationTokenone")
                or login_resp.headers.get("__RequestVerificationToken")
                or token
            )

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payload = (
            "<?xml version='1.0' encoding='UTF-8'?>"
            "<request>"
            "<Index>-1</Index>"
            f"<Phones><Phone>{phone}</Phone></Phones>"
            "<Sca></Sca>"
            f"<Content>{escape(text)}</Content>"
            f"<Length>{len(text)}</Length>"
            "<Reserved>1</Reserved>"
            f"<Date>{now}</Date>"
            "</request>"
        )
        sms_resp = session.post(
            f"{base_url}/api/sms/send-sms",
            data=payload.encode("utf-8"),
            headers={
                "Content-Type": "application/xml",
                "__RequestVerificationToken": token,
            },
            timeout=10,
            verify=verify,
        )
        sms_resp.raise_for_status()
        body = sms_resp.text.strip().lower()
        return (
            "<ok" in body
            or "<response>ok</response>" in body
            or "<success>0</success>" in body
        )


@notify(on="huaweilte", name="Huawei LTE SMS")
@notify(on="huaweiltes", name="Huawei LTE SMS (HTTPS)")
def huawei_lte_notify(body, title="", notify_type=None, meta=None, *args, **kwargs):
    meta = meta or {}
    user = meta.get("user")
    password = meta.get("password")
    port = meta.get("port")
    qsd = meta.get("qsd") or {}
    verify = str(qsd.get("verify", "yes")).lower() not in {"0", "no", "false", "off"}
    secure = str(meta.get("schema", "")).lower() == "huaweiltes"
    default_country, allowed_countries = _phone_settings(qsd)

    host, targets = _resolve_host_and_targets(meta.get("host"), _meta_targets(meta))
    if not host or not targets:
        return False

    message = body if not title else f"{title}\n{body}"

    for raw_phone in targets:
        try:
            phone = _normalize_phone_e164(
                raw_phone,
                default_country=default_country,
                allowed_countries=allowed_countries,
            )
        except Exception:
            return False
        if not _post_sms(
            host=host,
            user=user,
            password=password,
            port=port,
            secure=secure,
            verify=verify,
            phone=phone,
            text=message,
        ):
            return False

    return True
