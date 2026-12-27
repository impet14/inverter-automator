<p align="center">
  <img src="docs/banner.png" alt="Inverter Automator Banner" width="100%" />
</p>

<h1 align="center">⚡ Inverter Automator</h1>

<p align="center">
  <strong>Autonomous Solar Inverter Controller on Render + UptimeRobot — 100% Free, Zero Delay, 24/7 Always Alive.</strong>
</p>

<p align="center">
  <a href="https://render.com"><img src="https://img.shields.io/badge/Render-Web_Service-46E3B7?style=for-the-badge&logo=render&logoColor=white" alt="Render"></a>
  <a href="https://uptimerobot.com"><img src="https://img.shields.io/badge/UptimeRobot-Keep_Alive_24%2F7-1ad1a5?style=for-the-badge&logo=uptimerobot&logoColor=white" alt="UptimeRobot"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python"></a>
  <a href="https://line.me/"><img src="https://img.shields.io/badge/LINE_Messenger-00C300?style=for-the-badge&logo=line&logoColor=white" alt="LINE"></a>
  <img src="https://img.shields.io/badge/Cost-$0%2Fmo-success?style=for-the-badge" alt="Cost">
</p>

<p align="center">
  <a href="https://render.com/deploy?repo=https://github.com/impet14/inverter-automator">
    <img src="https://render.com/images/deploy-to-render-button.svg" alt="Deploy to Render" />
  </a>
</p>

<p align="center">
  <a href="#-why-migrate-from-github-actions-to-render--uptimerobot">Why Render?</a> •
  <a href="#%EF%B8%8F-architecture">Architecture</a> •
  <a href="#-quick-start--deployment">Quick Start</a> •
  <a href="#-uptimerobot-keep-alive-setup">UptimeRobot Setup</a> •
  <a href="#-web-dashboard--controls">Dashboard</a> •
  <a href="#-schedule--configuration">Schedule</a> •
  <a href="#-api-endpoints">API</a> •
  <a href="#-faq">FAQ</a>
</p>

---

## ⚡ The Problem with GitHub Actions Cron

Solar priority switching requires **punctual execution**. As the sun rises (e.g., 04:00–05:00 AM) or when preparing for sunset/evening (18:30 PM), switching delay wastes solar energy or causes unnecessary battery draw.

GitHub Actions cron schedules run on best-effort shared infrastructure:
- ❌ **Unpredictable delays**: Scheduled jobs regularly delay by **15 to 45+ minutes**.
- ❌ **Dropped executions**: High GitHub platform load can drop cron triggers entirely.
- ❌ **Cold boot delays**: Every run spins up a new VM and installs dependencies from scratch.

## 💡 The Solution: Render + UptimeRobot (24/7 Always Alive)

By running this service on **Render's Free Web Service tier** and pinging it every 5 minutes with **UptimeRobot**:
- 🟢 **Always Awake**: Render's free tier never goes to sleep because UptimeRobot pings `/health` every 5 minutes.
- ⏱️ **Second-Accurate Execution**: Built-in in-memory scheduler (`APScheduler`) executes tasks at the exact second, zero delay.
- 📊 **Live Web Dashboard**: Real-time status overview, next run countdowns, and instant manual override buttons.
- 💬 **Instant LINE Notifications**: Real-time push notifications on success/failure with full retry logic.
- 💸 **100% Free**: Stays completely within Render and UptimeRobot free limits ($0/month).

---

## 🏗️ Architecture

```mermaid
flowchart TD
    subgraph KeepAlive["📡 Keep-Alive Engine"]
        UR["🤖 UptimeRobot (Ping every 5–10m)"] -->|GET /ping| APP["🌐 Render Web Service (app.py)"]
    end

    subgraph Service["⚡ Render 24/7 Service"]
        APP --> SCHED["⏰ APScheduler (Asia/Bangkok)"]
        APP --> DASH["📊 Web Dashboard UI (/)"]
        APP --> REST["🎛️ REST API (/api/trigger)"]
        
        SCHED -->|Days 1–23, 27–31 @ 04:00, 04:10, 04:20| SOLAR["☀️ set-solar"]
        SCHED -->|Days 24–26 @ 10:00, 10:10, 10:20| SOLAR
        SCHED -->|Every day @ 18:30| SBU["🔋 set-sbu"]
        SCHED -->|Every 4h| STATUS["📊 read-status"]
    end

    subgraph ShineMonitor["☁️ ShineMonitor / SmartESS Cloud"]
        SOLAR -->|ctrlDevice val=1 (Dynamic SHA-1)| API["🌐 ShineMonitor API"]
        SBU -->|ctrlDevice val=2 (Dynamic SHA-1)| API
        STATUS -->|queryDeviceCtrlValue| API
    end

    subgraph Alerts["📱 Notifications"]
        SOLAR -->|Push Result| LINE["💬 LINE Bot Push"]
        SBU -->|Push Result| LINE
    end

    style KeepAlive fill:#161b22,stroke:#1ad1a5,color:#c9d1d9
    style Service fill:#161b22,stroke:#46E3B7,color:#c9d1d9
    style ShineMonitor fill:#161b22,stroke:#f0c040,color:#c9d1d9
    style Alerts fill:#161b22,stroke:#00C300,color:#c9d1d9
```

---

## ✨ Key Features

| Feature | Description |
|---|---|
| ⏱️ **Zero-Delay Scheduling** | Runs via `APScheduler` in local timezone (`Asia/Bangkok`), eliminating GitHub Actions delay |
| 🔐 **Dynamic SHA-1 Auto-Login** | Automatically logs in via SmartESS/ShineMonitor `authSource` and computes fresh SHA-1 signatures — never fails with `ERR_SIGN` |
| 🛡️ **24/7 Keep-Alive** | UptimeRobot / cron-job.org pings `/ping` every 5–10 mins, keeping Render free tier active indefinitely |
| 🎛️ **HELIOS SCADA Studio UI** | Zero-emoji industrial SCADA dashboard (Obsidian Dark & Architectural Daylight themes, Executive vs. Engineer density toggle) with bespoke studio hardware renders, PowMr live RGB ring, calibrated SVG arc gauges, interactive subsystem drawer, Chart.js analytics, THB savings & CO₂ infographics, and CSV export |
| 💾 **Zero-Cost Hybrid Database ($0/mo)** | Built-in local SQLite (WAL mode) + automatic Eybond Cloud 5-min history backfill + plug-and-play **Supabase Free PostgreSQL (500 MB forever, zero compute-hour cap)** via `DATABASE_URL` |
| 📲 **Free Unlimited Telegram + LINE Router** | Unlimited free push notifications & optional 2-way bot commands (`/status`, `/temp`, `/solar`, `/sbu`) via **Telegram Bot API** + optional `LINE_CRITICAL_ONLY=true` mode to conserve LINE's 300/mo free quota |
| 🌡️ **2-Tier Thermal Guard (`Reg 4557`)** | Decodes hidden PowMr `POW-HVM6.2M-48V-N` Modbus Register `4557` directly from cloud raw frames — tracks Today Min–Max °C with 4-zone gauge and 2-tier LINE alerts (**Warning ≥ 75°C**, **Critical ≥ 85°C**, **Cool-down ≤ 68°C**) |
| 🛡️ **Smart Battery Guard** | Auto-switches SBU → Solar/Grid early if Battery SOC ≤ 25% or Voltage ≤ 44.0V (2-reading debounce + cooldown) |
| 🚨 **Grid Outage & Fault Alerts** | Instant LINE alerts on Grid outage/restore, inverter fault state, and new hardware warnings |
| 📊 **Daily Solar Summary (18:30)** | Includes today's total Solar yield (kWh), Battery SOC/Voltage, PV/Load, Inverter Temp °C, and Grid status in the 18:30 LINE notification |
| 📅 **Billing Period Late Solar** | Automatically shifts Solar start from **04:00 AM → 10:00 AM** on days **24–26** of each month (configurable) |
| 🔧 **Control Explorer (`/api/controls`)** | Read-only inspector listing all 31 controllable settings exposed by your inverter (`devcode=2477`) |
| 🔄 **Fork-Safe & Self-Healing** | Gunicorn `post_fork` hook (`gunicorn.conf.py`) + automatic scheduler thread verification & auto-reauthentication |
| 🔌 **REST API & Webhooks** | Trigger commands remotely via simple HTTP POST/GET requests from shortcuts or automations |
| ⚙️ **Configurable via Env Vars** | No secrets stored in git; customize schedules, credentials, safety thresholds, and device codes via Render dashboard |

---

## 📚 Deep-Dive Documentation

- 📖 [**Hardware & Parameter Reference (`docs/HARDWARE_PARAMETERS.md`)**](docs/HARDWARE_PARAMETERS.md) — Full **PowMr `POW-HVM6.2M-48V-N`** (`devcode=2477`) hardware specs, all live sensors, current EEPROM settings, all 31 controllable fields, and the complete 61-register raw Modbus binary map (`4501–4561`).
- 📘 [**Platform, API & Operations Manual (`docs/PLATFORM_AND_API_GUIDE.md`)**](docs/PLATFORM_AND_API_GUIDE.md) — SmartESS / ShineMonitor / DessMonitor SHA-1 authentication protocol, verified cloud API matrix, Render + Gunicorn fork-safety guide, keep-alive rules, full env var reference, REST API docs, and troubleshooting playbook.
- ⚠️ [**Concerns, Thermal Action Plan & Roadmap (`docs/CONCERNS_AND_ACTION_ITEMS.md`)**](docs/CONCERNS_AND_ACTION_ITEMS.md) — Tracked hardware/thermal/platform checklist including the midday **88–89°C inverter cooling plan**, SmartESS protection settings, overnight battery drain analysis, and $0/mo PostgreSQL persistence guide.

---

## 🚀 Quick Start & Deployment

### 1. Prerequisites
- A **ShineMonitor / SmartESS / DessMonitor-compatible** inverter (e.g., **PowMr `POW-HVM6.2M-48V-N`**, Growatt, DESS, etc.)
- A **Render.com** account (Free tier)
- An **UptimeRobot.com** (or **cron-job.org**) account (Free tier)
- A **LINE Messaging API** bot channel token & user ID

---

### 2. Deploy to Render

You can deploy directly using Render's Blueprint or create a manual Web Service:

#### Option A: One-Click Blueprint (Recommended)
1. Fork or push this repository to your GitHub account.
2. In the [Render Dashboard](https://dashboard.render.com/), click **New +** → **Blueprint**.
3. Select your repository. Render will automatically detect `render.yaml`.
4. Fill in your environment variables:
   - `SHINEMONITOR_USERNAME`: Your SmartESS / DessMonitor login username
   - `SHINEMONITOR_PASSWORD`: Your SmartESS / DessMonitor login password
   - `LINE_CHANNEL_ACCESS_TOKEN`: Your LINE bot Channel Access Token
   - `LINE_USER_ID`: Your LINE user ID (starts with `U...`)
5. Click **Apply**. Render will build and deploy your service!

#### Option B: Manual Web Service
1. Click **New +** → **Web Service** in Render.
2. Connect your repo and set:
   - **Language**: `Python 3`
   - **Region**: `Singapore` (closest to Southeast Asia)
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn -c gunicorn.conf.py app:app`
   - **Plan**: `Free`
3. Add the following **Environment Variables**:

| Variable | Description | Default / Example |
|---|---|---|
| `SHINEMONITOR_USERNAME` | **(Recommended)** ShineMonitor / SmartESS login username (auto-generates fresh SHA-1 signatures so `ERR_SIGN` never happens) | `your_username` |
| `SHINEMONITOR_PASSWORD` | **(Recommended)** ShineMonitor / SmartESS login password | `your_password` |
| `SHINEMONITOR_COMPANY_KEY` | *(Optional)* SmartESS/DessMonitor company key | `bnrl_frRFjEz8Mkn` |
| `SHINEMONITOR_BASE_URL` | *(Optional)* ShineMonitor API base URL | `http://android.shinemonitor.com/public/` |
| `INVERTER_TOKEN` | *(Legacy Fallback)* Static ShineMonitor token (only used if username/password are not set) | `e.g. 5f8a...` |
| `LINE_CHANNEL_ACCESS_TOKEN` | **(Required)** LINE Messaging API channel access token | `e.g. eyJ...` |
| `LINE_USER_ID` | **(Required)** Your personal LINE User ID | `e.g. U12345678...` |
| `TIMEZONE` | Timezone for scheduler and dashboard | `Asia/Bangkok` |
| `SOLAR_CRON_HOUR` | Hour(s) for Solar switch on normal days (days 1–23, 27–31) | `4` |
| `SOLAR_CRON_MINUTE` | Minute(s) for Solar switch on normal days | `0,10,20` |
| `SOLAR_BILLING_CRON_HOUR` | Hour(s) for Solar switch on billing days (days 24–26) | `10` |
| `SOLAR_BILLING_CRON_MINUTE` | Minute(s) for Solar switch on billing days | `0,10,20` |
| `SBU_CRON_HOUR` | Hour(s) for SBU mode switch | `18` |
| `SBU_CRON_MINUTE` | Minute(s) for SBU mode switch | `30` |
| `STATUS_CRON_HOUR` | Hour(s) for silent status query | `*/4` |
| `BILLING_SKIP_DAYS` | Day numbers that shift Solar start from 04:00 → 10:00 | `24,25,26` |
| `TELEMETRY_POLL_MINUTES` | Cloud telemetry & safety guard poll interval (read-only, zero EEPROM wear) | `5` |
| `BATTERY_GUARD_ENABLED` | Auto-switch SBU → Solar/Grid on low battery | `true` |
| `BATTERY_MIN_SOC` | Battery SOC % threshold for Smart Battery Guard | `25` |
| `BATTERY_MIN_VOLTAGE` | Battery voltage (V) threshold for Smart Battery Guard | `44.0` |
| `BATTERY_GUARD_COOLDOWN_MIN` | Minimum cooldown minutes between battery guard switches | `60` |
| `GRID_ALERT_ENABLED` | Send LINE alerts on Grid outage & restore | `true` |
| `FAULT_ALERT_ENABLED` | Send LINE alerts on new inverter faults/warnings | `true` |
| `TEMP_ALERT_ENABLED` | Send 2-tier LINE overheat & cool-down alerts (decoded from PowMr Register 4557) | `true` |
| `TEMP_WARNING_C` | Tier-1 Warning inverter temperature threshold (°C) | `75` |
| `TEMP_CRITICAL_C` | Tier-2 Critical inverter overheat threshold (°C, near ~95–100°C Error 02 trip) | `85` |
| `TEMP_COOLDOWN_MIN` | Cooldown minutes between repeated overheat alerts | `30` |
| `DATABASE_URL` | *(Optional, $0/mo)* Free **Supabase PostgreSQL** pooler URI (500 MB free forever, zero compute-hour cap; auto-adds `sslmode=require`) for 20+ years of permanent Reg 4557 temp & audit logs across Render deploys | *(Optional)* |
| `TELEGRAM_BOT_TOKEN` | *(Recommended, $0/mo Unlimited)* Telegram Bot token from `@BotFather` for unlimited free push notifications | *(Optional)* |
| `TELEGRAM_CHAT_ID` | *(Recommended)* Your numeric Telegram Chat ID (from `@userinfobot`, comma-separated supported) | *(Optional)* |
| `LINE_CRITICAL_ONLY` | When `true`, LINE only sends emergency alerts (`≥85°C` overheat, Grid Outage, Faults) to stay well inside LINE's 200–300/mo free cap while Telegram receives everything | `false` |
| `ELECTRICITY_RATE_THB` | Local electricity tariff (THB/kWh) for live daily savings infographic | `4.20` |
| `BATTERY_CAPACITY_KWH` | Nominal 48V battery bank capacity (kWh) for autonomy estimation | `5.12` |
| `API_KEY` | *(Optional)* Protects `/api/trigger`, `/api/auth-test`, `/api/notify-test`, and `/api/discover` | *(Optional)* |

---

## 📡 UptimeRobot / cron-job.org Keep-Alive Setup

Render free web services spin down after **15 minutes** of HTTP inactivity. An external pinger prevents this by pinging `/ping` every **5–10 minutes** (must be under 15 minutes).

1. Create a free account at [UptimeRobot.com](https://uptimerobot.com) (or [cron-job.org](https://cron-job.org/) as a reliable backup/alternative).
2. Click **+ Add New Monitor**:
   - **Monitor Type**: `HTTP(s)`
   - **Friendly Name**: `Inverter Automator Keep-Alive`
   - **URL (or IP)**: `https://<YOUR-RENDER-APP-NAME>.onrender.com/ping`
   - **Monitoring Interval**: `Every 5–10 minutes`
3. Click **Create Monitor**.

🎉 **That's it!** Pinging `/ping` every 5–10 minutes keeps your Render service awake 24/7/365 without calling ShineMonitor, and the dashboard tracks external keep-alive pings separately from Render's internal health checks!

---

## 📊 Web Dashboard & Controls

Open your Render URL (`https://<YOUR-APP>.onrender.com/`) in any browser or mobile phone:

- **Live Inverter State**: Displays whether the inverter is in Solar, SBU, or Utility mode with timestamp.
- **Schedule Countdown**: Displays exact next run times for Solar switch (automatically showing `04:00` or `10:00 Billing`), SBU switch, and status queries.
- **Billing Period Status**: Indicates whether today is a billing period date (**24th–26th**, 10:00 AM Solar start).
- **Manual Control**:
  - `☀️ Switch to Solar (val=1)`
  - `🔋 Switch to SBU (val=2)`
  - `📊 Query Inverter Status`
  - `🔐 Refresh Auth Session`
  - `Override billing skip (Force)` checkbox to run regardless of the date.
- **Activity Log**: Shows recent execution history, HTTP status codes, and debug responses.

---

## 📅 Schedule & Configuration

The default schedule is calibrated for tropical solar conditions (Bangkok time, UTC+7):

| Days of Month | Time (UTC+7) | Action | Mode | Description |
|---|---|---|---|---|
| **Days 1–23, 27–31** | **04:00, 04:10, 04:20** | `set-solar` | `val=1` | Switches to Solar-first early morning (3 slots to guarantee delivery) |
| **Days 24–26 (Billing)** | **10:00, 10:10, 10:20** | `set-solar` | `val=1` | Late Solar-first start during monthly billing period (04:00 is skipped) |
| **Every day** | **18:30** | `set-sbu` | `val=2` | Switches to Battery-first (SBU) in the evening |
| **Every day** | **Every 4 hours** | `read-status` | Query | Silent status query (updates dashboard, no LINE spam) |

### Billing Adjustment Period (24th–26th)
During monthly utility billing days (**24th, 25th, and 26th** of each month), Solar mode automatically shifts from **04:00 AM → 10:00 AM** (`Asia/Bangkok`).
You can override this anytime via the Web Dashboard or API by toggling **Force**.

---

## 🔌 API Endpoints

You can trigger actions programmatically via curl, iOS Shortcuts, or Home Assistant:

### 1. Healthcheck (UptimeRobot)
```bash
GET /health
# or GET /ping
```
**Response (200 OK):**
```json
{
  "alive_24_7": true,
  "current_time": "2026-11-05 22:50:00 +07",
  "pings_received": 142,
  "scheduler_active": true,
  "service": "inverter-automator",
  "status": "healthy",
  "uptime": "2d 4h 12m 30s"
}
```

### 2. Manual Action Trigger
```bash
POST /api/trigger?action=set-solar&force=true
# Or GET /api/trigger?action=set-sbu
```
*(If `API_KEY` is set in environment, pass header `X-API-Key: YOUR_KEY` or `?key=YOUR_KEY`)*

### 3. Full System Status
```bash
GET /api/status
```

### 4. Historical Analytics, Hardware & CSV Exports
```bash
GET /api/history?date=YYYY-MM-DD&refresh=false   # 24h time-series + daily summaries (auto cloud backfill)
GET /api/hardware                                 # All 60+ categorized parameters + 61 raw Modbus registers
GET /api/controls                                 # All 31 remotely controllable settings
GET /api/logs?limit=100&status=&action=&q=        # Filterable, searchable persistent audit logs
GET /api/export/csv?type=telemetry&date=YYYY-MM-DD
GET /api/export/csv?type=logs
```

---

## 💻 CLI Usage (Standalone)

You can still run the script directly from the command line:

```bash
# Read current priority status
python inverter_control.py read-status

# Switch to Solar-first
python inverter_control.py set-solar

# Switch to SBU
python inverter_control.py set-sbu

# Force switch (bypasses billing date restriction)
python inverter_control.py set-solar --force
```

---

## ❓ FAQ

<details>
<summary><b>Why did we move away from GitHub Actions?</b></summary>

GitHub Actions cron triggers are queued on public runner pools. During peak hours, workflows are frequently delayed by **15 to 45 minutes**, and sometimes dropped entirely. For solar energy scheduling, exact timing is critical. Render + UptimeRobot provides a persistent in-memory process that triggers on the exact second.
</details>

<details>
<summary><b>Is Render really free?</b></summary>

Yes! Render provides 750 free instance hours per month. Since a month has at most 744 hours, running one free Web Service 24/7 costs **$0/month**.
</details>

<details>
<summary><b>How do I extract the ShineMonitor token?</b></summary>

1. Open the ShineMonitor / EybondSmart app on your Android/iOS phone.
2. Use an HTTP proxy tool (such as **HTTP Toolkit** or **Proxyman**).
3. Inspect any request to `android.shinemonitor.com`.
4. Copy the value of the `token=` query parameter into `INVERTER_TOKEN`.
</details>

<details>
<summary><b>Can I change the device SN, PN, or DEVCODE?</b></summary>

Yes! The constants default to the configured inverter, but you can override them via environment variables without touching the code:
- `INVERTER_PN`
- `INVERTER_SN`
- `INVERTER_DEVCODE`
- `INVERTER_DEVADDR`
</details>

---

## 📜 License

This project is open source under the [MIT License](LICENSE).
