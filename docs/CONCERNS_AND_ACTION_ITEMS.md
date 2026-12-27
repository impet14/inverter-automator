# ⚠️ Hardware, Thermal & Platform Concerns — Action Checklist

> Living checklist of all operational, hardware, thermal, and security concerns observed on **PowMr `POW-HVM6.2M-48V-N`** (`SN: Q002938999371409AD05`) and the **Render 24/7 Platform**. Review and check off items as you update your setup.

---

## 1. 🔥 CRITICAL — Midday Inverter High Temperature (`88–89°C` for 2–3 Hours)

### What Was Observed Live (`2026-12-27`)
- **04:00–07:00 (Night/Dawn):** `27°C` (cool ambient baseline)
- **08:25 (Morning PV):** `55°C` → **10:35:** `56°C` → **11:10:** `64°C`
- **11:40 – 13:15 (Peak Midday, `~3.9 kW` PV Input):** **`88–89°C`** sustained for 2–3+ hours (`Reg 4557`)

### Why This Matters
- On PowMr `POW-HVM6.2M-48V-N`, **Error 02 (Over-Temperature Shutdown)** typically trips around **`95–100°C`** internal heatsink/IGBT temperature.
- Running at **`88–89°C` daily** leaves only **~6–11°C headroom** before hard shutdown AND accelerates aging of internal electrolytic capacitors and MOSFETs/IGBTs (every `+10°C` roughly halves capacitor lifetime).
- **Important Note:** Look at your live midday state (`13:15`): `PV = 3,924W`, `Battery = 100% (55.0V, 0A)`, `Load = 124W`, `Grid = 240.6V`. Your inverter is pushing **~3.8 kW** continuously through the MPPT boost + DC-AC inverter bridge (exporting/blending to grid-side loads) during Thailand's hottest ambient midday hours (`33–36°C`).

### Recommended Cooling Action Plan (Ordered by Easiest & Most Effective)
- [ ] **1. Clean Intake Dust Mesh & Vents Immediately:** Power off or carefully brush/vacuum the anti-dust mesh filter and side/bottom intake grilles on `POW-HVM6.2M-48V-N`. Clogged filters trap 10–15°C of heat.
- [ ] **2. Verify Both Internal Cooling Fans Spin Freely at Full Speed:** During midday `3–4 kW` solar, listen/feel at the exhaust vents. If one fan is sluggish, noisy, or clogged with dust/insects, replace it before it triggers `Error 01` (Fan Lock) / `Error 02` (Overheat).
- [ ] **3. Check Mounting Clearances & Sunlight:** Ensure ≥20 cm clearance on left/right sides and ≥50 cm above/below. Make sure direct afternoon sunlight does NOT hit the inverter wall/chassis.
- [ ] **4. Add an External Cooling Fan (~฿150–300 / $5–$8) *(Highest Impact!)*:**
  - Mount a quiet 220V AC fan or 12V dual PC fan blowing cool air across the intake/heatsink OR extracting hot air above the top vents.
  - Can be plugged into a simple smart plug/timer (e.g., ON `10:00–16:00` daily) or thermal switch (`45°C`). Typically drops heatsink temperature by **12–20°C** (`89°C → ~68–74°C`).
- [ ] **5. Enable `Over Temperature Auto Restart` in SmartESS Control:** Currently `Prohibited`. Enabling it ensures the inverter automatically restarts once cooled if it ever trips `Error 02` while you are away.
- [ ] **6. Verify Temperature on LCD Screen:** Walk by during midday (`12:00–13:30`) and compare the inverter LCD reading against Dashboard `Reg 4557` (`88–89°C`) to confirm exact calibration.

### Platform Alert Tuning Applied
- Upgraded Render thermal monitoring to **2-Tier Alerts**:
  - **Normal:** `< 65°C` (Green)
  - **Warm:** `65–74°C` (Amber)
  - **⚠️ Warning (`TEMP_WARNING_C = 75°C`):** Orange alert (avoids morning false alerts at `55°C`)
  - **🔥 Critical (`TEMP_CRITICAL_C = 85°C`):** High-priority LINE alert (triggers immediately when entering danger zone, cools down below `68°C`).

---

## 2. 🔋 Overnight Battery Standby Drain & Voltage-to-SOC Calibration

### What Was Observed Live (`2026-12-27 00:28 → 02:20`)
- Battery dropped from **`47.1V (69%)`** → **`44.8V (46%)`** over ~2 hours overnight while in `SOLAR` (`Line Mode`, `Grid 236V`, `Discharge Current 0A`).
- **Cause:** With **`Charger Source Priority = Solar only`**, the inverter's own ~40–50W standby self-consumption draws from the battery when PV = `0W`.
- **Linear Voltage-to-SOC Curve Observed on `POW-HVM6.2M-48V-N`:**
  - `47.1V → 69%`, `46.8V → 66%`, `46.4V → 62%`, `46.0V → 58%`, `45.6V → 54%`, `44.8V → 46%`
  - Formula: `SOC % ≈ (V - 40.2) × 10` (so `44.0V ≈ 38%`, `43.0V ≈ 28%`, `42.7V ≈ 25%`, `40.0V = 0%`).

### Action Items
- [ ] **Confirm Battery Chemistry vs Voltage Settings:** Current EEPROM settings are `Bulk 57.2V`, `Float 55.0V`, `SBU Comeback Utility 43.0V`, `SBU Comeback Battery 55.0V`, `Low Cutoff 40.0V`. Verify these match your exact battery pack datasheet (e.g., Li-ion 14S/15S vs LiFePO4 16S vs Lead-Acid).
- [ ] **Tune `BATTERY_MIN_VOLTAGE` if Desired:** Current Render Smart Battery Guard is **`BATTERY_MIN_SOC = 25%`** and **`BATTERY_MIN_VOLTAGE = 44.0V`** (~38% SOC). Because it only triggers in **SBU / Battery Mode**, it will never false-trigger in `SOLAR / Line Mode`. Lower `BATTERY_MIN_VOLTAGE` to `43.5` in Render Environment if you want deeper SBU discharge before auto-switching.

---

## 3. 🛡️ Inverter Protection Flags (SmartESS Device Control)

Verified directly from your SmartESS Device Control screenshot (`Reg 4535 = 0x0164`):
- `Record Fault Code` = **`Enable`** ✅
- `LCD Backlight` = **`Enable`** ✅
- `Beeps While Primary Source Interrupt` = **`Enable`** ✅
- `Return To The Main LCD Page` = **`Enable`** ✅
- **`Overload Auto Restart`** = **`Prohibited`** ⚠️
- **`Over Temperature Auto Restart`** = **`Prohibited`** ⚠️
- **`Transfer To Bypass Overload`** = **`Prohibited`** ⚠️

### Action Items
- [ ] **Consider Enabling `Transfer To Bypass Overload`:** Allows sudden appliance surges to fall back seamlessly to Grid instead of cutting power to your home.
- [ ] **Consider Enabling `Overload Auto Restart` & `Over Temperature Auto Restart`:** Ensures automatic recovery if a trip occurs when nobody is home.

---

## 4. 💾 Database Persistence & Zero-Cost ($0/mo) Cloud Options

- **Current Built-In Mode ($0/mo, zero setup):**
  - Local **SQLite (`data/inverter.db`)** persists all 5-minute telemetry snapshots (including `Reg 4557` temperature!), daily summaries, and audit logs continuously while Render is kept alive by UptimeRobot.
  - On any Render redeploy (which resets local ephemeral disk), the platform **automatically backfills 24-hour historical power/battery/grid data from Eybond Cloud (`queryDeviceDataOneDay`)** so charts are never empty!
- **Optional Permanent Multi-Year Cloud DB Upgrade ($0/mo Forever):**
  - [ ] Create a free PostgreSQL database on **[Neon.tech](https://neon.tech)** (0.5 GB free forever, no credit card) or **[Supabase](https://supabase.com)** (500 MB free forever).
  - [ ] Copy the connection string into Render Environment as **`DATABASE_URL`** (`postgresql://...`).
  - [ ] `database.py` automatically detects `DATABASE_URL` and switches from SQLite to PostgreSQL — preserving **all `Reg 4557` temperature history and activity logs permanently across redeploys** at **$0/month**!

---

## 5. 📡 Platform Keep-Alive & Optional Security

- **UptimeRobot Keep-Alive:** Verified working (`65+ external pings`, `10h 55m+` continuous uptime at `10m` interval to `/ping`). Keep interval strictly **`≤ 10 minutes`** (Render sleeps after `15m` inactivity).
- [ ] *(Optional)* **Add `cron-job.org` 10-min backup monitor** to `/ping` for dual-provider redundancy ($0/mo).
- [ ] *(Optional)* **Set `API_KEY` in Render Environment** if you want to lock `/api/trigger`, `/api/auth-test`, and `/api/discover` behind a secret key (dashboard will prompt once and remember it in browser `localStorage`).
