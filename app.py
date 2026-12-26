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
    # Render internal probes come directly without X-Forwarded-For / CF-Ray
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
            message = f"HTTP {result.get('status_code', 200)} OK"
            if result.get("parsed"):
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
    logger.info("Executing scheduled SBU task")
    result = inverter_control.call_api('set-sbu', exit_on_failure=False, force=False)
    record_activity('set-sbu', 'scheduled', result)
    update_inverter_status_from_result('set-sbu', result)


def scheduled_status_task():
    logger.info("Executing scheduled STATUS check task")
    result = inverter_control.call_api('read-status', exit_on_failure=False, force=False)
    record_activity('read-status', 'scheduled', result)
    update_inverter_status_from_result('read-status', result)


# --- Scheduler Initialization ---
scheduler = BackgroundScheduler(timezone=TIMEZONE, misfire_grace_time=300)

billing_days_expr = inverter_control.get_billing_days_cron_expr()
normal_days_expr = inverter_control.get_normal_days_cron_expr() if billing_days_expr else "*"

scheduler.add_job(
    scheduled_solar_task,
    'cron',
    day=normal_days_expr,
    hour=SOLAR_HOURS,
    minute=SOLAR_MINUTES,
    id='job_set_solar',
    name='Solar Priority Switch (Normal Days)'
)

if billing_days_expr:
    scheduler.add_job(
        scheduled_solar_billing_task,
        'cron',
        day=billing_days_expr,
        hour=SOLAR_BILLING_HOURS,
        minute=SOLAR_BILLING_MINUTES,
        id='job_set_solar_billing',
        name=f'Solar Priority Switch (Billing Days {billing_days_expr})'
    )

scheduler.add_job(
    scheduled_sbu_task,
    'cron',
    hour=SBU_HOURS,
    minute=SBU_MINUTES,
    id='job_set_sbu',
    name='SBU Priority Switch'
)

scheduler.add_job(
    scheduled_status_task,
    'cron',
    hour=STATUS_HOURS,
    minute=STATUS_MINUTES,
    id='job_read_status',
    name='Output Status Query'
)

if not scheduler.running:
    scheduler.start()
    logger.info(f"APScheduler started in timezone: {TIMEZONE_NAME} | Auth mode: {inverter_control.get_auth_mode()}")
    for j in scheduler.get_jobs():
        logger.info(f" - Configured Job '{j.id}': {j.name} (Next run: {j.next_run_time})")


# Run initial status check in background after 3s
def initial_status_check():
    time.sleep(3)
    logger.info("Running startup initial inverter status check...")
    res = inverter_control.call_api('read-status', exit_on_failure=False, force=True)
    record_activity('read-status', 'startup', res)
    update_inverter_status_from_result('read-status', res)


threading.Thread(target=initial_status_check, daemon=True).start()


# --- Helper Functions for Endpoints ---
def check_api_key():
    if not API_KEY:
        return True
    provided = request.headers.get("X-API-Key") or request.args.get("key") or request.form.get("key")
    return provided == API_KEY


def get_next_job_runs():
    runs = {}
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
        "scheduler_active": scheduler.running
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
        "scheduler_active": scheduler.running
    }), 200


@app.route('/api/status')
def api_status():
    """Returns complete JSON status of the service, auth, and scheduler."""
    is_skip, current_day = inverter_control.is_billing_skip_day(TIMEZONE_NAME)
    now_local = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S %Z")
    now_utc = datetime.now(pytz.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    return jsonify({
        "service": "inverter-automator",
        "uptime": get_uptime_string(),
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
        "scheduler_running": scheduler.running,
        "recent_activities": list(activity_logs)
    })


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


@app.route('/api/discover')
def api_discover():
    """Read-only endpoint to inspect live sensors, control fields, plants, and warnings for this inverter."""
    if not check_api_key():
        return jsonify({"success": False, "error": "Unauthorized: Invalid or missing API key"}), 401
    return jsonify(inverter_control.discover_device_capabilities())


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
        .container { max-width: 1040px; margin: 0 auto; }

        /* Header */
        header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 20px; padding-bottom: 18px; border-bottom: 1px solid var(--border); }
        .brand { display: flex; align-items: center; gap: 12px; }
        .logo { font-size: 32px; background: linear-gradient(135deg, #fbbf24, #f59e0b); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
        h1 { font-size: 24px; font-weight: 700; }
        .subtitle { font-size: 13px; color: var(--text-secondary); margin-top: 2px; }
        .header-badges { display: flex; gap: 8px; flex-wrap: wrap; }
        .badge { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 9999px; font-size: 12px; font-weight: 600; }
        .badge-alive { background: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.3); }
        .badge-render { background: rgba(59, 130, 246, 0.15); color: #60a5fa; border: 1px solid rgba(59, 130, 246, 0.3); }
        .badge-warn { background: rgba(245, 158, 11, 0.15); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.35); }
        .pulse-dot { width: 8px; height: 8px; border-radius: 50%; background-color: #10b981; box-shadow: 0 0 10px #10b981; animation: pulse 2s infinite; }
        @keyframes pulse { 0% { opacity: 1; transform: scale(1); } 50% { opacity: 0.4; transform: scale(0.85); } 100% { opacity: 1; transform: scale(1); } }

        /* Banners */
        .ping-banner { background: rgba(30, 41, 59, 0.6); border: 1px solid var(--border); border-radius: 12px; padding: 12px 18px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; font-size: 13px; color: var(--text-secondary); flex-wrap: wrap; gap: 10px; }
        .ping-banner strong { color: var(--text-primary); }
        .warn-banner { background: rgba(245, 158, 11, 0.12); border: 1px solid rgba(245, 158, 11, 0.4); border-radius: 12px; padding: 12px 18px; margin-bottom: 18px; font-size: 13px; color: #fde68a; line-height: 1.5; }
        .warn-banner code { background: rgba(15, 23, 42, 0.7); padding: 2px 6px; border-radius: 4px; color: #fff; }

        /* Grid Layout */
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 16px; margin-bottom: 24px; }
        .card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 20px; box-shadow: 0 4px 20px var(--card-glow); transition: transform 0.2s, border-color 0.2s; }
        .card:hover { transform: translateY(-2px); border-color: rgba(96, 165, 250, 0.4); }
        .card-title { font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-secondary); margin-bottom: 8px; display: flex; align-items: center; justify-content: space-between; gap: 6px; }
        .card-value { font-size: 20px; font-weight: 700; color: var(--text-primary); margin-bottom: 4px; display: flex; align-items: center; gap: 8px; }
        .card-sub { font-size: 13px; color: var(--text-secondary); }

        /* Action Controls */
        .controls-card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 22px; margin-bottom: 24px; }
        .controls-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; flex-wrap: wrap; gap: 12px; }
        .controls-header h2 { font-size: 18px; font-weight: 600; }
        .btn-group { display: flex; flex-wrap: wrap; gap: 12px; }
        .btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; padding: 12px 20px; border-radius: 10px; font-size: 14px; font-weight: 600; border: none; cursor: pointer; transition: all 0.2s; text-decoration: none; }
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
        #feedback-toast { display: none; padding: 12px 18px; border-radius: 10px; margin-top: 16px; font-size: 13px; font-weight: 500; animation: fadeIn 0.3s; word-break: break-word; }
        .toast-success { background: rgba(16, 185, 129, 0.15); border: 1px solid rgba(16, 185, 129, 0.4); color: #34d399; }
        .toast-failure { background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); color: #f87171; }
        .toast-skipped { background: rgba(245, 158, 11, 0.15); border: 1px solid rgba(245, 158, 11, 0.4); color: #fbbf24; }
        @keyframes fadeIn { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: translateY(0); } }

        /* Activity Table */
        .logs-card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 22px; }
        .logs-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
        .logs-header h2 { font-size: 18px; font-weight: 600; }
        .table-wrap { overflow-x: auto; }
        table { width: 100%; border-collapse: collapse; text-align: left; font-size: 13px; }
        th { padding: 12px 14px; background: rgba(15, 23, 42, 0.6); color: var(--text-secondary); font-weight: 600; border-bottom: 1px solid var(--border); }
        td { padding: 12px 14px; border-bottom: 1px solid rgba(35, 49, 82, 0.4); color: var(--text-primary); }
        tr:hover td { background-color: var(--surface-hover); }
        .badge-status { padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 600; text-transform: uppercase; }
        .status-success { background: rgba(16, 185, 129, 0.2); color: #34d399; }
        .status-failure { background: rgba(239, 68, 68, 0.2); color: #f87171; }
        .status-skipped { background: rgba(245, 158, 11, 0.2); color: #fbbf24; }
        .tag-trigger { padding: 2px 6px; border-radius: 4px; font-size: 11px; background: rgba(148, 163, 184, 0.15); color: #94a3b8; }

        footer { margin-top: 32px; text-align: center; font-size: 12px; color: var(--text-secondary); }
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
                    <div class="subtitle">Autonomous Solar Inverter Controller • Render 24/7 Engine</div>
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
                <span>Last: {{ last_external_ping or 'None since boot (Configure UptimeRobot / cron-job.org to ping /ping every 5–10m)' }}</span>
                {% if last_external_source %}<span>({{ last_external_source }})</span>{% endif %}
            </div>
            <div>Timezone: <strong>{{ timezone_name }}</strong></div>
        </div>

        {% if not auth_status.is_dynamic %}
        <div class="warn-banner">
            <strong>⚠️ Legacy Static Signature Active:</strong> ShineMonitor may return <code>ERR_SIGN</code> with static tokens.
            To fix permanently, set <code>SHINEMONITOR_USERNAME</code> and <code>SHINEMONITOR_PASSWORD</code> in your Render Environment Variables so the service auto-signs every request with fresh SHA-1 signatures.
        </div>
        {% endif %}

        <!-- Metric Cards Grid -->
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
                    {{ inverter_mode.description }} • <span style="font-size:11px;">Checked: {{ inverter_mode.checked_at or 'Pending' }}</span>
                </div>
            </div>

            <!-- Next Solar Run -->
            <div class="card">
                <div class="card-title">
                    <span>☀️ Next Solar Switch</span>
                    <span>{{ next_solar_schedule_label }}</span>
                </div>
                <div class="card-value" style="color: var(--solar);">
                    {{ next_solar.next_run }}
                </div>
                <div class="card-sub">
                    {{ next_solar.time_until }} • {{ next_solar.schedule_type }}
                </div>
            </div>

            <!-- Next SBU Run -->
            <div class="card">
                <div class="card-title">
                    <span>🔋 Next SBU Switch</span>
                    <span>{{ sbu_schedule_label }}</span>
                </div>
                <div class="card-value" style="color: var(--sbu);">
                    {{ next_runs.get('job_set_sbu', {}).get('next_run', 'Paused') }}
                </div>
                <div class="card-sub">
                    {{ next_runs.get('job_set_sbu', {}).get('time_until', '') }}
                </div>
            </div>

            <!-- Billing Gate Status -->
            <div class="card">
                <div class="card-title">
                    <span>📅 Billing Period (Days {{ skip_days_str }})</span>
                    <span>Day {{ billing_day }}</span>
                </div>
                <div class="card-value" style="font-size: 18px;">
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
                    📊 Query Inverter Status
                </button>
                {% if auth_status.mode == 'dynamic_login' %}
                <button class="btn btn-status action-btn" onclick="testAuth()">
                    🔐 Refresh Auth Session
                </button>
                {% endif %}
            </div>

            <div id="feedback-toast"></div>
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
            Inverter Automator • Keep-Alive Endpoint: /ping • Powered by Render Web Service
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

                setTimeout(() => {
                    window.location.reload();
                }, 2200);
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
        next_runs=get_next_job_runs(),
        billing_day=current_day,
        billing_skip_active=is_skip,
        skip_days_str=skip_days_str,
        logs=list(activity_logs)
    )


if __name__ == '__main__':
    logger.info(f"Starting Inverter Automator Web Server on port {PORT}...")
    app.run(host='0.0.0.0', port=PORT)
