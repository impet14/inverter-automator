# ⚡ Hardware & Parameter Reference — PowMr `POW-HVM6.2M-48V-N`

> Complete hardware specification, live sensor catalog, active configuration snapshot, all 31 remotely controllable fields, and full 61-register raw Modbus map captured directly from the **PowMr `POW-HVM6.2M-48V-N`** (`devcode=2477`) via the SmartESS / ShineMonitor / DessMonitor Cloud API.

---

## 1. 🏷️ Hardware Identity & Rated Specifications

| Parameter | Value | Source / Register |
|---|---|---|
| **Inverter Model** | **PowMr `POW-HVM6.2M-48V-N`** | Hardware |
| **Inverter Serial Number (`SN`)** | `Q002938999371409AD05` | Cloud API |
| **Wi-Fi Datalogger (`PN`)** | `Q0029389993714` | Eybond Wi-Fi Module |
| **Protocol Code (`DEVCODE`)** | `2477` | SmartESS / DessMonitor |
| **Modbus Slave Address (`DEVADDR`)** | `5` (RS232/RS485, 2400 baud) | Hardware Bus |
| **Plant ID (`PID`)** | `5471981` (`PLANT`) | `queryPlants` |
| **Install Date** | `2025-06-08` | `queryPlants` |
| **Main CPU Firmware Version** | `3105` (`Secondary CPU: 0`) | Reg `4518` / `4519` |
| **Battery Piece / Class** | `48V(5KW)` — **4 × 12V 200Ah VRLA GEL (`9.60 kWh` nominal, ~4.8 kWh @ 50% DoD)** | Reg `4520` / User Hardware |
| **Rated Battery Voltage** | `48.0 V` | Reg `4525` |
| **Nominal Output Active Power** | `6200 W` | Reg `4522` |
| **Nominal Output Apparent Power** | `6200 VA` | Reg `4521` |
| **Nominal AC Input Voltage / Current** | `230 V` / `26 A` | Reg `4523` / `4524` |
| **Nominal AC Output Voltage / Current** | `230 V` / `26 A` | Reg `4526` / `4528` |
| **Nominal Output Frequency** | `50.0 Hz` | Reg `4527` |

---

## 2. 📡 All Live Telemetry Sensors (Real-Time Measurements)

Every real-time sensor available from `POW-HVM6.2M-48V-N` over the Eybond Cloud API (polled every 5 minutes by `app.py` with zero EEPROM wear):

### 🔋 Battery Sensors
| Sensor | Unit | Cloud API Field ID | Modbus Reg |
|---|---|---|---|
| **Battery Capacity (SOC)** | `%` | `bt_battery_capacity` | `4507` |
| **Battery Voltage** | `V` | `bt_battery_voltage` | `4506` (`÷ 10`) |
| **Battery Charging Current** | `A` | `bt_battery_charging_current` | `4508` |
| **Battery Discharge Current** | `A` | `bt_battery_discharge_current` | `4509` |
| **Battery Status** | text | `bt_battery_status` | Derived (`4553`) |

### ☀️ Solar PV Sensors
| Sensor | Unit | Cloud API Field ID | Modbus Reg |
|---|---|---|---|
| **PV Input Power** | `W` | `pv_output_power` | `4505` |
| **PV Input Voltage** | `V` | `pv_input_voltage` | `4504` (`÷ 10`) |
| **PV Status** | text | `pv_status` | Derived |
| **Today's Solar Yield** | `kWh` | `queryDeviceEnergyDay` / `queryDeviceDataOneDay` | Cloud history integration |

### 🏠 AC Output / Home Load Sensors
| Sensor | Unit | Cloud API Field ID | Modbus Reg |
|---|---|---|---|
| **Output Active Power** | `W` | `output_power` (`queryDeviceParsEs`) | `4513` |
| **Output Apparent Power** | `VA` | `bc_output_apparent_power` | `4512` |
| **AC Output Load %** | `%` | `bc_battery_capacity` *(API misnomer for AC Load %)* | `4514` / `4515` |
| **Output Voltage** | `V` | `bc_output_voltage` | `4510` (`÷ 10`) |
| **Output Frequency** | `Hz` | `bc_output_frequency` | `4511` (`÷ 10`) |
| **Load Status** | text | `bc_load_status` | Derived (`4553`) |

### 🔌 Grid / AC Input Sensors
| Sensor | Unit | Cloud API Field ID | Modbus Reg |
|---|---|---|---|
| **AC Input (Grid) Voltage** | `V` | `gd_ac_input_voltage` | `4502` (`÷ 10`) |
| **AC Input Frequency** | `Hz` | `gd_ac_input_frequency` | `4503` (`÷ 10`) |
| **Mains Status** | text | `gd_mains_status` | Derived (`4553`) |

### 🌡️ Thermal, Internal & System State Sensors
| Sensor | Unit | Cloud API Source | Modbus Reg |
|---|---|---|---|
| **Inverter Temperature** | `°C` | `queryDeviceLastRawData` *(hidden from SmartESS/DessMonitor UI)* | **`4557`** (signed int16 LE) |
| **Internal DC Bus Voltage** | `V` | `queryDeviceLastRawData` *(hidden from SmartESS/DessMonitor UI)* | **`4517`** (uint16 LE) |
| **Working State** | text | `sy_status` (`Line Mode`, `Battery Mode`, `Fault Mode`) | `4501` (`4 = Line Mode`) |
| **Fault / Error Codes** | code | `queryDeviceWarning` (`err=264` = 0 warnings) | `4529` / `4530` |

> **Hardware Limitation Note:** Over the Eybond Wi-Fi logger (`devcode=2477`), `POW-HVM6.2M-48V-N` transmits only its single internal inverter temperature sensor (`Reg 4557`). Individual battery cell voltages (BMS), separate battery-pack temperature probes, ambient room temperature, and fan RPM are not transmitted over the cloud logger.

---

## 3. ⚙️ Active Inverter Configuration Snapshot (`2026-12-27`)

Settings read directly from the inverter's EEPROM:

### Power & Charging Priorities
| Setting | Observed Value | Register |
|---|---|---|
| **Output Source Priority** | `Solar` (`1`) — *switched automatically by Render* | `4537` |
| **Charger Source Priority** | `Solar only` (`2`) | `4536` |
| **AC Input Range** | `Appliance` (`0` = 90–280 VAC) | `4538` |
| **Target Output Voltage** | `220 V` | `4542` |
| **Target Output Frequency** | `50 Hz` | `4540` |

### Battery Voltages & Charging Limits
| Setting | Observed Value | Register |
|---|---|---|
| **Battery Type** | `User` (`2`) | `4539` |
| **Max Total Charge Current** | `30 A` | `4541` |
| **Max Utility (AC) Charge Current** | `2 A` | `4543` |
| **Bulk Charging Voltage** | `57.2 V` | `4546` |
| **Floating Charging Voltage** | `55.0 V` | `4547` |
| **Comeback Utility Mode Voltage (SBU)** | `43.0 V` | `4544` |
| **Comeback Battery Mode Voltage (SBU)** | `55.0 V` | `4545` |
| **Low Battery Cut-off Voltage** | `40.0 V` | `4548` |
| **Battery Equalization** | `Prohibited` | `4535` (bit 1) |
| **Battery Equalization Voltage** | `58.4 V` | `4549` |
| **Battery Equalized Time / Timeout / Interval** | `60 min` / `120 min` / `30 day` | `4550` / `4551` / `4552` |

### System Flags & Protections (`Register 4535` Bitmask — Hardware Verified `0x0164 → 0x01FC`!)
> **Hardware Proof (`POW-HVM6.2M-48V-N`, `devcode=2477`):** When Programs `06`, `07`, and `23` were enabled via SmartESS on `2026-12-27`, raw `Reg 4535` transitioned cleanly from **`0x0164`** (`0b0000_0001_0110_0100`, 4 bits set) to **`0x01FC`** (`0b0000_0001_1111_1100`, **7 bits set**; `XOR = 0x0098` = bits `3, 4, 7`). Eybond's `queryDeviceLastData` parser suffers from an inverted bitmask bug and falsely displays `Prohibited` — **HELIOS SCADA decodes `Reg 4535` directly from raw Modbus (`decode_reg4535_flags`)** for 100% accurate live status.

| Manual Prog | Setting | Reg 4535 Bit | Active State (`0x01FC`) |
|---|---|---|---|
| **Prog 18** | **Buzzer Alarm** | Bit 0 | `Disabled` (`bOF`) |
| — | **Power Saving Mode** | Bit 1 | `Disabled` |
| **Prog 20** | **LCD Backlight** | Bit 2 | **`Enabled` (`LON`)** ✅ |
| **Prog 06** | **Overload Auto Restart** | Bit 3 | **`Enabled` (`LtE`)** ✅ *(Updated 2026-12-27)* |
| **Prog 07** | **Over-Temperature Auto Restart** | Bit 4 | **`Enabled` (`ttE`)** ✅ *(Updated 2026-12-27)* |
| **Prog 22** | **Beeps While Primary Source Interrupt** | Bit 5 | **`Enabled` (`AON`)** ✅ |
| **Prog 19** | **Auto Return To Main LCD Screen** | Bit 6 | **`Enabled` (`ESP`)** ✅ |
| **Prog 23** | **Overload Bypass (Transfer to Grid)** | Bit 7 | **`Enabled` (`byE`)** ✅ *(Updated 2026-12-27)* |
| **Prog 25** | **Record Fault Code** | Bit 8 | **`Enabled` (`FEN`)** ✅ |
| **Prog 30** | **Battery Equalization** | Bit 9 | `Disabled` (`EdS`) |
| **Prog 36** | **Equalization Activated Immediately** | Bit 10 | `Disabled` (`AdS`) |

### Local HMI-Only Parameters & Operating Mode #4: Grid-Tie (Manual Rev 1227, Sec 5.4 / Table 5)
> The Eybond Wi-Fi logger polls only Modbus block `4501–4561`. Programs **`37, 38, 39, 41, 42`** and **`PV NTC Temperature`** are **Local HMI Only (Telemetry Unavailable via Cloud API)**:

| Manual Prog | Parameter | Local HMI Value | Factory Default | Allowed Range | Telemetry Status |
|---|---|---|---|---|---|
| **Prog 37** | **GRID-tie Operation (Mode #4)** | **`HYd` (Hybrid Feed-in)** | `OFF` (Off-Grid) | `OFF` / `HYd` | `LOCAL HMI ONLY — NO API` |
| **Prog 38** | **GRID-tie Max Feed-in Current** | **`18–22 A` (~4.1–5.1 kW)** | `10 A` | `2 A – 26.9 A` (`2A` step) | `LOCAL HMI ONLY — NO API` |
| **Prog 39** | **RGB LED Pattern Light** | `LON` (On) | `LON` (On) | `LON` / `LOF` | `LOCAL HMI ONLY — NO API` |
| **Prog 41** | **Dual Output (Smart Secondary Load)** | `L2F` (Disabled) | `L2F` (Disabled) | `L2F` / `L2O` (`2,066 W` max) | `LOCAL HMI ONLY — NO API` |
| **Prog 42** | **Dual Output Cut-off Voltage** | `44.0 V` | `44.0 V` | `40.0 V – 52.0 V` (`0.1V` step) | `LOCAL HMI ONLY — NO API` |

**Official Grid-Tie Electrical Ratings (Manual Table 5, 6.2kW Model):**
- Feed-in Grid Voltage Window: **`195 – 253 VAC`** | Frequency: **`49 – 51 Hz (±1 Hz)`**
- Max Nominal Feed-in Current: **`26.9 A`** | Power Factor: **`> 0.99`** | Peak DC/AC Efficiency: **`97%`**
- **Maintenance Requirement (Manual Sec 6, p. 30):** Factory **Anti-Dust Kit** side foam filters (secured by 2 top screws) **must be cleaned every 1 month**.

---

## 4. 🎛️ All 31 Remotely Controllable Parameters (`action=ctrlDevice`)

Discovered via `action=queryDeviceCtrlField` on `devcode=2477`. Any of these can be read with `queryDeviceCtrlValue&id=<FIELD_ID>` and written with `ctrlDevice&id=<FIELD_ID>&val=<KEY>`:

| # | Cloud Control Field ID | Setting Name | Allowed Values / Options | Local Modbus Write Reg |
|---|---|---|---|---|
| 1 | `grd_ac_input_range` | AC Input Range | `0=Appliance`, `1=UPS` | `5019` |
| 2 | `los_output_source_priority` | Output Source Priority | `0=Utility`, `1=Solar`, `2=SBU` | `5018` |
| 3 | `bat_charger_source_priority` | Charger Source Priority | `0=Solar priority`, `1=Solar and mains`, `2=Solar only` | `5017` |
| 4 | `los_output_voltage` | Output Voltage | `220=220Vac`, `230=230Vac`, `240=240Vac` | `5023` |
| 5 | `los_output_frequency` | Output Frequency | `0=50Hz`, `1=60Hz` | `5021` |
| 6 | `bat_max_total_charge_current` | Max Total Charge Current | `10A .. 120A` (12 steps) | `5022` |
| 7 | `bat_max_utility_charge_current` | Max Utility Charge Current | `2A .. 100A` (11 steps) | `5024` |
| 8 | `bat_battery_type` | Battery Type | `0=AGM`, `1=Flooded`, `2=User` | `5020` |
| 9 | `bat_sp_bulk_charging_voltage` | Bulk Charging Voltage | `12.0V .. 61.0V` (228 steps) | `5027` |
| 10 | `bat_sp_floting_charging_voltage` | Floating Charging Voltage | `12.0V .. 61.0V` (228 steps) | `5028` |
| 11 | `bat_sp_low_battery_voltage` | Low Battery Cut-off Voltage | `10.0V .. 48.0V` (143 steps) | `5029` |
| 12 | `bat_sp_utility_mode_voltage` | Comeback Utility Mode Voltage (SBU) | `10.5V .. 51.0V` (36 steps) | `5025` |
| 13 | `bat_sp_battery_mode_voltage` | Comeback Battery Mode Voltage (SBU) | `12.0V .. 58.0V` (38 steps) | `5026` |
| 14 | `bat_battery_equalization` | Battery Equalization | `0=Prohibited`, `1=Enable` | — |
| 15 | `bat_sp_battery_equalization_voltage` | Battery Equalization Voltage | `25.0V .. 61.0V` (197 steps) | `5030` |
| 16 | `bat_sp_battery_equalized_time` | Battery Equalized Time | `5min .. 900min` (180 steps) | `5031` |
| 17 | `bat_sp_battery_equalized_timeout` | Battery Equalized Timeout | `5min .. 900min` (180 steps) | `5032` |
| 18 | `bat_sp_battery_equalization_interval` | Battery Equalization Interval | `1day .. 90day` (90 steps) | `5033` |
| 19 | `bat_battery_equalization_activated_immediately` | Equalization Activated Immediately | `0=Prohibited`, `1=Enable` | — |
| 20 | `pvs_clear_all_generation` | Clear All Historical Generation | `1=Clear All Power Generation` | — |
| 21 | `cts_buzzer_alarm` | Buzzer Alarm | `0=Prohibited`, `1=Enable` | `5002` |
| 22 | `cts_beeps_while_primary_source_interupt` | Beeps on Primary Source Interrupt | `0=Prohibited`, `1=Enable` | `5007` |
| 23 | `cts_lcd_backlight` | LCD Backlight | `0=Prohibited`, `1=Enable` | `5004` |
| 24 | `cts_return_to_the_main_page` | Return to Main LCD Page | `0=Prohibited`, `1=Enable` | `5008` |
| 25 | `cts_power_saving_mode` | Power Saving Mode | `0=Prohibited`, `1=Enable` | — |
| 26 | `los_overload_auto_restart` | Overload Auto Restart | `0=Prohibited`, `1=Enable` | `5005` |
| 27 | `cts_over_temperature_auto_restart` | Over Temperature Auto Restart | `0=Prohibited`, `1=Enable` | `5006` |
| 28 | `los_transfer_to_bypass_overload` | Transfer to Bypass @ Overload | `0=Prohibited`, `1=Enable` | `5009` |
| 29 | `cts_record_fault_code` | Record Fault Code | `0=Prohibited`, `1=Enable` | `5010` |
| 30 | `sys_system_time` | System Time | `yyyy-mm-dd hh:mm:ss` | — |
| 31 | `cts_restore_defaults` | Restore Defaults | `0=Prohibited`, `1=Enable` | — |

> **EEPROM Wear Warning:** `ctrlDevice` writes directly to the inverter's non-volatile EEPROM. Only call `ctrlDevice` when changing settings (a few times per day). Reading live telemetry (`querySPDeviceLastData`, `queryDeviceParsEs`, `queryDeviceLastRawData`) reads Eybond's cloud cache and causes zero EEPROM wear.

---

## 5. 🧬 Complete Raw 61-Register Modbus Frame Map (`4501–4561`)

### Binary Packet Structure (`action=queryDeviceLastRawData`)
The Eybond Wi-Fi logger polls the PowMr inverter over RS232/Modbus RTU (Slave ID `5`, 2400 baud) in **two contiguous blocks** and uploads a **130-byte Base64-encoded binary payload**:

```text
Block 1 (94 bytes):
  [2B Big-Endian: 0x1195 = 4501] [2B Big-Endian: 0x11C1 = 4545] [45 × 2B Little-Endian uint16 values]

Block 2 (36 bytes):
  [2B Big-Endian: 0x11C2 = 4546] [2B Big-Endian: 0x11D1 = 4561] [16 × 2B Little-Endian uint16 values]
```

Implemented in `inverter_control.py` → `parse_raw_modbus_blocks()`.

### Register-by-Register Reference (`4501–4561`)

| Reg | Sample Hex | Sample Value | Decoded Meaning & Scaling |
|---|---|---|---|
| `4501` | `0x0004` | `4` | Working State (`4 = Line Mode`) |
| `4502` | `0x0968` | `2408` | AC Input Voltage (`÷ 10` → `240.8 V`) |
| `4503` | `0x01f3` | `499` | AC Input Frequency (`÷ 10` → `49.9 Hz`) |
| `4504` | `0x0000` | `0` | PV Input Voltage (`÷ 10` → `0.0 V`) |
| `4505` | `0x0000` | `0` | PV Input Power (`0 W`) |
| `4506` | `0x01d0` | `464` | Battery Voltage (`÷ 10` → `46.4 V`) |
| `4507` | `0x003e` | `62` | Battery Capacity / SOC (`62 %`) |
| `4508` | `0x0000` | `0` | Battery Charging Current (`0 A`) |
| `4509` | `0x0000` | `0` | Battery Discharge Current (`0 A`) |
| `4510` | `0x0968` | `2408` | Output Voltage (`÷ 10` → `240.8 V`) |
| `4511` | `0x01f3` | `499` | Output Frequency (`÷ 10` → `49.9 Hz`) |
| `4512` | `0x0108` | `264` | Output Apparent Power (`264 VA`) |
| `4513` | `0x007d` | `125` | Output Active Power (`125 W`) |
| `4514` | `0x0004` | `4` | AC Output Load % (`4 %`) |
| `4515` | `0x0004` | `4` | AC Output Load % (secondary) |
| `4516` | `0x0000` | `0` | Machine Type / Overload flags |
| **`4517`** | `0x01b7` | **`439`** | **⚡ Internal DC Bus Voltage (`439 V`)** |
| `4518` | `0x0c21` | `3105` | Main CPU Firmware Version (`3105`) |
| `4519` | `0x0000` | `0` | Secondary CPU Version (`0`) |
| `4520` | `0x0002` | `2` | Battery Piece (`2 = 48V(5KW)`) |
| `4521` | `0x1838` | `6200` | Nominal Output Apparent Power (`6200 VA`) |
| `4522` | `0x1838` | `6200` | Nominal Output Active Power (`6200 W`) |
| `4523` | `0x00e6` | `230` | Nominal AC Voltage (`230 V`) |
| `4524` | `0x001a` | `26` | Nominal AC Current (`26 A`) |
| `4525` | `0x01e0` | `480` | Rated Battery Voltage (`÷ 10` → `48.0 V`) |
| `4526` | `0x00e6` | `230` | Nominal Output Voltage (`230 V`) |
| `4527` | `0x01f4` | `500` | Nominal Output Frequency (`÷ 10` → `50.0 Hz`) |
| `4528` | `0x001a` | `26` | Nominal Output Current (`26 A`) |
| `4529` | `0x0000` | `0` | Warning / Fault Code (High) |
| `4530` | `0x0000` | `0` | Error / Fault Code (`0 = No Fault`) |
| `4531–4534` | `0x23f9..0x0002` | `9209, 230, 5243, 2` | Internal firmware/calibration metadata |
| `4535` | `0x0164` | `356` | Settings Bitmask (`0b101100100` — 4 bits set: `LCD Backlight`, `Beeps on Interrupt`, `Return to Main LCD`, `Record Fault Code`) |
| `4536` | `0x0002` | `2` | Charger Source Priority (`2 = Solar only`) |
| `4537` | `0x0001` | `1` | Output Source Priority (`1 = Solar`) |
| `4538` | `0x0000` | `0` | AC Input Range (`0 = Appliance`) |
| `4539` | `0x0002` | `2` | Battery Type (`2 = User`) |
| `4540` | `0x0000` | `0` | Target Output Frequency (`0 = 50 Hz`) |
| `4541` | `0x001e` | `30` | Max Total Charge Current (`30 A`) |
| `4542` | `0x00dc` | `220` | Target Output Voltage (`220 V`) |
| `4543` | `0x0002` | `2` | Max Utility Charge Current (`2 A`) |
| `4544` | `0x01ae` | `430` | Comeback Utility Mode Voltage (`÷ 10` → `43.0 V`) |
| `4545` | `0x0226` | `550` | Comeback Battery Mode Voltage (`÷ 10` → `55.0 V`) |
| `4546` | `0x023c` | `572` | Bulk Charging Voltage (`÷ 10` → `57.2 V`) |
| `4547` | `0x0226` | `550` | Floating Charging Voltage (`÷ 10` → `55.0 V`) |
| `4548` | `0x0190` | `400` | Low Battery Cut-off Voltage (`÷ 10` → `40.0 V`) |
| `4549` | `0x0248` | `584` | Battery Equalization Voltage (`÷ 10` → `58.4 V`) |
| `4550` | `0x003c` | `60` | Battery Equalized Time (`60 min`) |
| `4551` | `0x0078` | `120` | Battery Equalized Timeout (`120 min`) |
| `4552` | `0x001e` | `30` | Battery Equalization Interval (`30 day`) |
| `4553` | `0x0561` | `1377` | Operational Binary Status Flags (`0x100` Batt / `0x200` AC / `0x4000` Load) |
| `4554` | `0x0000` | `0` | Secondary Status Flags / Daily Energy Counter |
| `4555` | `0x000a` | `10` | Charger / Internal State Code |
| `4556` | `0x0000` | `0` | Reserved / Extended Counter |
| **`4557`** | `0x0020` | **`32`** | **🌡️ Inverter Temperature Sensor (`32 °C`, signed int16)** |
| `4558` | `0x063b` | `1595` | Cumulative Energy / Auxiliary Telemetry Register |
| `4559–4561` | `0x0001..0x0001` | `1, 10, 1` | Extended Firmware Status Flags |
