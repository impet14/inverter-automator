import os
import sys
import logging
import time
import json
import base64
import struct
import hashlib
import threading
from datetime import datetime
from urllib.parse import quote
import pytz
import requests

# --- Logging Configuration ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger("inverter-debug")

# --- Configuration ---
MAX_RETRIES = int(os.environ.get("INVERTER_MAX_RETRIES", "3"))
REQUEST_TIMEOUT = int(os.environ.get("INVERTER_REQUEST_TIMEOUT", "60"))

# Device Constants (Configurable via environment variables with defaults)
DEFAULT_PN = "Q0029389993714"
DEFAULT_SN = "Q002938999371409AD05"
DEFAULT_DEVCODE = "2477"
DEFAULT_DEVADDR = "5"

DEFAULT_TIMEZONE = "Asia/Bangkok"
DEFAULT_BILLING_SKIP_DAYS = "24,25,26"

DEFAULT_BASE_URL = "http://android.shinemonitor.com/public/"
DEFAULT_COMPANY_KEY = "bnrl_frRFjEz8Mkn"
DEFAULT_AUTH_ACTION = "authSource"
CLIENT_SUFFIX = "&source=1&_app_client_=android&_app_id_=com.eybond.smartclient.ess&_app_version_=3.43.0.1"

# ShineMonitor error codes that indicate an expired/invalid session token, salt, or signature
AUTH_ERROR_CODES = {4, 5, 10, 11, 12, 13, 14}

# Legacy static URL signatures (fallback only when SHINEMONITOR_USERNAME/PASSWORD and INVERTER_SECRET are not set)
LEGACY_STATIC_SIGNS = {
    'read-status': ("5e19204eda29cb35c95e9f661d9887a70baa487c", "1771039412410"),
    'set-solar': ("f641c3f877283488a6e0a9c4e2fd52ca7fe268cd", "1771039559330"),
    'set-sbu': ("8e31da38ae8b3878bc5bbd552b76616f1111d25d", "1771039708297"),
}

ACTION_DESCRIPTIONS = {
    'read-status': "Read Output Priority Status",
    'set-solar': "Set priority to SOLAR (val=1)",
    'set-sbu': "Set priority to SBU (val=2)",
}

# Thread-safe in-memory session cache for dynamic login
_auth_lock = threading.Lock()
_cached_session = {
    "token": None,
    "secret": None,
    "expires_at": 0.0,
    "last_auth_at": None,
    "last_auth_error": None,
}


def _env(key: str, default: str = "") -> str:
    """Reads an environment variable and strips accidental leading/trailing whitespace."""
    val = os.environ.get(key)
    if val is None:
        return default
    stripped = val.strip()
    return stripped if stripped else default


def _sha1_hex(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _to_float(val, default=None):
    if val is None:
        return default
    try:
        return float(str(val).strip())
    except Exception:
        return default


def _to_int(val, default=None):
    f = _to_float(val, None)
    return int(round(f)) if f is not None else default


def get_base_url() -> str:
    url = _env("SHINEMONITOR_BASE_URL", DEFAULT_BASE_URL)
    return url if url.endswith("/") else url + "/"


def get_device_config() -> dict:
    return {
        "pn": _env("INVERTER_PN", DEFAULT_PN),
        "sn": _env("INVERTER_SN", DEFAULT_SN),
        "devcode": _env("INVERTER_DEVCODE", DEFAULT_DEVCODE),
        "devaddr": _env("INVERTER_DEVADDR", DEFAULT_DEVADDR),
    }


def _dev_params() -> str:
    dev = get_device_config()
    return f"&sn={dev['sn']}&pn={dev['pn']}&devcode={dev['devcode']}&devaddr={dev['devaddr']}"


def get_action_tail(action: str) -> str:
    """Builds the canonical ShineMonitor action query tail (used both for SHA-1 signing and URL)."""
    dp = _dev_params()

    if action == "read-status":
        return f"&action=queryDeviceCtrlValue{dp}&id=los_output_source_priority&i18n=en_US{CLIENT_SUFFIX}"
    if action == "set-solar":
        return f"&action=ctrlDevice{dp}&id=los_output_source_priority&val=1&i18n=en_US{CLIENT_SUFFIX}"
    if action == "set-sbu":
        return f"&action=ctrlDevice{dp}&id=los_output_source_priority&val=2&i18n=en_US{CLIENT_SUFFIX}"
    raise ValueError(f"Unknown action '{action}'")


def get_auth_mode() -> str:
    """Determines which authentication mode is configured."""
    if _env("SHINEMONITOR_USERNAME") and _env("SHINEMONITOR_PASSWORD"):
        return "dynamic_login"
    if _env("INVERTER_TOKEN") and _env("INVERTER_SECRET"):
        return "token_secret"
    if _env("INVERTER_TOKEN"):
        return "legacy_static"
    return "unconfigured"


def get_auth_status() -> dict:
    """Returns non-sensitive authentication status metadata for dashboard & diagnostics."""
    mode = get_auth_mode()
    with _auth_lock:
        now = time.time()
        expires_at = _cached_session["expires_at"]
        session_valid = bool(_cached_session["token"] and _cached_session["secret"] and now < expires_at)
        ttl_seconds = max(0, int(expires_at - now)) if session_valid else 0
        last_auth_at = _cached_session["last_auth_at"]
        last_auth_error = _cached_session["last_auth_error"]

    mode_labels = {
        "dynamic_login": "Dynamic Auto-Login (SHA-1)",
        "token_secret": "Token + Secret (Dynamic SHA-1)",
        "legacy_static": "Legacy Static Sign (May fail with ERR_SIGN)",
        "unconfigured": "Not Configured",
    }

    return {
        "mode": mode,
        "label": mode_labels.get(mode, mode),
        "is_dynamic": mode in ("dynamic_login", "token_secret"),
        "session_cached": session_valid,
        "session_ttl_seconds": ttl_seconds,
        "last_auth_at": last_auth_at,
        "last_auth_error": last_auth_error,
        "base_url": get_base_url(),
    }


def invalidate_session():
    """Clears cached dynamic auth session so the next request re-authenticates."""
    with _auth_lock:
        _cached_session["token"] = None
        _cached_session["secret"] = None
        _cached_session["expires_at"] = 0.0


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Linux; Android 16; 2312FPCA6G Build/BP2A.250605.031.A3; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/144.0.7559.132 Mobile Safari/537.36',
        'X-Requested-With': 'com.eybond.smartclient.ess'
    })
    return session


def authenticate_dynamic(force_refresh: bool = False) -> tuple:
    """
    Logs in to ShineMonitor/SmartESS via `action=authSource` using SHA-1 signing
    and caches the returned (token, secret) until shortly before expiry.
    Returns (token, secret, error_message).
    """
    username = _env("SHINEMONITOR_USERNAME")
    password = _env("SHINEMONITOR_PASSWORD")
    company_key = _env("SHINEMONITOR_COMPANY_KEY", DEFAULT_COMPANY_KEY)
    auth_action = _env("SHINEMONITOR_AUTH_ACTION", DEFAULT_AUTH_ACTION)

    if not username or not password:
        return None, None, "SHINEMONITOR_USERNAME or SHINEMONITOR_PASSWORD not set"

    with _auth_lock:
        now = time.time()
        if (
            not force_refresh
            and _cached_session["token"]
            and _cached_session["secret"]
            and now < _cached_session["expires_at"] - 300
        ):
            return _cached_session["token"], _cached_session["secret"], None

        salt = str(int(time.time() * 1000))
        pwd_sha1 = _sha1_hex(password)
        encoded_usr = quote(username, safe="@._-")
        action_tail = f"&action={auth_action}&usr={encoded_usr}&company-key={company_key}{CLIENT_SUFFIX}"
        sign = _sha1_hex(salt + pwd_sha1 + action_tail)

        base_url = get_base_url()
        url = f"{base_url}?sign={sign}&salt={salt}{action_tail}"
        session = make_session()

        try:
            logger.info(f"Authenticating dynamically with ShineMonitor ({auth_action})...")
            resp = session.get(url, timeout=REQUEST_TIMEOUT)
            try:
                data = resp.json()
            except Exception:
                data = {"raw_text": resp.text}

            if resp.ok and data.get("err") == 0 and isinstance(data.get("dat"), dict):
                dat = data["dat"]
                token = str(dat.get("token", "")).strip()
                secret = str(dat.get("secret", "")).strip()
                expire = int(dat.get("expire", 86400) or 86400)

                if token and secret:
                    _cached_session["token"] = token
                    _cached_session["secret"] = secret
                    _cached_session["expires_at"] = time.time() + min(expire, 43200)
                    _cached_session["last_auth_at"] = datetime.now(pytz.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
                    _cached_session["last_auth_error"] = None
                    logger.info(f"ShineMonitor dynamic authentication succeeded (token expires in {expire}s).")
                    return token, secret, None

            err_desc = data.get("desc", str(data))
            err_code = data.get("err", resp.status_code)
            err_msg = f"ShineMonitor login failed (err={err_code}): {err_desc}"
            _cached_session["last_auth_error"] = err_msg
            logger.error(err_msg)
            return None, None, err_msg

        except Exception as e:
            err_msg = f"ShineMonitor login exception: {e}"
            _cached_session["last_auth_error"] = err_msg
            logger.error(err_msg)
            return None, None, err_msg


def build_signed_request_url(action: str, force_reauth: bool = False) -> tuple:
    """
    Constructs a fully signed ShineMonitor request URL using the best available auth mode.
    Returns (url, auth_mode, error_message).
    """
    mode = get_auth_mode()
    base_url = get_base_url()
    action_tail = get_action_tail(action)

    if mode == "dynamic_login":
        token, secret, err = authenticate_dynamic(force_refresh=force_reauth)
        if err:
            return None, mode, err
        salt = str(int(time.time() * 1000))
        sign = _sha1_hex(salt + secret + token + action_tail)
        url = f"{base_url}?sign={sign}&salt={salt}&token={token}{action_tail}"
        return url, mode, None

    if mode == "token_secret":
        token = _env("INVERTER_TOKEN")
        secret = _env("INVERTER_SECRET")
        salt = str(int(time.time() * 1000))
        sign = _sha1_hex(salt + secret + token + action_tail)
        url = f"{base_url}?sign={sign}&salt={salt}&token={token}{action_tail}"
        return url, mode, None

    if mode == "legacy_static":
        token = _env("INVERTER_TOKEN")
        sign, salt = LEGACY_STATIC_SIGNS[action]
        url = f"{base_url}?sign={sign}&salt={salt}&token={token}{action_tail}"
        return url, mode, None

    return (
        None,
        mode,
        "No inverter credentials found. Set SHINEMONITOR_USERNAME & SHINEMONITOR_PASSWORD (recommended) or INVERTER_TOKEN.",
    )


def get_billing_skip_days() -> list:
    raw = _env("BILLING_SKIP_DAYS", DEFAULT_BILLING_SKIP_DAYS)
    days = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            d = int(part)
            if 1 <= d <= 31 and d not in days:
                days.append(d)
    return sorted(days)


def get_billing_days_cron_expr() -> str:
    """Returns comma-separated day numbers for billing period (e.g. '24,25,26')."""
    days = get_billing_skip_days()
    return ",".join(str(d) for d in days)


def get_normal_days_cron_expr() -> str:
    """Returns comma-separated non-billing day numbers (e.g. '1,2,...,23,27,...,31')."""
    billing = set(get_billing_skip_days())
    normal = [str(d) for d in range(1, 32) if d not in billing]
    return ",".join(normal)


def is_billing_skip_day(tz_name=None) -> tuple:
    """Checks if today is within billing period dates (default 24th–26th in Asia/Bangkok)."""
    tz_name = tz_name or _env("TIMEZONE", DEFAULT_TIMEZONE)
    try:
        tz = pytz.timezone(tz_name)
    except Exception:
        tz = pytz.UTC
    now = datetime.now(tz)
    skip_days = get_billing_skip_days()
    return (now.day in skip_days, now.day)


def parse_priority_value(raw_val):
    """Maps a numeric or text priority value to a normalized dict."""
    if raw_val is None:
        return None
    val_str = str(raw_val).strip()
    val_lower = val_str.lower()

    if val_lower in ("1", "solar", "sol", "solar first"):
        return {"val": 1, "name": "SOLAR", "description": "Solar First", "icon": "☀️"}
    if val_lower in ("2", "sbu", "solar-battery-utility", "sbu priority"):
        return {"val": 2, "name": "SBU", "description": "Solar-Battery-Utility", "icon": "🔋"}
    if val_lower in ("0", "utility", "uti", "utility first", "usb"):
        return {"val": 0, "name": "UTILITY", "description": "Utility First", "icon": "🔌"}
    if val_str:
        return {"val": val_str, "name": val_str.upper(), "description": f"Output Priority: {val_str}", "icon": "⚡"}
    return None


def parse_priority_mode(data):
    """Extracts human-readable priority mode from ShineMonitor JSON response (numeric or text)."""
    if not isinstance(data, dict):
        return None
    dat = data.get("dat")
    raw_val = None
    if isinstance(dat, list) and len(dat) > 0 and isinstance(dat[0], dict):
        raw_val = dat[0].get("val")
    elif isinstance(dat, dict):
        raw_val = dat.get("val")
    return parse_priority_value(raw_val)


def _escape_html(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def get_notification_status() -> dict:
    """Returns non-sensitive notification channel configuration for dashboard diagnostics."""
    tg_ok = bool(_env("TELEGRAM_BOT_TOKEN") and _env("TELEGRAM_CHAT_ID"))
    line_ok = bool(_env("LINE_CHANNEL_ACCESS_TOKEN") and _env("LINE_USER_ID"))
    line_crit_only = _env("LINE_CRITICAL_ONLY", "false").lower() in ("true", "1", "yes")
    if tg_ok and line_ok:
        primary = "Telegram (Unlimited) + LINE" + (" (Critical Only)" if line_crit_only else "")
    elif tg_ok:
        primary = "Telegram Bot API (Unlimited Free)"
    elif line_ok:
        primary = "LINE Messaging API (200-300/mo Free)"
    else:
        primary = "Unconfigured"
    return {
        "telegram_configured": tg_ok,
        "line_configured": line_ok,
        "line_critical_only": line_crit_only,
        "primary_channel": primary,
    }


def send_telegram_message(message: str, parse_mode: str = "HTML", silent: bool = False) -> bool:
    """Sends a free, unlimited push notification via Telegram Bot API."""
    bot_token = _env("TELEGRAM_BOT_TOKEN")
    chat_ids_raw = _env("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_ids_raw:
        return False

    chat_ids = [c.strip() for c in chat_ids_raw.split(",") if c.strip()]
    if not chat_ids:
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    any_ok = False
    for cid in chat_ids:
        payload = {
            "chat_id": cid,
            "text": message[:4000],
            "disable_notification": bool(silent),
            "disable_web_page_preview": True,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        try:
            r = requests.post(url, json=payload, timeout=15)
            if r.ok and (r.json() or {}).get("ok"):
                any_ok = True
            else:
                # Fallback to plain text if HTML formatting ever fails
                if parse_mode:
                    payload.pop("parse_mode", None)
                    r2 = requests.post(url, json=payload, timeout=15)
                    if r2.ok and (r2.json() or {}).get("ok"):
                        any_ok = True
                        continue
                logger.error(f"Telegram API error (chat {cid}): HTTP {r.status_code} {r.text[:200]}")
        except Exception as e:
            logger.error(f"Telegram notification failed (chat {cid}): {e}")
    return any_ok


def send_line_message(message: str) -> bool:
    """Sends a text push notification to LINE Messaging API."""
    line_token = _env('LINE_CHANNEL_ACCESS_TOKEN')
    line_user_id = _env('LINE_USER_ID')

    if not line_token or not line_user_id:
        logger.debug("LINE credentials missing; skipping LINE notification.")
        return False

    url = "https://api.line.me/v2/bot/message/push"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {line_token}"}
    payload = {"to": line_user_id, "messages": [{"type": "text", "text": message[:4900]}]}

    try:
        r = requests.post(url, headers=headers, json=payload, timeout=15)
        if not r.ok:
            logger.error(f"LINE API returned HTTP {r.status_code}: {r.text}")
            return False
        return True
    except Exception as e:
        logger.error(f"LINE Notification Failed: {e}")
        return False


def send_notification(message: str, severity: str = "info", html_message: str = None) -> dict:
    """
    Multi-Channel Smart Notification Router:
      - Telegram Bot API: Always sends (100% free & unlimited) when configured.
      - LINE Messaging API: Respects LINE_CRITICAL_ONLY=true to preserve monthly quota
        (only sends severity='critical' alerts to LINE while routine events go to Telegram).
    """
    sev = (severity or "info").strip().lower()
    tg_configured = bool(_env("TELEGRAM_BOT_TOKEN") and _env("TELEGRAM_CHAT_ID"))
    line_configured = bool(_env("LINE_CHANNEL_ACCESS_TOKEN") and _env("LINE_USER_ID"))
    line_crit_only = _env("LINE_CRITICAL_ONLY", "false").lower() in ("true", "1", "yes")

    results = {"severity": sev, "telegram": None, "line": None}

    if tg_configured:
        tg_text = html_message if html_message else _escape_html(message)
        results["telegram"] = send_telegram_message(tg_text, parse_mode="HTML", silent=(sev == "info"))

    if line_configured:
        if line_crit_only and sev != "critical":
            results["line"] = "skipped_quota_saver"
        else:
            results["line"] = send_line_message(message)

    return results


def send_line_debug(action_desc, status_code, response_data, is_success=True, extra_note=None):
    """Sends inverter task notifications via Multi-Channel Smart Router (Telegram + LINE)."""
    icon = "✅" if is_success else "❌"
    severity = "info" if is_success else "critical"

    try:
        formatted_json = json.dumps(response_data, indent=2, ensure_ascii=False)
    except Exception:
        formatted_json = str(response_data)

    parts = [f"{icon} Inverter Task: {action_desc}"]
    if extra_note:
        parts.append("----------------------")
        parts.append(extra_note.strip())
    parts.append("----------------------")
    parts.append(f"HTTP Status: {status_code}")
    parts.append(f"Body:\n{formatted_json}")
    plain_msg = "\n".join(parts)

    # Clean HTML card for Telegram
    tg_lines = [f"<b>{_escape_html(icon + ' ' + action_desc)}</b>"]
    if extra_note:
        tg_lines.append("")
        tg_lines.append(_escape_html(extra_note.strip()))
    tg_lines.append("")
    tg_lines.append(f"<code>HTTP {status_code} | err={response_data.get('err', 'n/a') if isinstance(response_data, dict) else 'n/a'}</code>")
    if not is_success:
        tg_lines.append(f"<pre>{_escape_html(formatted_json[:800])}</pre>")

    send_notification(plain_msg, severity=severity, html_message="\n".join(tg_lines))


def call_raw_action(api_action: str, extra_params: str = "", timeout: int = 25) -> dict:
    """
    Executes any read-only ShineMonitor/DessMonitor API action using dynamic SHA-1 signing.
    Automatically re-authenticates once if an auth/sign error occurs.
    """
    mode = get_auth_mode()
    if mode not in ("dynamic_login", "token_secret"):
        return {
            "success": False,
            "error": "Dynamic auth (SHINEMONITOR_USERNAME & SHINEMONITOR_PASSWORD) is required for extended API queries."
        }

    base_url = get_base_url()
    action_tail = f"&action={api_action}{extra_params}&i18n=en_US{CLIENT_SUFFIX}"
    session = make_session()

    for attempt in range(1, 3):
        if mode == "dynamic_login":
            token, secret, err = authenticate_dynamic(force_refresh=(attempt > 1))
            if err:
                return {"success": False, "error": err, "api_action": api_action}
        else:
            token = _env("INVERTER_TOKEN")
            secret = _env("INVERTER_SECRET")

        salt = str(int(time.time() * 1000))
        sign = _sha1_hex(salt + secret + token + action_tail)
        url = f"{base_url}?sign={sign}&salt={salt}&token={token}{action_tail}"

        try:
            resp = session.get(url, timeout=timeout)
            try:
                data = resp.json()
            except Exception:
                data = {"raw_text": resp.text}

            if resp.ok and data.get("err") == 0:
                return {"success": True, "api_action": api_action, "data": data.get("dat"), "raw": data}

            if mode == "dynamic_login" and data.get("err") in AUTH_ERROR_CODES and attempt == 1:
                invalidate_session()
                continue

            return {
                "success": False,
                "api_action": api_action,
                "status_code": resp.status_code,
                "err": data.get("err"),
                "desc": data.get("desc"),
                "raw": data
            }
        except Exception as e:
            return {"success": False, "api_action": api_action, "error": str(e)}

    return {"success": False, "api_action": api_action, "error": "Max attempts reached"}


def parse_raw_modbus_blocks(raw_b64: str) -> dict:
    """
    Decodes Eybond queryDeviceLastRawData base64 register blocks.
    Format per block: [uint16 BE start_reg][uint16 BE end_reg][uint16 LE values...]
    On PowMr POW-HVM6.2M-48V-N (devcode=2477), this contains Modbus registers 4501..4561,
    including Register 4557 (Inverter Temperature °C) and Register 4517 (DC Bus Voltage V).
    """
    if not raw_b64:
        return {}
    try:
        raw = base64.b64decode(raw_b64)
    except Exception:
        return {}

    regs = {}
    i = 0
    while i + 4 <= len(raw):
        start_reg = struct.unpack(">H", raw[i:i + 2])[0]
        end_reg = struct.unpack(">H", raw[i + 2:i + 4])[0]
        count = end_reg - start_reg + 1
        i += 4
        if count <= 0 or i + count * 2 > len(raw):
            break
        for idx in range(count):
            regs[start_reg + idx] = struct.unpack("<H", raw[i + idx * 2:i + idx * 2 + 2])[0]
        i += count * 2
    return regs


def fetch_raw_registers() -> dict:
    """Fetches and decodes raw Modbus registers (4501..4561) via queryDeviceLastRawData."""
    dp = _dev_params()
    res = call_raw_action("queryDeviceLastRawData", dp, timeout=15)
    if not res.get("success") or not isinstance(res.get("data"), dict):
        return {"success": False, "regs": {}, "error": res.get("error") or res.get("desc")}

    raw_b64 = res["data"].get("dat", "")
    regs = parse_raw_modbus_blocks(raw_b64)

    # Register 4557: PowMr HVM internal temperature sensor (°C, signed int16)
    temp_raw = regs.get(4557)
    inverter_temp_c = None
    if temp_raw is not None:
        temp_signed = temp_raw - 65536 if temp_raw >= 32768 else temp_raw
        if -20 <= temp_signed <= 130:
            inverter_temp_c = temp_signed

    # Register 4517: Internal DC Bus Voltage (V)
    bus_raw = regs.get(4517)
    bus_voltage = float(bus_raw) if (bus_raw is not None and 0 < bus_raw <= 1000) else None

    return {
        "success": bool(regs),
        "gts": res["data"].get("gts"),
        "inverter_temp_c": inverter_temp_c,
        "bus_voltage": bus_voltage,
        "reg_count": len(regs),
        "regs": regs,
    }


def fetch_live_telemetry(tz_name=None) -> dict:
    """
    Queries live inverter telemetry via querySPDeviceLastData + queryDeviceParsEs (cloud-cached,
    zero EEPROM wear) and returns normalized metrics for dashboard & safety automations.
    """
    dp = _dev_params()
    tz_name = tz_name or _env("TIMEZONE", DEFAULT_TIMEZONE)
    try:
        tz = pytz.timezone(tz_name)
    except Exception:
        tz = pytz.UTC

    sp_res = call_raw_action("querySPDeviceLastData", dp, timeout=20)
    if not sp_res.get("success"):
        return {
            "success": False,
            "error": sp_res.get("error") or sp_res.get("desc") or "Failed to query telemetry",
            "raw": sp_res.get("raw")
        }

    # Flatten all parameter groups from querySPDeviceLastData
    flat = {}
    pars = (sp_res.get("data") or {}).get("pars") or {}
    if isinstance(pars, dict):
        for group_items in pars.values():
            if isinstance(group_items, list):
                for item in group_items:
                    if isinstance(item, dict) and item.get("id"):
                        flat[item["id"]] = str(item.get("val", "")).strip()

    # Fetch real active output power (W) from queryDeviceParsEs
    pars_es_res = call_raw_action("queryDeviceParsEs", dp, timeout=15)
    es_map = {}
    if pars_es_res.get("success"):
        for item in (pars_es_res.get("data") or {}).get("parameter") or []:
            if isinstance(item, dict) and item.get("par"):
                es_map[item["par"]] = str(item.get("val", "")).strip()

    battery_soc = _to_int(flat.get("bt_battery_capacity"))
    battery_voltage = _to_float(flat.get("bt_battery_voltage")) or _to_float(es_map.get("bt_battery_voltage"))
    battery_charge_a = _to_float(flat.get("bt_battery_charging_current"), 0.0)
    battery_discharge_a = _to_float(flat.get("bt_battery_discharge_current"), 0.0)

    pv_power = _to_float(flat.get("pv_output_power"), _to_float(es_map.get("pv_output_power"), 0.0))
    pv_voltage = _to_float(flat.get("pv_input_voltage"), 0.0)

    load_power_w = _to_float(es_map.get("output_power"))
    load_apparent_va = _to_float(flat.get("bc_output_apparent_power"))
    load_percent = _to_int(flat.get("bc_battery_capacity"))  # API id for "AC Output Load (%)"

    grid_voltage = _to_float(flat.get("gd_ac_input_voltage"), _to_float(es_map.get("gd_ac_input_voltage"), 0.0))
    grid_frequency = _to_float(flat.get("gd_ac_input_frequency"), 0.0)
    grid_online = (grid_voltage is not None and grid_voltage >= 150.0)

    output_voltage = _to_float(flat.get("bc_output_voltage"), _to_float(es_map.get("output_voltage")))
    output_frequency = _to_float(flat.get("bc_output_frequency"))

    priority_parsed = parse_priority_value(flat.get("bc_output_source_priority"))
    working_state = flat.get("sy_status", "Unknown")

    # Decode raw Modbus registers (4501..4561) for hidden sensors (Register 4557 = Inverter Temp °C, 4517 = DC Bus V)
    raw_regs = fetch_raw_registers()
    inverter_temp_c = raw_regs.get("inverter_temp_c") if raw_regs.get("success") else None
    bus_voltage = raw_regs.get("bus_voltage") if raw_regs.get("success") else None

    # Derived electrical telemetry: PV String Current & Estimated Grid-Tie Export (when Program 37 = HYd)
    pv_current_a = round(pv_power / pv_voltage, 1) if (pv_power and pv_voltage and pv_voltage > 10.0) else 0.0
    eff_load_w = load_power_w if load_power_w is not None else (load_apparent_va or 0.0)
    grid_tie_mode = _env("LOCAL_GRID_TIE_MODE", "HYd").upper()
    batt_charge_w = (battery_charge_a or 0.0) * (battery_voltage or 48.0)
    est_grid_export_w = 0.0
    est_grid_export_a = 0.0
    if grid_tie_mode == "HYD" and grid_online and (pv_power or 0.0) > 0:
        # Estimated excess PV exported to utility grid (~5% DC/AC conversion loss + 50W standby)
        surplus = (pv_power * 0.95) - eff_load_w - batt_charge_w - 50.0
        if surplus > 100.0:
            est_grid_export_w = round(surplus, 0)
            est_grid_export_a = round(surplus / max(grid_voltage or 230.0, 195.0), 1)

    now_local = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")
    return {
        "success": True,
        "timestamp": now_local,
        "battery_soc": battery_soc,
        "battery_voltage": battery_voltage,
        "battery_charge_current": battery_charge_a,
        "battery_discharge_current": battery_discharge_a,
        "battery_status": flat.get("bt_battery_status", "Unknown"),
        "comeback_utility_voltage": _to_float(flat.get("bt_comeback_utility_iode")),
        "low_cutoff_voltage": _to_float(flat.get("bt_battery_cut_off_voltage")),
        "pv_power": pv_power,
        "pv_voltage": pv_voltage,
        "pv_current": pv_current_a,
        "pv_status": flat.get("pv_status", "Unknown"),
        "load_power": load_power_w if load_power_w is not None else load_apparent_va,
        "load_apparent_power": load_apparent_va,
        "load_percent": load_percent,
        "load_status": flat.get("bc_load_status", "Unknown"),
        "grid_voltage": grid_voltage,
        "grid_frequency": grid_frequency,
        "grid_status": flat.get("gd_mains_status", "Unknown"),
        "grid_online": grid_online,
        "est_grid_export_w": est_grid_export_w,
        "est_grid_export_a": est_grid_export_a,
        "output_voltage": output_voltage,
        "output_frequency": output_frequency,
        "inverter_temp_c": inverter_temp_c,
        "bus_voltage": bus_voltage,
        "working_state": working_state,
        "output_priority": priority_parsed,
        "charger_priority": flat.get("bt_charger_source_priority", "Unknown"),
        "rated_power": flat.get("sy_nonimal_output_active_power", ""),
        "device_gts": (sp_res.get("data") or {}).get("gts"),
    }


def fetch_daily_solar_kwh(date_str=None, tz_name=None) -> dict:
    """
    Returns today's solar energy generation in kWh.
    Checks queryDeviceEnergyDay first, then falls back to integrating PV power from queryDeviceDataOneDay.
    """
    tz_name = tz_name or _env("TIMEZONE", DEFAULT_TIMEZONE)
    try:
        tz = pytz.timezone(tz_name)
    except Exception:
        tz = pytz.UTC
    date_str = date_str or datetime.now(tz).strftime("%Y-%m-%d")
    dp = _dev_params()

    # 1. Try queryDeviceEnergyDay
    res = call_raw_action("queryDeviceEnergyDay", f"{dp}&date={date_str}", timeout=15)
    if res.get("success") and res.get("data") is not None:
        dat = res["data"]
        if isinstance(dat, dict):
            for key in ("energy", "val", "eToday", "pvEnergy"):
                v = _to_float(dat.get(key))
                if v is not None:
                    return {"success": True, "date": date_str, "kwh": round(v, 2), "source": "queryDeviceEnergyDay"}
        elif isinstance(dat, (int, float, str)):
            v = _to_float(dat)
            if v is not None:
                return {"success": True, "date": date_str, "kwh": round(v, 2), "source": "queryDeviceEnergyDay"}

    # 2. Fallback: integrate PV Input Power time-series from queryDeviceDataOneDay
    day_res = call_raw_action("queryDeviceDataOneDay", f"{dp}&date={date_str}", timeout=20)
    if day_res.get("success") and isinstance(day_res.get("data"), dict):
        titles = day_res["data"].get("title") or []
        rows = day_res["data"].get("row") or []
        pv_idx = None
        ts_idx = None
        for idx, t in enumerate(titles):
            t_str = str(t.get("title", "") if isinstance(t, dict) else t).lower()
            if ts_idx is None and ("time" in t_str or "timestamp" in t_str or "date" in t_str):
                ts_idx = idx
            if "pv" in t_str and "power" in t_str:
                pv_idx = idx
                break

        if pv_idx is not None and rows:
            total_wh = 0.0
            prev_ts = None
            prev_w = None
            for row in rows:
                fields = row.get("field") if isinstance(row, dict) else row
                if not isinstance(fields, list) or len(fields) <= pv_idx:
                    continue
                w = _to_float(fields[pv_idx], 0.0)
                cur_ts = None
                if ts_idx is not None and len(fields) > ts_idx:
                    try:
                        cur_ts = datetime.strptime(str(fields[ts_idx]).strip()[:19], "%Y-%m-%d %H:%M:%S")
                    except Exception:
                        cur_ts = None
                if prev_ts is not None and cur_ts is not None:
                    dt_h = abs((cur_ts - prev_ts).total_seconds()) / 3600.0
                    if 0 < dt_h <= 1.0:
                        total_wh += ((prev_w + w) / 2.0) * dt_h
                elif prev_w is not None:
                    # Default 5-minute sampling interval
                    total_wh += ((prev_w + w) / 2.0) * (5.0 / 60.0)
                prev_ts = cur_ts
                prev_w = w
            return {
                "success": True,
                "date": date_str,
                "kwh": round(total_wh / 1000.0, 2),
                "samples": len(rows),
                "source": "queryDeviceDataOneDay_integrated"
            }

    # err=12 (ERR_NO_RECORD) means no solar production recorded yet today (e.g., before sunrise)
    return {"success": True, "date": date_str, "kwh": 0.0, "source": "none_yet"}


def fetch_device_warnings() -> dict:
    """Queries active/recent warnings for this inverter. Treats err=264 as 0 warnings."""
    dp = _dev_params()
    res = call_raw_action("queryDeviceWarning", f"{dp}&page=0&pagesize=10", timeout=15)

    if res.get("success"):
        dat = res.get("data") or {}
        raw_list = dat.get("warning") or dat.get("warnings") or (dat if isinstance(dat, list) else [])
        warnings = []
        for w in raw_list:
            if isinstance(w, dict):
                warnings.append({
                    "id": str(w.get("id", w.get("code", ""))),
                    "code": str(w.get("code", "")),
                    "desc": str(w.get("desc", w.get("info", "Unknown warning"))),
                    "gts": str(w.get("gts", w.get("time", ""))),
                    "status": w.get("status"),
                })
        return {"success": True, "count": len(warnings), "warnings": warnings}

    # err=264 (ERR_NOT_FOUND_DEVICE_WARNING) means zero warnings exist
    if res.get("err") == 264 or res.get("err") == 12:
        return {"success": True, "count": 0, "warnings": []}

    return {
        "success": False,
        "count": 0,
        "warnings": [],
        "error": res.get("error") or res.get("desc") or "Failed to query warnings"
    }


def fetch_ctrl_fields() -> dict:
    """Returns a concise, human-readable list of all controllable parameters on this inverter."""
    dp = _dev_params()
    res = call_raw_action("queryDeviceCtrlField", dp, timeout=20)
    if not res.get("success"):
        return {"success": False, "error": res.get("error") or res.get("desc") or "Failed to query control fields"}

    raw_fields = (res.get("data") or {}).get("field") or []
    fields = []
    for f in raw_fields:
        if not isinstance(f, dict):
            continue
        items = f.get("item") or []
        if items:
            if len(items) <= 6:
                options_summary = ", ".join(f"{x.get('key')}={x.get('val')}" for x in items)
            else:
                options_summary = f"{items[0].get('val')} .. {items[-1].get('val')} ({len(items)} options)"
        else:
            options_summary = f.get("hint") or f.get("unit") or ""

        fields.append({
            "id": f.get("id"),
            "name": f.get("name"),
            "options_count": len(items),
            "options_summary": options_summary,
        })

    return {
        "success": True,
        "devcode": get_device_config()["devcode"],
        "count": len(fields),
        "fields": fields,
    }


MODBUS_REGISTER_LABELS = {
    4501: ("Working State", "enum"),
    4502: ("AC Input Voltage", "V (/10)"),
    4503: ("AC Input Frequency", "Hz (/10)"),
    4504: ("PV Input Voltage", "V (/10)"),
    4505: ("PV Input Power", "W"),
    4506: ("Battery Voltage", "V (/10)"),
    4507: ("Battery Capacity (SOC)", "%"),
    4508: ("Battery Charge Current", "A"),
    4509: ("Battery Discharge Current", "A"),
    4510: ("AC Output Voltage", "V (/10)"),
    4511: ("AC Output Frequency", "Hz (/10)"),
    4512: ("Output Apparent Power", "VA"),
    4513: ("Output Active Power", "W"),
    4514: ("AC Output Load %", "%"),
    4515: ("AC Output Load % (Sec)", "%"),
    4516: ("Machine Type / Flags", "flags"),
    4517: ("Internal DC Bus Voltage", "V"),
    4518: ("Main CPU Firmware", "ver"),
    4519: ("Secondary CPU Firmware", "ver"),
    4520: ("Battery Class", "enum"),
    4521: ("Nominal Apparent Power", "VA"),
    4522: ("Nominal Active Power", "W"),
    4523: ("Nominal AC Voltage", "V"),
    4524: ("Nominal AC Current", "A"),
    4525: ("Rated Battery Voltage", "V (/10)"),
    4526: ("Nominal Output Voltage", "V"),
    4527: ("Nominal Output Frequency", "Hz (/10)"),
    4528: ("Nominal Output Current", "A"),
    4529: ("Fault / Warning Code (Hi)", "code"),
    4530: ("Fault / Error Code", "code"),
    4535: ("Settings Bitmask (4535)", "bitmask"),
    4536: ("Charger Source Priority", "enum"),
    4537: ("Output Source Priority", "enum"),
    4538: ("AC Input Range", "enum"),
    4539: ("Battery Type", "enum"),
    4540: ("Target Output Frequency", "enum"),
    4541: ("Max Total Charge Current", "A"),
    4542: ("Target Output Voltage", "V"),
    4543: ("Max Utility Charge Current", "A"),
    4544: ("Comeback Utility Voltage (SBU)", "V (/10)"),
    4545: ("Comeback Battery Voltage (SBU)", "V (/10)"),
    4546: ("Bulk Charging Voltage", "V (/10)"),
    4547: ("Floating Charging Voltage", "V (/10)"),
    4548: ("Low Battery Cut-off Voltage", "V (/10)"),
    4549: ("Battery Equalization Voltage", "V (/10)"),
    4550: ("Battery Equalized Time", "min"),
    4551: ("Battery Equalized Timeout", "min"),
    4552: ("Battery Equalization Interval", "day"),
    4553: ("Operational Status Bitmask", "bitmask"),
    4554: ("PV / Charging Status Flag", "enum"),
    4555: ("Internal State / Counter", "raw"),
    4556: ("Daily Energy / Counter", "raw"),
    4557: ("Inverter Temperature Sensor", "°C"),
    4558: ("Cumulative Energy / Aux", "raw"),
}


def fetch_day_history(date_str: str = None, tz_name: str = None) -> dict:
    """
    Fetches full 5-minute time-series history for any date (YYYY-MM-DD) from Eybond Cloud
    via queryDeviceDataOneDay and calculates integrated Solar kWh.
    Used for commercial analytics charts and automatic DB backfill on cold deploys.
    """
    tz_name = tz_name or _env("TIMEZONE", DEFAULT_TIMEZONE)
    try:
        tz = pytz.timezone(tz_name)
    except Exception:
        tz = pytz.UTC
    date_str = date_str or datetime.now(tz).strftime("%Y-%m-%d")
    dp = _dev_params()

    res = call_raw_action("queryDeviceDataOneDay", f"{dp}&date={date_str}", timeout=25)
    if not res.get("success") or not isinstance(res.get("data"), dict):
        if res.get("err") == 12:
            return {"success": True, "date": date_str, "records": [], "solar_kwh": 0.0, "source": "no_records"}
        return {"success": False, "date": date_str, "records": [], "error": res.get("error") or res.get("desc")}

    titles = res["data"].get("title") or []
    rows = res["data"].get("row") or []

    # Map column title -> first matching index
    col_map = {}
    for idx, t in enumerate(titles):
        t_name = str(t.get("title", "") if isinstance(t, dict) else t).strip().lower()
        if t_name not in col_map:
            col_map[t_name] = idx

    def _get_col(fields, *candidates):
        for c in candidates:
            idx = col_map.get(c)
            if idx is not None and idx < len(fields):
                return str(fields[idx]).strip()
        return None

    records = []
    total_wh = 0.0
    prev_ts = None
    prev_w = None

    for row in rows:
        fields = row.get("field") if isinstance(row, dict) else row
        if not isinstance(fields, list):
            continue
        ts_str = _get_col(fields, "timestamp", "time", "date")
        if not ts_str or len(ts_str) < 10:
            continue
        ts_str = ts_str[:19]

        pv_w = _to_float(_get_col(fields, "pv input power"), 0.0)
        grid_v = _to_float(_get_col(fields, "ac input voltage"), 0.0)
        rec = {
            "timestamp": ts_str,
            "battery_soc": _to_int(_get_col(fields, "battery capacity")),
            "battery_voltage": _to_float(_get_col(fields, "battery voltage")),
            "battery_charge_current": _to_float(_get_col(fields, "battery charging current"), 0.0),
            "battery_discharge_current": _to_float(_get_col(fields, "battery discharge current"), 0.0),
            "pv_power": pv_w,
            "pv_voltage": _to_float(_get_col(fields, "pv input voltage"), 0.0),
            "load_power": _to_float(_get_col(fields, "output active power")),
            "load_apparent_power": _to_float(_get_col(fields, "output apparent power")),
            "load_percent": _to_int(_get_col(fields, "ac output load")),
            "grid_voltage": grid_v,
            "grid_frequency": _to_float(_get_col(fields, "ac input frequency"), 0.0),
            "grid_online": bool(grid_v is not None and grid_v >= 150.0),
            "output_voltage": _to_float(_get_col(fields, "output voltage")),
            "working_state": _get_col(fields, "working state") or "",
            "output_priority": (_get_col(fields, "output source priority") or "").upper(),
        }
        records.append(rec)

        cur_ts = None
        try:
            cur_ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
        if prev_ts is not None and cur_ts is not None:
            dt_h = abs((cur_ts - prev_ts).total_seconds()) / 3600.0
            if 0 < dt_h <= 1.0:
                total_wh += ((prev_w + pv_w) / 2.0) * dt_h
        elif prev_w is not None:
            total_wh += ((prev_w + pv_w) / 2.0) * (5.0 / 60.0)
        prev_ts = cur_ts
        prev_w = pv_w

    return {
        "success": True,
        "date": date_str,
        "count": len(records),
        "solar_kwh": round(total_wh / 1000.0, 2),
        "records": records,
    }


OFFICIAL_FAULT_CODES = [
    {"code": "01", "event": "Fan is locked when inverter is off"},
    {"code": "02", "event": "Over temperature (NTC thermal cutoff)"},
    {"code": "03", "event": "Battery voltage is too high"},
    {"code": "04", "event": "Battery voltage is too low"},
    {"code": "05", "event": "Output short circuited or internal converter over-temperature"},
    {"code": "06", "event": "Output voltage is too high"},
    {"code": "07", "event": "Overload time out"},
    {"code": "08", "event": "DC Bus voltage is too high"},
    {"code": "09", "event": "DC Bus soft start failed"},
    {"code": "51", "event": "Over current or surge"},
    {"code": "52", "event": "DC Bus voltage is too low"},
    {"code": "53", "event": "Inverter soft start failed"},
    {"code": "55", "event": "Over DC voltage in AC output"},
    {"code": "57", "event": "Current sensor failed"},
    {"code": "58", "event": "Output voltage is too low"},
    {"code": "59", "event": "PV voltage is over limitation (>500 VDC)"},
]

OFFICIAL_WARNING_CODES = [
    {"code": "01", "event": "Fan is locked when inverter is on", "alarm": "Beep 3x / sec"},
    {"code": "03", "event": "Battery is over-charged", "alarm": "Beep 1x / sec"},
    {"code": "04", "event": "Low battery warning", "alarm": "Beep 1x / sec"},
    {"code": "07", "event": "Overload warning", "alarm": "Beep 1x / 0.5 sec"},
    {"code": "10", "event": "Output power derating", "alarm": "Beep 2x / 3 sec"},
    {"code": "15", "event": "PV energy is low", "alarm": "Beep 2x / 3 sec"},
    {"code": "Eq", "event": "Battery equalization active", "alarm": "Silent"},
    {"code": "bP", "event": "Battery is not connected", "alarm": "Silent"},
]

GRID_TIE_SPECIFICATIONS = [
    {"name": "Operating Mode #4", "val": "Grid-Tie Hybrid (Program 37 = HYd)", "note": "Manual Sec 5.6 / Table 5"},
    {"name": "Nominal Output Voltage", "val": "220 / 230 / 240 VAC", "note": "Single-phase pure sine"},
    {"name": "Feed-in Grid Voltage Window", "val": "195 – 253 VAC", "note": "Auto disconnect outside band"},
    {"name": "Feed-in Grid Frequency Window", "val": "49 – 51 Hz (±1 Hz) / 59 – 61 Hz", "note": "50/60 Hz auto sync"},
    {"name": "Rated Max Feed-in Current (6.2kW)", "val": "26.9 A (~6,200 W)", "note": "Program 38, 2A steps"},
    {"name": "Power Factor Range", "val": "> 0.99", "note": "Unity grid sync"},
    {"name": "Peak DC-to-AC Conversion Efficiency", "val": "97%", "note": "Grid-Tie path"},
    {"name": "Anti-Dust Kit Maintenance", "val": "Clean every 30 days", "note": "Manual Sec 6 (2 top screws)"},
]


def decode_reg4535_flags(reg_val) -> dict:
    """
    Hardware-verified bitmask decoder for PowMr POW-HVM6.2M-48V-N Register 4535.
    Verified live via EEPROM diff:
      0x0164 (bits 2,5,6,8) -> 0x01FC (bits 2,3,4,5,6,7,8) when enabling Programs 06, 07, 23.
    Bypasses Eybond Cloud's inverted queryDeviceLastData flag bug.
    """
    if reg_val is None:
        return {}
    v = int(reg_val)
    return {
        "buzzer_alarm": bool(v & (1 << 0)),                      # Prog 18 (bON / bOF)
        "power_saving_mode": bool(v & (1 << 1)),                 # Power Saving
        "lcd_backlight": bool(v & (1 << 2)),                     # Prog 20 (LON / LOF)
        "overload_auto_restart": bool(v & (1 << 3)),             # Prog 06 (LtE / Ltd)
        "over_temp_auto_restart": bool(v & (1 << 4)),            # Prog 07 (ttE / ttd)
        "beeps_primary_interrupt": bool(v & (1 << 5)),           # Prog 22 (AON / AOF)
        "auto_return_main_lcd": bool(v & (1 << 6)),              # Prog 19 (ESP / tEP)
        "overload_bypass": bool(v & (1 << 7)),                   # Prog 23 (byE / byd)
        "record_fault_code": bool(v & (1 << 8)),                 # Prog 25 (FEN / FdS)
        "battery_equalization": bool(v & (1 << 9)),              # Prog 30 (EEN / EdS)
        "equalization_immediate": bool(v & (1 << 10)),           # Prog 36 (AEN / AdS)
    }


def _fmt_flag(val, on_txt="Enabled", off_txt="Disabled"):
    if val is None:
        return "Telemetry Pending"
    return on_txt if val else off_txt


def build_lcd_program_catalog(regs: dict = None) -> list:
    """
    Complete Official PowMr POW-HVM6.2M-48V-N 32-Program LCD Parameter Matrix (Programs 00..42)
    per User Manual 1227 Section 5.4, combining:
      - Live Cloud / Modbus Telemetry (Regs 4536..4552)
      - Direct Modbus Bitmask Decoding (Reg 4535 — fixes Eybond Cloud inversion bug)
      - Local HMI Only parameters (Programs 37, 38, 39, 41, 42 — unexposed by Eybond Wi-Fi logger)
    """
    regs = regs or {}
    flags = decode_reg4535_flags(regs.get(4535)) if 4535 in regs else {}

    out_prio_map = {0: "USB — Utility First", 1: "SUB — Solar First", 2: "SBU — Solar-Battery-Utility"}
    chg_prio_map = {0: "CSO — Solar First", 1: "SNU — Solar & Utility", 2: "OSO — Solar Only"}
    ac_rng_map = {0: "APL — Appliance (90–280 VAC)", 1: "UPS — Computer (170–280 VAC)"}
    batt_type_map = {0: "AGM", 1: "FLd — Flooded", 2: "USE — User-Defined", 3: "LIb — Lithium", 4: "LIC — PACE BMS"}
    freq_map = {0: "50 Hz", 1: "60 Hz"}

    def _r(addr):
        return regs.get(addr)

    def _r_div10(addr, unit="V"):
        v = regs.get(addr)
        return f"{v / 10.0:.1f} {unit}" if v is not None else "Pending"

    def _r_int(addr, unit=""):
        v = regs.get(addr)
        return f"{v} {unit}".strip() if v is not None else "Pending"

    # User's Local HMI Reference Profile for parameters NOT exposed over Eybond Wi-Fi logger
    local_tie_mode = _env("LOCAL_GRID_TIE_MODE", "HYd")
    local_tie_curr = _env("LOCAL_GRID_TIE_CURRENT_A", "18–22 A")
    local_led_ring = _env("LOCAL_LED_RING", "LON (On)")
    local_dual_out = _env("LOCAL_DUAL_OUTPUT", "L2F (Disabled)")
    local_dual_v = _env("LOCAL_DUAL_OUTPUT_V", "44.0 V")

    has_live = bool(regs)
    live_st = "live_cloud" if has_live else "pending"
    mod_st = "modbus_decoded" if flags else "pending"

    return [
        # --- Priority & Grid-Tie ---
        {"program": "00", "category": "System & Display", "name": "Exit Setting / Factory Restore", "value": "GOE (Normal)", "default_val": "GOE", "range": "GOE (Escape) / GOH (Restore)", "modbus_reg": "Ctrl Only", "telemetry_status": "local_hmi_only", "notes": "Command-only parameter; remote restore via cts_restore_defaults"},
        {"program": "01", "category": "Priority & Grid-Tie", "name": "Output Source Priority", "value": out_prio_map.get(_r(4537), _r_int(4537)), "default_val": "SUB (Solar First)", "range": "USB / SUB / SBU", "modbus_reg": "4537", "telemetry_status": live_st, "notes": "Automated by HELIOS schedule (04:00/10:00 Solar, 18:30 SBU)"},
        {"program": "03", "category": "Priority & Grid-Tie", "name": "AC Input Voltage Range", "value": ac_rng_map.get(_r(4538), _r_int(4538)), "default_val": "APL (90–280V)", "range": "APL (90–280V) / UPS (170–280V)", "modbus_reg": "4538", "telemetry_status": live_st, "notes": "APL = 20ms transfer; UPS = 10ms transfer"},
        {"program": "16", "category": "Priority & Grid-Tie", "name": "Charger Source Priority", "value": chg_prio_map.get(_r(4536), _r_int(4536)), "default_val": "SNU (Solar+Util)", "range": "CSO / SNU / OSO", "modbus_reg": "4536", "telemetry_status": live_st, "notes": "OSO charges exclusively from PV array"},
        {"program": "37", "category": "Priority & Grid-Tie", "name": "Grid-Tie Hybrid Operation (Mode #4)", "value": f"{local_tie_mode} (Hybrid Feed-in)" if local_tie_mode.upper() == "HYD" else local_tie_mode, "default_val": "OFF (Off-Grid)", "range": "OFF (Off-Grid) / HYd (Hybrid Feed-in)", "modbus_reg": "Not Exposed", "telemetry_status": "local_hmi_only", "notes": "Local HMI Only — Not exposed by Eybond logger (4501–4561). Surplus PV feeds Grid (Table 5)"},
        {"program": "38", "category": "Priority & Grid-Tie", "name": "Grid-Tie Max Feed-in Current", "value": f"{local_tie_curr} (Local HMI)", "default_val": "10 A", "range": "2 A – 26.9 A (2 A step)", "modbus_reg": "Not Exposed", "telemetry_status": "local_hmi_only", "notes": "Local HMI Only — 18–22A ≈ 4.1–5.1 kW export; lowering to 16A reduces midday core heat"},

        # --- Battery & Charging ---
        {"program": "02", "category": "Battery & Charging", "name": "Max Total Charging Current (PV + AC)", "value": _r_int(4541, "A"), "default_val": "60 A", "range": "10 A – 120 A (10 A step)", "modbus_reg": "4541", "telemetry_status": live_st, "notes": "Combined solar + utility charge ceiling"},
        {"program": "05", "category": "Battery & Charging", "name": "Battery Chemistry / Type", "value": batt_type_map.get(_r(4539), _r_int(4539)), "default_val": "AGM", "range": "AGM / FLd / USE / LIb / LIC (PACE)", "modbus_reg": "4539", "telemetry_status": live_st, "notes": "USE unlocks Programs 26, 27, 29 custom voltages"},
        {"program": "11", "category": "Battery & Charging", "name": "Max Utility (AC) Charging Current", "value": _r_int(4543, "A"), "default_val": "30 A", "range": "2 A, 10 A – 100 A", "modbus_reg": "4543", "telemetry_status": live_st, "notes": "Capped by Program 02 if Prog 02 < Prog 11"},
        {"program": "12", "category": "Battery & Charging", "name": "SBU Return-to-Utility Voltage", "value": _r_div10(4544), "default_val": "46.0 V", "range": "42.0 V – 51.0 V (1 V step)", "modbus_reg": "4544", "telemetry_status": live_st, "notes": "Smart Battery Guard triggers safely above at 44.0V"},
        {"program": "13", "category": "Battery & Charging", "name": "SBU Return-to-Battery Voltage", "value": _r_div10(4545), "default_val": "54.0 V", "range": "FUL / 48.0 V – 58.0 V", "modbus_reg": "4545", "telemetry_status": live_st, "notes": "Switches back to battery once recharged to this point"},
        {"program": "26", "category": "Battery & Charging", "name": "Bulk Charging Voltage (C.V.)", "value": _r_div10(4546), "default_val": "56.4 V", "range": "48.0 V – 58.0 V (0.1 V step)", "modbus_reg": "4546", "telemetry_status": live_st, "notes": "Absorption target voltage (requires Prog 05 = USE)"},
        {"program": "27", "category": "Battery & Charging", "name": "Floating Charging Voltage", "value": _r_div10(4547), "default_val": "54.0 V", "range": "48.0 V – 58.0 V (0.1 V step)", "modbus_reg": "4547", "telemetry_status": live_st, "notes": "Float maintenance voltage"},
        {"program": "29", "category": "Battery & Charging", "name": "Low DC Cut-off Voltage", "value": _r_div10(4548), "default_val": "40.0 V", "range": "40.0 V – 48.0 V (0.1 V step)", "modbus_reg": "4548", "telemetry_status": live_st, "notes": "Hard battery inverter shutdown threshold"},
        {"program": "30", "category": "Battery & Charging", "name": "Battery Equalization Enable", "value": _fmt_flag(flags.get("battery_equalization"), "EEN (Enabled)", "EdS (Disabled)"), "default_val": "EdS (Disabled)", "range": "EEN / EdS", "modbus_reg": "4535 (bit 9)", "telemetry_status": mod_st, "notes": "Decoded from raw Reg 4535 (keep Disabled for Lithium)"},
        {"program": "31", "category": "Battery & Charging", "name": "Battery Equalization Voltage", "value": _r_div10(4549), "default_val": "58.4 V", "range": "48.0 V – 61.0 V (0.1 V step)", "modbus_reg": "4549", "telemetry_status": live_st, "notes": "Active only when Program 30 = EEN"},
        {"program": "33", "category": "Battery & Charging", "name": "Battery Equalized Time", "value": _r_int(4550, "min"), "default_val": "60 min", "range": "5 – 900 min (5 min step)", "modbus_reg": "4550", "telemetry_status": live_st, "notes": "Constant-voltage equalization duration"},
        {"program": "34", "category": "Battery & Charging", "name": "Battery Equalized Timeout", "value": _r_int(4551, "min"), "default_val": "120 min", "range": "5 – 900 min (5 min step)", "modbus_reg": "4551", "telemetry_status": live_st, "notes": "Safety cutoff if target voltage not reached"},
        {"program": "35", "category": "Battery & Charging", "name": "Equalization Interval", "value": _r_int(4552, "days"), "default_val": "30 days", "range": "0 – 90 days (1 day step)", "modbus_reg": "4552", "telemetry_status": live_st, "notes": "Cycle frequency in days"},
        {"program": "36", "category": "Battery & Charging", "name": "Equalization Activated Immediately", "value": _fmt_flag(flags.get("equalization_immediate"), "AEN (Active)", "AdS (Disabled)"), "default_val": "AdS (Disabled)", "range": "AEN / AdS", "modbus_reg": "4535 (bit 10)", "telemetry_status": mod_st, "notes": "Decoded from raw Reg 4535 (fixes cloud inversion bug)"},

        # --- AC Output & Dual Load ---
        {"program": "09", "category": "AC Output & Dual Load", "name": "Output AC Frequency", "value": freq_map.get(_r(4540), _r_int(4540)), "default_val": "50 Hz", "range": "50 Hz / 60 Hz", "modbus_reg": "4540", "telemetry_status": live_st, "notes": "Thailand PEA/MEA standard is 50 Hz"},
        {"program": "10", "category": "AC Output & Dual Load", "name": "Output AC Voltage", "value": _r_int(4542, "VAC"), "default_val": "230 VAC", "range": "220 / 230 / 240 VAC", "modbus_reg": "4542", "telemetry_status": live_st, "notes": "230V matches Thai grid (~235–240V) with smaller transfer step"},
        {"program": "41", "category": "AC Output & Dual Load", "name": "Dual Output (Smart Secondary Load)", "value": local_dual_out, "default_val": "L2F (Disabled)", "range": "L2F (Disable) / L2O (Enable)", "modbus_reg": "Not Exposed", "telemetry_status": "local_hmi_only", "notes": "Local HMI Only — Max secondary load 2,066 W on 6.2kW model"},
        {"program": "42", "category": "AC Output & Dual Load", "name": "Dual Output Cut-off Voltage Point", "value": local_dual_v, "default_val": "44.0 V", "range": "40.0 V – 52.0 V (0.1 V step)", "modbus_reg": "Not Exposed", "telemetry_status": "local_hmi_only", "notes": "Local HMI Only — Sheds main load at threshold (Table 3)"},

        # --- System & Protection (True Reg 4535 Hardware Decode!) ---
        {"program": "06", "category": "System & Protection", "name": "Auto Restart on Overload", "value": _fmt_flag(flags.get("overload_auto_restart"), "LtE (Enabled)", "Ltd (Disabled)"), "default_val": "Ltd (Disabled)", "range": "Ltd / LtE", "modbus_reg": "4535 (bit 3)", "telemetry_status": mod_st, "notes": "Verified live from Reg 4535 — auto-recovers after surge trips"},
        {"program": "07", "category": "System & Protection", "name": "Auto Restart on Over-Temperature", "value": _fmt_flag(flags.get("over_temp_auto_restart"), "ttE (Enabled)", "ttd (Disabled)"), "default_val": "ttd (Disabled)", "range": "ttd / ttE", "modbus_reg": "4535 (bit 4)", "telemetry_status": mod_st, "notes": "Verified live from Reg 4535 — auto-recovers after thermal cooldown"},
        {"program": "18", "category": "System & Protection", "name": "Audible Buzzer Alarm", "value": _fmt_flag(flags.get("buzzer_alarm"), "bON (On)", "bOF (Off)"), "default_val": "bON (On)", "range": "bON / bOF", "modbus_reg": "4535 (bit 0)", "telemetry_status": mod_st, "notes": "Verified live from Reg 4535 (fixes cloud inversion bug)"},
        {"program": "19", "category": "System & Protection", "name": "Auto Return to Default LCD Screen", "value": _fmt_flag(flags.get("auto_return_main_lcd"), "ESP (Enabled)", "tEP (Stay)"), "default_val": "ESP (Enabled)", "range": "ESP / tEP", "modbus_reg": "4535 (bit 6)", "telemetry_status": mod_st, "notes": "Returns to default V-in/V-out screen after 1 min idle"},
        {"program": "20", "category": "System & Protection", "name": "LCD Backlight Control", "value": _fmt_flag(flags.get("lcd_backlight"), "LON (On)", "LOF (Off)"), "default_val": "LON (On)", "range": "LON / LOF", "modbus_reg": "4535 (bit 2)", "telemetry_status": mod_st, "notes": "Verified live from Reg 4535"},
        {"program": "22", "category": "System & Protection", "name": "Beep on Primary Source Interrupt", "value": _fmt_flag(flags.get("beeps_primary_interrupt"), "AON (On)", "AOF (Off)"), "default_val": "AON (On)", "range": "AON / AOF", "modbus_reg": "4535 (bit 5)", "telemetry_status": mod_st, "notes": "Audible chirp when mains/solar primary input drops"},
        {"program": "23", "category": "System & Protection", "name": "Overload Bypass (Transfer to Grid)", "value": _fmt_flag(flags.get("overload_bypass"), "byE (Enabled)", "byd (Disabled)"), "default_val": "byd (Disabled)", "range": "byd / byE", "modbus_reg": "4535 (bit 7)", "telemetry_status": mod_st, "notes": "Verified live from Reg 4535 — seamlessly shifts overload to Grid"},
        {"program": "25", "category": "System & Protection", "name": "Record Fault Code in EEPROM", "value": _fmt_flag(flags.get("record_fault_code"), "FEN (Enabled)", "FdS (Disabled)"), "default_val": "FEN (Enabled)", "range": "FEN / FdS", "modbus_reg": "4535 (bit 8)", "telemetry_status": mod_st, "notes": "Verified live from Reg 4535 — preserves fault history"},
        {"program": "39", "category": "System & Display", "name": "Chassis RGB LED Pattern Light", "value": local_led_ring, "default_val": "LON (On)", "range": "LON (On) / LOF (Off)", "modbus_reg": "Not Exposed", "telemetry_status": "local_hmi_only", "notes": "Local HMI Only — Purple=PV, Blue=Utility, Red=Battery, White=Standby"},
    ]


def fetch_all_hardware_snapshot() -> dict:
    """
    Returns ALL categorized cloud parameters (queryDeviceLastData), TRUE Reg 4535 decoded flags,
    all 32 Official Manual LCD Programs (00..42 including Grid-Tie 37/38 & Local HMI-only items),
    and all 61 raw Modbus registers (4501..4561) for the Hardware & Modbus Inspector.
    """
    dp = _dev_params()
    last_res = call_raw_action("queryDeviceLastData", dp, timeout=15)
    raw_regs_res = fetch_raw_registers()
    regs = raw_regs_res.get("regs") or {}
    reg4535_flags = decode_reg4535_flags(regs.get(4535)) if 4535 in regs else {}

    categories = {
        "Thermal & Internal (Raw Modbus)": [],
        "Battery": [],
        "Solar PV": [],
        "AC Output & Load": [],
        "Grid / AC Input": [],
        "Hardware Specs & Identity": [],
        "Inverter Settings & Flags": [],
    }

    if raw_regs_res.get("success"):
        if raw_regs_res.get("inverter_temp_c") is not None:
            categories["Thermal & Internal (Raw Modbus)"].append({
                "name": "Inverter Core NTC Temperature (Reg 4557)",
                "val": str(raw_regs_res["inverter_temp_c"]),
                "unit": "°C",
            })
        if raw_regs_res.get("bus_voltage") is not None:
            categories["Thermal & Internal (Raw Modbus)"].append({
                "name": "Internal DC Bus Voltage (Reg 4517)",
                "val": f"{raw_regs_res['bus_voltage']:.0f}",
                "unit": "V",
            })
        categories["Thermal & Internal (Raw Modbus)"].append({
            "name": "PV MPPT NTC Temperature (Local LCD)",
            "val": "Local HMI Only — Not Exposed by Cloud API",
            "unit": "",
        })

    # Map of cloud titles that Eybond's queryDeviceLastData misdecodes -> replace with true Reg 4535 value
    flag_overrides = {
        "buzzer alarm": ("Buzzer Alarm (Prog 18, Reg 4535)", reg4535_flags.get("buzzer_alarm")),
        "power saving mode": ("Power Saving Mode (Reg 4535)", reg4535_flags.get("power_saving_mode")),
        "lcd backlight": ("LCD Backlight (Prog 20, Reg 4535)", reg4535_flags.get("lcd_backlight")),
        "overload auto restart": ("Overload Auto Restart (Prog 06, Reg 4535)", reg4535_flags.get("overload_auto_restart")),
        "over temperature auto restart": ("Over-Temp Auto Restart (Prog 07, Reg 4535)", reg4535_flags.get("over_temp_auto_restart")),
        "beeps while primary source interupt": ("Beeps on Primary Interrupt (Prog 22, Reg 4535)", reg4535_flags.get("beeps_primary_interrupt")),
        "auto return to default display screen": ("Auto Return to Main LCD (Prog 19, Reg 4535)", reg4535_flags.get("auto_return_main_lcd")),
        "transfer to bypass @ overload": ("Overload Bypass to Grid (Prog 23, Reg 4535)", reg4535_flags.get("overload_bypass")),
        "record fault code": ("Record Fault Code (Prog 25, Reg 4535)", reg4535_flags.get("record_fault_code")),
        "battery equalization": ("Battery Equalization (Prog 30, Reg 4535)", reg4535_flags.get("battery_equalization")),
        "battery equalization activated immediately": ("Equalization Immediate (Prog 36, Reg 4535)", reg4535_flags.get("equalization_immediate")),
    }

    flat_params = []
    if last_res.get("success") and isinstance(last_res.get("data"), list):
        for item in last_res["data"]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            val = str(item.get("val", "")).strip()
            unit = str(item.get("unit", "")).strip()
            if not title or title == "id":
                continue
            tl = title.lower()
            if reg4535_flags and tl in flag_overrides:
                clean_title, bool_val = flag_overrides[tl]
                entry = {"name": clean_title, "val": "Enabled" if bool_val else "Disabled", "unit": ""}
            else:
                entry = {"name": title, "val": val, "unit": unit}
            flat_params.append(entry)

            if any(k in tl for k in ("nominal", "nonimal", "rated", "cpu", "machine", "battery piece", "timestamp")):
                categories["Hardware Specs & Identity"].append(entry)
            elif any(k in tl for k in ("pv ",)):
                categories["Solar PV"].append(entry)
            elif any(k in tl for k in ("ac input", "mains")):
                categories["Grid / AC Input"].append(entry)
            elif any(k in tl for k in ("output active", "output apparent", "ac output load", "load status", "output voltage", "output frequency")):
                categories["AC Output & Load"].append(entry)
            elif any(k in tl for k in ("bulk", "floating", "cut-off", "comeback", "equaliz", "max total", "max utility", "battery type", "priority", "buzzer", "backlight", "restart", "beep", "bypass", "power saving", "record fault", "return to default")):
                categories["Inverter Settings & Flags"].append(entry)
            elif "battery" in tl:
                categories["Battery"].append(entry)
            else:
                categories["Thermal & Internal (Raw Modbus)"].append(entry)

    modbus_table = []
    if raw_regs_res.get("success"):
        for reg_addr, reg_val in sorted(regs.items()):
            label, unit = MODBUS_REGISTER_LABELS.get(reg_addr, ("Internal / Vendor Register", "raw"))
            modbus_table.append({
                "register": reg_addr,
                "hex": f"0x{reg_val:04X}",
                "dec": reg_val,
                "label": label,
                "unit": unit,
            })

    lcd_programs = build_lcd_program_catalog(regs)
    local_hmi_sensors = [
        {"name": "PV MPPT NTC Temperature", "manual_ref": "Sec 5.5 (Display)", "status": "local_hmi_only", "notes": "Visible on inverter LCD bottom-left; not transmitted in Eybond Modbus block 4501–4561"},
        {"name": "Lithium BMS Cell Voltage / MOS Temp (LIC)", "manual_ref": "Sec 5.6 (PACE BMS)", "status": "local_hmi_only", "notes": "Available only when Program 05 = LIC with RS485 BMS link"},
        {"name": "Actual Bi-Directional Grid Export Meter (W/A)", "manual_ref": "Sec 5.6 / Table 5", "status": "estimated", "notes": "Not exposed in Eybond frame; HELIOS computes real-time estimated export from PV − Load − Charge"},
    ]

    return {
        "success": bool(last_res.get("success") or raw_regs_res.get("success")),
        "device": get_device_config(),
        "model": "PowMr POW-HVM6.2M-48V-N",
        "timestamp": raw_regs_res.get("gts"),
        "param_count": len(flat_params),
        "categories": categories,
        "lcd_program_count": len(lcd_programs),
        "lcd_programs": lcd_programs,
        "local_hmi_sensors": local_hmi_sensors,
        "grid_tie_specs": GRID_TIE_SPECIFICATIONS,
        "fault_codes": OFFICIAL_FAULT_CODES,
        "warning_codes": OFFICIAL_WARNING_CODES,
        "reg4535_hex": f"0x{regs[4535]:04X}" if 4535 in regs else None,
        "reg4535_decoded": reg4535_flags,
        "modbus_count": len(modbus_table),
        "modbus_registers": modbus_table,
    }


def discover_device_capabilities() -> dict:
    """Read-only probe of live telemetry, raw sensor tables, control fields, plants, daily kWh, and warnings."""
    dev = get_device_config()
    dp = _dev_params()
    today_str = datetime.now(pytz.timezone(_env("TIMEZONE", DEFAULT_TIMEZONE))).strftime("%Y-%m-%d")

    # Also inspect raw register endpoints to discover every sensor (e.g. temperature, BMS, etc.)
    one_day = call_raw_action("queryDeviceDataOneDay", f"{dp}&date={today_str}", timeout=20)
    one_day_summary = {"success": one_day.get("success")}
    if one_day.get("success") and isinstance(one_day.get("data"), dict):
        titles = one_day["data"].get("title") or []
        rows = one_day["data"].get("row") or []
        one_day_summary["titles"] = titles
        one_day_summary["row_count"] = len(rows)
        one_day_summary["latest_row"] = rows[-1] if rows else None
    else:
        one_day_summary["raw"] = one_day.get("raw")

    return {
        "device": dev,
        "date": today_str,
        "telemetry": fetch_live_telemetry(),
        "daily_energy": fetch_daily_solar_kwh(today_str),
        "warnings": fetch_device_warnings(),
        "controls": fetch_ctrl_fields(),
        "raw_device_last_data": call_raw_action("queryDeviceLastData", dp, timeout=15),
        "raw_device_last_raw_data": call_raw_action("queryDeviceLastRawData", dp, timeout=15),
        "raw_one_day_columns": one_day_summary,
        "raw_device_pars": call_raw_action("queryDevicePars", dp, timeout=15),
        "raw_bms_last_data": call_raw_action("queryDeviceBmsLastData", dp, timeout=15),
        "plants": call_raw_action("queryPlants", "", timeout=15),
    }


def build_daily_summary_note(telemetry: dict = None, energy: dict = None, temp_stats: dict = None) -> str:
    """Formats a compact Daily Solar Summary block for LINE notifications (e.g., at 18:30 SBU switch)."""
    tz_name = _env("TIMEZONE", DEFAULT_TIMEZONE)
    try:
        tz = pytz.timezone(tz_name)
    except Exception:
        tz = pytz.UTC
    today_str = datetime.now(tz).strftime("%Y-%m-%d")

    t = telemetry if (telemetry and telemetry.get("success")) else fetch_live_telemetry(tz_name)
    e = energy if (energy and energy.get("success")) else fetch_daily_solar_kwh(today_str, tz_name)

    lines = [f"📊 Daily Solar Summary ({today_str}):"]
    if e and e.get("success"):
        lines.append(f"• Today Solar Yield: {e.get('kwh', 0.0):.2f} kWh")
    if t and t.get("success"):
        soc = t.get("battery_soc")
        volt = t.get("battery_voltage")
        pv_w = t.get("pv_power")
        load_w = t.get("load_power")
        grid_v = t.get("grid_voltage")
        temp_c = t.get("inverter_temp_c")
        grid_txt = f"{grid_v:.1f}V ({'Online' if t.get('grid_online') else 'OFFLINE'})" if grid_v is not None else "N/A"
        batt_txt = f"{soc}% ({volt:.1f}V)" if (soc is not None and volt is not None) else f"{volt}V"
        lines.append(f"• Battery: {batt_txt}")
        lines.append(f"• PV Now: {int(pv_w or 0)}W | Load: {int(load_w or 0)}W")
        if temp_c is not None:
            temp_line = f"• Inverter Temp: {temp_c}°C"
            if temp_stats and temp_stats.get("max_today_c") is not None:
                temp_line += f" (Today: {temp_stats.get('min_today_c')}–{temp_stats.get('max_today_c')}°C)"
            lines.append(temp_line)
        lines.append(f"• Grid: {grid_txt}")
    return "\n".join(lines)


def call_api(action: str, exit_on_failure: bool = False, force: bool = False, extra_line_note: str = None) -> dict:
    """Executes inverter API call with dynamic signing, auto-reauth, retries, and optional date check."""
    if action not in ACTION_DESCRIPTIONS:
        err_msg = f"Error: Unknown action '{action}'"
        logger.error(err_msg)
        if exit_on_failure:
            sys.exit(1)
        return {"success": False, "error": err_msg, "action": action}

    description = ACTION_DESCRIPTIONS[action]

    # Date Gate Check for set-solar (skips early schedule on billing period days unless forced)
    if action == 'set-solar' and not force:
        is_skip, current_day = is_billing_skip_day()
        if is_skip:
            skip_msg = f"Skipped early Solar task for billing period date: {current_day} (runs at 10:00 AM instead)"
            logger.info(skip_msg)
            return {
                "success": True,
                "skipped": True,
                "reason": skip_msg,
                "day": current_day,
                "action": action
            }

    mode = get_auth_mode()
    if mode == "unconfigured":
        err_msg = "No credentials configured. Set SHINEMONITOR_USERNAME & SHINEMONITOR_PASSWORD (recommended) or INVERTER_TOKEN."
        logger.error(err_msg)
        if action != 'read-status':
            send_line_debug(description, "CONFIG_ERROR", {"error": err_msg}, is_success=False)
        if exit_on_failure:
            sys.exit(1)
        return {"success": False, "error": err_msg, "action": action, "auth_mode": mode}

    session = make_session()
    attempts = MAX_RETRIES if action.startswith('set-') else 2 if mode == "dynamic_login" else 1
    force_reauth = False

    for attempt in range(1, attempts + 1):
        url, auth_mode, auth_err = build_signed_request_url(action, force_reauth=force_reauth)
        force_reauth = False

        if auth_err:
            logger.error(f"Auth error on attempt {attempt}/{attempts}: {auth_err}")
            if attempt == attempts:
                if action != 'read-status':
                    send_line_debug(description, "AUTH_ERROR", {"error": auth_err}, is_success=False)
                if exit_on_failure:
                    sys.exit(1)
                return {
                    "success": False,
                    "skipped": False,
                    "action": action,
                    "description": description,
                    "auth_mode": auth_mode,
                    "status_code": "AUTH_ERROR",
                    "error": auth_err,
                    "data": {"error": auth_err},
                }
            time.sleep(3)
            continue

        try:
            logger.info(f"Executing: {description} [mode={auth_mode}] (Attempt {attempt}/{attempts})")
            response = session.get(url, timeout=REQUEST_TIMEOUT)

            try:
                data = response.json()
            except Exception:
                data = {"raw_text": response.text}

            if response.ok and data.get("err") == 0:
                logger.info(f"API Success: {data}")
                if action != 'read-status':
                    send_line_debug(
                        description,
                        response.status_code,
                        data,
                        is_success=True,
                        extra_note=extra_line_note
                    )

                parsed = parse_priority_mode(data) if action == 'read-status' else None
                return {
                    "success": True,
                    "skipped": False,
                    "action": action,
                    "description": description,
                    "auth_mode": auth_mode,
                    "status_code": response.status_code,
                    "data": data,
                    "parsed": parsed,
                }
            else:
                err_code = data.get("err")
                logger.warning(f"API Failure (attempt {attempt}/{attempts}): {data}")

                if auth_mode == "dynamic_login" and err_code in AUTH_ERROR_CODES and attempt < attempts:
                    logger.info("Auth/Sign error detected — invalidating session and re-authenticating...")
                    invalidate_session()
                    force_reauth = True
                    time.sleep(1)
                    continue

                if attempt == attempts:
                    if action != 'read-status':
                        send_line_debug(
                            description,
                            response.status_code,
                            data,
                            is_success=False,
                            extra_note=extra_line_note
                        )
                    if exit_on_failure:
                        sys.exit(1)
                    return {
                        "success": False,
                        "skipped": False,
                        "action": action,
                        "description": description,
                        "auth_mode": auth_mode,
                        "status_code": response.status_code,
                        "data": data,
                    }
                time.sleep(5)

        except Exception as e:
            error_info = {"exception": str(e)}
            logger.error(f"Request Exception: {e}")
            if attempt == attempts:
                if action != 'read-status':
                    send_line_debug(
                        description,
                        "EXCEPTION",
                        error_info,
                        is_success=False,
                        extra_note=extra_line_note
                    )
                if exit_on_failure:
                    sys.exit(1)
                return {
                    "success": False,
                    "skipped": False,
                    "action": action,
                    "description": description,
                    "auth_mode": auth_mode,
                    "status_code": "EXCEPTION",
                    "error": str(e),
                    "data": error_info,
                }
            time.sleep(2)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        logger.error("No action provided. Usage: python inverter_control.py <read-status|set-solar|set-sbu> [--force]")
        sys.exit(1)

    action_arg = sys.argv[1]
    force_arg = "--force" in sys.argv or "-f" in sys.argv
    call_api(action_arg, exit_on_failure=True, force=force_arg)
