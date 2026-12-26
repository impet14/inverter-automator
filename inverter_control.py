import os
import sys
import logging
import time
import json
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


def get_action_tail(action: str) -> str:
    """Builds the canonical ShineMonitor action query tail (used both for SHA-1 signing and URL)."""
    dev = get_device_config()
    sn, pn, devcode, devaddr = dev["sn"], dev["pn"], dev["devcode"], dev["devaddr"]

    if action == "read-status":
        return (
            f"&action=queryDeviceCtrlValue&sn={sn}&pn={pn}"
            f"&devcode={devcode}&devaddr={devaddr}"
            f"&id=los_output_source_priority&i18n=en_US{CLIENT_SUFFIX}"
        )
    if action == "set-solar":
        return (
            f"&action=ctrlDevice&sn={sn}&pn={pn}"
            f"&devcode={devcode}&devaddr={devaddr}"
            f"&id=los_output_source_priority&val=1&i18n=en_US{CLIENT_SUFFIX}"
        )
    if action == "set-sbu":
        return (
            f"&action=ctrlDevice&sn={sn}&pn={pn}"
            f"&devcode={devcode}&devaddr={devaddr}"
            f"&id=los_output_source_priority&val=2&i18n=en_US{CLIENT_SUFFIX}"
        )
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
                    # Cap cache lifetime to at most 12 hours to stay fresh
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


def send_line_debug(action_desc, status_code, response_data, is_success=True):
    """Sends detailed debug / notification message to LINE."""
    line_token = _env('LINE_CHANNEL_ACCESS_TOKEN')
    line_user_id = _env('LINE_USER_ID')

    if not line_token or not line_user_id:
        logger.warning("LINE credentials missing; skipping LINE notification.")
        return

    icon = "✅" if is_success else "❌"

    try:
        formatted_json = json.dumps(response_data, indent=2, ensure_ascii=False)
    except Exception:
        formatted_json = str(response_data)

    message = (
        f"{icon} Inverter Task: {action_desc}\n"
        f"----------------------\n"
        f"HTTP Status: {status_code}\n"
        f"Body:\n{formatted_json}"
    )

    url = "https://api.line.me/v2/bot/message/push"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {line_token}"}
    payload = {"to": line_user_id, "messages": [{"type": "text", "text": message}]}

    try:
        r = requests.post(url, headers=headers, json=payload, timeout=15)
        if not r.ok:
            logger.error(f"LINE API returned HTTP {r.status_code}: {r.text}")
    except Exception as e:
        logger.error(f"LINE Notification Failed: {e}")


def call_api(action: str, exit_on_failure: bool = False, force: bool = False) -> dict:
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
                    send_line_debug(description, response.status_code, data, is_success=True)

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

                # If dynamic login got an auth/sign error, invalidate cache and force re-login on next attempt
                if auth_mode == "dynamic_login" and err_code in AUTH_ERROR_CODES and attempt < attempts:
                    logger.info("Auth/Sign error detected — invalidating session and re-authenticating...")
                    invalidate_session()
                    force_reauth = True
                    time.sleep(1)
                    continue

                if attempt == attempts:
                    if action != 'read-status':
                        send_line_debug(description, response.status_code, data, is_success=False)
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
                    send_line_debug(description, "EXCEPTION", error_info, is_success=False)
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

            return {"success": False, "api_action": api_action, "status_code": resp.status_code, "raw": data}
        except Exception as e:
            return {"success": False, "api_action": api_action, "error": str(e)}

    return {"success": False, "api_action": api_action, "error": "Max attempts reached"}


def discover_device_capabilities() -> dict:
    """Read-only probe of all live telemetry, control fields, plants, and warnings for this inverter."""
    dev = get_device_config()
    dev_params = f"&sn={dev['sn']}&pn={dev['pn']}&devcode={dev['devcode']}&devaddr={dev['devaddr']}"
    today_str = datetime.now(pytz.timezone(_env("TIMEZONE", DEFAULT_TIMEZONE))).strftime("%Y-%m-%d")

    probes = {
        "energy_flow": ("queryDeviceEnergyFlowEs", dev_params),
        "sp_last_data": ("querySPDeviceLastData", dev_params),
        "device_pars_es": ("queryDeviceParsEs", dev_params),
        "ctrl_fields": ("queryDeviceCtrlField", dev_params),
        "plants": ("queryPlants", ""),
        "device_warnings": ("queryDeviceWarning", f"{dev_params}&page=0&pagesize=10"),
        "energy_day": ("queryDeviceEnergyDay", f"{dev_params}&date={today_str}"),
    }

    results = {}
    for key, (api_action, params) in probes.items():
        results[key] = call_raw_action(api_action, params, timeout=20)
    return {
        "device": dev,
        "date": today_str,
        "results": results,
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        logger.error("No action provided. Usage: python inverter_control.py <read-status|set-solar|set-sbu> [--force]")
        sys.exit(1)

    action_arg = sys.argv[1]
    force_arg = "--force" in sys.argv or "-f" in sys.argv
    call_api(action_arg, exit_on_failure=True, force=force_arg)
