import os
import math
import logging
import time
from datetime import datetime, date
from collections import deque
import threading
import pytz
import requests
from flask import Flask, jsonify, request, render_template, Response
from apscheduler.schedulers.background import BackgroundScheduler

import inverter_control
from database import InverterDatabase

# --- Logging Configuration ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger("inverter-automator")

# --- Configuration ---
PORT = int(os.environ.get("PORT", "10000"))
TIMEZONE_NAME = os.environ.get("TIMEZONE", "Asia/Bangkok").strip() or "Asia/Bangkok"
try:
    TIMEZONE = pytz.timezone(TIMEZONE_NAME)
except Exception:
    TIMEZONE = pytz.timezone("Asia/Bangkok")
    TIMEZONE_NAME = "Asia/Bangkok"

# Schedules (Configurable via env vars, defaults in Asia/Bangkok UTC+7)
SOLAR_HOURS = os.environ.get("SOLAR_CRON_HOUR", "4").strip() or "4"
SOLAR_MINUTES = os.environ.get("SOLAR_CRON_MINUTE", "0,10,20").strip() or "0,10,20"

SOLAR_BILLING_HOURS = os.environ.get("SOLAR_BILLING_CRON_HOUR", "10").strip() or "10"
SOLAR_BILLING_MINUTES = os.environ.get("SOLAR_BILLING_CRON_MINUTE", "0,10,20").strip() or "0,10,20"

SBU_HOURS = os.environ.get("SBU_CRON_HOUR", "18").strip() or "18"
SBU_MINUTES = os.environ.get("SBU_CRON_MINUTE", "30").strip() or "30"

STATUS_HOURS = os.environ.get("STATUS_CRON_HOUR", "*/4").strip() or "*/4"
STATUS_MINUTES = os.environ.get("STATUS_CRON_MINUTE", "0").strip() or "0"

# Telemetry polling & Smart Safety Guards (tuned for PowMr POW-HVM6.2M-48V-N)
TELEMETRY_POLL_MINUTES = max(2, int(os.environ.get("TELEMETRY_POLL_MINUTES", "5")))
BATTERY_GUARD_ENABLED = os.environ.get("BATTERY_GUARD_ENABLED", "true").strip().lower() in ("true", "1", "yes")
BATTERY_MIN_SOC = int(os.environ.get("BATTERY_MIN_SOC", "25"))
BATTERY_MIN_VOLTAGE = float(os.environ.get("BATTERY_MIN_VOLTAGE", "44.0"))
BATTERY_GUARD_COOLDOWN_MIN = int(os.environ.get("BATTERY_GUARD_COOLDOWN_MIN", "60"))

GRID_ALERT_ENABLED = os.environ.get("GRID_ALERT_ENABLED", "true").strip().lower() in ("true", "1", "yes")
FAULT_ALERT_ENABLED = os.environ.get("FAULT_ALERT_ENABLED", "true").strip().lower() in ("true", "1", "yes")

# 2-Tier Thermal Monitoring (Reg 4557): Warning >= 75°C, Critical >= 85°C, Cool-down < 68°C
TEMP_ALERT_ENABLED = os.environ.get("TEMP_ALERT_ENABLED", "true").strip().lower() in ("true", "1", "yes")
TEMP_WARNING_C = float(os.environ.get("TEMP_WARNING_C", "75.0"))
TEMP_CRITICAL_C = float(os.environ.get("TEMP_CRITICAL_C", "85.0"))
TEMP_COOLDOWN_MIN = int(os.environ.get("TEMP_COOLDOWN_MIN", "30"))

# Energy Economics, Asset Metadata & Maintenance (4x12V 200Ah GEL = 9.60 kWh nominal)
ELECTRICITY_RATE_THB = float(os.environ.get("ELECTRICITY_RATE_THB", "4.20"))
CO2_FACTOR_KG_PER_KWH = float(os.environ.get("CO2_FACTOR_KG_PER_KWH", "0.4999"))
BATTERY_CAPACITY_KWH = float(os.environ.get("BATTERY_CAPACITY_KWH", "9.60"))
BATTERY_AH = float(os.environ.get("BATTERY_AH", "200.0"))
BATTERY_SERIES_COUNT = int(os.environ.get("BATTERY_SERIES_COUNT", "4"))
PV_CAPACITY_KWP = float(os.environ.get("PV_CAPACITY_KWP", "5.50"))
PLANT_INSTALL_DATE = os.environ.get("PLANT_INSTALL_DATE", "2025-06-08").strip() or "2025-06-08"
LAST_FILTER_CLEAN_DATE = os.environ.get("LAST_FILTER_CLEAN_DATE", "2026-12-27").strip() or "2026-12-27"
FILTER_CLEAN_INTERVAL_DAYS = int(os.environ.get("FILTER_CLEAN_INTERVAL_DAYS", "30"))

# Free Open-Meteo Weather & Solar Irradiance (W/m²) — $0/mo, zero API key required
WEATHER_LAT = float(os.environ.get("WEATHER_LAT", "13.7563"))
WEATHER_LON = float(os.environ.get("WEATHER_LON", "100.5018"))
WEATHER_LOCATION = os.environ.get("WEATHER_LOCATION", "Bangkok, TH").strip() or "Bangkok, TH"
_weather_cache = {"ts": 0.0, "data": None}

API_KEY = os.environ.get("API_KEY", "").strip()

# --- Application & Persistence ---
app = Flask(__name__, template_folder="templates", static_folder="static")
db = InverterDatabase()

SERVICE_START_TIME = datetime.now(pytz.UTC)
external_ping_counter = 0
last_external_ping_time = None
last_external_ping_source = None
internal_health_counter = 0
last_internal_health_time = None

latest_inverter_status = {
    "mode": "Unknown",
    "description": "Not yet checked",
    "val": None,
    "icon": "⚡",
    "checked_at": None
}
latest_telemetry = None
latest_daily_energy = {"date": None, "kwh": 0.0, "source": "pending"}
latest_warnings = {"count": 0, "warnings": [], "checked_at": None}

temp_stats = {
    "date": None,
    "current_c": None,
    "min_today_c": None,
    "max_today_c": None,
    "bus_voltage": None,
    "alert_level": "normal",  # normal | warning | critical
    "overheat_active": False,
    "last_overheat_alert_ts": 0.0,
    "updated_at": None,
}

guard_state = {
    "low_battery_streak": 0,
    "last_battery_switch_ts": 0.0,
    "last_battery_switch_at": None,
    "last_grid_online": None,
    "grid_outage_since": None,
    "seen_warning_keys": set(),
    "last_fault_mode_alerted": False,
}

activity_logs = deque(maxlen=80)
state_lock = threading.Lock()


def get_uptime_string():
    delta = datetime.now(pytz.UTC) - SERVICE_START_TIME
    days = delta.days
    hours, rem = divmod(delta.seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    parts = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    parts.append(f"{seconds}s")
    return " ".join(parts)


def _is_render_internal_healthcheck() -> bool:
    ua = (request.headers.get("User-Agent") or "").strip()
    if ua.lower().startswith("render/"):
        return True
    if not request.headers.get("X-Forwarded-For") and not request.headers.get("CF-Ray") and "uptimerobot" not in ua.lower():
        return True
    return False


def _record_external_ping(source_hint=None):
    global external_ping_counter, last_external_ping_time, last_external_ping_source
    ua = (request.headers.get("User-Agent") or "unknown").strip()
    if source_hint:
        source = source_hint
    elif "uptimerobot" in ua.lower():
        source = "UptimeRobot"
    elif "cron-job" in ua.lower():
        source = "cron-job.org"
    elif "betterstack" in ua.lower() or "betteruptime" in ua.lower():
        source = "BetterStack"
    else:
        source = ua[:40]
    with state_lock:
        external_ping_counter += 1
        last_external_ping_time = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
        last_external_ping_source = source


def record_activity(action, trigger_type, result):
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
    is_skipped = result.get("skipped", False)
    is_success = result.get("success", False)

    if is_skipped:
        status = "skipped"
        message = result.get("reason", "Skipped by rule")
    elif is_success:
        status = "success"
        message = result.get("summary") or f"HTTP {result.get('status_code', 200)} OK"
        if result.get("parsed") and not result.get("summary"):
            p = result["parsed"]
            message += f" ({p.get('name', '')}: {p.get('description', '')})"
    else:
        status = "failure"
        message = result.get("error") or str(result.get("data", "Failed"))

    entry = {
        "timestamp": now_local,
        "ts": now_local,
        "action": action,
        "trigger": trigger_type,
        "trigger_type": trigger_type,
        "status": status,
        "message": str(message)[:240],
    }
    with state_lock:
        activity_logs.appendleft(entry)

    db.insert_activity_log(now_local, action, trigger_type, status, str(message)[:240], raw=result)


def update_inverter_status_from_result(action, result):
    global latest_inverter_status
    if not result or not result.get("success") or result.get("skipped"):
        return

    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
    parsed = result.get("parsed")

    if parsed:
        with state_lock:
            latest_inverter_status = {
                "mode": parsed.get("name", "Unknown"),
                "description": parsed.get("description", "Unknown"),
                "val": parsed.get("val"),
                "icon": parsed.get("icon", "⚡"),
                "checked_at": now_local
            }
    elif action == "set-solar":
        with state_lock:
            latest_inverter_status = {
                "mode": "SOLAR",
                "description": "Solar First",
                "val": 1,
                "icon": "☀️",
                "checked_at": now_local
            }
    elif action == "set-sbu":
        with state_lock:
            latest_inverter_status = {
                "mode": "SBU",
                "description": "Solar-Battery-Utility",
                "val": 2,
                "icon": "🔋",
                "checked_at": now_local
            }


def _update_temp_stats(telemetry: dict):
    """Updates daily min/max/current inverter temperature (Reg 4557) & DC Bus V (Reg 4517)."""
    if not telemetry or not telemetry.get("success"):
        return
    temp_c = telemetry.get("inverter_temp_c")
    bus_v = telemetry.get("bus_voltage")
    now_dt = datetime.now(TIMEZONE)
    today_str = now_dt.strftime("%Y-%m-%d")
    now_local = now_dt.strftime("%Y-%m-%d %H:%M:%S")

    with state_lock:
        if temp_stats["date"] != today_str:
            temp_stats["date"] = today_str
            temp_stats["min_today_c"] = None
            temp_stats["max_today_c"] = None
        if bus_v is not None:
            temp_stats["bus_voltage"] = bus_v
        if temp_c is not None:
            temp_stats["current_c"] = temp_c
            temp_stats["updated_at"] = now_local
            if temp_stats["min_today_c"] is None or temp_c < temp_stats["min_today_c"]:
                temp_stats["min_today_c"] = temp_c
            if temp_stats["max_today_c"] is None or temp_c > temp_stats["max_today_c"]:
                temp_stats["max_today_c"] = temp_c


def _evaluate_temp_alert(telemetry: dict):
    """
    2-Tier Thermal Guard (Reg 4557):
      - Warning tier: >= TEMP_WARNING_C (default 75°C)
      - Critical tier: >= TEMP_CRITICAL_C (default 85°C — near 95-100°C Error 02 shutdown)
      - Cool-down recovery alert when temp drops <= TEMP_WARNING_C - 7°C
    """
    if not TEMP_ALERT_ENABLED:
        return
    temp_c = telemetry.get("inverter_temp_c")
    if temp_c is None:
        return

    now_ts = time.time()
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")

    with state_lock:
        prev_level = temp_stats["alert_level"]
        overheat_active = temp_stats["overheat_active"]
        since_last_min = (now_ts - temp_stats["last_overheat_alert_ts"]) / 60.0
        peak_today = temp_stats["max_today_c"]

    if temp_c >= TEMP_CRITICAL_C:
        new_level = "critical"
    elif temp_c >= TEMP_WARNING_C:
        new_level = "warning"
    else:
        new_level = "normal"

    if new_level in ("warning", "critical"):
        escalated = (new_level == "critical" and prev_level != "critical")
        if (not overheat_active) or escalated or (since_last_min >= TEMP_COOLDOWN_MIN):
            with state_lock:
                temp_stats["overheat_active"] = True
                temp_stats["alert_level"] = new_level
                temp_stats["last_overheat_alert_ts"] = now_ts

            title = (
                f"🔥 CRITICAL Inverter Overheat! ({now_local})"
                if new_level == "critical"
                else f"⚠️ High Inverter Temperature ({now_local})"
            )
            advice = (
                "• Action: Check fans, clean dust mesh, add airflow (Error 02 trips ~95–100°C)"
                if new_level == "critical"
                else "• Note: Monitor ventilation during midday PV peak"
            )
            msg = (
                f"{title}\n"
                f"----------------------\n"
                f"• Inverter Temp: {temp_c}°C (Warn ≥ {TEMP_WARNING_C:.0f}°C / Crit ≥ {TEMP_CRITICAL_C:.0f}°C)\n"
                f"• Today Peak: {peak_today}°C\n"
                f"• PV: {int(telemetry.get('pv_power') or 0)}W | Load: {int(telemetry.get('load_power') or 0)}W\n"
                f"• Battery: {telemetry.get('battery_soc')}% ({telemetry.get('battery_voltage')}V)\n"
                f"{advice}"
            )
            logger.warning(msg)
            inverter_control.send_notification(msg, severity=new_level)
            record_activity("temp-alert", "monitor", {"success": False, "error": f"[{new_level.upper()}] Inverter temp {temp_c}°C"})
    elif overheat_active and temp_c <= (TEMP_WARNING_C - 7.0):
        with state_lock:
            temp_stats["overheat_active"] = False
            temp_stats["alert_level"] = "normal"
        msg = (
            f"✅ Inverter Temperature Normal ({now_local})\n"
            f"----------------------\n"
            f"• Current Temp: {temp_c}°C (Cooled below {TEMP_WARNING_C - 7.0:.0f}°C)\n"
            f"• Today Peak: {peak_today}°C"
        )
        logger.info(msg)
        inverter_control.send_notification(msg, severity="info")
        record_activity("temp-alert", "monitor", {"success": True, "summary": f"Temp cooled to {temp_c}°C"})


def _evaluate_safety_guards(telemetry: dict, warn_res: dict):
    """Evaluates Grid Outage/Restore, Hardware Fault/Warning, and Smart Battery Guard."""
    now_ts = time.time()
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")

    # 1. Grid Outage / Restore Detection
    grid_online = telemetry.get("grid_online")
    grid_v = telemetry.get("grid_voltage")
    if GRID_ALERT_ENABLED and grid_online is not None:
        with state_lock:
            prev_grid = guard_state["last_grid_online"]
            guard_state["last_grid_online"] = grid_online
            outage_since = guard_state["grid_outage_since"]

        if prev_grid is True and grid_online is False:
            with state_lock:
                guard_state["grid_outage_since"] = now_local
            msg = (
                f"🚨 Grid Outage Detected! ({now_local})\n"
                f"----------------------\n"
                f"• Grid Voltage: {grid_v}V\n"
                f"• Battery: {telemetry.get('battery_soc')}% ({telemetry.get('battery_voltage')}V)\n"
                f"• Load: {int(telemetry.get('load_power') or 0)}W\n"
                f"• State: {telemetry.get('working_state')}"
            )
            logger.warning(msg)
            inverter_control.send_notification(msg, severity="critical")
            record_activity("grid-alert", "monitor", {"success": False, "error": f"Grid outage detected ({grid_v}V)"})

        elif prev_grid is False and grid_online is True:
            with state_lock:
                guard_state["grid_outage_since"] = None
            msg = (
                f"✅ Grid Power Restored ({now_local})\n"
                f"----------------------\n"
                f"• Grid Voltage: {grid_v}V ({telemetry.get('grid_frequency')}Hz)\n"
                f"• Outage Since: {outage_since or 'Unknown'}\n"
                f"• Battery: {telemetry.get('battery_soc')}% ({telemetry.get('battery_voltage')}V)"
            )
            logger.info(msg)
            inverter_control.send_notification(msg, severity="info")
            record_activity("grid-alert", "monitor", {"success": True, "summary": f"Grid restored ({grid_v}V)"})

    # 2. Inverter Fault Mode & Warning Detection
    if FAULT_ALERT_ENABLED:
        working_state = str(telemetry.get("working_state") or "")
        is_fault_mode = "fault" in working_state.lower() or "error" in working_state.lower()
        with state_lock:
            prev_fault_alerted = guard_state["last_fault_mode_alerted"]
            guard_state["last_fault_mode_alerted"] = is_fault_mode

        if is_fault_mode and not prev_fault_alerted:
            msg = (
                f"🚨 Inverter Fault State Detected! ({now_local})\n"
                f"----------------------\n"
                f"• Working State: {working_state}\n"
                f"• Battery: {telemetry.get('battery_soc')}% ({telemetry.get('battery_voltage')}V)\n"
                f"• Grid: {grid_v}V | Load: {int(telemetry.get('load_power') or 0)}W"
            )
            logger.error(msg)
            inverter_control.send_notification(msg, severity="critical")
            record_activity("fault-alert", "monitor", {"success": False, "error": f"Inverter state: {working_state}"})

        if warn_res and warn_res.get("success"):
            new_warnings = []
            with state_lock:
                for w in warn_res.get("warnings") or []:
                    w_key = f"{w.get('id')}:{w.get('code')}:{w.get('gts')}"
                    if w_key not in guard_state["seen_warning_keys"]:
                        guard_state["seen_warning_keys"].add(w_key)
                        new_warnings.append(w)
                if len(guard_state["seen_warning_keys"]) > 200:
                    guard_state["seen_warning_keys"] = set(list(guard_state["seen_warning_keys"])[-100:])

            if new_warnings:
                lines = [f"⚠️ Inverter Warning Alert ({now_local})", "----------------------"]
                for w in new_warnings[:5]:
                    lines.append(f"• [{w.get('code') or w.get('id')}] {w.get('desc')} ({w.get('gts')})")
                inverter_control.send_notification("\n".join(lines), severity="warning")
                record_activity("warning-alert", "monitor", {"success": False, "error": f"{len(new_warnings)} new warning(s)"})

    # 3. Smart Battery-Aware Early Switch (SBU -> Solar/Grid)
    if not BATTERY_GUARD_ENABLED:
        return

    soc = telemetry.get("battery_soc")
    volt = telemetry.get("battery_voltage")
    prio = (telemetry.get("output_priority") or {}).get("name", "")
    working = str(telemetry.get("working_state") or "").lower()
    in_battery_sbu = (prio == "SBU") or ("battery" in working)

    soc_low = (soc is not None and soc <= BATTERY_MIN_SOC)
    volt_low = (volt is not None and volt > 10.0 and volt <= BATTERY_MIN_VOLTAGE)

    if in_battery_sbu and (soc_low or volt_low):
        with state_lock:
            guard_state["low_battery_streak"] += 1
            streak = guard_state["low_battery_streak"]
            since_last_min = (now_ts - guard_state["last_battery_switch_ts"]) / 60.0

        logger.warning(
            f"Low battery in SBU/Battery mode: SOC={soc}% (min {BATTERY_MIN_SOC}%), "
            f"V={volt}V (min {BATTERY_MIN_VOLTAGE}V) | streak={streak}/2"
        )

        if streak >= 2 and since_last_min >= BATTERY_GUARD_COOLDOWN_MIN:
            reason_parts = []
            if soc_low:
                reason_parts.append(f"SOC {soc}% ≤ {BATTERY_MIN_SOC}%")
            if volt_low:
                reason_parts.append(f"Voltage {volt}V ≤ {BATTERY_MIN_VOLTAGE}V")
            note = (
                f"🛡️ Smart Battery Guard Triggered ({now_local})\n"
                f"• Reason: {', '.join(reason_parts)}\n"
                f"• Current Battery: {soc}% ({volt}V)\n"
                f"• Load: {int(telemetry.get('load_power') or 0)}W | Grid: {grid_v}V\n"
                f"• Action: Auto-switched early from SBU → SOLAR/Grid"
            )
            res = inverter_control.call_api("set-solar", exit_on_failure=False, force=True, extra_line_note=note)
            record_activity("set-solar", "battery-guard", res)
            update_inverter_status_from_result("set-solar", res)
            with state_lock:
                guard_state["last_battery_switch_ts"] = now_ts
                guard_state["last_battery_switch_at"] = now_local
                guard_state["low_battery_streak"] = 0
    else:
        with state_lock:
            guard_state["low_battery_streak"] = 0


def backfill_date_from_cloud(date_str: str) -> dict:
    """Fetches a full day's 5-min history from Eybond Cloud and backfills the database."""
    if inverter_control.get_auth_mode() not in ("dynamic_login", "token_secret"):
        return {"success": False, "error": "Dynamic auth required for cloud history backfill"}
    hist = inverter_control.fetch_day_history(date_str=date_str, tz_name=TIMEZONE_NAME)
    if hist.get("success"):
        recs = hist.get("records") or []
        inserted = db.bulk_backfill_telemetry(recs)
        if recs:
            db.upsert_daily_summary(date_str, solar_kwh=hist.get("solar_kwh"))
        with state_lock:
            _balance_cache["ts"] = 0.0
        return {"success": True, "date": date_str, "backfilled": inserted, "solar_kwh": hist.get("solar_kwh", 0.0)}
    return hist


def refresh_telemetry_and_monitor(run_guards: bool = True) -> dict:
    """Polls cloud telemetry, raw Modbus temperature (4557), daily kWh, persists to DB, and runs guards."""
    global latest_telemetry, latest_daily_energy, latest_warnings

    if inverter_control.get_auth_mode() not in ("dynamic_login", "token_secret"):
        return {"success": False, "error": "Dynamic auth required for live telemetry"}

    t_res = inverter_control.fetch_live_telemetry(TIMEZONE_NAME)
    w_res = inverter_control.fetch_device_warnings()
    e_res = inverter_control.fetch_daily_solar_kwh(tz_name=TIMEZONE_NAME)

    now_dt = datetime.now(TIMEZONE)
    now_local = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    today_str = now_dt.strftime("%Y-%m-%d")

    if t_res.get("success"):
        with state_lock:
            latest_telemetry = t_res
        _update_temp_stats(t_res)
        db.insert_telemetry(t_res, source="live")
        with state_lock:
            _balance_cache["ts"] = 0.0
        if t_res.get("output_priority"):
            update_inverter_status_from_result("read-status", {"success": True, "parsed": t_res["output_priority"]})

    if e_res.get("success"):
        with state_lock:
            latest_daily_energy = e_res

    if t_res.get("success") or e_res.get("success"):
        db.upsert_daily_summary(
            today_str,
            solar_kwh=(e_res.get("kwh") if e_res.get("success") else None),
            updated_at=now_local
        )

    if w_res.get("success"):
        with state_lock:
            latest_warnings = {
                "count": w_res.get("count", 0),
                "warnings": w_res.get("warnings", []),
                "checked_at": now_local,
            }

    if run_guards and t_res.get("success"):
        _evaluate_safety_guards(t_res, w_res)
        _evaluate_temp_alert(t_res)

    return {
        "success": t_res.get("success", False),
        "telemetry": latest_telemetry,
        "temperature": get_temp_summary(),
        "daily_energy": latest_daily_energy,
        "economics": get_energy_economics(),
        "engineering": get_engineering_kpis(),
        "weather": fetch_local_weather(),
        "sun": compute_sun_info(),
        "notifications": inverter_control.get_notification_status(),
        "warnings": latest_warnings,
    }


# --- Scheduled Task Callbacks ---
def scheduled_solar_task():
    logger.info("Executing scheduled SOLAR task (Normal schedule)")
    result = inverter_control.call_api('set-solar', exit_on_failure=False, force=False)
    record_activity('set-solar', 'scheduled', result)
    update_inverter_status_from_result('set-solar', result)


def scheduled_solar_billing_task():
    is_billing, current_day = inverter_control.is_billing_skip_day(TIMEZONE_NAME)
    if not is_billing:
        logger.info(f"Skipping billing-day SOLAR task on non-billing date: {current_day}")
        return
    logger.info(f"Executing scheduled SOLAR task (Billing day {current_day} @ {SOLAR_BILLING_HOURS}:{SOLAR_BILLING_MINUTES})")
    result = inverter_control.call_api('set-solar', exit_on_failure=False, force=True)
    record_activity('set-solar', 'scheduled-billing', result)
    update_inverter_status_from_result('set-solar', result)


def scheduled_sbu_task():
    logger.info("Executing scheduled SBU task with Daily Solar Summary")
    summary_note = None
    try:
        if inverter_control.get_auth_mode() in ("dynamic_login", "token_secret"):
            refreshed = refresh_telemetry_and_monitor(run_guards=False)
            summary_note = inverter_control.build_daily_summary_note(
                telemetry=refreshed.get("telemetry"),
                energy=refreshed.get("daily_energy"),
                temp_stats=refreshed.get("temperature")
            )
    except Exception as e:
        logger.warning(f"Could not build daily solar summary before SBU switch: {e}")

    result = inverter_control.call_api('set-sbu', exit_on_failure=False, force=False, extra_line_note=summary_note)
    record_activity('set-sbu', 'scheduled', result)
    update_inverter_status_from_result('set-sbu', result)


def scheduled_status_task():
    logger.info("Executing scheduled STATUS check task")
    result = inverter_control.call_api('read-status', exit_on_failure=False, force=False)
    record_activity('read-status', 'scheduled', result)
    update_inverter_status_from_result('read-status', result)


def scheduled_telemetry_task():
    logger.info("Polling live telemetry, persisting to DB & running safety guards...")
    refresh_telemetry_and_monitor(run_guards=True)


# --- Scheduler Initialization (Fork-Safe & Self-Healing for Gunicorn/Render) ---
scheduler = None
_init_lock = threading.Lock()
_started_pid = None


def is_scheduler_thread_alive() -> bool:
    if scheduler is None or not scheduler.running:
        return False
    t = getattr(scheduler, "_thread", None)
    return bool(t is not None and t.is_alive())


def _create_and_start_scheduler():
    sched = BackgroundScheduler(timezone=TIMEZONE, misfire_grace_time=300)

    billing_days_expr = inverter_control.get_billing_days_cron_expr()
    normal_days_expr = inverter_control.get_normal_days_cron_expr() if billing_days_expr else "*"

    sched.add_job(
        scheduled_solar_task,
        'cron',
        day=normal_days_expr,
        hour=SOLAR_HOURS,
        minute=SOLAR_MINUTES,
        id='job_set_solar',
        name='Solar Priority Switch (Normal Days)'
    )

    if billing_days_expr:
        sched.add_job(
            scheduled_solar_billing_task,
            'cron',
            day=billing_days_expr,
            hour=SOLAR_BILLING_HOURS,
            minute=SOLAR_BILLING_MINUTES,
            id='job_set_solar_billing',
            name=f'Solar Priority Switch (Billing Days {billing_days_expr})'
        )

    sched.add_job(
        scheduled_sbu_task,
        'cron',
        hour=SBU_HOURS,
        minute=SBU_MINUTES,
        id='job_set_sbu',
        name='SBU Priority Switch + Daily Summary'
    )

    sched.add_job(
        scheduled_status_task,
        'cron',
        hour=STATUS_HOURS,
        minute=STATUS_MINUTES,
        id='job_read_status',
        name='Output Status Query'
    )

    sched.add_job(
        scheduled_telemetry_task,
        'interval',
        minutes=TELEMETRY_POLL_MINUTES,
        id='job_telemetry_monitor',
        name=f'Live Telemetry & Safety Guard (every {TELEMETRY_POLL_MINUTES}m)'
    )

    sched.start()
    logger.info(
        f"APScheduler started in PID={os.getpid()} | tz={TIMEZONE_NAME} | "
        f"auth={inverter_control.get_auth_mode()} | db={db.engine} | "
        f"thread_alive={bool(sched._thread and sched._thread.is_alive())}"
    )
    for j in sched.get_jobs():
        logger.info(f" - Configured Job '{j.id}': {j.name} (Next run: {j.next_run_time})")
    return sched


def initial_startup_sync():
    time.sleep(2)
    logger.info(f"Running startup initial telemetry & cloud backfill sync in PID={os.getpid()}...")
    try:
        if inverter_control.get_auth_mode() in ("dynamic_login", "token_secret"):
            today_str = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
            # Backfill today's 5-min history from Eybond Cloud so charts are instantly populated after deploy!
            bf = backfill_date_from_cloud(today_str)
            logger.info(f"Startup cloud backfill ({today_str}): {bf.get('backfilled', 0)} pts, {bf.get('solar_kwh', 0.0)} kWh")

            res = refresh_telemetry_and_monitor(run_guards=False)
            if res.get("telemetry") and res["telemetry"].get("success"):
                with state_lock:
                    guard_state["last_grid_online"] = res["telemetry"].get("grid_online")
                    for w in (res.get("warnings") or {}).get("warnings") or []:
                        guard_state["seen_warning_keys"].add(f"{w.get('id')}:{w.get('code')}:{w.get('gts')}")
        else:
            res = inverter_control.call_api('read-status', exit_on_failure=False, force=True)
            record_activity('read-status', 'startup', res)
            update_inverter_status_from_result('read-status', res)
    except Exception as e:
        logger.error(f"Startup sync error: {e}")


def start_background_services():
    global scheduler, _started_pid
    pid = os.getpid()
    if _started_pid == pid and is_scheduler_thread_alive():
        return

    with _init_lock:
        if _started_pid == pid and is_scheduler_thread_alive():
            return
        if scheduler is not None:
            try:
                scheduler.shutdown(wait=False)
            except Exception:
                pass
        scheduler = _create_and_start_scheduler()
        _started_pid = pid
        threading.Thread(target=initial_startup_sync, daemon=True).start()


@app.before_request
def _ensure_background_services_alive():
    if _started_pid != os.getpid() or not is_scheduler_thread_alive():
        start_background_services()


# --- Helper Functions for Endpoints ---
def check_api_key():
    if not API_KEY:
        return True
    provided = request.headers.get("X-API-Key") or request.args.get("key") or request.form.get("key")
    return provided == API_KEY


def get_next_job_runs():
    runs = {}
    if scheduler is None:
        return runs
    for j in scheduler.get_jobs():
        if j.next_run_time:
            local_time = j.next_run_time.astimezone(TIMEZONE)
            delta = j.next_run_time - datetime.now(TIMEZONE)
            total_sec = delta.total_seconds()
            if total_sec <= 0:
                time_until = "due now"
            else:
                mins = int(total_sec // 60)
                hrs, rem_mins = divmod(mins, 60)
                days_left, rem_hrs = divmod(hrs, 24)
                if days_left > 0:
                    time_until = f"in {days_left}d {rem_hrs}h {rem_mins}m"
                elif hrs > 0:
                    time_until = f"in {hrs}h {rem_mins}m"
                else:
                    time_until = f"in {rem_mins}m"
            runs[j.id] = {
                "name": j.name,
                "next_run": local_time.strftime("%Y-%m-%d %H:%M:%S"),
                "time_until": time_until
            }
        else:
            runs[j.id] = {"name": j.name, "next_run": "Paused", "time_until": ""}
    return runs


def get_next_solar_run():
    if scheduler is None:
        return {"next_run": "Starting...", "time_until": "", "schedule_type": "Starting"}
    candidates = []
    for job_id in ("job_set_solar", "job_set_solar_billing"):
        job = scheduler.get_job(job_id)
        if job and job.next_run_time:
            candidates.append(job)
    if not candidates:
        return {"next_run": "Paused", "time_until": "", "schedule_type": "Paused"}
    earliest = min(candidates, key=lambda j: j.next_run_time)
    runs = get_next_job_runs()
    info = runs.get(earliest.id, {"next_run": "Paused", "time_until": ""})
    is_billing_job = earliest.id == "job_set_solar_billing"
    return {
        "job_id": earliest.id,
        "next_run": info["next_run"],
        "time_until": info["time_until"],
        "is_billing": is_billing_job,
        "schedule_type": "Billing Late Solar" if is_billing_job else "Normal Solar",
    }


def get_temp_summary():
    with state_lock:
        tc = temp_stats["current_c"]
        if tc is None:
            band = "unknown"
        elif tc >= TEMP_CRITICAL_C:
            band = "critical"
        elif tc >= TEMP_WARNING_C:
            band = "warning"
        elif tc >= 60.0:
            band = "warm"
        else:
            band = "cool"
        return {
            "date": temp_stats["date"],
            "current_c": tc,
            "min_today_c": temp_stats["min_today_c"],
            "max_today_c": temp_stats["max_today_c"],
            "bus_voltage": temp_stats["bus_voltage"],
            "band": band,
            "alert_level": temp_stats["alert_level"],
            "overheat_active": temp_stats["overheat_active"],
            "warning_threshold_c": TEMP_WARNING_C,
            "critical_threshold_c": TEMP_CRITICAL_C,
            "alert_enabled": TEMP_ALERT_ENABLED,
            "register": 4557,
            "updated_at": temp_stats["updated_at"],
        }


def get_energy_economics():
    """Computes live financial savings (THB), CO2 avoided (kg), battery autonomy, and PowMr RGB LED state."""
    with state_lock:
        t = latest_telemetry or {}
        e = latest_daily_energy or {}
    kwh = float(e.get("kwh") or 0.0)
    est_savings_thb = round(kwh * ELECTRICITY_RATE_THB, 2)
    co2_avoided_kg = round(kwh * CO2_FACTOR_KG_PER_KWH, 2)

    soc = t.get("battery_soc")
    load_w = float(t.get("load_power") or 0.0)
    pv_w = float(t.get("pv_power") or 0.0)
    dis_a = float(t.get("battery_discharge_current") or 0.0)
    working = str(t.get("working_state") or "").lower()

    # Estimate remaining usable battery runtime down to BATTERY_MIN_SOC
    autonomy_hours = None
    if soc is not None:
        usable_pct = max(0.0, float(soc) - float(BATTERY_MIN_SOC)) / 100.0
        usable_wh = usable_pct * BATTERY_CAPACITY_KWH * 1000.0
        eff_load_w = max(load_w, 60.0)  # include ~50W inverter standby self-consumption
        autonomy_hours = round(min(usable_wh / eff_load_w, 99.9), 1)

    # Authentic PowMr POW-HVM6.2M-48V-N RGB LED Ring color mapping:
    # Purple = PV Active | Red = Battery Mode | Blue = Utility/Line Mode | White = Standby
    if "battery" in working or dis_a > 1.0:
        rgb_mode = "battery"
        rgb_label = "Battery Discharge"
    elif pv_w >= 80.0:
        rgb_mode = "pv"
        rgb_label = "PV Generation Active"
    elif t.get("grid_online"):
        rgb_mode = "grid"
        rgb_label = "Utility / Line Mode"
    else:
        rgb_mode = "standby"
        rgb_label = "Standby"

    return {
        "solar_kwh": round(kwh, 2),
        "electricity_rate_thb": ELECTRICITY_RATE_THB,
        "est_savings_thb": est_savings_thb,
        "co2_avoided_kg": co2_avoided_kg,
        "battery_capacity_kwh": BATTERY_CAPACITY_KWH,
        "est_autonomy_hours": autonomy_hours,
        "inverter_rgb_mode": rgb_mode,
        "inverter_rgb_label": rgb_label,
        "grid_tie_mode": os.environ.get("LOCAL_GRID_TIE_MODE", "HYd").strip() or "HYd",
        "grid_tie_current_a": os.environ.get("LOCAL_GRID_TIE_CURRENT_A", "18–22 A").strip() or "18–22 A",
        "est_grid_export_w": float(t.get("est_grid_export_w") or 0.0),
        "est_grid_export_a": float(t.get("est_grid_export_a") or 0.0),
    }


WMO_WEATHER_LABELS = {
    0: ("Clear", "sun"),
    1: ("Mainly Clear", "sun"),
    2: ("Partly Cloudy", "cloud"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "cloud"),
    48: ("Fog", "cloud"),
    51: ("Light Drizzle", "rain"),
    53: ("Drizzle", "rain"),
    61: ("Light Rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Heavy Rain", "rain"),
    80: ("Showers", "rain"),
    81: ("Rain Showers", "rain"),
    95: ("Thunderstorm", "rain"),
}


def fetch_local_weather(force: bool = False) -> dict:
    """
    Fetches live local ambient temperature, humidity, wind, and solar irradiance (W/m²)
    from Open-Meteo ($0/month, zero API key required), cached for 15 minutes.
    """
    now_ts = time.time()
    with state_lock:
        if not force and _weather_cache["data"] and (now_ts - _weather_cache["ts"] < 900):
            return _weather_cache["data"]

    fallback = {
        "success": False,
        "location": WEATHER_LOCATION,
        "lat": WEATHER_LAT,
        "lon": WEATHER_LON,
        "temp_c": None,
        "humidity_pct": None,
        "wind_kmh": None,
        "irradiance_wm2": None,
        "condition": "Syncing",
        "icon_type": "sun",
    }
    headers = {"User-Agent": "HELIOS-Energy-Platform/4.0"}
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast"
            f"?latitude={WEATHER_LAT}&longitude={WEATHER_LON}"
            f"&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m,shortwave_radiation"
            f"&timezone=auto"
        )
        r = requests.get(url, headers=headers, timeout=6)
        if r.ok:
            cur = (r.json() or {}).get("current") or {}
            wcode = int(cur.get("weather_code") or 0)
            cond, ico = WMO_WEATHER_LABELS.get(wcode, ("Clear", "sun"))
            res = {
                "success": True,
                "source": "open-meteo",
                "location": WEATHER_LOCATION,
                "lat": WEATHER_LAT,
                "lon": WEATHER_LON,
                "temp_c": round(float(cur["temperature_2m"]), 1) if cur.get("temperature_2m") is not None else None,
                "humidity_pct": int(round(float(cur["relative_humidity_2m"]))) if cur.get("relative_humidity_2m") is not None else None,
                "wind_kmh": round(float(cur["wind_speed_10m"]), 1) if cur.get("wind_speed_10m") is not None else None,
                "irradiance_wm2": int(round(float(cur["shortwave_radiation"]))) if cur.get("shortwave_radiation") is not None else 0,
                "condition": cond,
                "icon_type": ico,
                "updated_at": datetime.now(TIMEZONE).strftime("%H:%M"),
            }
            with state_lock:
                _weather_cache["ts"] = now_ts
                _weather_cache["data"] = res
            return res
    except Exception as e:
        logger.debug(f"Open-Meteo weather fetch skipped: {e}")

    # Secondary zero-key fallback (wttr.in) if Render shared egress IP is rate-limited by Open-Meteo
    try:
        wttr_url = f"https://wttr.in/{WEATHER_LAT},{WEATHER_LON}?format=j1"
        r2 = requests.get(wttr_url, headers=headers, timeout=6)
        if r2.ok:
            cc = ((r2.json() or {}).get("current_condition") or [{}])[0]
            if cc.get("temp_C") is not None:
                desc = (((cc.get("weatherDesc") or [{}])[0]).get("value") or "Clear").strip()
                dl = desc.lower()
                ico = "rain" if any(k in dl for k in ("rain", "drizzle", "shower", "storm")) else ("cloud" if any(k in dl for k in ("cloud", "overcast", "mist", "fog")) else "sun")
                res = {
                    "success": True,
                    "source": "wttr.in",
                    "location": WEATHER_LOCATION,
                    "lat": WEATHER_LAT,
                    "lon": WEATHER_LON,
                    "temp_c": round(float(cc["temp_C"]), 1),
                    "humidity_pct": int(round(float(cc["humidity"]))) if cc.get("humidity") is not None else None,
                    "wind_kmh": round(float(cc["windspeedKmph"]), 1) if cc.get("windspeedKmph") is not None else None,
                    "irradiance_wm2": None,
                    "condition": desc,
                    "icon_type": ico,
                    "updated_at": datetime.now(TIMEZONE).strftime("%H:%M"),
                }
                with state_lock:
                    _weather_cache["ts"] = now_ts
                    _weather_cache["data"] = res
                return res
    except Exception as e:
        logger.debug(f"wttr.in weather fallback skipped: {e}")

    with state_lock:
        if _weather_cache["data"]:
            return _weather_cache["data"]
    return fallback


def compute_sun_info(now_dt: datetime = None, lat: float = None, lon: float = None) -> dict:
    """
    Local sunrise / sunset / solar noon via the NOAA solar position approximation
    (pure Python, zero dependencies, accurate to ~1–2 minutes for tropical latitudes).
    Also returns the current sky phase used by the dashboard's time-aware scene.
    """
    now_dt = now_dt or datetime.now(TIMEZONE)
    lat = WEATHER_LAT if lat is None else lat
    lon = WEATHER_LON if lon is None else lon
    d = now_dt.date()

    n = d.timetuple().tm_yday
    g = 2.0 * math.pi / 365.0 * (n - 1)
    eqtime = 229.18 * (
        0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
        - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g)
    )
    decl = (
        0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g)
        - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
        - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g)
    )
    lat_r = math.radians(lat)
    cos_ha = (math.cos(math.radians(90.833)) / (math.cos(lat_r) * math.cos(decl))) - math.tan(lat_r) * math.tan(decl)
    cos_ha = max(-1.0, min(1.0, cos_ha))
    ha = math.degrees(math.acos(cos_ha))

    try:
        ref = now_dt.replace(hour=12, minute=0, second=0, microsecond=0)
        offset_min = ref.utcoffset().total_seconds() / 60.0 if ref.utcoffset() is not None else 0.0
    except Exception:
        offset_min = 420.0

    sunrise_min = (720.0 - 4.0 * (lon + ha) - eqtime + offset_min) % 1440
    sunset_min = (720.0 - 4.0 * (lon - ha) - eqtime + offset_min) % 1440
    noon_min = (720.0 - 4.0 * lon - eqtime + offset_min) % 1440
    now_min = now_dt.hour * 60 + now_dt.minute + now_dt.second / 60.0

    def _hhmm(m: float) -> str:
        m = int(round(m)) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"

    is_day = sunrise_min <= now_min <= sunset_min
    progress = round((now_min - sunrise_min) / max(1.0, sunset_min - sunrise_min), 4) if is_day else None

    if now_min < sunrise_min - 40 or now_min > sunset_min + 40:
        phase = "night"
    elif now_min < sunrise_min + 45:
        phase = "dawn"
    elif now_min < sunset_min - 75:
        phase = "day"
    elif now_min <= sunset_min:
        phase = "golden"
    else:
        phase = "dusk"

    if now_min < sunrise_min:
        to_sunrise = sunrise_min - now_min
    else:
        to_sunrise = (1440 - now_min) + sunrise_min

    return {
        "date": d.isoformat(),
        "sunrise": _hhmm(sunrise_min),
        "sunset": _hhmm(sunset_min),
        "solar_noon": _hhmm(noon_min),
        "sunrise_min": round(sunrise_min, 1),
        "sunset_min": round(sunset_min, 1),
        "solar_noon_min": round(noon_min, 1),
        "day_length_min": round(sunset_min - sunrise_min, 1),
        "now_min": round(now_min, 1),
        "now_local": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "is_day": is_day,
        "progress": progress,
        "phase": phase,
        "minutes_to_sunrise": None if is_day else round(to_sunrise, 0),
        "lat": lat,
        "lon": lon,
    }


def _parse_ts_seconds(ts) -> float:
    try:
        s = str(ts)[:19]
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        return dt.timestamp()
    except Exception:
        return None


def compute_energy_balance(points: list, max_gap_min: float = 15.0) -> dict:
    """
    Honest energy balance by trapezoidal integration of recorded telemetry samples.
    Gaps longer than `max_gap_min` are skipped (no invented energy).

    Returns where solar energy went (home / battery / grid export) and where home energy
    came from (solar direct / battery / grid), plus true self-sufficiency %.
    """
    rows = []
    for p in points or []:
        t = _parse_ts_seconds(p.get("ts") or p.get("timestamp"))
        if t is None:
            continue
        v = float(p.get("battery_voltage") or 48.0)
        soc_val = p.get("battery_soc")
        rows.append({
            "t": t,
            "pv": max(0.0, float(p.get("pv_power") or 0.0)),
            "load": max(0.0, float(p.get("load_power") or 0.0)),
            "chg": max(0.0, float(p.get("battery_charge_a") or p.get("battery_charge_current") or 0.0)) * v,
            "dis": max(0.0, float(p.get("battery_discharge_a") or p.get("battery_discharge_current") or 0.0)) * v,
            "soc": float(soc_val) if soc_val is not None else None,
            "work": str(p.get("working_state") or "").lower(),
            "grid": p.get("grid_online") in (True, 1, "1", "true", "True"),
        })
    rows.sort(key=lambda r: r["t"])

    cap_wh = BATTERY_CAPACITY_KWH * 1000.0
    acc = {k: 0.0 for k in ("solar", "load", "solar_direct", "batt_chg", "batt_dis", "grid_import", "export")}
    covered_h = 0.0
    for a, b in zip(rows, rows[1:]):
        dt_h = (b["t"] - a["t"]) / 3600.0
        if dt_h <= 0 or dt_h > (max_gap_min / 60.0):
            continue
        covered_h += dt_h
        pv = (a["pv"] + b["pv"]) / 2.0
        ld = (a["load"] + b["load"]) / 2.0
        chg_wh = ((a["chg"] + b["chg"]) / 2.0) * dt_h
        dis_wh = ((a["dis"] + b["dis"]) / 2.0) * dt_h

        # Cloud backfill rows omit battery current; infer from ΔSOC / Battery Mode when currents are 0
        if chg_wh == 0.0 and dis_wh == 0.0:
            in_batt_mode = ("battery" in a["work"]) or ("battery" in b["work"])
            dsoc = (b["soc"] - a["soc"]) if (a["soc"] is not None and b["soc"] is not None) else 0.0
            if dsoc > 0 and pv > ld:
                chg_wh = min((pv - ld) * dt_h, (dsoc / 100.0) * cap_wh)
            elif in_batt_mode and ld > pv:
                dis_wh = (ld - pv) * dt_h
            elif dsoc < 0 and ld > pv:
                dis_wh = min((ld - pv) * dt_h, (-dsoc / 100.0) * cap_wh)

        grid_on = a["grid"] or b["grid"]
        pv_wh = pv * dt_h
        ld_wh = ld * dt_h
        acc["solar"] += pv_wh
        acc["load"] += ld_wh
        acc["solar_direct"] += min(pv_wh, ld_wh)
        acc["batt_chg"] += chg_wh
        acc["batt_dis"] += dis_wh
        if grid_on:
            acc["grid_import"] += max(0.0, ld_wh - pv_wh - dis_wh)
            acc["export"] += max(0.0, pv_wh - ld_wh - chg_wh)

    kwh = {k: v / 1000.0 for k, v in acc.items()}
    solar = kwh["solar"]
    load = kwh["load"]

    solar_to_home = min(kwh["solar_direct"], solar)
    solar_to_batt = min(kwh["batt_chg"], max(0.0, solar - solar_to_home))
    solar_to_grid = min(kwh["export"], max(0.0, solar - solar_to_home - solar_to_batt))

    home_from_solar = min(kwh["solar_direct"], load)
    home_from_batt = min(kwh["batt_dis"], max(0.0, load - home_from_solar))
    home_from_grid = max(0.0, load - home_from_solar - home_from_batt)

    self_suff = round(((home_from_solar + home_from_batt) / load) * 100.0) if load >= 0.05 else None

    def r2(x):
        return round(x, 2)

    return {
        "samples": len(rows),
        "covered_hours": round(covered_h, 2),
        "solar_kwh": r2(solar),
        "load_kwh": r2(load),
        "battery_charge_kwh": r2(kwh["batt_chg"]),
        "battery_discharge_kwh": r2(kwh["batt_dis"]),
        "grid_import_kwh": r2(home_from_grid),
        "grid_export_kwh": r2(solar_to_grid),
        "solar_to_home_kwh": r2(solar_to_home),
        "solar_to_battery_kwh": r2(solar_to_batt),
        "solar_to_grid_kwh": r2(solar_to_grid),
        "home_from_solar_kwh": r2(home_from_solar),
        "home_from_battery_kwh": r2(home_from_batt),
        "home_from_grid_kwh": r2(home_from_grid),
        "self_sufficiency_pct": self_suff,
    }


_balance_cache = {"key": None, "ts": 0.0, "data": None}


def get_today_energy_balance() -> dict:
    """Today's energy balance from the persistent telemetry DB (cached 60 s)."""
    today_str = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
    now_ts = time.time()
    with state_lock:
        if _balance_cache["key"] == today_str and _balance_cache["data"] and now_ts - _balance_cache["ts"] < 60:
            return _balance_cache["data"]
    try:
        bal = compute_energy_balance(db.get_telemetry_by_date(today_str))
    except Exception as e:
        logger.debug(f"Energy balance computation skipped: {e}")
        bal = compute_energy_balance([])
    bal["date"] = today_str
    with state_lock:
        _balance_cache.update({"key": today_str, "ts": now_ts, "data": bal})
    return bal


def get_engineering_kpis():
    """
    Comprehensive SCADA Engineering Telemetry & Asset Metadata:
      - AC Power Quality (Power Factor, Reactive VAR, Output Current A, Grid Deviation)
      - 4x12V 200Ah GEL Battery Health (Per-12V Block V, Per-2V Cell V, C-Rate, DoD %)
      - Solar Performance (Specific Yield kWh/kWp = Peak Sun Hours, Multi-Day Monthly/Annual THB Projections)
      - Thermal Headroom to ERR 02 (95°C) & 30-Day Anti-Dust Filter Maintenance Countdown
      - Complete Asset & Protocol Metadata
    """
    with state_lock:
        t = latest_telemetry or {}
        e = latest_daily_energy or {}
        tp = dict(temp_stats)

    now_dt = datetime.now(TIMEZONE)
    today_d = now_dt.date()

    # 1. AC Power Quality
    load_w = float(t.get("load_power") or 0.0)
    load_va = float(t.get("load_apparent_power") or 0.0)
    out_v = float(t.get("output_voltage") or 230.0)
    grid_v = t.get("grid_voltage")
    grid_hz = t.get("grid_frequency")

    reactive_var = round(math.sqrt(max(0.0, (load_va ** 2) - (load_w ** 2))), 0) if load_va > load_w else 0.0
    pf = round(min(1.0, load_w / load_va), 2) if load_va > 5.0 else (1.0 if load_w > 0 else None)
    ac_out_a = round(load_va / out_v, 2) if (load_va > 0 and out_v > 50.0) else 0.0
    grid_dev_v = round(float(grid_v) - 230.0, 1) if (grid_v is not None and float(grid_v) > 50.0) else None
    grid_dev_hz = round(float(grid_hz) - 50.0, 2) if (grid_hz is not None and float(grid_hz) > 10.0) else None

    # 2. 4x12V 200Ah GEL Storage Health
    batt_v = t.get("battery_voltage")
    soc = t.get("battery_soc")
    chg_a = float(t.get("battery_charge_current") or 0.0)
    dis_a = float(t.get("battery_discharge_current") or 0.0)
    v_per_block = round(float(batt_v) / max(1, BATTERY_SERIES_COUNT), 2) if batt_v is not None else None
    v_per_cell = round(float(batt_v) / (max(1, BATTERY_SERIES_COUNT) * 6), 3) if batt_v is not None else None
    batt_power_w = round((chg_a - dis_a) * float(batt_v or 48.0), 0)
    c_rate = round(max(chg_a, dis_a) / max(1.0, BATTERY_AH), 3)
    dod_pct = max(0, min(100, 100 - int(soc))) if soc is not None else None
    usable_kwh = round((max(0.0, float(soc) - float(BATTERY_MIN_SOC)) / 100.0) * BATTERY_CAPACITY_KWH, 2) if soc is not None else None

    if batt_v is None:
        gel_state = "Pending"
    elif float(batt_v) >= 56.0:
        gel_state = "Bulk / Absorption"
    elif float(batt_v) >= 53.6:
        gel_state = "Float Maintenance"
    elif float(batt_v) >= 48.0:
        gel_state = "Healthy Reserve"
    elif float(batt_v) >= 45.0:
        gel_state = "Moderate Discharge"
    else:
        gel_state = "Deep Discharge Guard"

    # 3. PV Performance & Multi-Day Supabase Projections
    today_kwh = float(e.get("kwh") or 0.0)
    pv_w = float(t.get("pv_power") or 0.0)
    pv_v = float(t.get("pv_voltage") or 0.0)
    pv_a = float(t.get("pv_current") or (round(pv_w / pv_v, 1) if pv_v > 10.0 else 0.0))
    specific_yield = round(today_kwh / max(0.1, PV_CAPACITY_KWP), 2)

    summaries = db.get_daily_summaries(limit=30)
    valid_days = [s for s in summaries if (s.get("samples") or 0) > 20 and (s.get("solar_kwh") or 0) > 0]
    cum_kwh = round(sum(float(s.get("solar_kwh") or 0.0) for s in valid_days), 2)
    avg_daily_kwh = round(cum_kwh / len(valid_days), 2) if valid_days else round(today_kwh, 2)
    proj_monthly_kwh = round(avg_daily_kwh * 30.0, 1)
    proj_monthly_thb = round(proj_monthly_kwh * ELECTRICITY_RATE_THB, 0)
    proj_annual_thb = round(avg_daily_kwh * 365.0 * ELECTRICITY_RATE_THB, 0)
    trees_equiv = round((avg_daily_kwh * 365.0 * CO2_FACTOR_KG_PER_KWH) / 21.0, 1)

    # 4. Thermal Headroom & 30-Day Anti-Dust Kit Maintenance
    cur_t = tp.get("current_c")
    min_t = tp.get("min_today_c")
    max_t = tp.get("max_today_c")
    headroom_err02 = round(95.0 - float(cur_t), 1) if cur_t is not None else None
    thermal_swing = round(float(max_t) - float(min_t), 1) if (max_t is not None and min_t is not None) else None

    try:
        clean_d = date.fromisoformat(LAST_FILTER_CLEAN_DATE[:10])
        days_since_clean = max(0, (today_d - clean_d).days)
    except Exception:
        days_since_clean = 0
    days_remaining = FILTER_CLEAN_INTERVAL_DAYS - days_since_clean
    if days_remaining <= 0:
        filter_status = "OVERDUE"
    elif days_remaining <= 5:
        filter_status = "DUE SOON"
    else:
        filter_status = "OPTIMAL"

    try:
        inst_d = date.fromisoformat(PLANT_INSTALL_DATE[:10])
        age_days = max(0, (today_d - inst_d).days)
    except Exception:
        age_days = None

    # 5. Composite System Scores — honest Self-Sufficiency (from integrated energy balance)
    #    and a transparent Health Score whose deductions are returned for the UI to explain.
    balance = get_today_energy_balance()
    self_suff_pct = balance.get("self_sufficiency_pct")

    with state_lock:
        warn_count = int((latest_warnings or {}).get("count") or 0)

    deductions = []
    if cur_t is not None:
        if float(cur_t) >= TEMP_CRITICAL_C:
            deductions.append({"key": "temp_critical", "points": 22})
        elif float(cur_t) >= TEMP_WARNING_C:
            deductions.append({"key": "temp_warning", "points": 10})
    if soc is not None and int(soc) < 35:
        deductions.append({"key": "soc_low", "points": 14})
    if days_remaining <= 0:
        deductions.append({"key": "filter_overdue", "points": 8})
    elif days_remaining <= 5:
        deductions.append({"key": "filter_due", "points": 3})
    if t.get("grid_online") is False:
        deductions.append({"key": "grid_offline", "points": 15})
    if warn_count > 0:
        deductions.append({"key": "device_warnings", "points": min(20, 10 * warn_count)})

    opt_score = max(40, min(100, 100 - sum(d["points"] for d in deductions)))

    return {
        "system_scores": {
            "self_sufficiency_pct": self_suff_pct,
            "optimization_score": opt_score,
            "health_score": opt_score,
            "health_deductions": deductions,
            "strategy_label": "Grid-Tie Hybrid (HYd) + Billing Gate",
        },
        "energy_balance": balance,
        "power_quality": {
            "load_active_w": round(load_w, 0),
            "load_apparent_va": round(load_va, 0),
            "load_reactive_var": reactive_var,
            "power_factor": pf,
            "ac_output_current_a": ac_out_a,
            "grid_voltage_deviation_v": grid_dev_v,
            "grid_freq_deviation_hz": grid_dev_hz,
            "inverter_utilization_pct": round((load_w / 6200.0) * 100.0, 1),
        },
        "battery_engineering": {
            "chemistry": "VRLA GEL (4×12V 200Ah)",
            "series_blocks": BATTERY_SERIES_COUNT,
            "nominal_kwh": BATTERY_CAPACITY_KWH,
            "bank_ah": BATTERY_AH,
            "voltage_per_12v_block": v_per_block,
            "voltage_per_2v_cell": v_per_cell,
            "battery_power_w": batt_power_w,
            "c_rate": c_rate,
            "dod_pct": dod_pct,
            "usable_kwh_to_guard": usable_kwh,
            "gel_health_state": gel_state,
        },
        "pv_performance": {
            "installed_kwp": PV_CAPACITY_KWP,
            "pv_current_a": pv_a,
            "specific_yield_kwh_kwp": specific_yield,
            "peak_sun_hours_eq": specific_yield,
            "recorded_days": len(valid_days),
            "cumulative_recorded_kwh": cum_kwh,
            "avg_daily_kwh": avg_daily_kwh,
            "projected_monthly_kwh": proj_monthly_kwh,
            "projected_monthly_thb": proj_monthly_thb,
            "projected_annual_thb": proj_annual_thb,
            "annual_trees_equivalent": trees_equiv,
        },
        "thermal_maintenance": {
            "headroom_to_err02_c": headroom_err02,
            "daily_thermal_swing_c": thermal_swing,
            "bus_voltage_v": tp.get("bus_voltage"),
            "bus_health": "Nominal (320–500V)" if tp.get("bus_voltage") and 320 <= tp["bus_voltage"] <= 500 else "Check",
            "last_filter_clean_date": LAST_FILTER_CLEAN_DATE,
            "filter_interval_days": FILTER_CLEAN_INTERVAL_DAYS,
            "filter_days_since_clean": days_since_clean,
            "filter_days_remaining": days_remaining,
            "filter_status": filter_status,
        },
        "asset_metadata": {
            "model": "PowMr POW-HVM6.2M-48V-N",
            "rated_ac_w": 6200,
            "max_pv_w": 6500,
            "max_grid_tie_a": 26.9,
            "plant_id": "5471981",
            "install_date": PLANT_INSTALL_DATE,
            "system_age_days": age_days,
            "firmware_main": "3105",
            "modbus_bus": "RS232/RS485 • Slave 5 • 2400 baud",
            "modbus_polled_range": "4501–4561 (61 regs)",
            "unexposed_local_hmi": [
                "P37 Grid-Tie Hybrid (HYd)",
                "P38 Grid-Tie Current (18–22A)",
                "P39 RGB LED Ring",
                "P41/P42 Dual Output",
                "PV MPPT NTC Temp",
                "Individual Block/Cell Voltages",
            ],
        },
    }


def get_guard_config_summary():
    with state_lock:
        return {
            "telemetry_poll_minutes": TELEMETRY_POLL_MINUTES,
            "battery_guard_enabled": BATTERY_GUARD_ENABLED,
            "battery_min_soc": BATTERY_MIN_SOC,
            "battery_min_voltage": BATTERY_MIN_VOLTAGE,
            "battery_guard_cooldown_min": BATTERY_GUARD_COOLDOWN_MIN,
            "low_battery_streak": guard_state["low_battery_streak"],
            "last_battery_switch_at": guard_state["last_battery_switch_at"],
            "grid_alert_enabled": GRID_ALERT_ENABLED,
            "fault_alert_enabled": FAULT_ALERT_ENABLED,
            "grid_outage_since": guard_state["grid_outage_since"],
            "temp_alert_enabled": TEMP_ALERT_ENABLED,
            "temp_warning_c": TEMP_WARNING_C,
            "temp_critical_c": TEMP_CRITICAL_C,
            "temp_cooldown_min": TEMP_COOLDOWN_MIN,
        }


# --- Routes ---

@app.route('/')
def dashboard():
    """Commercial Solar Energy Management Platform SPA."""
    ua = (request.headers.get("User-Agent") or "").lower()
    if any(k in ua for k in ("uptimerobot", "cron-job", "betterstack", "betteruptime")):
        _record_external_ping()
    return render_template(
        "index.html",
        timezone_name=TIMEZONE_NAME,
        today_date=datetime.now(TIMEZONE).strftime("%Y-%m-%d"),
        api_key_required=bool(API_KEY),
    )


@app.route('/ping')
def ping():
    """Dedicated External Keep-Alive Endpoint (Use this URL in UptimeRobot / cron-job.org)."""
    _record_external_ping()
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S %Z")
    return jsonify({
        "status": "ok",
        "service": "inverter-automator",
        "alive_24_7": True,
        "uptime": get_uptime_string(),
        "external_pings_received": external_ping_counter,
        "last_external_ping": last_external_ping_time,
        "last_external_source": last_external_ping_source,
        "timezone": TIMEZONE_NAME,
        "current_time": now_local,
        "scheduler_active": is_scheduler_thread_alive(),
        "worker_pid": os.getpid()
    }), 200


@app.route('/health')
def health():
    """Render Internal Health Check & External Keep-Alive Endpoint."""
    global internal_health_counter, last_internal_health_time

    if _is_render_internal_healthcheck():
        with state_lock:
            internal_health_counter += 1
            last_internal_health_time = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
    else:
        _record_external_ping()

    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S %Z")
    return jsonify({
        "status": "healthy",
        "service": "inverter-automator",
        "alive_24_7": True,
        "uptime": get_uptime_string(),
        "pings_received": external_ping_counter,
        "last_ping": last_external_ping_time,
        "external_pings_received": external_ping_counter,
        "last_external_ping": last_external_ping_time,
        "last_external_source": last_external_ping_source,
        "internal_health_checks": internal_health_counter,
        "timezone": TIMEZONE_NAME,
        "current_time": now_local,
        "scheduler_active": is_scheduler_thread_alive(),
        "worker_pid": os.getpid()
    }), 200


@app.route('/api/status')
def api_status():
    """Complete JSON status of the platform, telemetry, DB, auth, guards, and schedules."""
    is_skip, current_day = inverter_control.is_billing_skip_day(TIMEZONE_NAME)
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S %Z")
    now_utc = datetime.now(pytz.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    return jsonify({
        "service": "inverter-automator",
        "model": "PowMr POW-HVM6.2M-48V-N",
        "device": inverter_control.get_device_config(),
        "uptime": get_uptime_string(),
        "worker_pid": os.getpid(),
        "timezone": TIMEZONE_NAME,
        "current_time_local": now_local,
        "current_time_utc": now_utc,
        "pings_received": external_ping_counter,
        "last_ping": last_external_ping_time,
        "external_pings_received": external_ping_counter,
        "last_external_ping": last_external_ping_time,
        "last_external_source": last_external_ping_source,
        "internal_health_checks": internal_health_counter,
        "auth": inverter_control.get_auth_status(),
        "inverter_mode": latest_inverter_status,
        "telemetry": latest_telemetry,
        "temperature": get_temp_summary(),
        "daily_energy": latest_daily_energy,
        "economics": get_energy_economics(),
        "engineering": get_engineering_kpis(),
        "weather": fetch_local_weather(),
        "sun": compute_sun_info(),
        "notifications": inverter_control.get_notification_status(),
        "warnings": latest_warnings,
        "safety_guards": get_guard_config_summary(),
        "database": db.get_db_stats(),
        "billing_gate": {
            "current_day": current_day,
            "skip_days": inverter_control.get_billing_skip_days(),
            "billing_days": inverter_control.get_billing_skip_days(),
            "skip_active": is_skip,
            "billing_period_active": is_skip,
            "normal_solar_schedule": f"{SOLAR_HOURS.split(',')[0].zfill(2)}:{SOLAR_MINUTES.split(',')[0].zfill(2)}",
            "billing_solar_schedule": f"{SOLAR_BILLING_HOURS.split(',')[0].zfill(2)}:{SOLAR_BILLING_MINUTES.split(',')[0].zfill(2)}",
            "sbu_schedule": f"{SBU_HOURS.split(',')[0].zfill(2)}:{SBU_MINUTES.split(',')[0].zfill(2)}",
        },
        "next_solar_run": get_next_solar_run(),
        "next_scheduled_runs": get_next_job_runs(),
        "scheduler_running": bool(scheduler and scheduler.running),
        "scheduler_thread_alive": is_scheduler_thread_alive(),
        "recent_activities": db.get_activity_logs(limit=30) or list(activity_logs),
    })


@app.route('/api/telemetry')
def api_telemetry():
    """Returns live telemetry, temperature, daily kWh, and warnings. Pass ?refresh=true for fresh fetch."""
    do_refresh = request.args.get("refresh", "false").lower() in ("true", "1", "yes")
    if do_refresh or latest_telemetry is None:
        return jsonify(refresh_telemetry_and_monitor(run_guards=False))
    return jsonify({
        "success": True,
        "telemetry": latest_telemetry,
        "temperature": get_temp_summary(),
        "daily_energy": latest_daily_energy,
        "economics": get_energy_economics(),
        "engineering": get_engineering_kpis(),
        "weather": fetch_local_weather(),
        "sun": compute_sun_info(),
        "notifications": inverter_control.get_notification_status(),
        "warnings": latest_warnings,
        "safety_guards": get_guard_config_summary(),
    })


@app.route('/api/history')
def api_history():
    """
    Returns 24-hour telemetry history for Chart.js analytics + recent daily summaries.
    Automatically backfills from Eybond Cloud (queryDeviceDataOneDay) if DB has sparse points for that date.
    """
    today_str = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
    date_str = (request.args.get("date") or today_str).strip()[:10]
    force_refresh = request.args.get("refresh", "false").lower() in ("true", "1", "yes")

    points = db.get_telemetry_by_date(date_str)
    backfill_info = None

    if (force_refresh or len(points) < 6) and inverter_control.get_auth_mode() in ("dynamic_login", "token_secret"):
        backfill_info = backfill_date_from_cloud(date_str)
        points = db.get_telemetry_by_date(date_str)

    summaries = db.get_daily_summaries(limit=14)
    day_summary = next((s for s in summaries if s.get("date") == date_str), None)

    return jsonify({
        "success": True,
        "date": date_str,
        "count": len(points),
        "points": points,
        "energy_balance": compute_energy_balance(points),
        "day_summary": day_summary,
        "daily_summaries": list(reversed(summaries)),
        "backfill": backfill_info,
        "database": db.get_db_stats(),
    })


@app.route('/api/hardware')
def api_hardware():
    """Returns ALL 60 categorized cloud parameters + all 61 decoded Modbus registers (4501..4561)."""
    return jsonify(inverter_control.fetch_all_hardware_snapshot())


@app.route('/api/warnings')
def api_warnings():
    return jsonify(inverter_control.fetch_device_warnings())


@app.route('/api/controls')
def api_controls():
    return jsonify(inverter_control.fetch_ctrl_fields())


@app.route('/api/discover')
def api_discover():
    if not check_api_key():
        return jsonify({"success": False, "error": "Unauthorized: Invalid or missing API key"}), 401
    return jsonify(inverter_control.discover_device_capabilities())


@app.route('/api/auth-test', methods=['GET', 'POST'])
def api_auth_test():
    if not check_api_key():
        return jsonify({"success": False, "error": "Unauthorized: Invalid or missing API key"}), 401

    mode = inverter_control.get_auth_mode()
    if mode != "dynamic_login":
        return jsonify({
            "success": False,
            "auth_mode": mode,
            "message": "Dynamic login is not configured. Set SHINEMONITOR_USERNAME and SHINEMONITOR_PASSWORD in Render Environment."
        }), 200

    token, secret, err = inverter_control.authenticate_dynamic(force_refresh=True)
    if err:
        return jsonify({"success": False, "auth_mode": mode, "error": err}), 200

    return jsonify({
        "success": True,
        "auth_mode": mode,
        "message": "Dynamic ShineMonitor authentication succeeded!",
        "auth": inverter_control.get_auth_status()
    }), 200


@app.route('/api/trigger', methods=['GET', 'POST'])
def api_trigger():
    if not check_api_key():
        return jsonify({"success": False, "error": "Unauthorized: Invalid or missing API key"}), 401

    json_body = request.get_json(silent=True) or {}
    action = request.args.get("action") or request.form.get("action") or json_body.get("action")
    force_raw = request.args.get("force")
    if force_raw is not None:
        force = force_raw.lower() in ("true", "1", "yes")
    else:
        force = bool(json_body.get("force", False))

    if not action:
        return jsonify({"success": False, "error": "Missing 'action' parameter (read-status, set-solar, set-sbu)"}), 400

    if action not in ('read-status', 'set-solar', 'set-sbu'):
        return jsonify({"success": False, "error": f"Invalid action '{action}'. Must be read-status, set-solar, or set-sbu"}), 400

    result = inverter_control.call_api(action, exit_on_failure=False, force=force)
    record_activity(action, 'manual', result)
    update_inverter_status_from_result(action, result)
    return jsonify(result)


@app.route('/api/notify-test', methods=['POST', 'GET'])
def api_notify_test():
    """Sends a live verification message through all configured notification channels (Telegram / LINE)."""
    if not check_api_key():
        return jsonify({"success": False, "error": "Unauthorized: Invalid or missing API key"}), 401

    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S %Z")
    t = latest_telemetry or {}
    tp = get_temp_summary()
    econ = get_energy_economics()
    plain_msg = (
        f"🔔 SolarOS Alert Channel Test ({now_local})\n"
        f"----------------------\n"
        f"• Inverter: PowMr POW-HVM6.2M-48V-N\n"
        f"• PV: {int(t.get('pv_power') or 0)}W | Load: {int(t.get('load_power') or 0)}W\n"
        f"• Battery: {t.get('battery_soc', '--')}% ({t.get('battery_voltage', '--')}V)\n"
        f"• Temp (Reg 4557): {tp.get('current_c', '--')}°C\n"
        f"• Today Yield: {econ['solar_kwh']} kWh (~฿{econ['est_savings_thb']})"
    )
    res = inverter_control.send_notification(plain_msg, severity="critical")
    ok = bool(res.get("telegram") is True or res.get("line") is True)
    return jsonify({
        "success": ok,
        "channels": inverter_control.get_notification_status(),
        "delivery": res,
    })


@app.route('/api/telegram/webhook', methods=['POST'])
def api_telegram_webhook():
    """
    Optional 2-way Telegram Bot Webhook (100% Free & Unlimited).
    Only accepts commands from authorized TELEGRAM_CHAT_ID(s):
      /status, /temp, /today, /solar, /sbu
    """
    allowed_raw = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    allowed_ids = {c.strip() for c in allowed_raw.split(",") if c.strip()}
    update = request.get_json(silent=True) or {}
    msg = update.get("message") or {}
    chat_id = str((msg.get("chat") or {}).get("id") or "").strip()
    text = str(msg.get("text") or "").strip()

    if not chat_id or (allowed_ids and chat_id not in allowed_ids):
        return jsonify({"ok": True, "ignored": True}), 200

    cmd = text.split()[0].lower().split("@")[0] if text else ""
    if cmd in ("/status", "/start", "/today"):
        t = latest_telemetry or {}
        tp = get_temp_summary()
        econ = get_energy_economics()
        reply = (
            f"<b>PowMr POW-HVM6.2M-48V-N Live Status</b>\n"
            f"Mode: <b>{latest_inverter_status.get('mode', '--')}</b> ({t.get('working_state', '--')})\n"
            f"Solar PV: <b>{int(t.get('pv_power') or 0)} W</b> ({t.get('pv_voltage', '--')} V)\n"
            f"Home Load: <b>{int(t.get('load_power') or 0)} W</b> ({t.get('load_percent', '--')}%)\n"
            f"Battery: <b>{t.get('battery_soc', '--')}%</b> ({t.get('battery_voltage', '--')} V)\n"
            f"Temp (Reg 4557): <b>{tp.get('current_c', '--')}°C</b> (Today max {tp.get('max_today_c', '--')}°C)\n"
            f"Today: <b>{econ['solar_kwh']} kWh</b> (~฿{econ['est_savings_thb']} saved)"
        )
        inverter_control.send_telegram_message(reply, parse_mode="HTML")
    elif cmd == "/temp":
        tp = get_temp_summary()
        reply = (
            f"<b>Inverter Thermal Monitor (Reg 4557)</b>\n"
            f"Current: <b>{tp.get('current_c', '--')}°C</b> [{tp.get('band', '--').upper()}]\n"
            f"Today Min–Max: <b>{tp.get('min_today_c', '--')}–{tp.get('max_today_c', '--')}°C</b>\n"
            f"DC Bus: <b>{tp.get('bus_voltage', '--')} V</b>\n"
            f"Thresholds: Warn {tp.get('warning_threshold_c')}°C / Crit {tp.get('critical_threshold_c')}°C"
        )
        inverter_control.send_telegram_message(reply, parse_mode="HTML")
    elif cmd == "/solar":
        r = inverter_control.call_api("set-solar", exit_on_failure=False, force=True)
        record_activity("set-solar", "telegram-cmd", r)
        update_inverter_status_from_result("set-solar", r)
    elif cmd == "/sbu":
        r = inverter_control.call_api("set-sbu", exit_on_failure=False, force=True)
        record_activity("set-sbu", "telegram-cmd", r)
        update_inverter_status_from_result("set-sbu", r)
    else:
        inverter_control.send_telegram_message(
            "Commands: /status, /temp, /today, /solar, /sbu", parse_mode="HTML"
        )
    return jsonify({"ok": True}), 200


@app.route('/api/weather')
def api_weather():
    force = request.args.get("refresh", "false").lower() in ("true", "1", "yes")
    return jsonify(fetch_local_weather(force=force))


@app.route('/api/sun')
def api_sun():
    return jsonify(compute_sun_info())


@app.route('/api/energy/calendar')
def api_energy_calendar():
    """Per-day solar yield, peak temperature & SOC range for a month (calendar heatmap)."""
    month = (request.args.get("month") or datetime.now(TIMEZONE).strftime("%Y-%m")).strip()[:7]
    try:
        datetime.strptime(month, "%Y-%m")
    except ValueError:
        return jsonify({"success": False, "error": "month must be YYYY-MM"}), 400

    rows = [s for s in db.get_daily_summaries(limit=400) if str(s.get("date", "")).startswith(month)]
    rows.sort(key=lambda s: s.get("date"))
    days = [{
        "date": s.get("date"),
        "solar_kwh": round(float(s.get("solar_kwh") or 0.0), 2),
        "peak_pv_w": s.get("peak_pv_w"),
        "peak_load_w": s.get("peak_load_w"),
        "max_temp_c": s.get("max_temp_c"),
        "min_soc": s.get("min_soc"),
        "max_soc": s.get("max_soc"),
        "samples": s.get("samples"),
    } for s in rows]
    total = round(sum(d["solar_kwh"] for d in days), 2)
    producing = [d for d in days if d["solar_kwh"] > 0]
    best = max(producing, key=lambda d: d["solar_kwh"]) if producing else None
    return jsonify({
        "success": True,
        "month": month,
        "days": days,
        "total_kwh": total,
        "avg_kwh": round(total / len(producing), 2) if producing else 0.0,
        "best_day": best,
        "savings_thb": round(total * ELECTRICITY_RATE_THB, 0),
        "co2_kg": round(total * CO2_FACTOR_KG_PER_KWH, 1),
        "rate_thb": ELECTRICITY_RATE_THB,
    })


@app.route('/api/logs')
def api_logs():
    limit = request.args.get("limit", "100")
    status = request.args.get("status", "").strip() or None
    action = request.args.get("action", "").strip() or None
    search = request.args.get("q", "").strip() or None
    rows = db.get_activity_logs(limit=int(limit) if str(limit).isdigit() else 100, status=status, action=action, search=search)
    return jsonify({"success": True, "count": len(rows), "logs": rows})


@app.route('/api/export/csv')
def api_export_csv():
    export_type = (request.args.get("type") or "telemetry").strip().lower()
    today_str = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
    date_str = (request.args.get("date") or today_str).strip()[:10]

    if export_type == "logs":
        csv_data = db.export_logs_csv(limit=500)
        filename = f"inverter_logs_{today_str}.csv"
    else:
        csv_data = db.export_telemetry_csv(date_str)
        filename = f"inverter_telemetry_{date_str}.csv"

    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


if __name__ == '__main__':
    start_background_services()
    logger.info(f"Starting Inverter Automator Commercial Platform on port {PORT}...")
    app.run(host='0.0.0.0', port=PORT)
