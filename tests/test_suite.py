import base64
import os
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

# Ensure project root is importable
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from database import InverterDatabase
import inverter_control


class TestInverterDatabase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_inverter.db")
        self.db = InverterDatabase(sqlite_path=self.db_path, database_url="")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_telemetry_upsert_preserves_live_temp(self):
        ts = "2026-12-27 12:30:00"
        # 1. Backfill row from Eybond Cloud (no temperature)
        inserted = self.db.bulk_backfill_telemetry([
            {
                "timestamp": ts,
                "battery_soc": 95,
                "battery_voltage": 54.8,
                "pv_power": 3800.0,
                "load_power": 420.0,
                "grid_voltage": 240.2,
                "grid_online": True,
                "working_state": "Line Mode",
                "output_priority": "SOLAR",
            }
        ])
        self.assertEqual(inserted, 1)

        # 2. Live poll enriches same timestamp with Reg 4557 temp & Reg 4517 bus V
        ok = self.db.insert_telemetry(
            {
                "timestamp": ts,
                "battery_soc": 96,
                "battery_voltage": 54.9,
                "pv_power": 3920.0,
                "load_power": 450.0,
                "grid_voltage": 240.5,
                "grid_online": True,
                "inverter_temp_c": 88.0,
                "bus_voltage": 439.0,
                "working_state": "Line Mode",
                "output_priority": {"name": "SOLAR"},
            },
            source="live",
        )
        self.assertTrue(ok)

        # 3. Subsequent cloud backfill must NOT overwrite live temperature
        self.db.bulk_backfill_telemetry([
            {
                "timestamp": ts,
                "battery_soc": 95,
                "pv_power": 3800.0,
                "inverter_temp_c": None,
            }
        ])

        rows = self.db.get_telemetry_by_date("2026-12-27")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["inverter_temp_c"], 88.0)
        self.assertEqual(rows[0]["bus_voltage"], 439.0)
        self.assertEqual(rows[0]["source"], "live")

    def test_daily_summary_and_csv_export(self):
        self.db.insert_telemetry(
            {
                "timestamp": "2026-12-27 06:00:00",
                "battery_soc": 46,
                "battery_voltage": 44.8,
                "pv_power": 120.0,
                "load_power": 180.0,
                "inverter_temp_c": 27.0,
            }
        )
        self.db.insert_telemetry(
            {
                "timestamp": "2026-12-27 12:30:00",
                "battery_soc": 100,
                "battery_voltage": 55.0,
                "pv_power": 3924.0,
                "load_power": 510.0,
                "inverter_temp_c": 89.0,
            }
        )
        self.db.upsert_daily_summary("2026-12-27", solar_kwh=15.66)

        sums = self.db.get_daily_summaries(limit=5)
        self.assertEqual(len(sums), 1)
        self.assertAlmostEqual(sums[0]["solar_kwh"], 15.66)
        self.assertEqual(sums[0]["peak_pv_w"], 3924.0)
        self.assertEqual(sums[0]["min_temp_c"], 27.0)
        self.assertEqual(sums[0]["max_temp_c"], 89.0)
        self.assertEqual(sums[0]["min_soc"], 46)
        self.assertEqual(sums[0]["max_soc"], 100)

        csv_txt = self.db.export_telemetry_csv("2026-12-27")
        self.assertIn("inverter_temp_c", csv_txt)
        self.assertIn("89.0", csv_txt)

        # Empty 0-sample future date should NOT pollute get_daily_summaries()
        self.db.upsert_daily_summary("2026-12-30", solar_kwh=0.0)
        sums_filtered = self.db.get_daily_summaries(limit=10)
        dates = [s["date"] for s in sums_filtered]
        self.assertIn("2026-12-27", dates)
        self.assertNotIn("2026-12-30", dates)

    def test_activity_logs_filtering_and_stats(self):
        self.db.insert_activity_log("2026-12-27 04:00:00", "set-solar", "scheduled", "success", "Switched to SOLAR")
        self.db.insert_activity_log("2026-12-27 12:30:00", "temp-alert", "monitor", "failure", "[CRITICAL] Temp 89°C")
        self.db.insert_activity_log("2026-12-27 18:30:00", "set-sbu", "scheduled", "success", "Switched to SBU")

        all_logs = self.db.get_activity_logs(limit=10)
        self.assertEqual(len(all_logs), 3)

        failures = self.db.get_activity_logs(status="failure")
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["action"], "temp-alert")

        searched = self.db.get_activity_logs(search="SBU")
        self.assertEqual(len(searched), 1)
        self.assertEqual(searched[0]["action"], "set-sbu")

        stats = self.db.get_db_stats()
        self.assertEqual(stats["engine"], "sqlite")
        self.assertEqual(stats["activity_log_rows"], 3)

        csv_logs = self.db.export_logs_csv()
        self.assertIn("temp-alert", csv_logs)


class TestInverterControlLogic(unittest.TestCase):
    def test_sha1_signature_deterministic(self):
        sig1 = inverter_control._sha1_hex("1700000000000mysecret&action=test")
        sig2 = inverter_control._sha1_hex("1700000000000mysecret&action=test")
        self.assertEqual(len(sig1), 40)
        self.assertEqual(sig1, sig2)

    def test_modbus_decoder_extracts_temp_and_bus_v(self):
        # Build synthetic Eybond raw frame: [uint16 BE start=4501][uint16 BE end=4561] + 61 LE uint16 regs
        regs = [0] * 61
        regs[4517 - 4501] = 439  # DC Bus Voltage = 439 V
        regs[4557 - 4501] = 89   # Inverter Temperature = 89 °C
        payload = struct.pack(">HH", 4501, 4561) + struct.pack("<" + "H" * 61, *regs)
        b64 = base64.b64encode(payload).decode("ascii")

        decoded = inverter_control.parse_raw_modbus_blocks(b64)
        self.assertEqual(decoded[4517], 439)
        self.assertEqual(decoded[4557], 89)

    def test_billing_cron_expressions(self):
        with patch.dict(os.environ, {"BILLING_SKIP_DAYS": "24,25,26"}):
            self.assertEqual(inverter_control.get_billing_days_cron_expr(), "24,25,26")
            normal = inverter_control.get_normal_days_cron_expr()
            self.assertNotIn(",24,", f",{normal},")
            self.assertNotIn(",25,", f",{normal},")
            self.assertNotIn(",26,", f",{normal},")
            self.assertIn("1,", normal)

    def test_priority_mode_parser(self):
        self.assertEqual(inverter_control.parse_priority_mode({"dat": {"val": "1"}})["name"], "SOLAR")
        self.assertEqual(inverter_control.parse_priority_mode({"dat": {"val": "2"}})["name"], "SBU")
        self.assertEqual(inverter_control.parse_priority_mode({"dat": {"val": "0"}})["name"], "UTILITY")

    def test_reg4535_bitmask_decoder_and_manual_catalog(self):
        # Baseline 0x0164 (4 flags enabled)
        f_old = inverter_control.decode_reg4535_flags(0x0164)
        self.assertTrue(f_old["lcd_backlight"])
        self.assertTrue(f_old["record_fault_code"])
        self.assertFalse(f_old["overload_auto_restart"])
        self.assertFalse(f_old["over_temp_auto_restart"])
        self.assertFalse(f_old["overload_bypass"])

        # Revised 0x01FC (7 flags enabled — Programs 06, 07, 23 turned ON)
        f_new = inverter_control.decode_reg4535_flags(0x01FC)
        self.assertTrue(f_new["overload_auto_restart"])
        self.assertTrue(f_new["over_temp_auto_restart"])
        self.assertTrue(f_new["overload_bypass"])
        self.assertFalse(f_new["buzzer_alarm"])

        # Official Manual 32-Program Catalog including Grid-Tie 37 & 38
        catalog = inverter_control.build_lcd_program_catalog({4535: 0x01FC, 4537: 2, 4541: 30, 4542: 220})
        self.assertGreaterEqual(len(catalog), 32)
        p37 = next(p for p in catalog if p["program"] == "37")
        p38 = next(p for p in catalog if p["program"] == "38")
        p06 = next(p for p in catalog if p["program"] == "06")
        self.assertEqual(p37["telemetry_status"], "local_hmi_only")
        self.assertEqual(p38["telemetry_status"], "local_hmi_only")
        self.assertEqual(p06["telemetry_status"], "modbus_decoded")
        self.assertIn("Enabled", p06["value"])
        self.assertEqual(len(inverter_control.OFFICIAL_FAULT_CODES), 16)
        self.assertEqual(len(inverter_control.OFFICIAL_WARNING_CODES), 8)

    @patch("inverter_control.call_raw_action")
    def test_fetch_day_history_integrates_kwh(self, mock_raw):
        mock_raw.return_value = {
            "success": True,
            "data": {
                "title": [
                    {"title": "Timestamp"},
                    {"title": "PV Input Power"},
                    {"title": "Output Active Power"},
                    {"title": "Battery Capacity"},
                    {"title": "Battery Voltage"},
                    {"title": "AC Input Voltage"},
                    {"title": "Working State"},
                ],
                "row": [
                    {"field": ["2026-12-27 10:00:00", "2000", "300", "80", "52.0", "238.5", "Line Mode"]},
                    {"field": ["2026-12-27 11:00:00", "4000", "400", "95", "54.5", "240.0", "Line Mode"]},
                ],
            },
        }
        hist = inverter_control.fetch_day_history("2026-12-27", tz_name="Asia/Bangkok")
        self.assertTrue(hist["success"])
        self.assertEqual(hist["count"], 2)
        # Trapezoidal integration: avg(2000, 4000) W * 1.0 h = 3.00 kWh
        self.assertAlmostEqual(hist["solar_kwh"], 3.0, places=2)
        self.assertEqual(hist["records"][1]["battery_soc"], 95)
        self.assertTrue(hist["records"][1]["grid_online"])


class TestFlaskAppAndGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        os.environ["SQLITE_PATH"] = os.path.join(cls.tmpdir.name, "app_test.db")
        os.environ["TEMP_WARNING_C"] = "75"
        os.environ["TEMP_CRITICAL_C"] = "85"
        os.environ["DATABASE_URL"] = ""

        # Prevent background scheduler/startup thread from calling live network during unit tests
        import app as app_module
        cls.app_mod = app_module
        cls.app_mod.db = InverterDatabase(sqlite_path=os.environ["SQLITE_PATH"], database_url="")
        cls.app_mod._started_pid = os.getpid()
        cls.app_mod.is_scheduler_thread_alive = lambda: True
        cls.client = cls.app_mod.app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    def test_dashboard_and_static_routes(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("HELIOS", html)
        self.assertIn("cockpit-grid", html)
        self.assertIn("topoBusSvg", html)
        self.assertIn("hero-hologram-house.webp", html)
        self.assertIn("battCylLiquid", html)
        self.assertIn("chartSparkSolar", html)
        self.assertIn("dashboard.css", html)
        self.assertIn("dashboard.js", html)

        for img in (
            "hero-hologram-house.webp",
            "hw-inverter.webp",
            "hw-solar.webp",
            "hw-battery.webp",
            "hw-grid.webp",
            "hw-home.webp",
        ):
            with self.client.get(f"/static/img/{img}") as ri:
                self.assertEqual(ri.status_code, 200, f"Missing static asset {img}")

    def test_open_meteo_weather_and_fallback(self):
        # Reset weather cache
        self.app_mod._weather_cache.update({"ts": 0.0, "data": None})

        class FakeResp:
            ok = True

            def json(self):
                return {
                    "current": {
                        "temperature_2m": 31.4,
                        "relative_humidity_2m": 62,
                        "weather_code": 1,
                        "wind_speed_10m": 8.2,
                        "shortwave_radiation": 785.6,
                    }
                }

        with patch("app.requests.get", return_value=FakeResp()):
            w = self.app_mod.fetch_local_weather(force=True)
            self.assertTrue(w["success"])
            self.assertEqual(w["temp_c"], 31.4)
            self.assertEqual(w["humidity_pct"], 62)
            self.assertEqual(w["irradiance_wm2"], 786)
            self.assertEqual(w["icon_type"], "sun")

        # Offline fallback with empty cache
        self.app_mod._weather_cache.update({"ts": 0.0, "data": None})
        with patch("app.requests.get", side_effect=RuntimeError("offline")):
            w_fail = self.app_mod.fetch_local_weather(force=True)
            self.assertFalse(w_fail["success"])
            self.assertIn("location", w_fail)

    def test_economics_notifications_and_telegram_router(self):
        # Populate representative live telemetry for engineering KPI calculations
        self.app_mod.latest_telemetry = {
            "success": True,
            "pv_power": 3600.0,
            "pv_voltage": 225.0,
            "load_power": 158.0,
            "load_apparent_power": 259.0,
            "output_voltage": 235.5,
            "grid_voltage": 235.5,
            "grid_frequency": 50.0,
            "grid_online": True,
            "battery_soc": 56,
            "battery_voltage": 46.8,
            "battery_charge_current": 0.0,
            "battery_discharge_current": 0.0,
            "working_state": "Line Mode",
        }
        self.app_mod.latest_daily_energy = {"date": "2026-12-29", "kwh": 27.5}
        self.app_mod.temp_stats.update({"current_c": 29, "min_today_c": 24, "max_today_c": 82, "bus_voltage": 439.0})

        fake_weather = {
            "success": True,
            "location": "Bangkok, TH",
            "temp_c": 30.5,
            "humidity_pct": 64,
            "wind_kmh": 7.0,
            "irradiance_wm2": 620,
            "condition": "Clear",
            "icon_type": "sun",
        }
        with patch("app.fetch_local_weather", return_value=fake_weather):
            r_st = self.client.get("/api/status")
        st = r_st.get_json()
        self.assertIn("economics", st)
        self.assertIn("engineering", st)
        self.assertIn("notifications", st)
        self.assertIn("weather", st)
        self.assertEqual(st["weather"]["irradiance_wm2"], 620)
        self.assertIn("est_savings_thb", st["economics"])
        self.assertIn("inverter_rgb_mode", st["economics"])

        eng = st["engineering"]
        self.assertIn("system_scores", eng)
        self.assertGreaterEqual(eng["system_scores"]["optimization_score"], 50)
        self.assertGreaterEqual(eng["system_scores"]["self_sufficiency_pct"], 0)
        self.assertAlmostEqual(eng["power_quality"]["power_factor"], 0.61, places=2)
        self.assertEqual(eng["power_quality"]["load_reactive_var"], 205.0)
        self.assertAlmostEqual(eng["battery_engineering"]["voltage_per_12v_block"], 11.70, places=2)
        self.assertAlmostEqual(eng["battery_engineering"]["voltage_per_2v_cell"], 1.950, places=3)
        self.assertEqual(eng["battery_engineering"]["dod_pct"], 44)
        self.assertAlmostEqual(eng["pv_performance"]["specific_yield_kwh_kwp"], 5.0, places=1)
        self.assertEqual(eng["thermal_maintenance"]["headroom_to_err02_c"], 66.0)
        self.assertEqual(eng["asset_metadata"]["plant_id"], "5471981")

        # Verify every DOM ID referenced in dashboard.js exists in templates/index.html
        import re
        with open(os.path.join(PROJECT_ROOT, "templates", "index.html"), encoding="utf-8") as fh:
            html_src = fh.read()
        with open(os.path.join(PROJECT_ROOT, "static", "js", "dashboard.js"), encoding="utf-8") as fj:
            js_src = fj.read()
        html_ids = set(re.findall(r'id="([^"]+)"', html_src))
        js_ids = set(re.findall(r"(?:\$|setText|setHeroUnit|setHudRing)\(['\"]([a-zA-Z0-9_-]+)['\"]", js_src))
        missing = sorted(js_ids - html_ids)
        self.assertEqual(missing, [], f"DOM IDs referenced in JS but missing in HTML: {missing}")

        # Test LINE_CRITICAL_ONLY quota saver + Telegram unlimited routing
        with patch.dict(os.environ, {
            "TELEGRAM_BOT_TOKEN": "123:TEST",
            "TELEGRAM_CHAT_ID": "99999",
            "LINE_CHANNEL_ACCESS_TOKEN": "line_tok",
            "LINE_USER_ID": "U1234",
            "LINE_CRITICAL_ONLY": "true",
        }), patch("inverter_control.send_telegram_message", return_value=True) as mock_tg, \
             patch("inverter_control.send_line_message", return_value=True) as mock_ln:
            res_info = inverter_control.send_notification("Routine switch", severity="info")
            self.assertTrue(res_info["telegram"])
            self.assertEqual(res_info["line"], "skipped_quota_saver")
            self.assertEqual(mock_tg.call_count, 1)
            self.assertEqual(mock_ln.call_count, 0)

            res_crit = inverter_control.send_notification("89C OVERHEAT", severity="critical")
            self.assertTrue(res_crit["telegram"])
            self.assertTrue(res_crit["line"])
            self.assertEqual(mock_ln.call_count, 1)

        # Test Telegram Webhook rejects unauthorized chat IDs
        with patch.dict(os.environ, {"TELEGRAM_CHAT_ID": "99999"}), \
             patch("inverter_control.send_telegram_message") as mock_tg:
            r_unauth = self.client.post("/api/telegram/webhook", json={"message": {"chat": {"id": 11111}, "text": "/status"}})
            self.assertEqual(r_unauth.status_code, 200)
            self.assertTrue(r_unauth.get_json().get("ignored"))
            self.assertEqual(mock_tg.call_count, 0)

            r_auth = self.client.post("/api/telegram/webhook", json={"message": {"chat": {"id": 99999}, "text": "/temp"}})
            self.assertEqual(r_auth.status_code, 200)
            self.assertEqual(mock_tg.call_count, 1)

    def test_ping_and_health_separation(self):
        before = self.app_mod.external_ping_counter
        r_int = self.client.get("/health", headers={"User-Agent": "Render/1.0"})
        self.assertEqual(r_int.status_code, 200)
        self.assertEqual(self.app_mod.external_ping_counter, before)

        r_ext = self.client.get("/ping", headers={"User-Agent": "UptimeRobot/2.0"})
        self.assertEqual(r_ext.status_code, 200)
        data = r_ext.get_json()
        self.assertEqual(data["external_pings_received"], before + 1)
        self.assertEqual(data["last_external_source"], "UptimeRobot")

    def test_api_status_and_exports(self):
        self.app_mod.db.insert_telemetry(
            {
                "timestamp": "2026-12-27 12:00:00",
                "battery_soc": 100,
                "battery_voltage": 55.0,
                "pv_power": 3500.0,
                "load_power": 250.0,
                "inverter_temp_c": 82.0,
            }
        )
        self.app_mod.db.upsert_daily_summary("2026-12-27", solar_kwh=12.5)

        with patch("app.fetch_local_weather", return_value={"success": False, "location": "Bangkok, TH"}):
            r_st = self.client.get("/api/status")
        self.assertEqual(r_st.status_code, 200)
        st = r_st.get_json()
        self.assertEqual(st["model"], "PowMr POW-HVM6.2M-48V-N")
        self.assertEqual(st["temperature"]["warning_threshold_c"], 75.0)
        self.assertEqual(st["temperature"]["critical_threshold_c"], 85.0)
        self.assertEqual(st["database"]["engine"], "sqlite")

        r_hist = self.client.get("/api/history?date=2026-12-27")
        self.assertEqual(r_hist.status_code, 200)
        hd = r_hist.get_json()
        self.assertTrue(hd["success"])
        self.assertGreaterEqual(hd["count"], 1)

        r_csv = self.client.get("/api/export/csv?type=telemetry&date=2026-12-27")
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("text/csv", r_csv.content_type)
        self.assertIn("inverter_temp_c", r_csv.get_data(as_text=True))

        r_logs_csv = self.client.get("/api/export/csv?type=logs")
        self.assertEqual(r_logs_csv.status_code, 200)
        self.assertIn("action,trigger_type,status", r_logs_csv.get_data(as_text=True))

    @patch("inverter_control.send_notification")
    def test_two_tier_thermal_alert_escalation_and_cooldown(self, mock_notify):
        # Reset temp state
        self.app_mod.temp_stats.update({
            "alert_level": "normal",
            "overheat_active": False,
            "last_overheat_alert_ts": 0.0,
            "max_today_c": 89.0,
        })

        # 1. Normal (60°C) -> no alert
        self.app_mod._evaluate_temp_alert({"inverter_temp_c": 60.0})
        self.assertEqual(mock_notify.call_count, 0)

        # 2. Tier-1 Warning (78°C) -> sends warning alert
        self.app_mod._evaluate_temp_alert({"inverter_temp_c": 78.0, "pv_power": 3000, "load_power": 200})
        self.assertEqual(mock_notify.call_count, 1)
        self.assertIn("High Inverter Temperature", mock_notify.call_args[0][0])
        self.assertEqual(mock_notify.call_args[1]["severity"], "warning")
        self.assertEqual(self.app_mod.temp_stats["alert_level"], "warning")

        # 3. Escalation to Tier-2 Critical (88°C) -> immediately sends CRITICAL alert even inside cooldown!
        self.app_mod._evaluate_temp_alert({"inverter_temp_c": 88.0, "pv_power": 3900, "load_power": 200})
        self.assertEqual(mock_notify.call_count, 2)
        self.assertIn("CRITICAL Inverter Overheat", mock_notify.call_args[0][0])
        self.assertEqual(mock_notify.call_args[1]["severity"], "critical")
        self.assertEqual(self.app_mod.temp_stats["alert_level"], "critical")

        # 4. Cool-down recovery (65°C <= 68°C) -> sends normal recovery alert
        self.app_mod._evaluate_temp_alert({"inverter_temp_c": 65.0})
        self.assertEqual(mock_notify.call_count, 3)
        self.assertIn("Temperature Normal", mock_notify.call_args[0][0])
        self.assertEqual(mock_notify.call_args[1]["severity"], "info")
        self.assertFalse(self.app_mod.temp_stats["overheat_active"])

    @patch("inverter_control.call_api")
    @patch("inverter_control.send_notification")
    def test_battery_guard_debounce_and_grid_outage(self, mock_notify, mock_call_api):
        mock_call_api.return_value = {"success": True, "action": "set-solar"}
        self.app_mod.guard_state.update({
            "low_battery_streak": 0,
            "last_battery_switch_ts": 0.0,
            "last_grid_online": True,
            "grid_outage_since": None,
            "last_fault_mode_alerted": False,
        })

        low_tel = {
            "battery_soc": 22,
            "battery_voltage": 43.8,
            "output_priority": {"name": "SBU"},
            "working_state": "Battery Mode",
            "grid_online": False,
            "grid_voltage": 0.0,
            "load_power": 300,
        }

        # 1st reading: triggers Grid Outage alert, battery streak = 1/2 (no switch yet)
        self.app_mod._evaluate_safety_guards(low_tel, {"success": True, "warnings": []})
        self.assertEqual(self.app_mod.guard_state["low_battery_streak"], 1)
        self.assertEqual(mock_call_api.call_count, 0)
        self.assertEqual(mock_notify.call_count, 1)
        self.assertIn("Grid Outage", mock_notify.call_args[0][0])
        self.assertEqual(mock_notify.call_args[1]["severity"], "critical")

        # 2nd consecutive low battery reading: triggers Smart Battery Guard switch to set-solar!
        low_tel_restored = dict(low_tel, grid_online=True, grid_voltage=238.0, grid_frequency=50.0)
        self.app_mod._evaluate_safety_guards(low_tel_restored, {"success": True, "warnings": []})
        self.assertEqual(mock_call_api.call_count, 1)
        self.assertEqual(mock_call_api.call_args[0][0], "set-solar")
        self.assertEqual(self.app_mod.guard_state["low_battery_streak"], 0)
        # Also fired Grid Restored alert
        self.assertIn("Grid Power Restored", mock_notify.call_args[0][0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
