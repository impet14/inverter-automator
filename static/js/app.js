/* =========================================================================
   HELIOS V5 — "Calm Precision" Application Controller
   Native ES Modules · Zero Build Step · EN / ไทย · Honest Telemetry
   ========================================================================= */

import {
  applyStaticI18n,
  buildGreeting,
  buildNarrativeSegments,
  translateWorkingState,
  translatePriority,
  translateDeduction,
} from './i18n.js';
import { FlowScene } from './flow.js';
import { renderThermoGauge, renderScheduleClock, renderCalendarHeatmap } from './gauges.js';
import { renderKpiSparklines, renderStoryChart, renderEnergyCharts } from './charts.js';

const BOOT = window.APP_BOOT || { timezone: 'Asia/Bangkok', todayDate: '', apiKeyRequired: false };
const VIEWS = new Set(['live', 'energy', 'device', 'automation', 'activity']);

const state = {
  view: 'live',
  lang: localStorage.getItem('helios_lang') || 'en',
  theme: document.documentElement.getAttribute('data-theme') || localStorage.getItem('helios_theme') || 'dark',
  apiKey: localStorage.getItem('helios_api_key') || '',
  todayDate: BOOT.todayDate || new Date().toISOString().slice(0, 10),
  historyDate: BOOT.todayDate || new Date().toISOString().slice(0, 10),
  todayHistory: null,
  historyData: null,
  calMonth: (BOOT.todayDate || new Date().toISOString().slice(0, 10)).slice(0, 7),
  calData: null,
  status: null,
  hardware: null,
  controls: null,
  logs: null,
  lastSyncMs: 0,
  pendingConfirmAction: null,
  openDetailKey: null,
};

const flowScene = new FlowScene();
const tweenState = new Map();
const $ = (id) => document.getElementById(id);

/* =========================================================================
   DOM & FORMATTING HELPERS
   ========================================================================= */
function fmt(v, digits = 0, fallback = '—') {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return fallback;
  return Number(v).toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function setText(id, val) {
  const el = $(id);
  if (el) el.textContent = val;
}

function elText(tag, cls, txt) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt !== undefined && txt !== null) e.textContent = String(txt);
  return e;
}

function tweenNumber(id, target, digits = 2) {
  const el = $(id);
  if (!el) return;
  if (target === null || target === undefined || Number.isNaN(Number(target))) {
    el.textContent = '—';
    tweenState.delete(id);
    return;
  }
  const to = Number(target);
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const prev = tweenState.get(id);
  tweenState.set(id, to);

  if (reduced || prev === undefined || Math.abs(to - prev) < 0.005) {
    el.textContent = fmt(to, digits);
    return;
  }
  const start = performance.now();
  const dur = 360;
  const step = (now) => {
    const p = Math.min(1, (now - start) / dur);
    const eased = 1 - Math.pow(1 - p, 3);
    const cur = prev + (to - prev) * eased;
    el.textContent = fmt(cur, digits);
    if (p < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function addDays(dateStr, delta) {
  const d = new Date(`${dateStr}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + delta);
  return d.toISOString().slice(0, 10);
}

function shiftMonth(ym, delta) {
  const m = String(ym || '').match(/^(\d{4})-(\d{2})$/);
  if (!m) return ym;
  const d = new Date(Date.UTC(parseInt(m[1], 10), parseInt(m[2], 10) - 1 + delta, 15));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
}

function toast(msg, type = 'info') {
  const host = $('toasts');
  if (!host) return;
  const item = elText('div', `toast toast-${type}`, msg);
  host.appendChild(item);
  setTimeout(() => {
    item.style.opacity = '0';
    item.style.transition = 'opacity 0.25s ease';
    setTimeout(() => item.remove(), 260);
  }, 4200);
}

/* =========================================================================
   NETWORK CLIENT
   ========================================================================= */
function authHeaders() {
  const h = { Accept: 'application/json' };
  if (state.apiKey) h['X-API-Key'] = state.apiKey;
  return h;
}

async function apiGet(url) {
  const r = await fetch(url, { headers: authHeaders() });
  const data = await r.json().catch(() => ({ success: false, error: `HTTP ${r.status}` }));
  if (!r.ok && !data.error) data.error = `HTTP ${r.status}`;
  return data;
}

async function apiPost(url, body = {}) {
  const r = await fetch(url, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({ success: false, error: `HTTP ${r.status}` }));
  if (!r.ok && !data.error) data.error = `HTTP ${r.status}`;
  return data;
}

let clientWxCache = { ts: 0, data: null };
async function enrichWeatherFromBrowser(w) {
  if (w && w.success && w.irradiance_wm2 !== null && w.irradiance_wm2 !== undefined) return;
  const now = Date.now();
  if (clientWxCache.data && now - clientWxCache.ts < 900000) {
    if (state.status) {
      state.status.weather = { ...(state.status.weather || {}), ...clientWxCache.data };
      renderTopWeather(state.status.weather);
      flowScene.update(state.status, state.lang);
    }
    return;
  }
  try {
    const lat = (w && w.lat) || 13.7563;
    const lon = (w && w.lon) || 100.5018;
    const url = `https://api.open-meteo.com/v1/forecast?latitude=${encodeURIComponent(lat)}&longitude=${encodeURIComponent(lon)}&current=temperature_2m,relative_humidity_2m,weather_code,shortwave_radiation&timezone=auto`;
    const res = await fetch(url);
    if (!res.ok) return;
    const cur = ((await res.json()) || {}).current || {};
    const code = Number(cur.weather_code || 0);
    const iconType = code >= 51 ? 'rain' : code >= 2 ? 'cloud' : 'sun';
    const enriched = {
      success: true,
      temp_c: cur.temperature_2m != null ? Number(cur.temperature_2m) : (w && w.temp_c),
      humidity_pct: cur.relative_humidity_2m != null ? Math.round(Number(cur.relative_humidity_2m)) : (w && w.humidity_pct),
      irradiance_wm2: cur.shortwave_radiation != null ? Math.round(Number(cur.shortwave_radiation)) : 0,
      icon_type: (w && w.success && w.icon_type) ? w.icon_type : iconType,
    };
    clientWxCache = { ts: now, data: enriched };
    if (state.status) {
      state.status.weather = { ...(state.status.weather || {}), ...enriched };
      renderTopWeather(state.status.weather);
      flowScene.update(state.status, state.lang);
    }
  } catch (_e) {
    // Graceful no-op if client offline
  }
}

/* =========================================================================
   THEME, LANGUAGE, CLOCK & ROUTER
   ========================================================================= */
function applyTheme(theme) {
  state.theme = theme === 'light' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', state.theme);
  localStorage.setItem('helios_theme', state.theme);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', state.theme === 'light' ? '#F3F4F6' : '#07090D');
  const use = $('themeIconUse');
  if (use) use.setAttribute('href', state.theme === 'dark' ? '#i-sun' : '#i-moon');

  if (state.todayHistory) renderLiveCharts();
  if (state.historyData && state.view === 'energy') renderEnergyViewCharts();
}

function applyLanguage(lang) {
  state.lang = lang === 'th' ? 'th' : 'en';
  localStorage.setItem('helios_lang', state.lang);
  document.querySelectorAll('.seg-lang button').forEach((b) => {
    b.classList.toggle('is-active', b.dataset.lang === state.lang);
  });
  applyStaticI18n(state.lang);

  if (state.status) renderAllFromStatus();
  if (state.todayHistory) renderLiveCharts();
  if (state.calData) renderCalendarSection();
  if (state.historyData) {
    renderEnergyStats(state.historyData);
    if (state.view === 'energy') renderEnergyViewCharts();
  }
  if (state.hardware) renderDeviceCatalog();
  if (state.controls) renderControlsCatalog();
  if (state.logs) renderTimeline(state.logs);
  if (state.openDetailKey) openDetailSheet(state.openDetailKey);
}

function getLocalClockParts() {
  const tz = BOOT.timezone || 'Asia/Bangkok';
  try {
    const now = new Date();
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: tz,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    }).formatToParts(now);
    const h = parseInt((parts.find((p) => p.type === 'hour') || {}).value || '0', 10);
    const m = parseInt((parts.find((p) => p.type === 'minute') || {}).value || '0', 10);
    return { hhmm: `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`, hour: h, nowMin: h * 60 + m };
  } catch (_e) {
    const now = new Date();
    return { hhmm: now.toTimeString().slice(0, 5), hour: now.getHours(), nowMin: now.getHours() * 60 + now.getMinutes() };
  }
}

function updateClockAndSyncChip() {
  const { hhmm } = getLocalClockParts();
  setText('clockTime', hhmm);

  const chip = $('syncChip');
  if (!chip) return;
  if (!state.lastSyncMs) {
    chip.setAttribute('data-state', 'idle');
    setText('syncText', state.lang === 'th' ? 'กำลังซิงก์…' : 'Syncing…');
    return;
  }
  const ageSec = Math.max(0, Math.round((Date.now() - state.lastSyncMs) / 1000));
  const alive = state.status && state.status.scheduler_thread_alive !== false;
  if (!alive) {
    chip.setAttribute('data-state', 'error');
    setText('syncText', state.lang === 'th' ? 'ตรวจสอบบริการ' : 'Check scheduler');
  } else if (ageSec > 180) {
    chip.setAttribute('data-state', 'stale');
    setText('syncText', `${Math.round(ageSec / 60)}m`);
  } else {
    chip.setAttribute('data-state', 'live');
    setText('syncText', ageSec < 12
      ? (state.lang === 'th' ? 'สดตอนนี้' : 'Live')
      : (state.lang === 'th' ? `อัปเดต ${ageSec}วิ` : `Updated ${ageSec}s ago`));
  }
}

function switchView(name, pushHash = true) {
  const target = VIEWS.has(name) ? name : 'live';
  state.view = target;

  document.querySelectorAll('.tab[data-view]').forEach((b) => {
    b.classList.toggle('is-active', b.dataset.view === target);
  });
  document.querySelectorAll('.view').forEach((v) => {
    v.classList.toggle('is-active', v.id === `view-${target}`);
  });
  flowScene.setPaused(target !== 'live');

  if (pushHash && window.location.hash !== `#${target}`) {
    history.replaceState(null, '', `#${target}`);
  }

  if (target === 'energy') {
    if (!state.historyData) loadHistory(state.historyDate, false);
    else renderEnergyViewCharts();
  } else if (target === 'device') {
    if (!state.hardware) loadHardware();
    if (!state.controls) loadControls();
  } else if (target === 'activity') {
    loadLogs();
  }
}

/* =========================================================================
   DATA LOADERS
   ========================================================================= */
async function loadStatus() {
  const data = await apiGet('/api/status');
  if (data && data.service) {
    state.status = data;
    state.lastSyncMs = Date.now();
    renderAllFromStatus();
    enrichWeatherFromBrowser(data.weather);
  }
}

async function loadTodayHistory() {
  const dt = state.todayDate;
  const data = await apiGet(`/api/history?date=${encodeURIComponent(dt)}`);
  if (data && data.success) {
    state.todayHistory = data;
    if (state.historyDate === dt) {
      state.historyData = data;
      renderEnergyStats(data);
    }
    renderLiveCharts();
    if (state.view === 'energy' && state.historyDate === dt) renderEnergyViewCharts();
  }
}

async function loadHistory(dateStr, forceRefresh = false) {
  const dt = dateStr || state.historyDate;
  state.historyDate = dt;
  if ($('historyDate')) $('historyDate').value = dt;
  if ($('btnExportCsv')) $('btnExportCsv').href = `/api/export/csv?type=telemetry&date=${encodeURIComponent(dt)}`;

  const data = await apiGet(`/api/history?date=${encodeURIComponent(dt)}&refresh=${forceRefresh ? 'true' : 'false'}`);
  if (data && data.success) {
    state.historyData = data;
    if (dt === state.todayDate) {
      state.todayHistory = data;
      renderLiveCharts();
    }
    renderEnergyStats(data);
    if (state.view === 'energy') renderEnergyViewCharts();
    if (forceRefresh) {
      const kwh = (data.backfill && data.backfill.solar_kwh) ?? (data.day_summary && data.day_summary.solar_kwh) ?? 0;
      toast(
        state.lang === 'th'
          ? `ซิงก์แล้ว ${data.count || 0} ตัวอย่าง (${fmt(kwh, 2)} kWh)`
          : `Synced ${data.count || 0} samples for ${dt} (${fmt(kwh, 2)} kWh)`,
        'success'
      );
    }
  }
}

async function loadCalendar(ym) {
  const target = ym || state.calMonth;
  state.calMonth = target;
  const data = await apiGet(`/api/energy/calendar?month=${encodeURIComponent(target)}`);
  if (data && data.success) {
    state.calData = data;
    renderCalendarSection();
  }
}

async function loadHardware() {
  const data = await apiGet('/api/hardware');
  if (data && (data.lcd_programs || data.success)) {
    state.hardware = data;
    renderDeviceCatalog();
  }
}

async function loadControls() {
  const data = await apiGet('/api/controls');
  if (data && data.fields) {
    state.controls = data;
    renderControlsCatalog();
  }
}

async function loadLogs() {
  const params = new URLSearchParams({ limit: '150' });
  const st = $('logStatus') ? $('logStatus').value : '';
  const ac = $('logAction') ? $('logAction').value : '';
  const q = $('logSearch') ? $('logSearch').value.trim() : '';
  if (st) params.set('status', st);
  if (ac) params.set('action', ac);
  if (q) params.set('q', q);

  const data = await apiGet(`/api/logs?${params.toString()}`);
  if (data && data.logs) {
    state.logs = data;
    renderTimeline(data);
  }
}

/* =========================================================================
   RENDER: LIVE VIEW (HERO, FLOW, KPIS, BALANCE, SAVINGS, HEALTH)
   ========================================================================= */
function renderTopWeather(w) {
  if (!w) return;
  const wxIcon = $('wxIcon');
  if (wxIcon) {
    const use = wxIcon.querySelector('use');
    const isNight = state.status && state.status.sun && state.status.sun.is_day === false;
    const map = { sun: isNight ? '#i-moon' : '#i-sun', cloud: '#i-cloud', rain: '#i-rain' };
    if (use) use.setAttribute('href', map[w.icon_type] || (isNight ? '#i-moon' : '#i-sun'));
  }
  setText('wxTemp', w.temp_c != null ? `${fmt(w.temp_c, 1)}°` : '—');
  const chip = $('wxChip');
  if (chip) {
    const loc = (w.location || 'Bangkok').split(',')[0];
    const rh = w.humidity_pct != null ? ` · ${w.humidity_pct}% RH` : '';
    const irr = w.irradiance_wm2 != null ? ` · ${w.irradiance_wm2} W/m²` : '';
    chip.title = `${loc} · ${w.condition || ''}${rh}${irr}`;
  }
}

function renderAllFromStatus() {
  const d = state.status;
  if (!d) return;
  const lang = state.lang;
  const t = d.telemetry || {};
  const temp = d.temperature || {};
  const energy = d.daily_energy || {};
  const econ = d.economics || {};
  const eng = d.engineering || {};
  const pq = eng.power_quality || {};
  const be = eng.battery_engineering || {};
  const pv = eng.pv_performance || {};
  const tm = eng.thermal_maintenance || {};
  const scores = eng.system_scores || {};
  const bal = eng.energy_balance || {};
  const warn = d.warnings || {};
  const mode = d.inverter_mode || {};
  const bg = d.billing_gate || {};

  updateClockAndSyncChip();
  renderTopWeather(d.weather);

  // 1. Status pill & nav alert dot
  const pill = $('statusPill');
  const curT = temp.current_c;
  const warnT = temp.warning_threshold_c || 75;
  const critT = temp.critical_threshold_c || 85;
  let level = 'ok';
  let statusTxt = lang === 'th' ? 'ระบบทำงานปกติ' : 'All systems normal';
  if (t.grid_online === false) {
    level = 'alert';
    statusTxt = lang === 'th' ? 'ไฟหลวงดับ · ใช้ไฟสำรอง' : 'Grid outage · running on backup';
  } else if (curT != null && curT >= critT) {
    level = 'alert';
    statusTxt = lang === 'th' ? `อุณหภูมิสูงมาก (${Math.round(curT)} °C)` : `High inverter temperature (${Math.round(curT)} °C)`;
  } else if ((warn.count || 0) > 0) {
    level = 'warn';
    statusTxt = lang === 'th' ? `มีการแจ้งเตือน (${warn.count})` : `${warn.count} active device warning`;
  } else if (curT != null && curT >= warnT) {
    level = 'warn';
    statusTxt = lang === 'th' ? `เครื่องเริ่มร้อน (${Math.round(curT)} °C)` : `Inverter running warm (${Math.round(curT)} °C)`;
  }
  if (pill) pill.setAttribute('data-level', level);
  setText('statusText', statusTxt);
  if ($('navDot')) $('navDot').classList.toggle('hidden', level === 'ok' && tm.filter_status !== 'OVERDUE');

  // 2. Greeting + Plain-language Narrative (synced to plant timezone via d.sun)
  const clockParts = getLocalClockParts();
  const sunInfo = d.sun || {};
  const plantNowMin = sunInfo.now_min != null ? Number(sunInfo.now_min) : clockParts.nowMin;
  const plantHour = Math.floor(plantNowMin / 60) % 24;
  const nowMin = plantNowMin;
  setText('greeting', buildGreeting(plantHour, lang));
  const narEl = $('narrative');
  if (narEl) {
    narEl.textContent = '';
    for (const seg of buildNarrativeSegments(d, lang)) {
      if (seg.cls) {
        narEl.appendChild(elText('span', seg.cls, seg.text));
      } else {
        narEl.appendChild(document.createTextNode(seg.text));
      }
    }
  }

  // 3. 4 Quick Facts — separates Output Priority setting from actual Working State!
  setText('factMode', translatePriority(mode.mode, lang));
  setText('factWork', translateWorkingState(t.working_state, lang));
  setText('factTemp', curT != null ? `${Math.round(curT)} °C` : '—');

  const nextSolar = d.next_solar_run || {};
  const nextSbu = (d.next_scheduled_runs || {}).job_set_sbu || {};
  const mSol = String(nextSolar.next_run || '').match(/(\d{2}:\d{2})/);
  const mSbu = String(nextSbu.next_run || '').match(/(\d{2}:\d{2})/);
  let nextStr = '—';
  if (mSol && mSbu) {
    const pickSolar = String(nextSolar.next_run) < String(nextSbu.next_run);
    nextStr = `${pickSolar ? 'Solar' : 'SBU'} · ${pickSolar ? mSol[1] : mSbu[1]}`;
  } else if (mSol) {
    nextStr = `Solar · ${mSol[1]}`;
  } else if (mSbu) {
    nextStr = `SBU · ${mSbu[1]}`;
  } else {
    const solSched = bg.billing_period_active ? (bg.billing_solar_schedule || '10:00') : (bg.normal_solar_schedule || '04:00');
    const sbuSched = bg.sbu_schedule || '18:30';
    const solM = parseInt(solSched.slice(0, 2), 10) * 60 + parseInt(solSched.slice(3, 5), 10);
    const sbuM = parseInt(sbuSched.slice(0, 2), 10) * 60 + parseInt(sbuSched.slice(3, 5), 10);
    nextStr = (nowMin >= solM && nowMin < sbuM) ? `SBU · ${sbuSched}` : `Solar · ${solSched}`;
  }
  setText('factNext', nextStr);

  // 4. Signature Energy Flow + Sun Arc
  flowScene.update(d, lang);

  // 5. 4 KPI Tiles
  const pvW = Number(t.pv_power || 0);
  tweenNumber('kSolarVal', t.pv_power != null ? pvW / 1000 : null, 2);
  setText('kSolarUnit', 'kW');
  const solarTodayKwh = Math.max(Number(econ.solar_kwh ?? energy.kwh ?? 0), Number(bal.solar_kwh ?? 0));
  setText('kSolarToday', `${fmt(solarTodayKwh, 2)} kWh`);
  const todaySum = (state.todayHistory && state.todayHistory.day_summary) || {};
  setText('kSolarPeak', todaySum.peak_pv_w != null ? `${fmt(todaySum.peak_pv_w / 1000, 2)} kW` : (pvW > 0 ? `${fmt(pvW / 1000, 2)} kW` : '—'));

  tweenNumber('kBattVal', t.battery_soc != null ? Number(t.battery_soc) : null, 0);
  const bp = Number(be.battery_power_w || 0);
  setText('kBattState', bp > 25
    ? (lang === 'th' ? `ชาร์จ +${Math.round(bp)} W` : `+${Math.round(bp)} W`)
    : bp < -25
      ? (lang === 'th' ? `จ่ายไฟ ${Math.round(bp)} W` : `${Math.round(bp)} W`)
      : (lang === 'th' ? 'พัก' : 'Resting'));
  setText('kBattVolt', t.battery_voltage != null ? `${fmt(t.battery_voltage, 1)} V` : '—');
  setText('kBattReserve', econ.est_autonomy_hours != null ? `~${fmt(econ.est_autonomy_hours, 1)} h` : '—');

  const loadW = Number(t.load_power || 0);
  tweenNumber('kHomeVal', t.load_power != null ? loadW / 1000 : null, 2);
  setText('kHomeUnit', 'kW');
  setText('kHomeToday', bal.samples > 1 ? `${fmt(bal.load_kwh, 2)} kWh` : '—');
  setText('kHomePf', pq.power_factor != null ? fmt(pq.power_factor, 2) : '—');

  const expW = Number(t.est_grid_export_w || econ.est_grid_export_w || 0);
  const gridOnline = t.grid_online === true;
  const disW = Math.round(Number(t.battery_discharge_current || 0) * Number(t.battery_voltage || 48));
  const estImportW = gridOnline && expW <= 80 ? Math.max(0, loadW - pvW - disW) : 0;
  if (t.grid_online === false) {
    setText('kGridVal', lang === 'th' ? 'ดับ' : 'Off');
    setText('kGridUnit', '');
    setText('kGridState', lang === 'th' ? 'ขัดข้อง' : 'Outage');
  } else if (gridOnline && expW > 100) {
    tweenNumber('kGridVal', expW / 1000, 2);
    setText('kGridUnit', 'kW');
    setText('kGridState', lang === 'th' ? 'ส่งออก' : 'Exporting');
  } else {
    tweenNumber('kGridVal', estImportW / 1000, 2);
    setText('kGridUnit', 'kW');
    setText('kGridState', estImportW > 20 ? (lang === 'th' ? 'ดึงไฟ' : 'Importing') : (lang === 'th' ? 'สแตนด์บาย' : 'Standby'));
  }
  setText('kGridVolt', t.grid_voltage != null ? `${fmt(t.grid_voltage, 0)} V · ${fmt(t.grid_frequency, 1)} Hz` : '—');
  setText('kGridToday', bal.samples > 1 ? `${fmt(bal.grid_import_kwh, 2)} kWh` : '—');

  // 6. Honest Energy Balance Card
  renderEnergyBalanceCard(bal, solarTodayKwh, lang);

  // 7. Savings & Impact KPIs (paired with Calendar Heatmap)
  const rate = Number(econ.electricity_rate_thb || 4.2);
  setText('savSub', lang === 'th'
    ? `คำนวณจากอัตราค่าไฟ ฿${fmt(rate, 2)}/kWh · เฉลี่ย ${fmt(pv.avg_daily_kwh, 1)} kWh/วัน`
    : `At ฿${fmt(rate, 2)}/kWh · averaging ${fmt(pv.avg_daily_kwh, 1)} kWh/day`);
  setText('savToday', `฿${fmt(solarTodayKwh * rate, 2)}`);
  setText('savYear', `~฿${fmt(pv.projected_annual_thb, 0)}`);
  setText('savTrees', `${fmt(pv.annual_trees_equivalent, 1)}`);
  if (!state.calData) {
    setText('savMonth', `~฿${fmt(pv.projected_monthly_thb, 0)}`);
    setText('savCo2', `${fmt(econ.co2_avoided_kg, 1)} kg`);
  }

  // 8. Device Health Card (Thermal Arc Gauge + Filter Ring + Transparent Score Deductions)
  const hScore = scores.health_score ?? scores.optimization_score ?? 100;
  const scEl = $('hlScore');
  if (scEl) {
    scEl.textContent = `${hScore} / 100`;
    scEl.setAttribute('data-tone', hScore >= 88 ? 'ok' : hScore >= 70 ? 'warn' : 'alert');
  }
  setText('hlSub', lang === 'th'
    ? 'คะแนนโปร่งใสจากอุณหภูมิ แบตเตอรี่ ไฟหลวง และฟิลเตอร์'
    : 'Transparent score across temperature, battery, grid and filters');
  renderThermoGauge($('thermoGauge'), curT, warnT, critT, lang);
  setText('hlPeak', temp.max_today_c != null ? `${Math.round(temp.max_today_c)} °C` : '—');
  setText('hlHeadroom', tm.headroom_to_err02_c != null ? `+${Math.round(tm.headroom_to_err02_c)} °C` : '—');

  const interval = Math.max(1, Number(tm.filter_interval_days || 30));
  const rem = Number(tm.filter_days_remaining ?? 30);
  const filterPct = Math.max(0, Math.min(100, (rem / interval) * 100));
  if ($('filterArc')) $('filterArc').setAttribute('stroke-dasharray', `${filterPct.toFixed(1)} 100`);
  setText('filterDays', rem >= 0
    ? (lang === 'th' ? `${rem} วัน` : `${rem} days`)
    : (lang === 'th' ? `เกิน ${Math.abs(rem)} วัน` : `${Math.abs(rem)}d overdue`));

  const hlList = $('hlList');
  if (hlList) {
    hlList.textContent = '';
    const deds = scores.health_deductions || [];
    if (!deds.length) {
      hlList.appendChild(elText('li', 'is-ok', translateDeduction('all_good', lang)));
    } else {
      for (const item of deds) {
        const li = document.createElement('li');
        li.appendChild(elText('span', '', translateDeduction(item.key, lang)));
        li.appendChild(elText('b', '', `−${item.points}`));
        hlList.appendChild(li);
      }
    }
  }

  // 9. Keep Device, Automation & Activity views live
  renderDeviceOverview(d);
  renderAutomationView(d, nowMin);
  renderActivitySidebar(d);
}

function renderEnergyBalanceCard(bal, fallbackSolarKwh, lang) {
  const suff = bal.self_sufficiency_pct;
  const ring = $('balRing');
  if (ring) ring.setAttribute('stroke-dasharray', `${suff != null ? Math.max(0, Math.min(100, suff)) : 0} 100`);
  setText('balPct', suff != null ? `${suff}%` : (lang === 'th' ? 'รอข้อมูล' : '—'));

  const sTot = Math.max(Number(bal.solar_kwh || 0), Number(fallbackSolarKwh || 0));
  const sHome = Number(bal.solar_to_home_kwh || 0);
  const sBatt = Number(bal.solar_to_battery_kwh || 0);
  const sGrid = Number(bal.solar_to_grid_kwh || 0);
  setText('balSolarTotal', `${fmt(sTot, 2)} kWh`);
  updateStackBars('balSolarStack', 'balSolarLegend', [sHome, sBatt, sGrid], sTot);

  const hTot = Number(bal.load_kwh || 0);
  const hSolar = Number(bal.home_from_solar_kwh || 0);
  const hBatt = Number(bal.home_from_battery_kwh || 0);
  const hGrid = Number(bal.home_from_grid_kwh || 0);
  setText('balHomeTotal', `${fmt(hTot, 2)} kWh`);
  updateStackBars('balHomeStack', 'balHomeLegend', [hSolar, hBatt, hGrid], hTot);
}

function updateStackBars(stackId, legendId, vals, total) {
  const stack = $(stackId);
  const legend = $(legendId);
  const denom = total > 0.001 ? total : vals.reduce((a, b) => a + b, 0);
  if (stack) {
    const bars = stack.querySelectorAll('i');
    vals.forEach((v, i) => {
      if (bars[i]) bars[i].style.width = denom > 0 ? `${Math.max(0, Math.min(100, (v / denom) * 100)).toFixed(1)}%` : '0%';
    });
  }
  if (legend) {
    const bs = legend.querySelectorAll('b');
    vals.forEach((v, i) => {
      if (bs[i]) bs[i].textContent = `${fmt(v, 2)} kWh`;
    });
  }
}

function renderCalendarSection() {
  const cal = state.calData;
  if (!cal) return;
  setText('savMonth', `฿${fmt(cal.savings_thb, 0)}`);
  setText('savCo2', `${fmt(cal.co2_kg, 1)} kg`);
  renderCalendarHeatmap(
    $('calGrid'),
    $('calSummary'),
    $('calMonth'),
    cal,
    state.todayDate,
    state.lang,
    (pickedDate) => {
      loadHistory(pickedDate, false);
      switchView('energy');
    }
  );
}

function buildChartContext(forDate) {
  const sun = (state.status && state.status.sun) || {};
  const bg = (state.status && state.status.billing_gate) || {};
  const { nowMin } = getLocalClockParts();
  return {
    isToday: forDate === state.todayDate,
    nowMin: sun.now_min != null ? Number(sun.now_min) : nowMin,
    sunriseMin: sun.sunrise_min ?? 395,
    sunsetMin: sun.sunset_min ?? 1085,
    isBilling: Boolean(bg.billing_period_active),
  };
}

function renderLiveCharts() {
  const h = state.todayHistory;
  if (!h) return;
  const pts = h.points || [];
  const ctx = buildChartContext(h.date);
  const sun = (state.status && state.status.sun) || {};
  setText(
    'storySub',
    state.lang === 'th'
      ? `แกนเวลาเต็ม 24 ชม. (${pts.length} ตัวอย่าง) · พระอาทิตย์ขึ้น ${sun.sunrise || '06:35'} · ตก ${sun.sunset || '18:05'}`
      : `Full 24-hour axis (${pts.length} samples) · sunrise ${sun.sunrise || '06:35'} · sunset ${sun.sunset || '18:05'}`
  );
  renderKpiSparklines(pts, ctx);
  renderStoryChart(pts, ctx, state.lang);
}

/* =========================================================================
   RENDER: ENERGY VIEW
   ========================================================================= */
function renderEnergyStats(data) {
  if (!data) return;
  const pts = data.points || [];
  const sum = data.day_summary || {};
  const bal = data.energy_balance || {};
  const pvVals = pts.map((p) => p.pv_power).filter((v) => v != null);
  const ldVals = pts.map((p) => p.load_power).filter((v) => v != null);
  const tpVals = pts.map((p) => p.inverter_temp_c).filter((v) => v != null);
  const scVals = pts.map((p) => p.battery_soc).filter((v) => v != null);
  const vtVals = pts.map((p) => p.battery_voltage).filter((v) => v != null);

  const yieldKwh = sum.solar_kwh ?? bal.solar_kwh;
  const peakPv = sum.peak_pv_w ?? (pvVals.length ? Math.max(...pvVals) : null);
  const peakLd = sum.peak_load_w ?? (ldVals.length ? Math.max(...ldVals) : null);
  const minT = sum.min_temp_c ?? (tpVals.length ? Math.min(...tpVals) : null);
  const maxT = sum.max_temp_c ?? (tpVals.length ? Math.max(...tpVals) : null);
  const minS = sum.min_soc ?? (scVals.length ? Math.min(...scVals) : null);
  const maxS = sum.max_soc ?? (scVals.length ? Math.max(...scVals) : null);
  const minV = sum.min_batt_v ?? (vtVals.length ? Math.min(...vtVals) : null);
  const maxV = sum.max_batt_v ?? (vtVals.length ? Math.max(...vtVals) : null);

  setText('anSolar', yieldKwh != null ? `${fmt(yieldKwh, 2)} kWh` : '—');
  setText('anPeakPv', peakPv != null ? `${fmt(peakPv, 0)} W` : '—');
  setText('anPeakLoad', peakLd != null ? `${fmt(peakLd, 0)} W` : '—');
  setText('anTemp', minT != null && maxT != null ? `${fmt(minT, 0)}–${fmt(maxT, 0)} °C` : (state.lang === 'th' ? 'เฉพาะโพลสด' : 'Live poll only'));
  setText('anSoc', minS != null && maxS != null ? `${minS}–${maxS}%` : '—');
  setText('anVolt', minV != null && maxV != null ? `${fmt(minV, 1)}–${fmt(maxV, 1)} V` : '—');
  setText('anSamples', state.lang === 'th'
    ? `${data.date} · ${pts.length} ตัวอย่าง · ใช้ไฟบ้านรวม ${fmt(bal.load_kwh, 2)} kWh`
    : `${data.date} · ${pts.length} samples · home consumed ${fmt(bal.load_kwh, 2)} kWh`);
}

function renderEnergyViewCharts() {
  if (!state.historyData) return;
  renderEnergyCharts(state.historyData, buildChartContext(state.historyData.date), state.lang);
}

/* =========================================================================
   RENDER: DEVICE VIEW (SVG TWIN + 4-BLOCK GEL BANK + 00–42 CATALOG)
   ========================================================================= */
function renderSpecList(dlEl, pairs) {
  if (!dlEl) return;
  dlEl.textContent = '';
  for (const [k, v] of pairs) {
    const row = document.createElement('div');
    row.appendChild(elText('dt', '', k));
    row.appendChild(elText('dd', '', v ?? '—'));
    dlEl.appendChild(row);
  }
}

function renderDeviceOverview(d) {
  const lang = state.lang;
  const t = d.telemetry || {};
  const temp = d.temperature || {};
  const econ = d.economics || {};
  const eng = d.engineering || {};
  const pq = eng.power_quality || {};
  const be = eng.battery_engineering || {};
  const tm = eng.thermal_maintenance || {};
  const am = eng.asset_metadata || {};
  const dev = d.device || {};
  const mode = d.inverter_mode || {};

  setText('idSn', `SN ${dev.sn || '—'}`);
  setText('idDev', `DEV ${dev.devcode || '2477'} · #${dev.devaddr || '5'}`);
  if (!state.hardware) {
    setText('idReg', 'REG 4535 · 0x01FC');
    setText('idSync', t.timestamp ? t.timestamp.slice(11, 19) : '—');
  }

  // Front-panel LCD Twin
  const pad = (v, d0 = 0, fb = '--') => (v != null && !Number.isNaN(Number(v)) ? Number(v).toFixed(d0) : fb);
  setText('twL1', `AC IN  ${pad(t.grid_voltage, 1, '---.-')}V ${pad(t.grid_frequency, 1, '--.-')}Hz`);
  setText('twL2', `PV     ${pad(t.pv_voltage, 0, '---')}V  ${pad(t.pv_power, 0, '----')}W`);
  setText('twL3', `BAT    ${pad(t.battery_voltage, 1, '--.-')}V  ${t.battery_soc ?? '--'}%`);
  setText('twL4', `OUT    ${pad(t.load_power, 0, '----')}W  ${t.load_percent ?? '--'}%`);
  setText('twL5', `TEMP   ${pad(temp.current_c, 0, '--')}°C  BUS ${pad(temp.bus_voltage, 0, '---')}V`);
  if ($('twLed')) $('twLed').setAttribute('data-rgb', econ.inverter_rgb_mode || 'standby');

  renderSpecList($('twSpecs'), [
    [lang === 'th' ? 'ลำดับการจ่ายไฟ' : 'Output priority', translatePriority(mode.mode, lang)],
    [lang === 'th' ? 'สถานะการทำงาน' : 'Working state', translateWorkingState(t.working_state, lang)],
    [lang === 'th' ? 'วงแหวนไฟ RGB' : 'RGB ring state', econ.inverter_rgb_label || '—'],
    [lang === 'th' ? 'แรงดัน / ความถี่ขาออก' : 'AC output', `${fmt(t.output_voltage, 1)} V · ${fmt(t.output_frequency || t.grid_frequency, 1)} Hz`],
    [lang === 'th' ? 'กำลังปรากฏ / PF' : 'Apparent power · PF', `${fmt(pq.load_apparent_va, 0)} VA · PF ${fmt(pq.power_factor, 2)}`],
    [lang === 'th' ? 'บัสไฟตรงภายใน (4517)' : 'Internal DC bus (4517)', temp.bus_voltage != null ? `${fmt(temp.bus_voltage, 0)} V` : '—'],
    [lang === 'th' ? 'อุณหภูมิเครื่อง (4557)' : 'Core temperature (4557)', temp.current_c != null ? `${fmt(temp.current_c, 0)} °C (max ${fmt(temp.max_today_c, 0)} °C)` : '—'],
    [lang === 'th' ? 'โหมดออนกริด (P37 / P38)' : 'Grid-tie (P37 / P38)', `${econ.grid_tie_mode || 'HYd'} · ${econ.grid_tie_current_a || '18–22 A'}`],
    [lang === 'th' ? 'เฟิร์มแวร์หลัก' : 'Main CPU firmware', `VER ${am.firmware_main || '3105'}`],
  ]);

  // 4 × 12V 200Ah GEL Bank
  const soc = Math.max(0, Math.min(100, Number(t.battery_soc ?? 0)));
  const blkV = be.voltage_per_12v_block;
  document.querySelectorAll('#view-device .bank .cell').forEach((cell) => {
    cell.classList.toggle('is-low', soc > 0 && soc < 35);
    const fill = cell.querySelector('.cell-fill');
    if (fill) fill.style.height = `${soc}%`;
    const vEl = cell.querySelector('.cell-v');
    if (vEl) vEl.textContent = blkV != null ? `${fmt(blkV, 2)} V` : '—';
  });

  renderSpecList($('bankSpecs'), [
    [lang === 'th' ? 'ระดับประจุ (SOC)' : 'State of charge', t.battery_soc != null ? `${t.battery_soc}% (${be.dod_pct ?? '—'}% DoD)` : '—'],
    [lang === 'th' ? 'แรงดันรวม' : 'Bank voltage', t.battery_voltage != null ? `${fmt(t.battery_voltage, 1)} V DC` : '—'],
    [lang === 'th' ? 'เฉลี่ยต่อเซลล์ 2V' : 'Est. per 2 V cell', be.voltage_per_2v_cell != null ? `${fmt(be.voltage_per_2v_cell, 3)} V` : '—'],
    [lang === 'th' ? 'กระแสชาร์จ / คาย (C-rate)' : 'Charge / discharge', `+${fmt(t.battery_charge_current, 1)} A / −${fmt(t.battery_discharge_current, 1)} A (${fmt(be.c_rate, 3)}C)`],
    [lang === 'th' ? 'พลังงานสำรองก่อนตัด' : 'Usable reserve', be.usable_kwh_to_guard != null ? `${fmt(be.usable_kwh_to_guard, 2)} kWh` : '—'],
    [lang === 'th' ? 'สถานะแบต GEL' : 'GEL operating state', be.gel_health_state || '—'],
    [lang === 'th' ? 'การ์ดซอฟต์แวร์ / เครื่อง' : 'Guard / comeback V', `${(d.safety_guards || {}).battery_min_voltage ?? 44.0} V / ${t.comeback_utility_voltage ?? 43.0} V`],
    [lang === 'th' ? 'ฟิลเตอร์กันฝุ่น' : 'Dust filter care', `${tm.filter_days_remaining ?? '—'}d (${tm.last_filter_clean_date || '—'})`],
  ]);
}

function renderDeviceCatalog() {
  const hw = state.hardware;
  if (!hw) return;
  const lang = state.lang;
  const q = ($('hwSearch') ? $('hwSearch').value : '').trim().toLowerCase();
  const srcFilter = $('hwFilter') ? $('hwFilter').value : '';
  const dev = hw.device || {};

  setText('idSn', `SN ${dev.sn || '—'}`);
  setText('idDev', `DEV ${dev.devcode || '2477'} · #${dev.devaddr || '5'}`);
  setText('idReg', `REG 4535 · ${hw.reg4535_hex || '—'}`);
  setText('idSync', hw.timestamp || 'LIVE');

  setText('cntPrograms', String(hw.lcd_program_count ?? (hw.lcd_programs || []).length));
  setText('cntParams', String(hw.param_count ?? 0));
  setText('cntModbus', String(hw.modbus_count ?? 0));

  // Tab 1: Programs 00–42
  const pBody = $('hwProgramsBody');
  if (pBody) {
    pBody.textContent = '';
    const rows = (hw.lcd_programs || []).filter((p) => {
      if (srcFilter === 'live' && p.telemetry_status === 'local_hmi_only') return false;
      if (srcFilter === 'local_hmi_only' && p.telemetry_status !== 'local_hmi_only') return false;
      if (!q) return true;
      return [p.program, p.category, p.name, p.value, p.modbus_reg, p.notes]
        .some((x) => String(x || '').toLowerCase().includes(q));
    });
    if (!rows.length) {
      const tr = document.createElement('tr');
      const td = elText('td', 'empty', lang === 'th' ? 'ไม่พบรายการที่ตรงกัน' : 'No matching settings');
      td.colSpan = 5;
      tr.appendChild(td);
      pBody.appendChild(tr);
    } else {
      const badgeMap = {
        live_cloud: [lang === 'th' ? 'คลาวด์สด' : 'Live cloud', 'ok'],
        modbus_decoded: ['Modbus', 'battery'],
        local_hmi_only: [lang === 'th' ? 'เฉพาะหน้าเครื่อง' : 'Local panel only', 'muted'],
        pending: [lang === 'th' ? 'รอข้อมูล' : 'Pending', 'warn'],
      };
      for (const p of rows) {
        const tr = document.createElement('tr');
        if (p.program === '37' || p.program === '38') tr.className = 'is-key';
        tr.appendChild(elText('td', 'mono', `P${p.program}`));

        const tdSetting = document.createElement('td');
        tdSetting.appendChild(elText('div', '', p.name || ''));
        tdSetting.appendChild(elText('div', 'muted', p.notes ? `${p.category} · ${p.notes}` : (p.category || '')));
        tr.appendChild(tdSetting);

        tr.appendChild(elText('td', 'mono', p.value || '—'));

        const tdRange = document.createElement('td');
        tdRange.appendChild(elText('div', 'mono', `${lang === 'th' ? 'ค่าเริ่ม' : 'Default'}: ${p.default_val || '—'}`));
        tdRange.appendChild(elText('div', 'muted', p.range || ''));
        tr.appendChild(tdRange);

        const tdSrc = document.createElement('td');
        const [lbl, tone] = badgeMap[p.telemetry_status] || [p.telemetry_status || '—', 'muted'];
        const ch = elText('span', 'chip', lbl);
        ch.setAttribute('data-tone', tone);
        tdSrc.appendChild(ch);
        if (p.modbus_reg) tdSrc.appendChild(elText('div', 'muted mono', p.modbus_reg));
        tr.appendChild(tdSrc);
        pBody.appendChild(tr);
      }
    }
  }

  renderSpecList($('hwGridTie'), (hw.grid_tie_specs || []).map((s) => [s.name, s.val]));

  const locList = $('hwLocal');
  if (locList) {
    locList.textContent = '';
    for (const s of hw.local_hmi_sensors || []) {
      const li = document.createElement('li');
      li.appendChild(elText('b', '', s.name || ''));
      li.appendChild(document.createTextNode(`${s.manual_ref ? `${s.manual_ref} — ` : ''}${s.notes || ''}`));
      locList.appendChild(li);
    }
  }

  // Tab 2: Live Parameters grouped by category
  const pGrid = $('hwParamsGrid');
  if (pGrid) {
    pGrid.textContent = '';
    let count = 0;
    for (const [cat, items] of Object.entries(hw.categories || {})) {
      const filtered = (items || []).filter((it) => {
        if (!q) return true;
        return [cat, it.name, it.val].some((x) => String(x || '').toLowerCase().includes(q));
      });
      if (!filtered.length) continue;
      count += filtered.length;
      const box = elText('div', 'param-card');
      const h4 = elText('h4', '', cat);
      h4.appendChild(elText('span', '', String(filtered.length)));
      box.appendChild(h4);
      const dl = elText('dl', 'spec-list');
      renderSpecList(dl, filtered.map((it) => [it.name, it.unit ? `${it.val} ${it.unit}` : String(it.val ?? '—')]));
      box.appendChild(dl);
      pGrid.appendChild(box);
    }
    if (!count) pGrid.appendChild(elText('p', 'empty', lang === 'th' ? 'ไม่พบพารามิเตอร์' : 'No matching parameters'));
  }

  // Tab 4: Modbus holding registers + Fault/Warning reference tables
  const mBody = $('hwModbusBody');
  if (mBody) {
    mBody.textContent = '';
    const regs = (hw.modbus_registers || []).filter((r) => {
      if (!q) return true;
      return [r.register, r.hex, r.label].some((x) => String(x || '').toLowerCase().includes(q));
    });
    if (!regs.length) {
      const tr = document.createElement('tr');
      const td = elText('td', 'empty', lang === 'th' ? 'ไม่พบรีจิสเตอร์' : 'No matching registers');
      td.colSpan = 5;
      tr.appendChild(td);
      mBody.appendChild(tr);
    } else {
      for (const r of regs) {
        const tr = document.createElement('tr');
        if (r.register === 4557 || r.register === 4517 || r.register === 4535) tr.className = 'is-key';
        tr.appendChild(elText('td', 'mono', r.register));
        tr.appendChild(elText('td', 'mono', r.hex));
        tr.appendChild(elText('td', 'mono', r.dec));
        tr.appendChild(elText('td', '', r.label));
        tr.appendChild(elText('td', 'muted mono', r.unit || ''));
        mBody.appendChild(tr);
      }
    }
  }

  const fBody = $('hwFaultsBody');
  if (fBody) {
    fBody.textContent = '';
    for (const f of hw.fault_codes || []) {
      const tr = document.createElement('tr');
      if (f.code === '02') tr.className = 'is-key';
      tr.appendChild(elText('td', 'mono', `E${f.code}`));
      tr.appendChild(elText('td', '', f.event));
      fBody.appendChild(tr);
    }
  }

  const wBody = $('hwWarnsBody');
  if (wBody) {
    wBody.textContent = '';
    for (const w of hw.warning_codes || []) {
      const tr = document.createElement('tr');
      tr.appendChild(elText('td', 'mono', `W${w.code}`));
      tr.appendChild(elText('td', '', w.event));
      tr.appendChild(elText('td', 'muted', w.alarm || ''));
      wBody.appendChild(tr);
    }
  }
}

function renderControlsCatalog() {
  const c = state.controls;
  const body = $('hwControlsBody');
  if (!c || !body) return;
  setText('cntControls', String(c.count ?? (c.fields || []).length));
  const q = ($('hwSearch') ? $('hwSearch').value : '').trim().toLowerCase();
  const rows = (c.fields || []).filter((f) => {
    if (!q) return true;
    return [f.id, f.name, f.options_summary].some((x) => String(x || '').toLowerCase().includes(q));
  });
  body.textContent = '';
  if (!rows.length) {
    const tr = document.createElement('tr');
    const td = elText('td', 'empty', state.lang === 'th' ? 'ไม่พบคำสั่งควบคุม' : 'No matching controls');
    td.colSpan = 4;
    tr.appendChild(td);
    body.appendChild(tr);
    return;
  }
  for (const f of rows) {
    const tr = document.createElement('tr');
    tr.appendChild(elText('td', 'mono', f.id));
    tr.appendChild(elText('td', '', f.name));
    tr.appendChild(elText('td', 'mono', f.options_count ?? 0));
    tr.appendChild(elText('td', 'muted mono', f.options_summary || ''));
    body.appendChild(tr);
  }
}

/* =========================================================================
   RENDER: AUTOMATION VIEW (24H CLOCK + MANUAL CONTROL + JOBS + GUARDS)
   ========================================================================= */
function renderAutomationView(d, nowMin) {
  const lang = state.lang;
  const bg = d.billing_gate || {};
  const modeName = ((d.inverter_mode || {}).mode || '').toUpperCase();

  const badge = $('auBadge');
  if (badge) {
    const isBill = Boolean(bg.billing_period_active);
    badge.textContent = isBill
      ? (lang === 'th' ? `รอบวันจดมิเตอร์ (วันที่ ${bg.current_day}) · โซลาร์ 10:00` : `Billing days (${bg.current_day}) · Solar at 10:00`)
      : (lang === 'th' ? `ตารางปกติ (วันที่ ${bg.current_day}) · โซลาร์ 04:00` : `Standard schedule (day ${bg.current_day}) · Solar at 04:00`);
    badge.setAttribute('data-tone', isBill ? 'solar' : 'ok');
  }

  renderScheduleClock($('schedClock'), bg, nowMin, modeName || '—', lang);

  // Highlight active mode card
  document.querySelectorAll('.mode-card[data-action]').forEach((btn) => {
    const act = btn.dataset.action;
    const isCur = (act === 'set-solar' && modeName === 'SOLAR') || (act === 'set-sbu' && modeName === 'SBU');
    btn.classList.toggle('is-current', isCur);
    const tEl = btn.querySelector('.mode-t');
    if (tEl) tEl.setAttribute('data-current', lang === 'th' ? '· ใช้อยู่' : '· Active');
  });

  const alive = $('schedAlive');
  if (alive) {
    const ok = d.scheduler_thread_alive !== false;
    alive.textContent = ok ? (lang === 'th' ? 'ทำงานปกติ' : 'Running 24/7') : (lang === 'th' ? 'หยุดทำงาน' : 'Stopped');
    alive.setAttribute('data-tone', ok ? 'ok' : 'alert');
  }

  const jobsList = $('jobsList');
  if (jobsList) {
    jobsList.textContent = '';
    const jobs = Object.values(d.next_scheduled_runs || {});
    if (!jobs.length) {
      jobsList.appendChild(elText('li', 'empty', lang === 'th' ? 'ไม่พบงานในตาราง' : 'No scheduled jobs'));
    } else {
      for (const j of jobs) {
        const li = document.createElement('li');
        li.appendChild(elText('div', 'job-name', j.name || '—'));
        const chip = elText('span', 'chip num job-in', j.time_until || '—');
        li.appendChild(chip);
        li.appendChild(elText('div', 'job-when', j.next_run || '—'));
        jobsList.appendChild(li);
      }
    }
  }

  const g = d.safety_guards || {};
  const gGrid = $('guardsGrid');
  if (gGrid) {
    gGrid.textContent = '';
    const cards = [
      [
        lang === 'th' ? 'การ์ดป้องกันแบตต่ำ' : 'Low-battery guard',
        Boolean(g.battery_guard_enabled),
        `≤ ${g.battery_min_soc ?? 25}% / ≤ ${g.battery_min_voltage ?? 44.0} V (${g.low_battery_streak ?? 0}/2)`,
      ],
      [
        lang === 'th' ? 'การ์ดอุณหภูมิ 2 ระดับ' : 'Two-tier thermal guard',
        Boolean(g.temp_alert_enabled),
        `${lang === 'th' ? 'เตือน' : 'Warn'} ${g.temp_warning_c ?? 75} °C · ${lang === 'th' ? 'วิกฤต' : 'Crit'} ${g.temp_critical_c ?? 85} °C`,
      ],
      [
        lang === 'th' ? 'ตรวจจับไฟหลวงดับ' : 'Grid outage monitor',
        Boolean(g.grid_alert_enabled),
        g.grid_outage_since ? `${lang === 'th' ? 'ดับตั้งแต่' : 'Since'} ${g.grid_outage_since}` : (lang === 'th' ? 'ออนไลน์ปกติ' : 'Watching mains V/Hz'),
      ],
      [
        lang === 'th' ? 'ตรวจจับรหัสความผิดปกติ' : 'Fault & warning monitor',
        Boolean(g.fault_alert_enabled),
        lang === 'th' ? 'แจ้งเตือนทันทีผ่าน Telegram / LINE' : 'Instant alert via Telegram / LINE',
      ],
    ];
    for (const [name, on, desc] of cards) {
      const box = elText('div', 'guard');
      const top = elText('div', 'guard-top');
      top.appendChild(elText('span', 'guard-name', name));
      top.appendChild(elText('i', `guard-dot${on ? '' : ' is-off'}`));
      box.appendChild(top);
      box.appendChild(elText('div', 'guard-val num', desc));
      gGrid.appendChild(box);
    }
  }
}

/* =========================================================================
   RENDER: ACTIVITY VIEW (GROUPED TIMELINE + PLATFORM HEALTH)
   ========================================================================= */
function renderActivitySidebar(d) {
  const lang = state.lang;
  const auth = d.auth || {};
  const notif = d.notifications || {};
  const db = d.database || {};
  const am = ((d.engineering || {}).asset_metadata) || {};

  renderSpecList($('rtList'), [
    [lang === 'th' ? 'เวลาทำงานต่อเนื่อง' : 'Uptime', d.uptime || '—'],
    [lang === 'th' ? 'เธรดตารางเวลา' : 'Scheduler', d.scheduler_thread_alive ? (lang === 'th' ? 'ทำงาน' : 'Active') : 'Inactive'],
    ['UptimeRobot (/ping)', `${d.external_pings_received ?? 0} (${d.last_external_source || 'waiting'})`],
    [lang === 'th' ? 'ปิงล่าสุด' : 'Last external ping', d.last_external_ping || '—'],
    [lang === 'th' ? 'การยืนยันตัวตนคลาวด์' : 'Cloud session', auth.label || auth.mode || '—'],
  ]);

  renderSpecList($('ntList'), [
    ['Telegram', notif.telegram_configured ? '@impet14_solar_bot' : (lang === 'th' ? 'ยังไม่ตั้งค่า' : 'Not configured')],
    ['LINE', notif.line_configured ? (notif.line_critical_only ? 'Critical only' : 'Connected') : 'Not configured'],
    [lang === 'th' ? 'คำสั่งบอท' : 'Bot commands', '/status /temp /today /solar /sbu'],
  ]);

  const dbBadge = $('dbBadge');
  if (dbBadge) {
    const isPg = db.engine === 'postgresql';
    dbBadge.textContent = isPg ? 'Supabase PG' : 'SQLite';
    dbBadge.setAttribute('data-tone', isPg ? 'ok' : 'muted');
  }
  renderSpecList($('dbList'), [
    [lang === 'th' ? 'ความคงอยู่ข้ามการอัปเดต' : 'Persistence', db.persistent_across_deploys ? 'Permanent (Supabase)' : 'Local + cloud backfill'],
    [lang === 'th' ? 'แถวข้อมูลพลังงาน' : 'Telemetry samples', fmt(db.telemetry_rows ?? 0)],
    [lang === 'th' ? 'แถวบันทึกเหตุการณ์' : 'Activity entries', fmt(db.activity_log_rows ?? 0)],
    [lang === 'th' ? 'ช่วงวันที่' : 'Date span', `${db.earliest_date || '—'} → ${db.latest_date || '—'}`],
  ]);

  renderSpecList($('assetList'), [
    ['Plant ID', `#${am.plant_id || '5471981'}`],
    [lang === 'th' ? 'วันที่ติดตั้ง' : 'Installed', `${am.install_date || '2025-06-08'} (${am.system_age_days ?? '—'}d)`],
    [lang === 'th' ? 'พิกัดอินเวอร์เตอร์' : 'Rated AC / Max PV', `${fmt(am.rated_ac_w || 6200)} W / ${fmt(am.max_pv_w || 6500)} W`],
    ['Modbus', am.modbus_bus || 'Slave 5 · 2400 baud'],
  ]);
}

function actionLabel(act, lang) {
  const map = {
    'set-solar': [lang === 'th' ? 'สลับเป็นโหมด Solar first' : 'Switched to Solar first', 'solar'],
    'set-sbu': [lang === 'th' ? 'สลับเป็นโหมด SBU (ใช้แบตก่อน)' : 'Switched to SBU (battery first)', 'battery'],
    'read-status': [lang === 'th' ? 'ตรวจสอบโหมดอินเวอร์เตอร์' : 'Checked inverter priority', 'grid'],
    'temp-alert': [lang === 'th' ? 'แจ้งเตือนอุณหภูมิ' : 'Temperature alert', 'alert'],
    'grid-alert': [lang === 'th' ? 'สถานะไฟหลวงเปลี่ยนแปลง' : 'Grid status alert', 'alert'],
    'fault-alert': [lang === 'th' ? 'แจ้งเตือนความผิดปกติ' : 'Device fault / warning', 'alert'],
  };
  return map[act] || [act || 'Event', 'grid'];
}

function formatDayHeading(dateStr, lang) {
  if (dateStr === state.todayDate) return lang === 'th' ? 'วันนี้' : 'Today';
  if (dateStr === addDays(state.todayDate, -1)) return lang === 'th' ? 'เมื่อวาน' : 'Yesterday';
  return dateStr;
}

function renderTimeline(data) {
  const host = $('timeline');
  if (!host) return;
  const lang = state.lang;
  const rows = (data && data.logs) || [];
  setText('logCount', lang === 'th' ? `${rows.length} รายการล่าสุด` : `${rows.length} recent entries`);

  host.textContent = '';
  if (!rows.length) {
    host.appendChild(elText('p', 'empty', lang === 'th' ? 'ไม่พบบันทึกที่ตรงกับตัวกรอง' : 'No activity matches this filter'));
    return;
  }

  let currentDay = null;
  for (const r of rows) {
    const ts = String(r.ts || r.timestamp || '');
    const day = ts.slice(0, 10) || '—';
    const time = ts.slice(11, 16) || ts;
    if (day !== currentDay) {
      currentDay = day;
      host.appendChild(elText('div', 'tl-day', formatDayHeading(day, lang)));
    }

    const [title, colorKey] = actionLabel(r.action, lang);
    const st = String(r.status || '').toLowerCase();
    const dotColor = st === 'failure' ? 'alert' : colorKey;

    const item = elText('div', 'tl-item');
    item.appendChild(elText('div', 'tl-time', time));

    const mark = elText('div', 'tl-mark');
    mark.setAttribute('data-c', dotColor);
    mark.appendChild(document.createElement('i'));
    item.appendChild(mark);

    const body = elText('div', 'tl-body');
    const head = elText('div', 'tl-title');
    head.appendChild(elText('span', '', title));
    const chip = elText('span', 'chip', r.trigger_type || r.trigger || st);
    chip.setAttribute('data-tone', st === 'success' ? 'ok' : st === 'skipped' ? 'warn' : 'alert');
    head.appendChild(chip);
    body.appendChild(head);
    if (r.message) body.appendChild(elText('div', 'tl-msg', r.message));
    item.appendChild(body);
    host.appendChild(item);
  }
}

/* =========================================================================
   DETAIL SHEET & MANUAL DISPATCH CONFIRMATION
   ========================================================================= */
function openDetailSheet(key) {
  const d = state.status || {};
  const lang = state.lang;
  const t = d.telemetry || {};
  const temp = d.temperature || {};
  const energy = d.daily_energy || {};
  const econ = d.economics || {};
  const eng = d.engineering || {};
  const pq = eng.power_quality || {};
  const be = eng.battery_engineering || {};
  const pv = eng.pv_performance || {};
  const tm = eng.thermal_maintenance || {};
  const bal = eng.energy_balance || {};
  const mode = d.inverter_mode || {};
  const guards = d.safety_guards || {};
  const dev = d.device || {};

  const defs = {
    solar: {
      c: 'solar',
      icon: '#i-panel',
      kicker: lang === 'th' ? 'ระบบผลิตไฟฟ้าแสงอาทิตย์' : 'Photovoltaic array',
      title: lang === 'th' ? 'แผงโซลาร์เซลล์' : 'Solar generation',
      hero: `${fmt(Number(t.pv_power || 0) / 1000, 2)} kW`,
      sub: `${fmt(Math.max(Number(econ.solar_kwh ?? energy.kwh ?? 0), Number(bal.solar_kwh ?? 0)), 2)} kWh ${lang === 'th' ? 'วันนี้' : 'produced today'}`,
      rows: [
        [lang === 'th' ? 'กำลังผลิตสด' : 'Live power', `${fmt(t.pv_power, 0)} W`],
        [lang === 'th' ? 'แรงดัน / กระแสสตริง' : 'String V / I', `${fmt(t.pv_voltage, 1)} V · ${fmt(pv.pv_current_a, 1)} A`],
        [lang === 'th' ? 'ขนาดแผงติดตั้ง' : 'Installed capacity', `${fmt(pv.installed_kwp, 2)} kWp (max 6.5 kW)`],
        [lang === 'th' ? 'ชั่วโมงแดดเทียบเท่า' : 'Specific yield', `${fmt(pv.specific_yield_kwh_kwp, 2)} kWh/kWp`],
        [lang === 'th' ? 'ประหยัดวันนี้' : 'Saved today', `฿${fmt(econ.est_savings_thb, 2)}`],
        [lang === 'th' ? 'คาดการณ์รายเดือน' : 'Projected / month', `~฿${fmt(pv.projected_monthly_thb, 0)} (${fmt(pv.projected_monthly_kwh, 0)} kWh)`],
      ],
    },
    battery: {
      c: 'battery',
      icon: '#i-battery',
      kicker: '4 × 12 V 200 Ah VRLA GEL · 9.6 kWh',
      title: lang === 'th' ? 'ชุดแบตเตอรี่สำรอง' : 'Battery storage',
      hero: t.battery_soc != null ? `${t.battery_soc}%` : '—',
      sub: be.gel_health_state || '—',
      rows: [
        [lang === 'th' ? 'แรงดันขั้วแบต' : 'Terminal voltage', `${fmt(t.battery_voltage, 1)} V DC`],
        [lang === 'th' ? 'เฉลี่ยต่อลูก 12V / เซลล์ 2V' : 'Per 12 V block / 2 V cell', `${fmt(be.voltage_per_12v_block, 2)} V · ${fmt(be.voltage_per_2v_cell, 3)} V`],
        [lang === 'th' ? 'กระแสชาร์จ / คาย' : 'Charge / discharge', `+${fmt(t.battery_charge_current, 1)} A / −${fmt(t.battery_discharge_current, 1)} A`],
        ['C-rate · DoD', `${fmt(be.c_rate, 3)}C · ${be.dod_pct ?? '—'}% DoD`],
        [lang === 'th' ? 'พลังงานสำรองใช้ได้' : 'Usable reserve', `${fmt(be.usable_kwh_to_guard, 2)} kWh (~${fmt(econ.est_autonomy_hours, 1)} h)`],
        [lang === 'th' ? 'ระดับป้องกัน / กลับไฟหลวง' : 'Guard / comeback V', `${guards.battery_min_voltage ?? 44.0} V / ${t.comeback_utility_voltage ?? 43.0} V`],
      ],
    },
    home: {
      c: 'home',
      icon: '#i-home',
      kicker: lang === 'th' ? 'ระบบจ่ายไฟภายในบ้าน' : 'AC output distribution',
      title: lang === 'th' ? 'การใช้ไฟของบ้าน' : 'Home consumption',
      hero: `${fmt(Number(t.load_power || 0) / 1000, 2)} kW`,
      sub: `${fmt(pq.inverter_utilization_pct, 1)}% ${lang === 'th' ? 'ของพิกัด 6.2 kW' : 'of 6.2 kW rated capacity'}`,
      rows: [
        [lang === 'th' ? 'กำลังจริง / ปรากฏ' : 'Active / apparent power', `${fmt(pq.load_active_w, 0)} W · ${fmt(pq.load_apparent_va, 0)} VA`],
        [lang === 'th' ? 'กำลังรีแอกทีฟ / PF' : 'Reactive / power factor', `${fmt(pq.load_reactive_var, 0)} VAR · PF ${fmt(pq.power_factor, 2)}`],
        [lang === 'th' ? 'กระแสขาออก' : 'AC output current', `${fmt(pq.ac_output_current_a, 2)} A`],
        [lang === 'th' ? 'แรงดัน / ความถี่ขาออก' : 'Output V / Hz', `${fmt(t.output_voltage, 1)} V · ${fmt(t.output_frequency || t.grid_frequency, 1)} Hz`],
        [lang === 'th' ? 'ใช้ไฟสะสมวันนี้' : 'Consumed today', bal.samples > 1 ? `${fmt(bal.load_kwh, 2)} kWh` : '—'],
      ],
    },
    grid: {
      c: 'grid',
      icon: '#i-grid',
      kicker: lang === 'th' ? 'ระบบไฟหลวงและออนกริด #4' : 'Utility mains · Mode #4 Grid-Tie',
      title: lang === 'th' ? 'การเชื่อมต่อไฟหลวง' : 'Utility grid',
      hero: t.grid_online === false ? (lang === 'th' ? 'ไฟดับ' : 'Offline') : `${fmt(t.grid_voltage, 1)} V`,
      sub: `${fmt(t.grid_frequency, 1)} Hz · ${econ.grid_tie_mode || 'HYd'} (${econ.grid_tie_current_a || '18–22 A'})`,
      rows: [
        [lang === 'th' ? 'สถานะสายส่ง' : 'Connection', t.grid_online === true ? 'Online' : t.grid_online === false ? 'Offline' : '—'],
        [lang === 'th' ? 'ส่วนเบี่ยงเบนจาก 230V' : 'Deviation vs 230 V', pq.grid_voltage_deviation_v != null ? `${pq.grid_voltage_deviation_v >= 0 ? '+' : ''}${pq.grid_voltage_deviation_v} V` : '—'],
        [lang === 'th' ? 'ดึงไฟหลวงวันนี้' : 'Imported today', bal.samples > 1 ? `${fmt(bal.grid_import_kwh, 2)} kWh` : '—'],
        [lang === 'th' ? 'ส่งออกกริดขณะนี้ (ประมาณ)' : 'Est. export now', (econ.est_grid_export_w || 0) > 100 ? `~${fmt(econ.est_grid_export_w, 0)} W` : '0 W'],
        [lang === 'th' ? 'พิกัดกระแสส่งออก (P38)' : 'Feed-in limit (P38)', `${econ.grid_tie_current_a || '18–22 A'} (local panel)`],
      ],
    },
    inverter: {
      c: 'solar',
      icon: '#i-inverter',
      kicker: 'PowMr POW-HVM6.2M-48V-N',
      title: lang === 'th' ? 'ไฮบริดอินเวอร์เตอร์' : 'Hybrid inverter',
      hero: temp.current_c != null ? `${Math.round(temp.current_c)} °C` : (mode.mode || '—'),
      sub: `${translatePriority(mode.mode, lang)} · ${translateWorkingState(t.working_state, lang)}`,
      rows: [
        [lang === 'th' ? 'อุณหภูมิวันนี้ (ต่ำ–สูง)' : 'Today min – max', temp.min_today_c != null ? `${fmt(temp.min_today_c, 0)} – ${fmt(temp.max_today_c, 0)} °C` : '—'],
        [lang === 'th' ? 'ระยะห่างก่อนตัด 95°C' : 'Headroom to 95 °C trip', tm.headroom_to_err02_c != null ? `+${fmt(tm.headroom_to_err02_c, 0)} °C` : '—'],
        [lang === 'th' ? 'แรงดันบัส DC (4517)' : 'Internal DC bus (4517)', temp.bus_voltage != null ? `${fmt(temp.bus_voltage, 0)} V` : '—'],
        [lang === 'th' ? 'ครบกำหนดล้างฟิลเตอร์' : 'Filter cleaning', `${tm.filter_days_remaining ?? '—'}d (cleaned ${tm.last_filter_clean_date || '—'})`],
        ['Serial / CPU', `${dev.sn || '—'} · CPU 3105`],
      ],
    },
  };

  const cfg = defs[key];
  if (!cfg) return;
  state.openDetailKey = key;

  const icBox = $('sheetIcon');
  if (icBox) icBox.setAttribute('data-c', cfg.c);
  if ($('sheetIconUse')) $('sheetIconUse').setAttribute('href', cfg.icon);
  setText('sheetKicker', cfg.kicker);
  setText('sheetTitle', cfg.title);
  setText('sheetHero', cfg.hero);
  setText('sheetHeroSub', cfg.sub);
  renderSpecList($('sheetRows'), cfg.rows);

  $('sheetBackdrop').classList.remove('hidden');
  $('sheet').classList.add('is-open');
  $('sheet').setAttribute('aria-hidden', 'false');
}

function closeDetailSheet() {
  state.openDetailKey = null;
  if ($('sheetBackdrop')) $('sheetBackdrop').classList.add('hidden');
  if ($('sheet')) {
    $('sheet').classList.remove('is-open');
    $('sheet').setAttribute('aria-hidden', 'true');
  }
}

function askConfirmDispatch(action) {
  if (action === 'read-status') {
    runManualAction(action);
    return;
  }
  const lang = state.lang;
  const force = Boolean($('chkForce') && $('chkForce').checked);
  const isBill = Boolean(((state.status || {}).billing_gate || {}).billing_period_active);
  state.pendingConfirmAction = action;

  const isSolar = action === 'set-solar';
  setText(
    'confirmTitle',
    isSolar
      ? (lang === 'th' ? 'สลับเป็นโหมด Solar first?' : 'Switch to Solar first?')
      : (lang === 'th' ? 'สลับเป็นโหมด SBU (ใช้แบตก่อน)?' : 'Switch to SBU (battery first)?')
  );
  let body = isSolar
    ? (lang === 'th'
        ? 'อินเวอร์เตอร์จะจ่ายไฟจากโซลาร์และไฟหลวงโดยเก็บแบตเตอรี่ไว้ใช้ช่วงค่ำ'
        : 'The inverter will use solar and utility power while preserving battery reserve for the evening.')
    : (lang === 'th'
        ? 'อินเวอร์เตอร์จะใช้ไฟจากโซลาร์และแบตเตอรี่ก่อนดึงไฟหลวง'
        : 'The inverter will draw from solar and the battery bank before falling back to the grid.');
  if (isSolar && isBill && !force) {
    body += lang === 'th'
      ? ' (หมายเหตุ: วันนี้อยู่ในรอบวันจดมิเตอร์ 24–26 หากต้องการบังคับสลับทันทีให้เปิด "ข้ามเงื่อนไขวันจดมิเตอร์")'
      : ' (Note: Today is a billing day 24–26; enable "Override billing days" if you want to bypass the billing gate.)';
  }
  setText('confirmBody', body);
  $('confirmModal').classList.remove('hidden');
}

async function runManualAction(action) {
  const force = Boolean($('chkForce') && $('chkForce').checked);
  toast(state.lang === 'th' ? `กำลังส่งคำสั่ง ${action}…` : `Sending ${action}…`, 'info');
  const res = await apiPost('/api/trigger', { action, force });
  showReceipt(`POST /api/trigger · ${action}`, res);
  if (res.skipped) toast(res.reason || 'Skipped by billing gate', 'info');
  else if (res.success) toast(state.lang === 'th' ? 'อินเวอร์เตอร์ตอบรับคำสั่งแล้ว' : `Confirmed: ${action}`, 'success');
  else toast(res.error || 'Command failed', 'error');
  await loadStatus();
}

function showReceipt(title, payload) {
  if (!$('cmdBox')) return;
  $('cmdBox').classList.remove('hidden');
  setText('cmdTitle', title);
  setText('cmdPre', JSON.stringify(payload, null, 2));
}

/* =========================================================================
   EVENT BINDINGS & BOOTSTRAP
   ========================================================================= */
function bindEvents() {
  // Primary navigation (top + mobile bottom bar)
  document.querySelectorAll('.tab[data-view]').forEach((btn) => {
    btn.addEventListener('click', () => switchView(btn.dataset.view));
  });
  window.addEventListener('hashchange', () => {
    const h = window.location.hash.replace('#', '');
    if (VIEWS.has(h) && h !== state.view) switchView(h, false);
  });

  // Language & Theme
  document.querySelectorAll('.seg-lang button').forEach((btn) => {
    btn.addEventListener('click', () => applyLanguage(btn.dataset.lang));
  });
  if ($('btnTheme')) {
    $('btnTheme').addEventListener('click', () => applyTheme(state.theme === 'dark' ? 'light' : 'dark'));
  }

  // Global manual refresh
  if ($('btnRefresh')) {
    $('btnRefresh').addEventListener('click', async () => {
      const ic = $('refreshIcon');
      if (ic) ic.classList.add('spin');
      try {
        await apiGet('/api/telemetry?refresh=true');
        await Promise.all([loadStatus(), loadTodayHistory(), loadCalendar(state.calMonth)]);
        toast(state.lang === 'th' ? 'อัปเดตข้อมูลสดเรียบร้อย' : 'Live telemetry updated', 'success');
      } finally {
        if (ic) ic.classList.remove('spin');
      }
    });
  }

  // Clickable flow nodes & KPI cards -> Detail sheet
  document.querySelectorAll('[data-detail]').forEach((el) => {
    el.addEventListener('click', () => openDetailSheet(el.dataset.detail));
    el.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openDetailSheet(el.dataset.detail);
      }
    });
  });
  if ($('btnSheetClose')) $('btnSheetClose').addEventListener('click', closeDetailSheet);
  if ($('sheetBackdrop')) $('sheetBackdrop').addEventListener('click', closeDetailSheet);
  if ($('btnSheetMore')) {
    $('btnSheetMore').addEventListener('click', () => {
      closeDetailSheet();
      switchView('device');
    });
  }

  // Calendar month navigation
  if ($('calPrev')) $('calPrev').addEventListener('click', () => loadCalendar(shiftMonth(state.calMonth, -1)));
  if ($('calNext')) $('calNext').addEventListener('click', () => loadCalendar(shiftMonth(state.calMonth, 1)));

  // Energy view date controls
  if ($('historyDate')) $('historyDate').addEventListener('change', (e) => loadHistory(e.target.value, false));
  if ($('btnPrevDay')) $('btnPrevDay').addEventListener('click', () => loadHistory(addDays(state.historyDate, -1), false));
  if ($('btnNextDay')) $('btnNextDay').addEventListener('click', () => loadHistory(addDays(state.historyDate, 1), false));
  if ($('btnToday')) $('btnToday').addEventListener('click', () => loadHistory(state.todayDate, false));
  if ($('btnSyncCloud')) $('btnSyncCloud').addEventListener('click', () => loadHistory(state.historyDate, true));

  // Device subtabs & search
  const panelMap = { programs: 'pnlPrograms', params: 'pnlParams', controls: 'pnlControls', modbus: 'pnlModbus' };
  document.querySelectorAll('.subtab[data-hw]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.hw;
      document.querySelectorAll('.subtab[data-hw]').forEach((b) => b.classList.toggle('is-active', b === btn));
      Object.entries(panelMap).forEach(([k, id]) => {
        if ($(id)) $(id).classList.toggle('is-active', k === target);
      });
    });
  });
  if ($('hwFilter')) $('hwFilter').addEventListener('change', renderDeviceCatalog);
  if ($('hwSearch')) {
    $('hwSearch').addEventListener('input', () => {
      renderDeviceCatalog();
      renderControlsCatalog();
    });
  }
  if ($('btnHwRefresh')) {
    $('btnHwRefresh').addEventListener('click', async () => {
      toast(state.lang === 'th' ? 'กำลังดึงข้อมูลรีจิสเตอร์…' : 'Refreshing device snapshot…', 'info');
      await Promise.all([loadHardware(), loadControls()]);
      toast(state.lang === 'th' ? 'อัปเดตข้อมูลอุปกรณ์แล้ว' : 'Device catalog updated', 'success');
    });
  }

  // Automation manual dispatch + confirmation modal
  document.querySelectorAll('[data-action]').forEach((btn) => {
    btn.addEventListener('click', () => askConfirmDispatch(btn.dataset.action));
  });
  if ($('btnConfirmCancel')) {
    $('btnConfirmCancel').addEventListener('click', () => {
      state.pendingConfirmAction = null;
      $('confirmModal').classList.add('hidden');
    });
  }
  if ($('btnConfirmGo')) {
    $('btnConfirmGo').addEventListener('click', async () => {
      const act = state.pendingConfirmAction;
      state.pendingConfirmAction = null;
      $('confirmModal').classList.add('hidden');
      if (act) await runManualAction(act);
    });
  }
  if ($('btnPoll')) {
    $('btnPoll').addEventListener('click', async () => {
      const res = await apiGet('/api/telemetry?refresh=true');
      showReceipt('GET /api/telemetry?refresh=true', res);
      await loadStatus();
    });
  }
  if ($('btnAuth')) {
    $('btnAuth').addEventListener('click', async () => {
      const res = await apiPost('/api/auth-test');
      showReceipt('POST /api/auth-test', res);
      toast(res.message || res.error || 'Done', res.success ? 'success' : 'error');
      await loadStatus();
    });
  }
  if ($('btnCmdClear')) $('btnCmdClear').addEventListener('click', () => $('cmdBox').classList.add('hidden'));

  // Activity filters & test alert
  ['logStatus', 'logAction'].forEach((id) => {
    if ($(id)) $(id).addEventListener('change', loadLogs);
  });
  let logTimer = null;
  if ($('logSearch')) {
    $('logSearch').addEventListener('input', () => {
      clearTimeout(logTimer);
      logTimer = setTimeout(loadLogs, 260);
    });
  }
  if ($('btnTestNotify')) {
    $('btnTestNotify').addEventListener('click', async () => {
      const res = await apiPost('/api/notify-test');
      toast(
        res.success
          ? (state.lang === 'th' ? 'ส่งข้อความทดสอบแล้ว' : 'Test alert delivered')
          : (state.lang === 'th' ? 'ไม่สามารถส่งแจ้งเตือนได้' : 'Alert delivery failed'),
        res.success ? 'success' : 'error'
      );
    });
  }

  // Optional API Key modal
  if ($('btnApiKey') && $('apiKeyModal')) {
    $('btnApiKey').addEventListener('click', () => {
      $('apiKeyInput').value = state.apiKey;
      $('apiKeyModal').classList.remove('hidden');
    });
  }
  if ($('btnKeyCancel')) $('btnKeyCancel').addEventListener('click', () => $('apiKeyModal').classList.add('hidden'));
  if ($('btnKeySave')) {
    $('btnKeySave').addEventListener('click', () => {
      state.apiKey = ($('apiKeyInput').value || '').trim();
      localStorage.setItem('helios_api_key', state.apiKey);
      $('apiKeyModal').classList.add('hidden');
      toast(state.lang === 'th' ? 'บันทึก API key แล้ว' : 'API key saved', 'success');
    });
  }

  // Global Escape handler
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeDetailSheet();
      if ($('confirmModal')) $('confirmModal').classList.add('hidden');
      if ($('apiKeyModal')) $('apiKeyModal').classList.add('hidden');
    }
  });
  document.addEventListener('visibilitychange', () => {
    flowScene.setPaused(document.hidden || state.view !== 'live');
  });
}

async function boot() {
  try {
    const qp = new URLSearchParams(window.location.search);
    if (qp.get('theme') === 'light' || qp.get('theme') === 'dark') state.theme = qp.get('theme');
    if (qp.get('lang') === 'th' || qp.get('lang') === 'en') state.lang = qp.get('lang');
  } catch (_e) {}
  applyTheme(state.theme);
  applyLanguage(state.lang);
  bindEvents();

  const initialHash = window.location.hash.replace('#', '');
  if (VIEWS.has(initialHash)) switchView(initialHash, false);

  updateClockAndSyncChip();
  setInterval(updateClockAndSyncChip, 1000);

  await Promise.all([
    loadStatus(),
    loadTodayHistory(),
    loadCalendar(state.calMonth),
  ]);

  setInterval(() => {
    if (document.hidden) return;
    loadStatus();
    if (state.view === 'live') {
      loadTodayHistory();
    } else if (state.view === 'energy') {
      loadHistory(state.historyDate, false);
    } else if (state.view === 'activity') {
      loadLogs();
    }
  }, 60000);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', boot);
} else {
  boot();
}
