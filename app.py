import os
import logging
import time
from datetime import datetime
from collections import deque
import threading
import pytz
from flask import Flask, jsonify, request, render_template_string
from apscheduler.schedulers.background import BackgroundScheduler

import inverter_control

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

# Schedules (Configurable via env vars, with defaults matching UTC+7 times)
# Normal days (all except billing days 24-26): 04:00, 04:10, 04:20 Bangkok time
SOLAR_HOURS = os.environ.get("SOLAR_CRON_HOUR", "4").strip() or "4"
SOLAR_MINUTES = os.environ.get("SOLAR_CRON_MINUTE", "0,10,20").strip() or "0,10,20"

# Billing days (default days 24, 25, 26): 10:00, 10:10, 10:20 Bangkok time
SOLAR_BILLING_HOURS = os.environ.get("SOLAR_BILLING_CRON_HOUR", "10").strip() or "10"
SOLAR_BILLING_MINUTES = os.environ.get("SOLAR_BILLING_CRON_MINUTE", "0,10,20").strip() or "0,10,20"

# Every day: 18:30 Bangkok time = 11:30 UTC
SBU_HOURS = os.environ.get("SBU_CRON_HOUR", "18").strip() or "18"
SBU_MINUTES = os.environ.get("SBU_CRON_MINUTE", "30").strip() or "30"

# Status check every 4 hours
STATUS_HOURS = os.environ.get("STATUS_CRON_HOUR", "*/4").strip() or "*/4"
STATUS_MINUTES = os.environ.get("STATUS_CRON_MINUTE", "0").strip() or "0"

# Telemetry polling & Smart Safety Guards (defaults tuned for 48V devcode=2477: 43V comeback / 40V cutoff)
TELEMETRY_POLL_MINUTES = max(2, int(os.environ.get("TELEMETRY_POLL_MINUTES", "5")))
BATTERY_GUARD_ENABLED = os.environ.get("BATTERY_GUARD_ENABLED", "true").strip().lower() in ("true", "1", "yes")
BATTERY_MIN_SOC = int(os.environ.get("BATTERY_MIN_SOC", "25"))
BATTERY_MIN_VOLTAGE = float(os.environ.get("BATTERY_MIN_VOLTAGE", "44.0"))
BATTERY_GUARD_COOLDOWN_MIN = int(os.environ.get("BATTERY_GUARD_COOLDOWN_MIN", "60"))

GRID_ALERT_ENABLED = os.environ.get("GRID_ALERT_ENABLED", "true").strip().lower() in ("true", "1", "yes")
FAULT_ALERT_ENABLED = os.environ.get("FAULT_ALERT_ENABLED", "true").strip().lower() in ("true", "1", "yes")

TEMP_ALERT_ENABLED = os.environ.get("TEMP_ALERT_ENABLED", "true").strip().lower() in ("true", "1", "yes")
TEMP_WARNING_C = float(os.environ.get("TEMP_WARNING_C", "55.0"))
TEMP_COOLDOWN_MIN = int(os.environ.get("TEMP_COOLDOWN_MIN", "30"))

API_KEY = os.environ.get("API_KEY", "").strip()

# --- Application State ---
app = Flask(__name__)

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
    "overheat_active": False,
    "last_overheat_alert_ts": 0.0,
    "updated_at": None,
}

# Smart Safety Guard & Alert State
guard_state = {
    "low_battery_streak": 0,
    "last_battery_switch_ts": 0.0,
    "last_battery_switch_at": None,
    "last_grid_online": None,
    "grid_outage_since": None,
    "seen_warning_keys": set(),
    "last_fault_mode_alerted": False,
}

activity_logs = deque(maxlen=60)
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
    with state_lock:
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

        activity_logs.appendleft({
            "timestamp": now_local,
            "action": action,
            "trigger": trigger_type,
            "status": status,
            "message": str(message)[:200],
            "raw": result
        })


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


def _evaluate_safety_guards(telemetry: dict, warn_res: dict):
    """
    Evaluates:
      1) Smart Battery-Aware Auto-Switch (protects battery when SOC <= min or Voltage <= min)
      2) Grid Outage / Grid Restored LINE alerts
      3) Inverter Warning / Fault Mode LINE alerts
    """
    now_ts = time.time()
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")

    # --- 1. Grid Outage / Restore Detection ---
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
            inverter_control.send_line_message(msg)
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
            inverter_control.send_line_message(msg)
            record_activity("grid-alert", "monitor", {"success": True, "summary": f"Grid restored ({grid_v}V)"})

    # --- 2. Inverter Fault Mode & Warning Detection ---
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
            inverter_control.send_line_message(msg)
            record_activity("fault-alert", "monitor", {"success": False, "error": f"Inverter state: {working_state}"})

        if warn_res and warn_res.get("success"):
            new_warnings = []
            with state_lock:
                for w in warn_res.get("warnings") or []:
                    w_key = f"{w.get('id')}:{w.get('code')}:{w.get('gts')}"
                    if w_key not in guard_state["seen_warning_keys"]:
                        guard_state["seen_warning_keys"].add(w_key)
                        new_warnings.append(w)
                # Keep set bounded
                if len(guard_state["seen_warning_keys"]) > 200:
                    guard_state["seen_warning_keys"] = set(list(guard_state["seen_warning_keys"])[-100:])

            if new_warnings:
                lines = [f"⚠️ Inverter Warning Alert ({now_local})", "----------------------"]
                for w in new_warnings[:5]:
                    lines.append(f"• [{w.get('code') or w.get('id')}] {w.get('desc')} ({w.get('gts')})")
                inverter_control.send_line_message("\n".join(lines))
                record_activity("warning-alert", "monitor", {"success": False, "error": f"{len(new_warnings)} new warning(s)"})

    # --- 3. Smart Battery-Aware Early Switch (SBU -> Solar/Grid) ---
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
            f"Low battery detected in SBU/Battery mode: SOC={soc}% (min {BATTERY_MIN_SOC}%), "
            f"V={volt}V (min {BATTERY_MIN_VOLTAGE}V) | streak={streak}/2"
        )

        # Require 2 consecutive low readings (debounce) + cooldown check
        if streak >= 2 and since_last_min >= BATTERY_GUARD_COOLDOWN_MIN:
            reason_parts = []
            if soc_low:
                reason_parts.append(f"SOC {soc}% ≤ {BATTERY_MIN_SOC}%")
            if volt_low:
                reason_parts.append(f"Voltage {volt}V ≤ {BATTERY_MIN_VOLTAGE}V")
            reason_str = ", ".join(reason_parts)

            note = (
                f"🛡️ Smart Battery Guard Triggered ({now_local})\n"
                f"• Reason: {reason_str}\n"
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


def _update_temp_stats(telemetry: dict):
    """Updates daily min/max/current inverter temperature (Register 4557) & DC Bus voltage (4517)."""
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
    """Sends LINE overheat alert if inverter temp >= TEMP_WARNING_C and recovery alert when cooled."""
    if not TEMP_ALERT_ENABLED:
        return
    temp_c = telemetry.get("inverter_temp_c")
    if temp_c is None:
        return

    now_ts = time.time()
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")

    with state_lock:
        overheat_active = temp_stats["overheat_active"]
        since_last_min = (now_ts - temp_stats["last_overheat_alert_ts"]) / 60.0

    if temp_c >= TEMP_WARNING_C:
        if (not overheat_active) or (since_last_min >= TEMP_COOLDOWN_MIN):
            with state_lock:
                temp_stats["overheat_active"] = True
                temp_stats["last_overheat_alert_ts"] = now_ts
            msg = (
                f"🔥 Inverter High Temperature Alert! ({now_local})\n"
                f"----------------------\n"
                f"• Inverter Temp: {temp_c}°C (Threshold ≥ {TEMP_WARNING_C:.0f}°C)\n"
                f"• Today Peak: {temp_stats.get('max_today_c')}°C\n"
                f"• PV: {int(telemetry.get('pv_power') or 0)}W | Load: {int(telemetry.get('load_power') or 0)}W\n"
                f"• Battery: {telemetry.get('battery_soc')}% ({telemetry.get('battery_voltage')}V)"
            )
            logger.warning(msg)
            inverter_control.send_line_message(msg)
            record_activity("temp-alert", "monitor", {"success": False, "error": f"High inverter temp: {temp_c}°C"})
    elif overheat_active and temp_c <= (TEMP_WARNING_C - 5.0):
        with state_lock:
            temp_stats["overheat_active"] = False
        msg = (
            f"✅ Inverter Temperature Normal ({now_local})\n"
            f"----------------------\n"
            f"• Current Temp: {temp_c}°C (Cooled below {TEMP_WARNING_C - 5.0:.0f}°C)\n"
            f"• Today Peak: {temp_stats.get('max_today_c')}°C"
        )
        logger.info(msg)
        inverter_control.send_line_message(msg)
        record_activity("temp-alert", "monitor", {"success": True, "summary": f"Temp cooled to {temp_c}°C"})


def refresh_telemetry_and_monitor(run_guards: bool = True) -> dict:
    """Polls cloud telemetry, raw Modbus temperature (4557), daily kWh, and warnings, then runs safety guards."""
    global latest_telemetry, latest_daily_energy, latest_warnings

    if inverter_control.get_auth_mode() not in ("dynamic_login", "token_secret"):
        return {"success": False, "error": "Dynamic auth required for live telemetry"}

    t_res = inverter_control.fetch_live_telemetry(TIMEZONE_NAME)
    w_res = inverter_control.fetch_device_warnings()
    e_res = inverter_control.fetch_daily_solar_kwh(tz_name=TIMEZONE_NAME)

    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")

    if t_res.get("success"):
        with state_lock:
            latest_telemetry = t_res
        _update_temp_stats(t_res)
        if t_res.get("output_priority"):
            update_inverter_status_from_result("read-status", {"success": True, "parsed": t_res["output_priority"]})

    if e_res.get("success"):
        with state_lock:
            latest_daily_energy = e_res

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
    logger.info("Polling live telemetry & running safety guards...")
    refresh_telemetry_and_monitor(run_guards=True)


# --- Scheduler Initialization (Fork-Safe & Self-Healing for Gunicorn/Render) ---
scheduler = None
_init_lock = threading.Lock()
_started_pid = None


def is_scheduler_thread_alive() -> bool:
    """Checks if APScheduler's actual background thread is alive in the current process."""
    if scheduler is None or not scheduler.running:
        return False
    t = getattr(scheduler, "_thread", None)
    return bool(t is not None and t.is_alive())


def _create_and_start_scheduler():
    """Creates a fresh BackgroundScheduler bound to the current worker process and registers all jobs."""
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
        f"auth={inverter_control.get_auth_mode()} | thread_alive={bool(sched._thread and sched._thread.is_alive())}"
    )
    for j in sched.get_jobs():
        logger.info(f" - Configured Job '{j.id}': {j.name} (Next run: {j.next_run_time})")
    return sched


def initial_startup_sync():
    time.sleep(2)
    logger.info(f"Running startup initial telemetry & status sync in PID={os.getpid()}...")
    try:
        if inverter_control.get_auth_mode() in ("dynamic_login", "token_secret"):
            res = refresh_telemetry_and_monitor(run_guards=False)
            # Seed grid online baseline without alerting on cold boot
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
    """
    Idempotently starts APScheduler and initial sync inside the active worker process.
    Safe across Gunicorn fork() and self-heals if the background thread ever dies.
    """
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
    """Guarantees APScheduler is alive in this worker PID on the very first HTTP/health request."""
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
    """Returns whichever solar job (normal 04:00 or billing 10:00) will run earliest."""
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
        return {
            "date": temp_stats["date"],
            "current_c": temp_stats["current_c"],
            "min_today_c": temp_stats["min_today_c"],
            "max_today_c": temp_stats["max_today_c"],
            "bus_voltage": temp_stats["bus_voltage"],
            "overheat_active": temp_stats["overheat_active"],
            "warning_threshold_c": TEMP_WARNING_C,
            "alert_enabled": TEMP_ALERT_ENABLED,
            "register": 4557,
            "updated_at": temp_stats["updated_at"],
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
            "temp_cooldown_min": TEMP_COOLDOWN_MIN,
        }


# --- Routes ---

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
    """Returns complete JSON status of the service, telemetry, auth, guards, and scheduler."""
    is_skip, current_day = inverter_control.is_billing_skip_day(TIMEZONE_NAME)
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S %Z")
    now_utc = datetime.now(pytz.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    return jsonify({
        "service": "inverter-automator",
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
        "warnings": latest_warnings,
        "safety_guards": get_guard_config_summary(),
        "billing_gate": {
            "current_day": current_day,
            "skip_days": inverter_control.get_billing_skip_days(),
            "billing_days": inverter_control.get_billing_skip_days(),
            "skip_active": is_skip,
            "billing_period_active": is_skip,
            "normal_solar_schedule": f"{SOLAR_HOURS.zfill(2)}:{SOLAR_MINUTES}",
            "billing_solar_schedule": f"{SOLAR_BILLING_HOURS.zfill(2)}:{SOLAR_BILLING_MINUTES}",
        },
        "next_solar_run": get_next_solar_run(),
        "next_scheduled_runs": get_next_job_runs(),
        "scheduler_running": bool(scheduler and scheduler.running),
        "scheduler_thread_alive": is_scheduler_thread_alive(),
        "recent_activities": list(activity_logs)
    })


@app.route('/api/telemetry')
def api_telemetry():
    """Returns live inverter telemetry, daily solar kWh, and warnings. Pass ?refresh=true for fresh fetch."""
    do_refresh = request.args.get("refresh", "false").lower() in ("true", "1", "yes")
    if do_refresh or latest_telemetry is None:
        return jsonify(refresh_telemetry_and_monitor(run_guards=False))
    return jsonify({
        "success": True,
        "telemetry": latest_telemetry,
        "temperature": get_temp_summary(),
        "daily_energy": latest_daily_energy,
        "warnings": latest_warnings,
        "safety_guards": get_guard_config_summary(),
    })


@app.route('/api/warnings')
def api_warnings():
    """Queries live inverter warnings/faults."""
    return jsonify(inverter_control.fetch_device_warnings())


@app.route('/api/controls')
def api_controls():
    """Read-only list of all controllable parameters exposed by this inverter (queryDeviceCtrlField)."""
    return jsonify(inverter_control.fetch_ctrl_fields())


@app.route('/api/discover')
def api_discover():
    """Read-only full diagnostic probe for this inverter."""
    if not check_api_key():
        return jsonify({"success": False, "error": "Unauthorized: Invalid or missing API key"}), 401
    return jsonify(inverter_control.discover_device_capabilities())


@app.route('/api/auth-test', methods=['GET', 'POST'])
def api_auth_test():
    """Tests ShineMonitor dynamic authentication (re-logs in and reports result without exposing secrets)."""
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
        return jsonify({
            "success": False,
            "auth_mode": mode,
            "error": err
        }), 200

    return jsonify({
        "success": True,
        "auth_mode": mode,
        "message": "Dynamic ShineMonitor authentication succeeded!",
        "auth": inverter_control.get_auth_status()
    }), 200


@app.route('/api/trigger', methods=['GET', 'POST'])
def api_trigger():
    """Manual trigger endpoint for inverter actions."""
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


@app.route('/api/logs')
def api_logs():
    """Returns recent activity logs."""
    return jsonify(list(activity_logs))


# --- Web Dashboard Template ---
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>⚡ Inverter Automator</title>
    <link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 32 32%22><text y=%2226%22 font-size=%2226%22>⚡</text></svg>">
    <style>
        :root {
            --bg: #0b0f19;
            --surface: #131b2e;
            --surface-hover: #1c2742;
            --border: #233152;
            --text-primary: #f8fafc;
            --text-secondary: #94a3b8;
            --solar: #f59e0b;
            --sbu: #10b981;
            --utility: #3b82f6;
            --danger: #ef4444;
            --card-glow: rgba(59, 130, 246, 0.08);
        }
        * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; }
        body { background-color: var(--bg); color: var(--text-primary); min-height: 100vh; padding: 24px 16px; }
        .container { max-width: 1120px; margin: 0 auto; }

        /* Header */
        header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 18px; padding-bottom: 16px; border-bottom: 1px solid var(--border); }
        .brand { display: flex; align-items: center; gap: 12px; }
        .logo { font-size: 32px; background: linear-gradient(135deg, #fbbf24, #f59e0b); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
        h1 { font-size: 24px; font-weight: 700; }
        .subtitle { font-size: 13px; color: var(--text-secondary); margin-top: 2px; }
        .header-badges { display: flex; gap: 8px; flex-wrap: wrap; }
        .badge { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 9999px; font-size: 12px; font-weight: 600; }
        .badge-alive { background: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.3); }
        .badge-render { background: rgba(59, 130, 246, 0.15); color: #60a5fa; border: 1px solid rgba(59, 130, 246, 0.3); }
        .badge-warn { background: rgba(245, 158, 11, 0.15); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.35); }
        .badge-danger { background: rgba(239, 68, 68, 0.15); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.35); }
        .pulse-dot { width: 8px; height: 8px; border-radius: 50%; background-color: #10b981; box-shadow: 0 0 10px #10b981; animation: pulse 2s infinite; }
        @keyframes pulse { 0% { opacity: 1; transform: scale(1); } 50% { opacity: 0.4; transform: scale(0.85); } 100% { opacity: 1; transform: scale(1); } }

        /* Banners */
        .ping-banner { background: rgba(30, 41, 59, 0.6); border: 1px solid var(--border); border-radius: 12px; padding: 12px 18px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; font-size: 13px; color: var(--text-secondary); flex-wrap: wrap; gap: 10px; }
        .ping-banner strong { color: var(--text-primary); }
        .warn-banner { background: rgba(245, 158, 11, 0.12); border: 1px solid rgba(245, 158, 11, 0.4); border-radius: 12px; padding: 12px 18px; margin-bottom: 16px; font-size: 13px; color: #fde68a; line-height: 1.5; }
        .warn-banner code { background: rgba(15, 23, 42, 0.7); padding: 2px 6px; border-radius: 4px; color: #fff; }

        /* Section Titles */
        .section-head { display: flex; justify-content: space-between; align-items: center; margin: 6px 0 12px; }
        .section-head h2 { font-size: 15px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-secondary); font-weight: 700; }

        /* Grid Layout */
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 22px; }
        .card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 18px; box-shadow: 0 4px 20px var(--card-glow); transition: transform 0.2s, border-color 0.2s; }
        .card:hover { transform: translateY(-2px); border-color: rgba(96, 165, 250, 0.4); }
        .card-title { font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-secondary); margin-bottom: 8px; display: flex; align-items: center; justify-content: space-between; gap: 6px; }
        .card-value { font-size: 21px; font-weight: 700; color: var(--text-primary); margin-bottom: 4px; display: flex; align-items: center; gap: 8px; }
        .card-sub { font-size: 12px; color: var(--text-secondary); line-height: 1.4; }

        /* Battery Progress Bar */
        .soc-bar-bg { width: 100%; height: 8px; background: rgba(148, 163, 184, 0.18); border-radius: 999px; overflow: hidden; margin: 8px 0 6px; }
        .soc-bar-fill { height: 100%; border-radius: 999px; transition: width 0.4s ease; }

        /* Action Controls */
        .controls-card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 20px; margin-bottom: 22px; }
        .controls-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; flex-wrap: wrap; gap: 12px; }
        .controls-header h2 { font-size: 17px; font-weight: 600; }
        .btn-group { display: flex; flex-wrap: wrap; gap: 10px; }
        .btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; padding: 11px 16px; border-radius: 10px; font-size: 13px; font-weight: 600; border: none; cursor: pointer; transition: all 0.2s; text-decoration: none; }
        .btn-solar { background: linear-gradient(135deg, #f59e0b, #d97706); color: #fff; }
        .btn-solar:hover { filter: brightness(1.15); box-shadow: 0 0 15px rgba(245, 158, 11, 0.4); }
        .btn-sbu { background: linear-gradient(135deg, #10b981, #059669); color: #fff; }
        .btn-sbu:hover { filter: brightness(1.15); box-shadow: 0 0 15px rgba(16, 185, 129, 0.4); }
        .btn-status { background: var(--surface-hover); border: 1px solid var(--border); color: var(--text-primary); }
        .btn-status:hover { background: #273557; border-color: #3b82f6; }
        .btn:disabled { opacity: 0.5; cursor: not-allowed; }

        .force-checkbox-wrap { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--text-secondary); cursor: pointer; user-select: none; }
        .force-checkbox-wrap input { width: 16px; height: 16px; accent-color: var(--solar); cursor: pointer; }

        /* Feedback Toast */
        #feedback-toast { display: none; padding: 12px 18px; border-radius: 10px; margin-top: 14px; font-size: 13px; font-weight: 500; animation: fadeIn 0.3s; word-break: break-word; }
        .toast-success { background: rgba(16, 185, 129, 0.15); border: 1px solid rgba(16, 185, 129, 0.4); color: #34d399; }
        .toast-failure { background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); color: #f87171; }
        .toast-skipped { background: rgba(245, 158, 11, 0.15); border: 1px solid rgba(245, 158, 11, 0.4); color: #fbbf24; }
        @keyframes fadeIn { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: translateY(0); } }

        /* Tables (Controls Explorer & Logs) */
        .logs-card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 20px; margin-bottom: 22px; }
        .logs-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; flex-wrap: wrap; gap: 10px; }
        .logs-header h2 { font-size: 17px; font-weight: 600; }
        .table-wrap { overflow-x: auto; }
        table { width: 100%; border-collapse: collapse; text-align: left; font-size: 13px; }
        th { padding: 10px 12px; background: rgba(15, 23, 42, 0.6); color: var(--text-secondary); font-weight: 600; border-bottom: 1px solid var(--border); }
        td { padding: 10px 12px; border-bottom: 1px solid rgba(35, 49, 82, 0.4); color: var(--text-primary); }
        tr:hover td { background-color: var(--surface-hover); }
        .badge-status { padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 600; text-transform: uppercase; }
        .status-success { background: rgba(16, 185, 129, 0.2); color: #34d399; }
        .status-failure { background: rgba(239, 68, 68, 0.2); color: #f87171; }
        .status-skipped { background: rgba(245, 158, 11, 0.2); color: #fbbf24; }
        .tag-trigger { padding: 2px 6px; border-radius: 4px; font-size: 11px; background: rgba(148, 163, 184, 0.15); color: #94a3b8; }
        code.field-id { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: #93c5fd; }

        footer { margin-top: 24px; text-align: center; font-size: 12px; color: var(--text-secondary); }
    </style>
</head>
<body>
    <div class="container">
        <!-- Header -->
        <header>
            <div class="brand">
                <div class="logo">⚡</div>
                <div>
                    <h1>Inverter Automator</h1>
                    <div class="subtitle">Autonomous SmartESS / ShineMonitor Controller • Render 24/7 Engine</div>
                </div>
            </div>
            <div class="header-badges">
                <span class="badge badge-alive"><div class="pulse-dot"></div> 24/7 Active</span>
                <span class="badge {{ 'badge-alive' if auth_status.is_dynamic else 'badge-warn' }}">
                    {{ '🔐' if auth_status.is_dynamic else '⚠️' }} {{ auth_status.label }}
                </span>
                <span class="badge badge-render">Uptime: {{ uptime }}</span>
            </div>
        </header>

        <!-- Keep-Alive Banner -->
        <div class="ping-banner">
            <div>
                <strong>📡 External Keep-Alive (/ping):</strong>
                <span>{{ external_ping_counter }} external pings</span> •
                <span>Last: {{ last_external_ping or 'Waiting for UptimeRobot / cron-job.org (/ping every 5–10m)' }}</span>
                {% if last_external_source %}<span>({{ last_external_source }})</span>{% endif %}
            </div>
            <div>Timezone: <strong>{{ timezone_name }}</strong></div>
        </div>

        {% if not auth_status.is_dynamic %}
        <div class="warn-banner">
            <strong>⚠️ Legacy Static Signature Active:</strong> Set <code>SHINEMONITOR_USERNAME</code> and <code>SHINEMONITOR_PASSWORD</code> in Render Environment to enable Live Telemetry, Smart Battery Guard, Grid/Fault Alerts, and zero-<code>ERR_SIGN</code> dynamic SHA-1 auth.
        </div>
        {% endif %}

        <!-- Live Telemetry Section -->
        <div class="section-head">
            <h2>📡 Live Inverter Telemetry</h2>
            <span style="font-size: 12px; color: var(--text-secondary);">
                Updated: {{ telemetry.timestamp if telemetry else 'Pending initial poll...' }} (auto-polls every {{ guards.telemetry_poll_minutes }}m)
            </span>
        </div>

        <div class="grid">
            <!-- Battery Card -->
            <div class="card">
                <div class="card-title">
                    <span>🔋 Battery</span>
                    <span>{{ telemetry.battery_status if telemetry else '—' }}</span>
                </div>
                {% set soc = telemetry.battery_soc if (telemetry and telemetry.battery_soc is not none) else None %}
                <div class="card-value" style="color: {{ '#ef4444' if (soc is not none and soc <= guards.battery_min_soc) else ('#f59e0b' if (soc is not none and soc <= 45) else '#10b981') }};">
                    {{ (soc|string + '%') if soc is not none else '—' }}
                    <span style="font-size: 14px; color: var(--text-secondary); font-weight: 600;">
                        {{ ('%.1fV' % telemetry.battery_voltage) if (telemetry and telemetry.battery_voltage is not none) else '' }}
                    </span>
                </div>
                <div class="soc-bar-bg">
                    <div class="soc-bar-fill" style="width: {{ soc if soc is not none else 0 }}%; background: {{ '#ef4444' if (soc is not none and soc <= guards.battery_min_soc) else ('#f59e0b' if (soc is not none and soc <= 45) else '#10b981') }};"></div>
                </div>
                <div class="card-sub">
                    Chg: {{ telemetry.battery_charge_current if telemetry else '0' }}A • Dischg: {{ telemetry.battery_discharge_current if telemetry else '0' }}A
                </div>
            </div>

            <!-- PV Solar Card -->
            <div class="card">
                <div class="card-title">
                    <span>☀️ Solar PV</span>
                    <span>Today: {{ '%.2f' % (daily_energy.kwh or 0.0) }} kWh</span>
                </div>
                <div class="card-value" style="color: var(--solar);">
                    {{ ('%d W' % (telemetry.pv_power or 0)) if telemetry else '—' }}
                </div>
                <div class="card-sub">
                    PV Voltage: {{ ('%.1fV' % (telemetry.pv_voltage or 0)) if telemetry else '—' }} • {{ telemetry.pv_status if telemetry else '—' }}
                </div>
            </div>

            <!-- Home Load Card -->
            <div class="card">
                <div class="card-title">
                    <span>🏠 Home Load</span>
                    <span>{{ (telemetry.load_percent|string + '% Load') if (telemetry and telemetry.load_percent is not none) else '—' }}</span>
                </div>
                <div class="card-value" style="color: #60a5fa;">
                    {{ ('%d W' % (telemetry.load_power or 0)) if telemetry else '—' }}
                </div>
                <div class="card-sub">
                    Apparent: {{ ('%d VA' % (telemetry.load_apparent_power or 0)) if (telemetry and telemetry.load_apparent_power is not none) else '—' }} • Out: {{ ('%.1fV' % telemetry.output_voltage) if (telemetry and telemetry.output_voltage is not none) else '—' }}
                </div>
            </div>

            <!-- Grid Card -->
            <div class="card">
                <div class="card-title">
                    <span>🔌 Grid / Utility</span>
                    {% if telemetry %}
                        <span style="color: {{ '#34d399' if telemetry.grid_online else '#f87171' }}; font-weight: 700;">
                            {{ '● ONLINE' if telemetry.grid_online else '● OUTAGE' }}
                        </span>
                    {% else %}
                        <span>—</span>
                    {% endif %}
                </div>
                <div class="card-value">
                    {{ ('%.1f V' % telemetry.grid_voltage) if (telemetry and telemetry.grid_voltage is not none) else '—' }}
                </div>
                <div class="card-sub">
                    Freq: {{ ('%.1f Hz' % telemetry.grid_frequency) if (telemetry and telemetry.grid_frequency is not none) else '—' }} • State: {{ telemetry.working_state if telemetry else '—' }}
                </div>
            </div>

            <!-- Inverter Temperature Card (Modbus Reg 4557) -->
            <div class="card">
                <div class="card-title">
                    <span>🌡️ Inverter Temp</span>
                    <span>Reg 4557</span>
                </div>
                {% set tc = temp.current_c %}
                <div class="card-value" style="color: {{ '#ef4444' if (tc is not none and tc >= temp.warning_threshold_c) else ('#f59e0b' if (tc is not none and tc >= 45) else '#34d399') }};">
                    {{ (tc|string + ' °C') if tc is not none else '—' }}
                    {% if tc is not none %}
                        <span style="font-size: 12px; font-weight: 600; color: var(--text-secondary);">
                            {{ '🔥 HOT' if tc >= temp.warning_threshold_c else ('WARM' if tc >= 45 else 'COOL') }}
                        </span>
                    {% endif %}
                </div>
                <div class="card-sub">
                    Today: {{ (temp.min_today_c|string + '–' + temp.max_today_c|string + '°C') if temp.max_today_c is not none else '—' }}
                    {% if temp.bus_voltage %} • DC Bus: {{ '%dV' % temp.bus_voltage }}{% endif %}<br>
                    Alert ≥ {{ '%.0f' % temp.warning_threshold_c }}°C ({{ 'ON' if temp.alert_enabled else 'OFF' }})
                </div>
            </div>

            <!-- Safety Guards & Faults Card -->
            <div class="card">
                <div class="card-title">
                    <span>🛡️ Safety Guards</span>
                    <span>{{ warnings.count }} Faults</span>
                </div>
                <div class="card-value" style="font-size: 16px; color: {{ '#f87171' if warnings.count > 0 else '#34d399' }};">
                    {{ '⚠️ Active Warning' if warnings.count > 0 else '✅ All Healthy' }}
                </div>
                <div class="card-sub">
                    Batt Guard: {{ 'ON' if guards.battery_guard_enabled else 'OFF' }} (≤{{ guards.battery_min_soc }}% / ≤{{ guards.battery_min_voltage }}V)<br>
                    Grid & Fault Alerts: {{ 'ON' if (guards.grid_alert_enabled or guards.fault_alert_enabled) else 'OFF' }}
                </div>
            </div>
        </div>

        <!-- Schedule & Mode Cards -->
        <div class="section-head">
            <h2>⏰ Automation Schedule & Mode</h2>
        </div>

        <div class="grid">
            <!-- Inverter Status -->
            <div class="card">
                <div class="card-title">
                    <span>Inverter Output Mode</span>
                    <span>{{ inverter_mode.icon }}</span>
                </div>
                <div class="card-value">
                    {{ inverter_mode.mode }}
                </div>
                <div class="card-sub">
                    {{ inverter_mode.description }} • Checked: {{ inverter_mode.checked_at or 'Pending' }}
                </div>
            </div>

            <!-- Next Solar Run -->
            <div class="card">
                <div class="card-title">
                    <span>☀️ Next Solar Switch</span>
                    <span>{{ next_solar_schedule_label }}</span>
                </div>
                <div class="card-value" style="color: var(--solar); font-size: 18px;">
                    {{ next_solar.next_run }}
                </div>
                <div class="card-sub">
                    {{ next_solar.time_until }} • {{ next_solar.schedule_type }}
                </div>
            </div>

            <!-- Next SBU Run -->
            <div class="card">
                <div class="card-title">
                    <span>🔋 Next SBU + Summary</span>
                    <span>{{ sbu_schedule_label }}</span>
                </div>
                <div class="card-value" style="color: var(--sbu); font-size: 18px;">
                    {{ next_runs.get('job_set_sbu', {}).get('next_run', 'Paused') }}
                </div>
                <div class="card-sub">
                    {{ next_runs.get('job_set_sbu', {}).get('time_until', '') }} • Includes Daily kWh to LINE
                </div>
            </div>

            <!-- Billing Gate Status -->
            <div class="card">
                <div class="card-title">
                    <span>📅 Billing Period (Days {{ skip_days_str }})</span>
                    <span>Day {{ billing_day }}</span>
                </div>
                <div class="card-value" style="font-size: 17px;">
                    {% if billing_skip_active %}
                        <span style="color: var(--solar);">⏰ Late Solar ({{ solar_billing_short }})</span>
                    {% else %}
                        <span style="color: var(--sbu);">✅ Normal Solar ({{ solar_normal_short }})</span>
                    {% endif %}
                </div>
                <div class="card-sub">
                    {% if billing_skip_active %}
                        Today is day {{ billing_day }} (Billing period). Solar starts at {{ solar_billing_short }} instead of {{ solar_normal_short }}.
                    {% else %}
                        Days {{ skip_days_str }} start Solar at {{ solar_billing_short }} instead of {{ solar_normal_short }}.
                    {% endif %}
                </div>
            </div>
        </div>

        <!-- Manual Controls -->
        <div class="controls-card">
            <div class="controls-header">
                <h2>🎛️ Manual Override & Controls</h2>
                <label class="force-checkbox-wrap">
                    <input type="checkbox" id="force-checkbox">
                    <span>Override billing skip (Force)</span>
                </label>
            </div>

            <div class="btn-group">
                <button class="btn btn-solar action-btn" onclick="triggerAction('set-solar')">
                    ☀️ Switch to Solar (val=1)
                </button>
                <button class="btn btn-sbu action-btn" onclick="triggerAction('set-sbu')">
                    🔋 Switch to SBU (val=2)
                </button>
                <button class="btn btn-status action-btn" onclick="triggerAction('read-status')">
                    📊 Query Priority
                </button>
                <button class="btn btn-status action-btn" onclick="refreshTelemetry()">
                    📡 Refresh Telemetry
                </button>
                {% if auth_status.mode == 'dynamic_login' %}
                <button class="btn btn-status action-btn" onclick="testAuth()">
                    🔐 Refresh Auth
                </button>
                {% endif %}
                {% if auth_status.is_dynamic %}
                <button class="btn btn-status action-btn" onclick="loadControlsExplorer()">
                    🔧 Inspect Inverter Controls
                </button>
                {% endif %}
            </div>

            <div id="feedback-toast"></div>
        </div>

        <!-- Expandable Inverter Control Explorer -->
        <div class="logs-card" id="controls-explorer-card" style="display: none;">
            <div class="logs-header">
                <h2>🔧 Supported Inverter Controls (<span id="ctrl-meta">devcode=2477</span>)</h2>
                <button class="btn btn-status" style="padding: 6px 12px; font-size: 12px;" onclick="document.getElementById('controls-explorer-card').style.display='none'">
                    ✕ Hide
                </button>
            </div>
            <div class="table-wrap">
                <table>
                    <thead>
                        <tr>
                            <th>#</th>
                            <th>Field ID</th>
                            <th>Setting Name</th>
                            <th>Allowed Options / Format</th>
                        </tr>
                    </thead>
                    <tbody id="controls-tbody"></tbody>
                </table>
            </div>
        </div>

        <!-- Activity History -->
        <div class="logs-card">
            <div class="logs-header">
                <h2>📋 Recent Activity Log</h2>
                <button class="btn btn-status" style="padding: 6px 12px; font-size: 12px;" onclick="window.location.reload()">
                    🔄 Refresh
                </button>
            </div>
            <div class="table-wrap">
                <table>
                    <thead>
                        <tr>
                            <th>Time ({{ timezone_name }})</th>
                            <th>Action</th>
                            <th>Trigger</th>
                            <th>Status</th>
                            <th>Details</th>
                        </tr>
                    </thead>
                    <tbody id="logs-tbody">
                        {% for log in logs %}
                        <tr>
                            <td>{{ log.timestamp }}</td>
                            <td><strong>{{ log.action }}</strong></td>
                            <td><span class="tag-trigger">{{ log.trigger }}</span></td>
                            <td>
                                <span class="badge-status status-{{ log.status }}">{{ log.status }}</span>
                            </td>
                            <td>{{ log.message }}</td>
                        </tr>
                        {% else %}
                        <tr>
                            <td colspan="5" style="text-align: center; color: var(--text-secondary); padding: 24px;">
                                No recent activity yet. Scheduled tasks will appear here.
                            </td>
                        </tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>
        </div>

        <!-- Footer -->
        <footer>
            Inverter Automator • Keep-Alive: /ping • Telemetry: /api/telemetry • Controls: /api/controls • Powered by Render
        </footer>
    </div>

    <script>
        function setButtonsDisabled(disabled) {
            document.querySelectorAll('.action-btn').forEach(btn => btn.disabled = disabled);
        }

        function showToast(cls, text) {
            const toast = document.getElementById('feedback-toast');
            toast.style.display = 'block';
            toast.className = cls;
            toast.textContent = text;
        }

        async function triggerAction(action) {
            const force = document.getElementById('force-checkbox').checked;
            setButtonsDisabled(true);
            showToast('toast-skipped', '⏳ Executing ' + action + '... Please wait...');

            try {
                const response = await fetch(`/api/trigger?action=${encodeURIComponent(action)}&force=${force}`, {
                    method: 'POST'
                });
                const data = await response.json();

                if (data.skipped) {
                    showToast('toast-skipped', '⚠️ Skipped: ' + (data.reason || 'Billing period protection active.'));
                } else if (data.success) {
                    showToast('toast-success', '✅ Success: ' + action + ' executed successfully!');
                } else {
                    showToast('toast-failure', '❌ Failed: ' + (data.error || JSON.stringify(data.data || 'Unknown error')));
                }

                setTimeout(() => { window.location.reload(); }, 1800);
            } catch (err) {
                showToast('toast-failure', '❌ Network error: ' + err.message);
                setButtonsDisabled(false);
            }
        }

        async function refreshTelemetry() {
            setButtonsDisabled(true);
            showToast('toast-skipped', '📡 Fetching live telemetry, daily kWh, and warnings...');

            try {
                const response = await fetch('/api/telemetry?refresh=true');
                const data = await response.json();
                if (data.success) {
                    showToast('toast-success', '✅ Live telemetry refreshed!');
                    setTimeout(() => { window.location.reload(); }, 900);
                } else {
                    showToast('toast-failure', '❌ Telemetry error: ' + (data.error || 'Unknown error'));
                    setButtonsDisabled(false);
                }
            } catch (err) {
                showToast('toast-failure', '❌ Network error: ' + err.message);
                setButtonsDisabled(false);
            }
        }

        async function testAuth() {
            setButtonsDisabled(true);
            showToast('toast-skipped', '🔐 Testing ShineMonitor dynamic authentication...');

            try {
                const response = await fetch('/api/auth-test', { method: 'POST' });
                const data = await response.json();
                if (data.success) {
                    showToast('toast-success', '✅ ' + (data.message || 'Authentication succeeded!'));
                } else {
                    showToast('toast-failure', '❌ Auth Failed: ' + (data.error || data.message || 'Unknown error'));
                }
            } catch (err) {
                showToast('toast-failure', '❌ Network error: ' + err.message);
            } finally {
                setButtonsDisabled(false);
            }
        }

        async function loadControlsExplorer() {
            setButtonsDisabled(true);
            showToast('toast-skipped', '🔧 Querying inverter controllable fields (queryDeviceCtrlField)...');

            try {
                const response = await fetch('/api/controls');
                const data = await response.json();
                if (!data.success) {
                    showToast('toast-failure', '❌ Failed: ' + (data.error || 'Could not load control fields'));
                    return;
                }
                const card = document.getElementById('controls-explorer-card');
                const tbody = document.getElementById('controls-tbody');
                document.getElementById('ctrl-meta').textContent = `devcode=${data.devcode} • ${data.count} settings`;
                tbody.innerHTML = '';
                data.fields.forEach((f, idx) => {
                    const tr = document.createElement('tr');
                    const td1 = document.createElement('td'); td1.textContent = idx + 1;
                    const td2 = document.createElement('td');
                    const code = document.createElement('code'); code.className = 'field-id'; code.textContent = f.id;
                    td2.appendChild(code);
                    const td3 = document.createElement('td'); td3.textContent = f.name;
                    const td4 = document.createElement('td'); td4.textContent = f.options_summary;
                    tr.append(td1, td2, td3, td4);
                    tbody.appendChild(tr);
                });
                card.style.display = 'block';
                card.scrollIntoView({ behavior: 'smooth', block: 'start' });
                showToast('toast-success', `✅ Loaded ${data.count} controllable inverter fields!`);
            } catch (err) {
                showToast('toast-failure', '❌ Network error: ' + err.message);
            } finally {
                setButtonsDisabled(false);
            }
        }
    </script>
</body>
</html>
"""


@app.route('/')
def dashboard():
    """Web Dashboard UI."""
    ua = (request.headers.get("User-Agent") or "").lower()
    if any(k in ua for k in ("uptimerobot", "cron-job", "betterstack", "betteruptime")):
        _record_external_ping()

    is_skip, current_day = inverter_control.is_billing_skip_day(TIMEZONE_NAME)
    skip_days_str = ", ".join(str(d) for d in inverter_control.get_billing_skip_days())
    solar_mins_display = SOLAR_MINUTES if "," in SOLAR_MINUTES else SOLAR_MINUTES.zfill(2)
    solar_billing_mins_display = SOLAR_BILLING_MINUTES if "," in SOLAR_BILLING_MINUTES else SOLAR_BILLING_MINUTES.zfill(2)
    sbu_mins_display = SBU_MINUTES.zfill(2) if SBU_MINUTES.isdigit() else SBU_MINUTES

    solar_normal_short = f"{SOLAR_HOURS.zfill(2)}:00"
    solar_billing_short = f"{SOLAR_BILLING_HOURS.zfill(2)}:00"
    next_solar = get_next_solar_run()
    if next_solar.get("is_billing"):
        next_solar_schedule_label = f"{SOLAR_BILLING_HOURS.zfill(2)}:{solar_billing_mins_display} (Billing)"
    else:
        next_solar_schedule_label = f"{SOLAR_HOURS.zfill(2)}:{solar_mins_display} ({TIMEZONE_NAME})"
    sbu_label = f"{SBU_HOURS.zfill(2)}:{sbu_mins_display} ({TIMEZONE_NAME})"

    return render_template_string(
        DASHBOARD_HTML,
        uptime=get_uptime_string(),
        external_ping_counter=external_ping_counter,
        last_external_ping=last_external_ping_time,
        last_external_source=last_external_ping_source,
        timezone_name=TIMEZONE_NAME,
        next_solar=next_solar,
        next_solar_schedule_label=next_solar_schedule_label,
        solar_normal_short=solar_normal_short,
        solar_billing_short=solar_billing_short,
        sbu_schedule_label=sbu_label,
        auth_status=inverter_control.get_auth_status(),
        inverter_mode=latest_inverter_status,
        telemetry=latest_telemetry,
        temp=get_temp_summary(),
        daily_energy=latest_daily_energy,
        warnings=latest_warnings,
        guards=get_guard_config_summary(),
        next_runs=get_next_job_runs(),
        billing_day=current_day,
        billing_skip_active=is_skip,
        skip_days_str=skip_days_str,
        logs=list(activity_logs)
    )


if __name__ == '__main__':
    start_background_services()
    logger.info(f"Starting Inverter Automator Web Server on port {PORT}...")
    app.run(host='0.0.0.0', port=PORT)
