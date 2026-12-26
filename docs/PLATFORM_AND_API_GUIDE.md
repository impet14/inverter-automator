# 📘 Platform, API & Operations Manual

> Comprehensive technical guide covering the **SmartESS / ShineMonitor / DessMonitor Cloud API**, **Render 24/7 Web Service architecture**, **Gunicorn fork-safety**, **UptimeRobot keep-alive**, **automation rules & safety guards**, **REST API endpoints**, and **troubleshooting lessons**.

---

## 1. 🌐 Eybond Cloud Ecosystem (SmartESS / DessMonitor / ShineMonitor)

All three platforms used by the **PowMr `POW-HVM6.2M-48V-N`** share the exact same **Shenzhen Eybond Co., Ltd.** cloud backend:

| Platform / App | Endpoint / Portal | Notes |
|---|---|---|
| **SmartESS (Android App)** | `http://android.shinemonitor.com/public/` | Fastest verified API gateway (`~0.19s` auth, `~0.5–1s` telemetry). Used as default `SHINEMONITOR_BASE_URL`. App ID: `com.eybond.smartclient.ess`. |
| **DessMonitor (Web Portal)** | `https://www.dessmonitor.com/#/generalNew/home`<br>`https://web.dessmonitor.com/public/` | Same user account & `company-key`. Slower for device control queries than `android.shinemonitor.com`. |
| **ShineMonitor Open API** | `http://api.shinemonitor.com/public/` | Standard Eybond Open API spec. |

### Shared Authentication Parameters
- **`company-key`**: `bnrl_frRFjEz8Mkn` (verified for SmartESS / DessMonitor `source=1` ESS accounts)
- **Client Suffix**: `&source=1&_app_client_=android&_app_id_=com.eybond.smartclient.ess&_app_version_=3.43.0.1`
- **Account**: Same username & password used to sign in to SmartESS mobile app and `dessmonitor.com`.

---

## 2. 🔐 Dynamic SHA-1 Authentication (Permanent Fix for `ERR_SIGN`)

### Why Static Tokens Fail (`err: 4, ERR_SIGN`)
Capturing a static `sign`, `salt`, and `token` from a mobile proxy eventually breaks with `{"err": 4, "desc": "ERR_SIGN"}` whenever:
- The user logs into the SmartESS app again (rotating the session `secret`), or
- ShineMonitor invalidates old static `salt` timestamps.

### How Dynamic SHA-1 Signing Works (`inverter_control.py`)

#### Step 1: Login (`action=authSource`)
1. Generate millisecond timestamp: `salt = str(int(time.time() * 1000))`
2. Hash password: `pwd_sha1 = SHA1(password)`
3. Build canonical query tail (parameter order is strictly enforced by server):
   ```text
   tail = &action=authSource&usr=<username>&company-key=bnrl_frRFjEz8Mkn&source=1&_app_client_=android&_app_id_=com.eybond.smartclient.ess&_app_version_=3.43.0.1
   ```
4. Compute signature:
   ```text
   sign = SHA1(salt + pwd_sha1 + tail)
   ```
5. `GET {BASE_URL}?sign={sign}&salt={salt}{tail}` → returns `dat.token`, `dat.secret`, `dat.expire` (cached in memory up to 12 hours).

#### Step 2: Signed Device Requests
For every telemetry or control call:
1. Generate fresh `salt = str(int(time.time() * 1000))`
2. Build `tail = &action=<ACTION>&sn=<SN>&pn=<PN>&devcode=<DEVCODE>&devaddr=<DEVADDR>&...&i18n=en_US{CLIENT_SUFFIX}`
3. Compute signature:
   ```text
   sign = SHA1(salt + secret + token + tail)
   ```
4. `GET {BASE_URL}?sign={sign}&salt={salt}&token={token}{tail}`

#### Auto-Reauthentication
If Eybond returns any session/signature error code (`err ∈ {4, 5, 10, 11, 12, 13, 14}`: `ERR_SIGN`, `ERR_SALT`, `ERR_NO_AUTH`, `ERR_TOKEN_EXPIRED`), `inverter_control.py` automatically clears the cached session, re-authenticates via `authSource`, and retries transparently.

---

## 3. 📡 Verified Eybond Cloud API Action Matrix (`devcode=2477`)

Tested live against `PowMr POW-HVM6.2M-48V-N` (`devcode=2477`):

| API Action | Supported? | Purpose & Behavior on `devcode=2477` |
|---|---|---|
| `authSource` | ✅ Yes | Dynamic login returning `token`, `secret`, `expire` (`~0.19s`). |
| `querySPDeviceLastData` | ✅ Yes | Grouped live telemetry (`bc_`, `bt_`, `gd_`, `pv_`, `sy_` — Battery SOC/V/A, PV, Grid, Load VA/%, Mode, Settings). |
| `queryDeviceParsEs` | ✅ Yes | Returns real **Output Active Power (`W`)** (`output_power`), `output_voltage`, `bt_battery_voltage`, etc. |
| `queryDeviceLastData` | ✅ Yes | Flat list of all 60 named cloud parameters + timestamp. |
| **`queryDeviceLastRawData`** | ✅ Yes | **130-byte Base64 raw Modbus frame (`4501–4561`)** containing hidden **Register `4557` (Inverter Temp °C)** and **Register `4517` (DC Bus Voltage V)**! |
| `queryDeviceDataOneDay` | ✅ Yes | Full 5-minute time-series table for any date (`YYYY-MM-DD`); used to integrate Today's Solar `kWh`. |
| `queryDeviceCtrlField` | ✅ Yes | Returns all **31 controllable settings** with IDs, names, and allowed value lists. |
| `queryDeviceCtrlValue` | ✅ Yes | Reads a specific setting by `id` (e.g. `los_output_source_priority` → `"Solar"`). |
| `ctrlDevice` | ✅ Yes | Writes a setting (`id` + `val`, e.g., `val=1` Solar, `val=2` SBU). *Writes to EEPROM — use sparingly.* |
| `queryDeviceWarning` | ✅ Yes | Active/recent warnings. Returns `err=264` (`ERR_NOT_FOUND_DEVICE_WARNING`) when there are **0 warnings** (normal healthy state). |
| `queryDeviceEnergyDay` | ⚠️ Partial | Returns `err=12` (`ERR_NO_RECORD`) if no hardware daily counter exists; `inverter_control.py` automatically falls back to integrating `PV Input Power` from `queryDeviceDataOneDay`. |
| `queryPlants` | ✅ Yes | Lists plants (`pid=5471981`, `uid=5007052`, install date, timezone). |
| `queryDeviceEnergyFlowEs` | ❌ No | Returns `err=8` (`can not found action`). |
| `queryDevicePars` | ❌ No | Returns `err=8` (`can not found action`). |
| `queryDeviceBmsLastData` | ❌ No | Returns `err=8` (`can not found action`). |

---

## 4. 🏗️ Render 24/7 Architecture & Engineering Notes

### Why Render + UptimeRobot Replaced GitHub Actions Cron
- **GitHub Actions Cron:** Delayed randomly by 15–45+ minutes or silently dropped under load; disabled manually in GitHub Actions (preserved only as manual `workflow_dispatch` fallback).
- **Render Free Web Service:** Provides **750 free instance hours/month** (more than 744 hours in a 31-day month = **$0/month** for 1 service running 24/7).
- **In-Process `APScheduler`:** Fires scheduled jobs with second-level accuracy in `Asia/Bangkok` (UTC+7).

### Crucial Gunicorn Fork-Safety Fix (`gunicorn.conf.py` + `app.py`)
POSIX `os.fork()` **does not copy background threads** from the Gunicorn master process to forked worker processes. Starting `BackgroundScheduler` at module import time causes `scheduler.running` to appear `True` while `scheduler._thread` is dead (jobs freeze at `due now` and never fire!).

**Permanent Fix Implemented:**
1. **`gunicorn.conf.py`**: Runs `workers = 1`, `threads = 4`, `timeout = 120`, and starts `app.start_background_services()` inside Gunicorn's `post_fork(server, worker)` hook (strictly *after* fork inside the live worker PID).
2. **Self-Healing Guard (`@app.before_request`)**: On every request, verifies `_started_pid == os.getpid()` and `is_scheduler_thread_alive()` (`scheduler._thread.is_alive()`). If ever dead, recreates and restarts the scheduler automatically.
3. **Observability**: `/api/status` reports `worker_pid`, `scheduler_running`, and `scheduler_thread_alive` so health can be verified anytime.

### Keep-Alive Rules (UptimeRobot / `cron-job.org`)
- Render spins down free services after **15 minutes** without **external** HTTP traffic.
- Render's own internal `healthCheckPath: /health` probes (every 5s while awake) do **NOT** reset the 15-minute sleep timer!
- `app.py` tracks **`external_pings_received`** separately from **`internal_health_checks`** so the dashboard accurately reflects external keep-alive pings.
- **Recommended UptimeRobot Setup:**
  - **URL:** `https://inverter-automator.onrender.com/ping`
  - **Interval:** **`5` or `10` minutes** *(must be `< 15` minutes! Never set to 1–2 hours or Render will sleep before `04:00` / `18:30`.)*
  - **Zero ShineMonitor Traffic:** `/ping` only responds from Render memory — it never calls ShineMonitor/Eybond.

---

## 5. ⏰ Automation Schedule & Smart Safety Guards

### Scheduled Jobs (`Asia/Bangkok`, UTC+7)

| Job ID | Schedule | Action & Behavior |
|---|---|---|
| `job_set_solar` | **Days 1–23, 27–31** @ `04:00, 04:10, 04:20` | Switches to **SOLAR (`val=1`)** early morning (3 slots for reliability). Skipped on billing days `24–26`. |
| `job_set_solar_billing` | **Days 24, 25, 26** @ `10:00, 10:10, 10:20` | Late **SOLAR (`val=1`)** start during monthly utility billing adjustment days. |
| `job_set_sbu` | **Every day** @ `18:30` | Switches to **SBU (`val=2`)** and attaches a **📊 Daily Solar Summary** (Today's kWh, Battery SOC/V, PV/Load W, Inverter Temp °C & Today Min–Max, Grid status) inside the LINE push! |
| `job_read_status` | **Every 4 hours** (`00:00, 04:00, 08:00, ...`) | Silent priority status verification (no LINE spam). |
| `job_telemetry_monitor` | **Every 5 minutes** | Read-only cloud telemetry poll (`querySPDeviceLastData` + `queryDeviceParsEs` + `queryDeviceLastRawData` + `queryDeviceWarning` + daily kWh) + evaluates all safety guards. |

### Smart Safety Guards & LINE Alerts

| Guard | Default Trigger | Action |
|---|---|---|
| **🛡️ Smart Battery Guard** | Only while in **SBU / Battery Mode**, if **SOC ≤ `25%`** OR **Voltage ≤ `44.0V`** for **2 consecutive readings** (10 min debounce) | Auto-switches early **SBU → SOLAR/Grid** (`force=True`) + sends LINE alert (`60 min` cooldown). |
| **🔥 Overheat Alert** | Inverter Temp (`Reg 4557`) **≥ `55°C`** | Sends **🔥 Inverter High Temperature Alert** to LINE (`30 min` cooldown) + **✅ Temperature Normal** alert when cooled below **`50°C`**. |
| **🚨 Grid Outage / Restore** | Grid Voltage transitions `≥150V` → `<150V` (and back) | Instant **🚨 Grid Outage Detected** and **✅ Grid Power Restored** LINE notifications. |
| **⚠️ Fault / Warning Monitor** | New entry in `queryDeviceWarning` or `Working State` contains `Fault` | Deduplicated instant **⚠️ Inverter Warning / 🚨 Fault** LINE notification (alerts once per unique fault). |

---

## 6. ⚙️ Complete Environment Variables Reference (Render)

| Variable | Required | Default | Description |
|---|---|---|---|
| `SHINEMONITOR_USERNAME` | **Yes (Recommended)** | — | SmartESS / DessMonitor login username (e.g. `impet14`) |
| `SHINEMONITOR_PASSWORD` | **Yes (Recommended)** | — | SmartESS / DessMonitor login password |
| `SHINEMONITOR_COMPANY_KEY` | Optional | `bnrl_frRFjEz8Mkn` | SmartESS / DessMonitor tenant key |
| `SHINEMONITOR_BASE_URL` | Optional | `http://android.shinemonitor.com/public/` | Eybond API base URL |
| `INVERTER_TOKEN` | Legacy fallback | — | Static token (only used if username/password not set) |
| `INVERTER_SECRET` | Optional | — | Manual session secret (if pairing with `INVERTER_TOKEN`) |
| `LINE_CHANNEL_ACCESS_TOKEN` | **Yes** | — | LINE Messaging API bot channel access token |
| `LINE_USER_ID` | **Yes** | — | Target LINE user ID (`U...`) for push notifications |
| `API_KEY` | Optional | *(empty)* | Protects `/api/trigger`, `/api/auth-test`, `/api/discover` via `X-API-Key` header or `?key=` |
| `TIMEZONE` | Optional | `Asia/Bangkok` | Local timezone for schedules, billing gate, and dashboard |
| `SOLAR_CRON_HOUR` / `MINUTE` | Optional | `4` / `0,10,20` | Normal-day Solar switch time |
| `SOLAR_BILLING_CRON_HOUR` / `MINUTE` | Optional | `10` / `0,10,20` | Billing-day Solar switch time |
| `BILLING_SKIP_DAYS` | Optional | `24,25,26` | Comma-separated day numbers using late billing Solar schedule |
| `SBU_CRON_HOUR` / `MINUTE` | Optional | `18` / `30` | Daily SBU switch + Daily Summary time |
| `STATUS_CRON_HOUR` / `MINUTE` | Optional | `*/4` / `0` | Silent status check interval |
| `TELEMETRY_POLL_MINUTES` | Optional | `5` | Background telemetry & guard poll interval (min `2`) |
| `BATTERY_GUARD_ENABLED` | Optional | `true` | Enable/disable Smart Battery Guard auto-switch |
| `BATTERY_MIN_SOC` | Optional | `25` | Low-battery SOC % threshold |
| `BATTERY_MIN_VOLTAGE` | Optional | `44.0` | Low-battery voltage threshold (calibrated above `43.0V` comeback / `40.0V` cutoff) |
| `BATTERY_GUARD_COOLDOWN_MIN` | Optional | `60` | Minutes between automatic battery guard switches |
| `GRID_ALERT_ENABLED` | Optional | `true` | Enable/disable Grid outage & restore LINE alerts |
| `FAULT_ALERT_ENABLED` | Optional | `true` | Enable/disable Inverter fault/warning LINE alerts |
| `TEMP_ALERT_ENABLED` | Optional | `true` | Enable/disable Inverter overheat & cooldown LINE alerts |
| `TEMP_WARNING_C` | Optional | `55` | Inverter overheat threshold in °C (`Reg 4557`) |
| `TEMP_COOLDOWN_MIN` | Optional | `30` | Minutes between repeated overheat alerts |
| `INVERTER_PN` / `SN` / `DEVCODE` / `DEVADDR` | Optional | `Q0029389993714` / `Q002938999371409AD05` / `2477` / `5` | Device identifiers |
| `INVERTER_MAX_RETRIES` | Optional | `3` | Retry attempts for `set-*` commands |
| `INVERTER_REQUEST_TIMEOUT` | Optional | `60` | HTTP request timeout in seconds |

---

## 7. 🔌 Web Dashboard & REST API Reference

Base URL: `https://inverter-automator.onrender.com`

| Method & Path | Purpose |
|---|---|
| `GET /` | Dark-mode Web Dashboard (Live Telemetry, Inverter Temp °C, Schedules, Billing Gate, Manual Controls, Control Explorer, Activity Logs) |
| `GET /ping` | Dedicated lightweight external Keep-Alive endpoint for UptimeRobot / `cron-job.org` |
| `GET /health` | Render internal health check endpoint (also tracks external requests if non-Render UA) |
| `GET /api/status` | Full JSON state (worker PID, `scheduler_thread_alive`, auth mode, live telemetry, temp min/max, daily kWh, warnings, guards, billing gate, next jobs, recent logs) |
| `GET /api/telemetry` | Cached live telemetry (`?refresh=true` forces an immediate fresh cloud fetch) |
| `GET /api/warnings` | Live hardware faults & warnings (`queryDeviceWarning`) |
| `GET /api/controls` | Formatted list of all 31 controllable settings (`queryDeviceCtrlField`) |
| `GET /api/discover` | Full read-only diagnostic dump (telemetry, controls, raw 60-field table, raw 130B Modbus base64 frame, daily columns, plants) |
| `POST/GET /api/trigger?action=<ACTION>&force=<true\|false>` | Manually execute `read-status`, `set-solar`, or `set-sbu` |
| `POST/GET /api/auth-test` | Force-refresh Dynamic SHA-1 login session and verify credentials |
| `GET /api/logs` | Recent activity log entries (last 60 events) |

---

## 8. 🛠️ Troubleshooting Playbook

| Symptom | Root Cause & Fix |
|---|---|
| **`{'err': 4, 'desc': 'ERR_SIGN'}`** | Legacy static token/sign is stale. Set `SHINEMONITOR_USERNAME` & `SHINEMONITOR_PASSWORD` in Render Environment to activate Dynamic SHA-1 Auto-Login. |
| **No scheduled runs / no LINE messages for days** | Render fell asleep! Verify UptimeRobot is **Up**, pointing to `/ping`, with interval **`5–10 minutes`** (`< 15m`), and check `external_pings_received > 0` in `/api/status`. |
| **UptimeRobot shows `Down` while Render works in browser** | Cloudflare/UptimeRobot IP block or wrong URL (`/` instead of `/ping`). Update URL to `/ping` at 5–10m or add a free 5–10m monitor on `cron-job.org`. |
| **Scheduled job stuck at `due now` & `telemetry: null`** | Gunicorn forked after scheduler started. Fixed in `gunicorn.conf.py` (`post_fork`) + `@app.before_request`. Verify `scheduler_thread_alive: true` in `/api/status`. |
| **Billing days still showing `[24, 25]` on Render** | Render Dashboard env vars override `render.yaml` defaults until updated. Update `BILLING_SKIP_DAYS` to `24,25,26` in Render → Environment. |
| **Want Battery Pack / Room Ambient °C in the future** | `POW-HVM6.2M-48V-N` only reports internal inverter temp (`Reg 4557`) over Wi-Fi. To also measure battery cells or room air, an ESP32/ESP8266 + DS18B20 probes (~฿200) can POST readings to a future `/api/temperature` webhook on this Render service. |
