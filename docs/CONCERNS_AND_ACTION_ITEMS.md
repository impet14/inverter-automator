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

### Recommended Cooling Action Plan & Verified Results (`2026-12-28` – `2026-12-29`)
- [x] **1. Clean Side Anti-Dust Kit Foam Filters & Bottom Fans (Completed `2026-12-27`):** Both side dust nets (2 top screws, Manual Sec 6) and bottom fans were cleaned and verified spinning freely.
  - **Measured Thermal Result in Supabase:** Midday peak `Reg 4557` temperature dropped from **`89°C` (`2026-12-27`) → `81°C` (`2026-12-28`, `27.91 kWh`) and `82°C` (`2026-12-29`, `28.33 kWh`)** — a **`−7°C to −8°C` improvement**, staying safely below the `85°C` redline!
  - **Ongoing Care:** HELIOS V3 now tracks a **30-day Anti-Dust Maintenance Countdown** (`LAST_FILTER_CLEAN_DATE=2026-12-27`).
- [x] **2. Enable `Over Temperature Auto Restart` (Completed — Verified `Reg 4535 = 0x01FC`, Bit 4 = 1).**
- [ ] **3. Optional Hot-Season Lever (`Program 38` Grid-Tie Current):** Under `P37 = HYd` + `P38 = 18–22 A`, midday exports ~3.7–4.6 kW continuously. If summer peaks return above `85°C`, step `P38` down to `16–18 A` or add a small midday clip-on fan (`11:00–15:00`).
- [ ] **4. Cross-Check Dual LCD NTC Sensors:** Compare LCD `Inv NTC` (matches `Reg 4557`) and `PV NTC` (Local HMI only) during peak midday sun.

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

### Action Items — Confirmed Bank: `4 × 12V 200Ah VRLA GEL` (`9.60 kWh` Nominal)
- [x] **Battery Chemistry & Capacity Confirmed:** `4 × 12V 200Ah GEL` (`9.60 kWh`), calibrated in HELIOS V3 (`BATTERY_CAPACITY_KWH=9.60`, `BATTERY_AH=200`). `P02 Max Charge = 30 A (0.15C)` and `P30 Equalization = Disabled` are textbook optimal for GEL.
- [ ] **Lower Float Voltage (`P27`): `55.0V → 54.0–54.4V` (`13.50–13.60V/batt`)** and match `P13 Comeback Battery → 54.0V` to prevent sealed GEL dry-out in Thailand heat (`30–38°C`).
- [ ] **Refine Bulk Voltage (`P26`): `57.2V → 56.4–56.8V` (`14.10–14.20V/batt`)** for tropical GEL longevity.
- [ ] **Raise Low DC Cut-off (`P29`): `40.0V → 42.0V` (`10.5V/batt`)** to prevent deep sulfation during grid outages (and optionally raise `P12 SBU Utility Comeback` from `43.0V → 45.0–46.0V` to roughly double GEL cycle life).

---

## 3. 🛡️ Inverter Protection Flags (SmartESS Device Control — COMPLETED ✅)

Verified live via Modbus EEPROM diff (`Reg 4535: 0x0164 → 0x01FC`, 7 bits active):
- [x] **`P06` Overload Auto Restart** = **`Enabled`** ✅ (Bit 3)
- [x] **`P07` Over-Temperature Auto Restart** = **`Enabled`** ✅ (Bit 4)
- [x] **`P23` Overload Bypass (Transfer to Grid)** = **`Enabled`** ✅ (Bit 7)
- [x] **`P25` Record Fault Code** = **`Enabled`** ✅ (Bit 8)
- [x] **`P19 / P20 / P22`** Auto Return LCD / Backlight / Primary Interrupt Beep = **`Enabled`** ✅
- [ ] *(Optional)* Change **`P10` Output Voltage** from `220 VAC → 230 VAC` to match Thailand `235–240V` mains with a smaller transfer step.

---

## 4. 💾 Database Persistence & Unlimited Free Alerts (COMPLETED ✅)

- [x] **Supabase Free PostgreSQL (500 MB Forever, $0/mo) Connected:** Live on `aws-0-eu-central-2.pooler.supabase.com/postgres` (`persistent_across_deploys: true`, `964+` telemetry rows & `41+` audit logs retained seamlessly across Render redeploys).
- [x] **Free Unlimited Telegram Bot (`@impet14_solar_bot`) Connected:** 2-way slash commands (`/status`, `/temp`, `/today`, `/solar`, `/sbu`) + unlimited push notifications active at `$0/mo`.
- [ ] *(Optional)* Verify `LINE_CRITICAL_ONLY=true` in Render Environment if you want LINE strictly limited to emergencies while Telegram receives all routine updates.

---

## 5. 📡 Platform Keep-Alive & Optional Security

- **UptimeRobot Keep-Alive:** Verified working (`65+ external pings`, `10h 55m+` continuous uptime at `10m` interval to `/ping`). Keep interval strictly **`≤ 10 minutes`** (Render sleeps after `15m` inactivity).
- [ ] *(Optional)* **Add `cron-job.org` 10-min backup monitor** to `/ping` for dual-provider redundancy ($0/mo).
- [ ] *(Optional)* **Set `API_KEY` in Render Environment** if you want to lock `/api/trigger`, `/api/auth-test`, and `/api/discover` behind a secret key (dashboard will prompt once and remember it in browser `localStorage`).
