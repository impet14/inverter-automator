import os
import io
import csv
import json
import sqlite3
import logging
import threading
from datetime import datetime, timezone
from urllib.parse import urlparse

logger = logging.getLogger("inverter-db")

try:
    import psycopg2
    import psycopg2.extras
    HAS_PSYCOPG2 = True
except ImportError:
    HAS_PSYCOPG2 = False


class InverterDatabase:
    """
    Zero-cost hybrid persistence layer:
      - Automatically uses PostgreSQL when DATABASE_URL is configured (e.g., free Neon.tech / Supabase)
      - Defaults to local SQLite (WAL mode) with zero configuration
    Thread-safe across Flask threads and APScheduler background jobs.
    """

    def __init__(self, sqlite_path: str = None, database_url: str = None):
        self._lock = threading.Lock()
        self.database_url = (database_url if database_url is not None else os.environ.get("DATABASE_URL", "")).strip()
        self.postgres_error = None
        default_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        self._default_sqlite_path = sqlite_path or os.environ.get("SQLITE_PATH", os.path.join(default_dir, "inverter.db"))

        self.use_postgres = bool(
            self.database_url
            and (self.database_url.startswith("postgres://") or self.database_url.startswith("postgresql://"))
            and HAS_PSYCOPG2
        )

        if self.database_url and not HAS_PSYCOPG2:
            logger.warning("DATABASE_URL is set, but psycopg2 is not installed. Falling back to local SQLite.")

        if self.use_postgres:
            # Normalize legacy postgres:// scheme for psycopg2 & enforce SSL for Supabase/Cloud DBs
            if self.database_url.startswith("postgres://"):
                self.database_url = "postgresql://" + self.database_url[len("postgres://"):]
            if "sslmode=" not in self.database_url and "localhost" not in self.database_url and "127.0.0.1" not in self.database_url:
                sep = "&" if "?" in self.database_url else "?"
                self.database_url = f"{self.database_url}{sep}sslmode=require"
            self.engine = "postgresql"
            self.sqlite_path = None
            logger.info("Database engine: PostgreSQL (External Cloud DB via DATABASE_URL)")
            try:
                self._init_schema()
                return
            except Exception as e:
                self.postgres_error = str(e)
                logger.error(f"PostgreSQL connection failed ({e}); gracefully falling back to local SQLite!")
                self.use_postgres = False

        self.engine = "sqlite"
        self.sqlite_path = self._default_sqlite_path
        os.makedirs(os.path.dirname(os.path.abspath(self.sqlite_path)), exist_ok=True)
        logger.info(f"Database engine: SQLite ({self.sqlite_path})")
        self._init_schema()

    def _connect(self):
        if self.use_postgres:
            return psycopg2.connect(self.database_url, connect_timeout=10)
        conn = sqlite3.connect(self.sqlite_path, timeout=15, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _ph(self) -> str:
        return "%s" if self.use_postgres else "?"

    def _init_schema(self):
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                if self.use_postgres:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS telemetry_history (
                            ts TEXT PRIMARY KEY,
                            date TEXT NOT NULL,
                            battery_soc INTEGER,
                            battery_voltage DOUBLE PRECISION,
                            battery_charge_a DOUBLE PRECISION,
                            battery_discharge_a DOUBLE PRECISION,
                            pv_power DOUBLE PRECISION,
                            pv_voltage DOUBLE PRECISION,
                            load_power DOUBLE PRECISION,
                            load_va DOUBLE PRECISION,
                            load_percent INTEGER,
                            grid_voltage DOUBLE PRECISION,
                            grid_frequency DOUBLE PRECISION,
                            grid_online INTEGER,
                            output_voltage DOUBLE PRECISION,
                            inverter_temp_c DOUBLE PRECISION,
                            bus_voltage DOUBLE PRECISION,
                            working_state TEXT,
                            output_priority TEXT,
                            source TEXT DEFAULT 'live'
                        );
                    """)
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_telemetry_date ON telemetry_history(date);")
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS activity_logs (
                            id SERIAL PRIMARY KEY,
                            ts TEXT NOT NULL,
                            action TEXT NOT NULL,
                            trigger_type TEXT NOT NULL,
                            status TEXT NOT NULL,
                            message TEXT,
                            details_json TEXT
                        );
                    """)
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_logs(ts DESC);")
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS daily_summaries (
                            date TEXT PRIMARY KEY,
                            solar_kwh DOUBLE PRECISION DEFAULT 0.0,
                            peak_pv_w DOUBLE PRECISION DEFAULT 0.0,
                            peak_load_w DOUBLE PRECISION DEFAULT 0.0,
                            min_temp_c DOUBLE PRECISION,
                            max_temp_c DOUBLE PRECISION,
                            min_soc INTEGER,
                            max_soc INTEGER,
                            min_batt_v DOUBLE PRECISION,
                            max_batt_v DOUBLE PRECISION,
                            samples INTEGER DEFAULT 0,
                            updated_at TEXT
                        );
                    """)
                else:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS telemetry_history (
                            ts TEXT PRIMARY KEY,
                            date TEXT NOT NULL,
                            battery_soc INTEGER,
                            battery_voltage REAL,
                            battery_charge_a REAL,
                            battery_discharge_a REAL,
                            pv_power REAL,
                            pv_voltage REAL,
                            load_power REAL,
                            load_va REAL,
                            load_percent INTEGER,
                            grid_voltage REAL,
                            grid_frequency REAL,
                            grid_online INTEGER,
                            output_voltage REAL,
                            inverter_temp_c REAL,
                            bus_voltage REAL,
                            working_state TEXT,
                            output_priority TEXT,
                            source TEXT DEFAULT 'live'
                        );
                    """)
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_telemetry_date ON telemetry_history(date);")
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS activity_logs (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            ts TEXT NOT NULL,
                            action TEXT NOT NULL,
                            trigger_type TEXT NOT NULL,
                            status TEXT NOT NULL,
                            message TEXT,
                            details_json TEXT
                        );
                    """)
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_logs(ts DESC);")
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS daily_summaries (
                            date TEXT PRIMARY KEY,
                            solar_kwh REAL DEFAULT 0.0,
                            peak_pv_w REAL DEFAULT 0.0,
                            peak_load_w REAL DEFAULT 0.0,
                            min_temp_c REAL,
                            max_temp_c REAL,
                            min_soc INTEGER,
                            max_soc INTEGER,
                            min_batt_v REAL,
                            max_batt_v REAL,
                            samples INTEGER DEFAULT 0,
                            updated_at TEXT
                        );
                    """)
                conn.commit()
            finally:
                conn.close()

    def _row_to_dict(self, cursor, row):
        if row is None:
            return None
        if isinstance(row, sqlite3.Row):
            return dict(row)
        cols = [d[0] for d in cursor.description]
        return dict(zip(cols, row))

    def insert_telemetry(self, rec: dict, source: str = "live") -> bool:
        """Upserts a telemetry snapshot; live records enrich existing backfill rows with temp & bus V."""
        ts = str(rec.get("timestamp") or rec.get("ts") or "").strip()[:19]
        if len(ts) < 10:
            return False
        date_str = ts[:10]
        prio = rec.get("output_priority")
        if isinstance(prio, dict):
            prio = prio.get("name", "")
        grid_online = rec.get("grid_online")
        grid_online_int = 1 if grid_online else (0 if grid_online is False else None)

        vals = (
            ts,
            date_str,
            rec.get("battery_soc"),
            rec.get("battery_voltage"),
            rec.get("battery_charge_current"),
            rec.get("battery_discharge_current"),
            rec.get("pv_power"),
            rec.get("pv_voltage"),
            rec.get("load_power"),
            rec.get("load_apparent_power"),
            rec.get("load_percent"),
            rec.get("grid_voltage"),
            rec.get("grid_frequency"),
            grid_online_int,
            rec.get("output_voltage"),
            rec.get("inverter_temp_c"),
            rec.get("bus_voltage"),
            rec.get("working_state"),
            str(prio or ""),
            source,
        )
        p = self._ph()
        placeholders = ", ".join([p] * len(vals))

        sql = f"""
            INSERT INTO telemetry_history (
                ts, date, battery_soc, battery_voltage, battery_charge_a, battery_discharge_a,
                pv_power, pv_voltage, load_power, load_va, load_percent,
                grid_voltage, grid_frequency, grid_online, output_voltage,
                inverter_temp_c, bus_voltage, working_state, output_priority, source
            ) VALUES ({placeholders})
            ON CONFLICT (ts) DO UPDATE SET
                inverter_temp_c = COALESCE(excluded.inverter_temp_c, telemetry_history.inverter_temp_c),
                bus_voltage = COALESCE(excluded.bus_voltage, telemetry_history.bus_voltage),
                load_power = COALESCE(excluded.load_power, telemetry_history.load_power),
                pv_power = COALESCE(excluded.pv_power, telemetry_history.pv_power),
                battery_soc = COALESCE(excluded.battery_soc, telemetry_history.battery_soc),
                battery_voltage = COALESCE(excluded.battery_voltage, telemetry_history.battery_voltage),
                source = CASE WHEN excluded.source = 'live' THEN 'live' ELSE telemetry_history.source END
        """

        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute(sql, vals)
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"DB insert_telemetry error: {e}")
                return False
            finally:
                conn.close()

    def bulk_backfill_telemetry(self, records: list) -> int:
        """Inserts cloud history points without overwriting live rows that carry Reg 4557 temperature."""
        if not records:
            return 0
        p = self._ph()
        placeholders = ", ".join([p] * 20)
        sql = f"""
            INSERT INTO telemetry_history (
                ts, date, battery_soc, battery_voltage, battery_charge_a, battery_discharge_a,
                pv_power, pv_voltage, load_power, load_va, load_percent,
                grid_voltage, grid_frequency, grid_online, output_voltage,
                inverter_temp_c, bus_voltage, working_state, output_priority, source
            ) VALUES ({placeholders})
            ON CONFLICT (ts) DO NOTHING
        """
        rows = []
        for rec in records:
            ts = str(rec.get("timestamp") or rec.get("ts") or "").strip()[:19]
            if len(ts) < 10:
                continue
            grid_online = rec.get("grid_online")
            rows.append((
                ts,
                ts[:10],
                rec.get("battery_soc"),
                rec.get("battery_voltage"),
                rec.get("battery_charge_current"),
                rec.get("battery_discharge_current"),
                rec.get("pv_power"),
                rec.get("pv_voltage"),
                rec.get("load_power"),
                rec.get("load_apparent_power"),
                rec.get("load_percent"),
                rec.get("grid_voltage"),
                rec.get("grid_frequency"),
                1 if grid_online else (0 if grid_online is False else None),
                rec.get("output_voltage"),
                rec.get("inverter_temp_c"),
                rec.get("bus_voltage"),
                rec.get("working_state"),
                str(rec.get("output_priority") or ""),
                "cloud_backfill",
            ))

        if not rows:
            return 0

        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.executemany(sql, rows)
                conn.commit()
                return len(rows)
            except Exception as e:
                logger.error(f"DB bulk_backfill_telemetry error: {e}")
                return 0
            finally:
                conn.close()

    def get_telemetry_by_date(self, date_str: str) -> list:
        p = self._ph()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute(
                    f"SELECT * FROM telemetry_history WHERE date = {p} ORDER BY ts ASC",
                    (date_str,)
                )
                return [self._row_to_dict(cur, r) for r in cur.fetchall()]
            finally:
                conn.close()

    def upsert_daily_summary(self, date_str: str, solar_kwh: float = None, updated_at: str = None):
        """Recomputes daily min/max/peak aggregates from telemetry_history and persists in daily_summaries."""
        p = self._ph()
        updated_at = updated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute(
                    f"""
                    SELECT
                        COUNT(*) as samples,
                        MAX(pv_power) as peak_pv_w,
                        MAX(load_power) as peak_load_w,
                        MIN(inverter_temp_c) as min_temp_c,
                        MAX(inverter_temp_c) as max_temp_c,
                        MIN(battery_soc) as min_soc,
                        MAX(battery_soc) as max_soc,
                        MIN(battery_voltage) as min_batt_v,
                        MAX(battery_voltage) as max_batt_v
                    FROM telemetry_history
                    WHERE date = {p}
                    """,
                    (date_str,)
                )
                agg = self._row_to_dict(cur, cur.fetchone()) or {}

                # Estimate kWh from DB rows if solar_kwh not passed
                kwh_val = solar_kwh
                if kwh_val is None:
                    cur.execute(f"SELECT solar_kwh FROM daily_summaries WHERE date = {p}", (date_str,))
                    prev = cur.fetchone()
                    kwh_val = prev[0] if prev else 0.0

                placeholders = ", ".join([p] * 12)
                cur.execute(
                    f"""
                    INSERT INTO daily_summaries (
                        date, solar_kwh, peak_pv_w, peak_load_w,
                        min_temp_c, max_temp_c, min_soc, max_soc,
                        min_batt_v, max_batt_v, samples, updated_at
                    ) VALUES ({placeholders})
                    ON CONFLICT (date) DO UPDATE SET
                        solar_kwh = COALESCE(excluded.solar_kwh, daily_summaries.solar_kwh),
                        peak_pv_w = COALESCE(excluded.peak_pv_w, daily_summaries.peak_pv_w),
                        peak_load_w = COALESCE(excluded.peak_load_w, daily_summaries.peak_load_w),
                        min_temp_c = COALESCE(excluded.min_temp_c, daily_summaries.min_temp_c),
                        max_temp_c = COALESCE(excluded.max_temp_c, daily_summaries.max_temp_c),
                        min_soc = COALESCE(excluded.min_soc, daily_summaries.min_soc),
                        max_soc = COALESCE(excluded.max_soc, daily_summaries.max_soc),
                        min_batt_v = COALESCE(excluded.min_batt_v, daily_summaries.min_batt_v),
                        max_batt_v = COALESCE(excluded.max_batt_v, daily_summaries.max_batt_v),
                        samples = excluded.samples,
                        updated_at = excluded.updated_at
                    """,
                    (
                        date_str,
                        round(float(kwh_val or 0.0), 2),
                        agg.get("peak_pv_w") or 0.0,
                        agg.get("peak_load_w") or 0.0,
                        agg.get("min_temp_c"),
                        agg.get("max_temp_c"),
                        agg.get("min_soc"),
                        agg.get("max_soc"),
                        agg.get("min_batt_v"),
                        agg.get("max_batt_v"),
                        agg.get("samples") or 0,
                        updated_at,
                    )
                )
                conn.commit()
            except Exception as e:
                logger.error(f"DB upsert_daily_summary error: {e}")
            finally:
                conn.close()

    def get_daily_summaries(self, limit: int = 14) -> list:
        p = self._ph()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute(
                    f"SELECT * FROM daily_summaries WHERE samples > 0 ORDER BY date DESC LIMIT {p}",
                    (limit,)
                )
                return [self._row_to_dict(cur, r) for r in cur.fetchall()]
            finally:
                conn.close()

    def insert_activity_log(self, ts: str, action: str, trigger_type: str, status: str, message: str, raw=None):
        p = self._ph()
        try:
            details_json = json.dumps(raw, ensure_ascii=False, default=str)[:4000] if raw is not None else None
        except Exception:
            details_json = None

        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute(
                    f"""
                    INSERT INTO activity_logs (ts, action, trigger_type, status, message, details_json)
                    VALUES ({p}, {p}, {p}, {p}, {p}, {p})
                    """,
                    (ts, action, trigger_type, status, str(message)[:500], details_json)
                )
                conn.commit()
            except Exception as e:
                logger.error(f"DB insert_activity_log error: {e}")
            finally:
                conn.close()

    def get_activity_logs(self, limit: int = 100, status: str = None, action: str = None, search: str = None) -> list:
        p = self._ph()
        clauses = []
        params = []

        if status:
            clauses.append(f"status = {p}")
            params.append(status.strip().lower())
        if action:
            clauses.append(f"action = {p}")
            params.append(action.strip().lower())
        if search:
            like_op = "ILIKE" if self.use_postgres else "LIKE"
            clauses.append(f"(message {like_op} {p} OR action {like_op} {p} OR trigger_type {like_op} {p})")
            pat = f"%{search.strip()}%"
            params.extend([pat, pat, pat])

        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 500)))

        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute(
                    f"SELECT id, ts, action, trigger_type, status, message FROM activity_logs{where_sql} ORDER BY id DESC LIMIT {p}",
                    tuple(params)
                )
                rows = [self._row_to_dict(cur, r) for r in cur.fetchall()]
                # Normalize keys for dashboard compatibility
                for r in rows:
                    r["timestamp"] = r.get("ts")
                    r["trigger"] = r.get("trigger_type")
                return rows
            finally:
                conn.close()

    def get_db_stats(self) -> dict:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*), MIN(date), MAX(date) FROM telemetry_history")
                t_count, t_min, t_max = cur.fetchone()
                cur.execute("SELECT COUNT(*) FROM activity_logs")
                l_count = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM daily_summaries")
                d_count = cur.fetchone()[0]
            finally:
                conn.close()

        size_kb = None
        location = "PostgreSQL Cloud DB"
        provider = "SQLite (Local + Cloud Backfill)"
        if self.engine == "sqlite" and self.sqlite_path and os.path.exists(self.sqlite_path):
            size_kb = round(os.path.getsize(self.sqlite_path) / 1024.0, 1)
            location = os.path.basename(self.sqlite_path)
        elif self.engine == "postgresql":
            provider = "PostgreSQL Cloud"
            try:
                parsed = urlparse(self.database_url)
                host = parsed.hostname or ""
                if "supabase" in host.lower():
                    provider = "Supabase PostgreSQL (Free 500MB)"
                elif "neon.tech" in host.lower():
                    provider = "Neon Serverless PostgreSQL"
                location = f"{host}/{parsed.path.lstrip('/')}"
            except Exception:
                pass

        return {
            "engine": self.engine,
            "provider": provider,
            "persistent_across_deploys": self.use_postgres,
            "postgres_error": self.postgres_error,
            "location": location,
            "size_kb": size_kb,
            "telemetry_rows": t_count or 0,
            "activity_log_rows": l_count or 0,
            "daily_summary_rows": d_count or 0,
            "earliest_date": t_min,
            "latest_date": t_max,
        }

    def export_telemetry_csv(self, date_str: str) -> str:
        rows = self.get_telemetry_by_date(date_str)
        output = io.StringIO()
        fields = [
            "ts", "battery_soc", "battery_voltage", "battery_charge_a", "battery_discharge_a",
            "pv_power", "pv_voltage", "load_power", "load_va", "load_percent",
            "grid_voltage", "grid_frequency", "grid_online", "output_voltage",
            "inverter_temp_c", "bus_voltage", "working_state", "output_priority", "source"
        ]
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
        return output.getvalue()

    def export_logs_csv(self, limit: int = 500) -> str:
        rows = self.get_activity_logs(limit=limit)
        output = io.StringIO()
        fields = ["id", "ts", "action", "trigger_type", "status", "message"]
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
        return output.getvalue()
