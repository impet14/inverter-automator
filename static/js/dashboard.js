/* =========================================================================
   SolarOS SCADA — Frontend Controller
   Zero-dependency vanilla ES6 + Chart.js 4
   ========================================================================= */
(() => {
  'use strict';

  const BOOT = window.APP_BOOT || { timezone: 'Asia/Bangkok', todayDate: '', apiKeyRequired: false };

  const VIEW_TITLES = {
    overview: 'Overview & Live Energy Flow',
    analytics: 'Analytics, Charts & History',
    controls: 'Automation & Manual Controls',
    hardware: 'Hardware Parameters & Modbus Inspector',
    logs: 'Activity & Audit Logs',
    health: 'Platform Health, Free DB & Concerns',
  };

  const state = {
    activeView: 'overview',
    status: null,
    historyDate: BOOT.todayDate || new Date().toISOString().slice(0, 10),
    historyData: null,
    hardwareData: null,
    controlsData: null,
    logsData: null,
    hwSubtab: 'params',
    charts: {},
    apiKey: localStorage.getItem('solaros_api_key') || '',
  };

  const $ = (id) => document.getElementById(id);

  /* =======================================================================
     UTILITIES & SAFE DOM HELPERS
     ======================================================================= */
  function fmtNum(v, digits = 0, fallback = '--') {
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

  function showToast(msg, type = 'info') {
    const host = $('toastHost');
    if (!host) return;
    const div = document.createElement('div');
    div.className = `toast toast-${type}`;
    div.textContent = msg;
    host.appendChild(div);
    setTimeout(() => {
      div.style.opacity = '0';
      div.style.transition = 'opacity 0.25s ease';
      setTimeout(() => div.remove(), 260);
    }, 4200);
  }

  function authHeaders() {
    const h = { 'Accept': 'application/json' };
    if (state.apiKey) h['X-API-Key'] = state.apiKey;
    return h;
  }

  async function apiGet(url) {
    const res = await fetch(url, { headers: authHeaders() });
    const data = await res.json().catch(() => ({ success: false, error: `HTTP ${res.status}` }));
    if (!res.ok && !data.error) data.error = `HTTP ${res.status}`;
    return data;
  }

  async function apiPost(url, body = {}) {
    const res = await fetch(url, {
      method: 'POST',
      headers: { ...authHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({ success: false, error: `HTTP ${res.status}` }));
    if (!res.ok && !data.error) data.error = `HTTP ${res.status}`;
    return data;
  }

  function addDays(dateStr, delta) {
    const d = new Date(`${dateStr}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() + delta);
    return d.toISOString().slice(0, 10);
  }

  function shortTime(ts) {
    if (!ts) return '';
    return String(ts).slice(11, 16) || String(ts);
  }

  function badgeClassForStatus(st) {
    const s = String(st || '').toLowerCase();
    if (s === 'success') return 'badge-success';
    if (s === 'skipped') return 'badge-amber';
    return 'badge-danger';
  }

  function elWithText(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    el.textContent = text;
    return el;
  }

  /* =======================================================================
     THEME & NAVIGATION
     ======================================================================= */
  function initTheme() {
    const saved = localStorage.getItem('solaros_theme') || 'dark';
    applyTheme(saved);
    const btn = $('btnTheme');
    if (btn) {
      btn.addEventListener('click', () => {
        const cur = document.documentElement.getAttribute('data-theme') || 'dark';
        const next = cur === 'dark' ? 'light' : 'dark';
        applyTheme(next);
        localStorage.setItem('solaros_theme', next);
        if (state.historyData) {
          renderOverviewChart(state.historyData);
          renderAnalyticsCharts(state.historyData);
        }
      });
    }
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    const btn = $('btnTheme');
    if (btn) btn.textContent = theme === 'dark' ? '☀️' : '🌙';
  }

  function getChartColors() {
    const isLight = document.documentElement.getAttribute('data-theme') === 'light';
    return {
      grid: isLight ? 'rgba(15, 23, 42, 0.08)' : 'rgba(148, 163, 184, 0.12)',
      text: isLight ? '#475569' : '#94a3b8',
      tooltipBg: isLight ? '#0f172a' : '#0b1220',
    };
  }

  function switchView(viewName) {
    if (!VIEW_TITLES[viewName]) return;
    state.activeView = viewName;

    document.querySelectorAll('.nav-item').forEach((b) => {
      b.classList.toggle('active', b.dataset.view === viewName);
    });
    document.querySelectorAll('.view').forEach((v) => {
      v.classList.toggle('active', v.id === `view-${viewName}`);
    });
    setText('pageTitle', VIEW_TITLES[viewName]);
    closeMobileSidebar();

    if (viewName === 'analytics') {
      loadHistory(state.historyDate, false);
    } else if (viewName === 'hardware') {
      if (!state.hardwareData) loadHardware();
      if (!state.controlsData) loadControls();
    } else if (viewName === 'logs') {
      loadLogs();
    }
  }

  function closeMobileSidebar() {
    const sb = $('sidebar');
    const bd = $('sidebarBackdrop');
    if (sb) sb.classList.remove('open');
    if (bd) bd.classList.remove('open');
  }

  function initNavigation() {
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.addEventListener('click', () => switchView(btn.dataset.view));
    });
    document.querySelectorAll('[data-goto]').forEach((btn) => {
      btn.addEventListener('click', () => switchView(btn.dataset.goto));
    });

    const toggle = $('menuToggle');
    const bd = $('sidebarBackdrop');
    if (toggle) {
      toggle.addEventListener('click', () => {
        $('sidebar').classList.toggle('open');
        $('sidebarBackdrop').classList.toggle('open');
      });
    }
    if (bd) bd.addEventListener('click', closeMobileSidebar);
  }

  /* =======================================================================
     LOAD & RENDER STATUS + OVERVIEW + SVG ENERGY FLOW
     ======================================================================= */
  async function loadStatus() {
    try {
      const data = await apiGet('/api/status');
      state.status = data;
      renderStatus(data);
    } catch (err) {
      showToast(`Status fetch failed: ${err.message}`, 'error');
    }
  }

  function renderStatus(d) {
    if (!d) return;
    const t = d.telemetry || {};
    const temp = d.temperature || {};
    const energy = d.daily_energy || {};
    const warn = d.warnings || {};
    const mode = d.inverter_mode || {};
    const auth = d.auth || {};
    const bg = d.billing_gate || {};
    const guards = d.safety_guards || {};
    const db = d.database || {};
    const dev = d.device || {};

    // Topbar & Sidebar meta
    setText('liveClock', d.current_time_local || '--');
    setText('deviceSnPill', `SN: ${dev.sn || '--'}`);
    setText('sideUptime', d.uptime || '--');
    setText('sideDbEngine', (db.engine || 'sqlite').toUpperCase());

    const liveBadge = $('badgeLive');
    if (liveBadge) {
      liveBadge.className = `status-pill ${d.scheduler_thread_alive ? 'pill-online' : 'pill-neutral'}`;
      setText('badgeLiveText', d.scheduler_thread_alive ? '24/7 ACTIVE' : 'SCHEDULER CHECK');
    }
    setText('badgeAuth', `AUTH: ${auth.mode === 'dynamic_login' ? 'DYNAMIC SHA-1' : (auth.mode || '--').toUpperCase()}`);
    setText('badgeModeTop', `MODE: ${mode.icon || ''} ${mode.mode || 'Unknown'}`);

    // Thermal Advisory Banner & Nav Dot
    const banner = $('thermalBanner');
    const navDot = $('navConcernDot');
    const curTemp = temp.current_c;
    const warnT = temp.warning_threshold_c || 75;
    const critT = temp.critical_threshold_c || 85;
    if (banner && curTemp !== null && curTemp !== undefined && curTemp >= warnT) {
      banner.classList.remove('hidden');
      const isCrit = curTemp >= critT;
      banner.classList.toggle('critical', isCrit);
      setText('thermalBannerIcon', isCrit ? '🔥' : '⚠️');
      setText(
        'thermalBannerTitle',
        isCrit
          ? `CRITICAL Inverter Heat: ${curTemp}°C (Today Peak: ${temp.max_today_c ?? curTemp}°C)`
          : `High Inverter Temperature: ${curTemp}°C (Warn ≥ ${warnT}°C)`
      );
      setText(
        'thermalBannerDesc',
        isCrit
          ? `Reg 4557 is approaching the ~95–100°C Error 02 thermal trip limit. Clean dust filters, verify both cooling fans, and add external airflow.`
          : `Monitor midday ventilation while solar array is generating ${fmtNum(t.pv_power)} W.`
      );
      if (navDot) navDot.classList.remove('hidden');
    } else if (banner) {
      banner.classList.add('hidden');
      if (navDot) navDot.classList.toggle('hidden', (warn.count || 0) === 0);
    }

    // SVG Energy Flow Diagram
    renderEnergyFlow(t, temp, energy, warn, mode);

    // 6 KPI Cards
    const soc = t.battery_soc;
    const battV = t.battery_voltage;
    const chgA = t.battery_charge_current ?? 0;
    const disA = t.battery_discharge_current ?? 0;
    setText('kpiBattSoc', soc != null ? `${soc}%` : '--%');
    setText('kpiBattVolt', battV != null ? `${fmtNum(battV, 1)} V` : '-- V');
    const battBar = $('kpiBattProgress');
    if (battBar) battBar.style.width = `${Math.max(0, Math.min(100, Number(soc) || 0))}%`;
    setText('kpiBattCurrent', `Chg: ${fmtNum(chgA, 1)}A • Dis: ${fmtNum(disA, 1)}A`);
    setText('kpiBattGuard', `Guard: ${guards.battery_min_soc ?? 25}% / ${guards.battery_min_voltage ?? 44}V`);
    const battTag = $('kpiBattTag');
    if (battTag) {
      if (chgA > 0.5) { battTag.textContent = 'Charging'; battTag.className = 'badge badge-success'; }
      else if (disA > 0.5) { battTag.textContent = 'Discharging'; battTag.className = 'badge badge-amber'; }
      else { battTag.textContent = 'Standby'; battTag.className = 'badge badge-neutral'; }
    }

    const pvW = t.pv_power ?? 0;
    setText('kpiPvWatts', t.pv_power != null ? `${fmtNum(pvW)} W` : '-- W');
    setText('kpiPvVolt', t.pv_voltage != null ? `${fmtNum(t.pv_voltage, 1)} V` : '-- V');
    setText('kpiPvYieldBadge', `${fmtNum(energy.kwh ?? 0, 2)} kWh Today`);
    const pvBar = $('kpiPvProgress');
    if (pvBar) pvBar.style.width = `${Math.max(0, Math.min(100, (Number(pvW) / 6500) * 100))}%`;
    setText('kpiPvSource', energy.samples ? `${energy.samples} samples` : (energy.source || '--'));

    const loadW = t.load_power ?? 0;
    const loadPct = t.load_percent ?? 0;
    setText('kpiLoadWatts', t.load_power != null ? `${fmtNum(loadW)} W` : '-- W');
    setText('kpiLoadVa', t.load_apparent_power != null ? `${fmtNum(t.load_apparent_power)} VA` : '-- VA');
    setText('kpiLoadPctBadge', `${loadPct}% Load`);
    const loadBar = $('kpiLoadProgress');
    if (loadBar) loadBar.style.width = `${Math.max(0, Math.min(100, Number(loadPct) || 0))}%`;
    setText('kpiOutSpec', `Out: ${fmtNum(t.output_voltage, 1)}V / ${fmtNum(t.output_frequency, 1)}Hz`);

    // Thermal KPI
    const tempEl = $('kpiTempNow');
    setText('kpiTempNow', curTemp != null ? `${fmtNum(curTemp, 0)} °C` : '-- °C');
    setText('kpiBusVolt', temp.bus_voltage != null ? `Bus: ${fmtNum(temp.bus_voltage, 0)}V` : 'Bus: --V');
    setText(
      'kpiTempMinMax',
      temp.min_today_c != null
        ? `Today: ${fmtNum(temp.min_today_c, 0)} – ${fmtNum(temp.max_today_c, 0)} °C`
        : 'Today: --'
    );
    setText('kpiTempThresh', `Warn ${warnT}° / Crit ${critT}°`);

    const band = temp.band || 'unknown';
    const bandBadge = $('kpiTempBandBadge');
    const bandMap = {
      cool: ['COOL', 'badge-success', 'c-batt'],
      warm: ['WARM', 'badge-amber', 'c-pv'],
      warning: ['HIGH WARN', 'badge-amber', 'c-temp'],
      critical: ['CRITICAL', 'badge-danger', 'c-crit'],
      unknown: ['PENDING', 'badge-neutral', ''],
    };
    const [bLabel, bCls, numCls] = bandMap[band] || bandMap.unknown;
    if (bandBadge) { bandBadge.textContent = bLabel; bandBadge.className = `badge ${bCls}`; }
    if (tempEl) tempEl.className = `kpi-num ${numCls}`;
    const marker = $('thermalMarker');
    if (marker && curTemp != null) {
      // Scale 20°C..100°C -> 0..100%
      const pct = Math.max(0, Math.min(100, ((Number(curTemp) - 20) / 80) * 100));
      marker.style.left = `${pct}%`;
    }

    // Grid KPI
    setText('kpiGridVolt', t.grid_voltage != null ? `${fmtNum(t.grid_voltage, 1)} V` : '-- V');
    setText('kpiGridFreq', t.grid_frequency != null ? `${fmtNum(t.grid_frequency, 1)} Hz` : '-- Hz');
    const gBadge = $('kpiGridBadge');
    if (gBadge) {
      if (t.grid_online === true) { gBadge.textContent = 'ONLINE'; gBadge.className = 'badge badge-success'; }
      else if (t.grid_online === false) { gBadge.textContent = 'OFFLINE'; gBadge.className = 'badge badge-danger'; }
      else { gBadge.textContent = 'UNKNOWN'; gBadge.className = 'badge badge-neutral'; }
    }
    setText('kpiWarnCount', `${warn.count || 0} Active`);
    setText('kpiWorkState', t.working_state || '--');

    // Automation KPI
    setText('kpiModeName', `${mode.icon || ''} ${mode.mode || '--'}`);
    setText('kpiModeDesc', mode.description || '--');
    const bBadge = $('kpiBillingBadge');
    if (bBadge) {
      if (bg.billing_period_active) {
        bBadge.textContent = `Billing Day ${bg.current_day} (10:00)`;
        bBadge.className = 'badge badge-amber';
      } else {
        bBadge.textContent = `Normal Day ${bg.current_day || '--'} (04:00)`;
        bBadge.className = 'badge badge-success';
      }
    }
    const nextSolar = d.next_solar_run || {};
    const nextSbu = (d.next_scheduled_runs || {}).job_set_sbu || {};
    setText('kpiNextSolar', nextSolar.time_until ? `${nextSolar.next_run.slice(5, 16)} (${nextSolar.time_until})` : '--');
    setText('kpiNextSbu', nextSbu.time_until ? `${nextSbu.next_run.slice(5, 16)} (${nextSbu.time_until})` : '--');

    // Overview Recent Events
    renderOverviewEvents(d.recent_activities || []);

    // Automation View (Jobs, Timeline, Guards)
    renderControlsView(d);

    // Health View (Runtime & DB)
    renderHealthView(d);
  }

  function renderEnergyFlow(t, temp, energy, warn, mode) {
    const pvW = Number(t.pv_power || 0);
    const loadW = Number(t.load_power || 0);
    const chgA = Number(t.battery_charge_current || 0);
    const disA = Number(t.battery_discharge_current || 0);
    const battV = Number(t.battery_voltage || 0);
    const soc = Number(t.battery_soc || 0);
    const gridOnline = t.grid_online === true;

    setText('svgPvWatts', t.pv_power != null ? `${fmtNum(pvW)} W` : '-- W');
    setText('svgPvSub', `Voltage: ${fmtNum(t.pv_voltage, 1)} V`);
    setText('svgPvToday', `Today: ${fmtNum(energy.kwh ?? 0, 2)} kWh`);

    setText('svgGridStatus', gridOnline ? 'ONLINE' : (t.grid_online === false ? 'OFFLINE' : '--'));
    setText('svgGridVolt', `${fmtNum(t.grid_voltage, 1)} V • ${fmtNum(t.grid_frequency, 1)} Hz`);
    setText('svgGridWarn', `Warnings: ${warn.count || 0}`);

    setText('svgInvMode', mode.mode || '--');
    setText('svgInvState', t.working_state || 'Standby');
    setText('svgInvTemp', temp.current_c != null ? `🌡️ ${fmtNum(temp.current_c, 0)} °C` : '🌡️ -- °C');
    setText('svgBusVolt', temp.bus_voltage != null ? `DC Bus: ${fmtNum(temp.bus_voltage, 0)} V` : 'DC Bus: -- V');

    const tempBox = $('svgTempBox');
    if (tempBox) {
      tempBox.setAttribute('class', 'hub-temp-bg ' + (
        temp.band === 'critical' ? 'band-crit'
          : temp.band === 'warning' ? 'band-warn'
          : temp.band === 'cool' ? 'band-cool' : ''
      ));
    }

    setText('svgLoadWatts', t.load_power != null ? `${fmtNum(loadW)} W` : '-- W');
    setText('svgLoadVa', `${fmtNum(t.load_apparent_power)} VA • ${t.load_percent ?? '--'}% Cap`);
    setText('svgOutVolt', `Out: ${fmtNum(t.output_voltage, 1)} V / ${fmtNum(t.output_frequency, 1)} Hz`);

    setText('svgBattSoc', t.battery_soc != null ? `${soc}%` : '--%');
    setText('svgBattVolt', `${fmtNum(battV, 1)} V • +${fmtNum(chgA, 0)}A / -${fmtNum(disA, 0)}A`);
    const svgBar = $('svgBattBar');
    if (svgBar) svgBar.setAttribute('width', String(Math.round((Math.max(0, Math.min(100, soc)) / 100) * 164)));

    // Animated Flow Paths & Pills
    const pPv = $('pathPvToInv');
    const pGrid = $('pathGridToInv');
    const pLoad = $('pathInvToLoad');
    const pBatt = $('pathInvToBatt');

    if (pPv) pPv.setAttribute('class', `flow-line flow-pv ${pvW > 15 ? '' : 'idle'}`);
    setText('lblFlowPv', `${fmtNum(pvW)} W`);

    const workLower = String(t.working_state || '').toLowerCase();
    const gridActive = gridOnline && (workLower.includes('line') || (pvW < loadW && disA < 0.5));
    if (pGrid) pGrid.setAttribute('class', `flow-line flow-grid ${gridActive ? '' : 'idle'}`);
    setText('lblFlowGrid', gridOnline ? `${fmtNum(t.grid_voltage, 0)} V` : 'OFF');

    if (pLoad) pLoad.setAttribute('class', `flow-line flow-load ${loadW > 10 ? '' : 'idle'}`);
    setText('lblFlowLoad', `${fmtNum(loadW)} W`);

    if (pBatt) {
      if (chgA > 0.5) {
        pBatt.setAttribute('class', 'flow-line flow-batt');
        setText('lblFlowBatt', `+${fmtNum(chgA * battV)} W`);
      } else if (disA > 0.5) {
        pBatt.setAttribute('class', 'flow-line flow-batt reverse');
        setText('lblFlowBatt', `-${fmtNum(disA * battV)} W`);
      } else {
        pBatt.setAttribute('class', 'flow-line flow-batt idle');
        setText('lblFlowBatt', 'Idle');
      }
    }
  }

  function renderOverviewEvents(logs) {
    const box = $('overviewEvents');
    if (!box) return;
    box.textContent = '';
    if (!logs || !logs.length) {
      box.appendChild(elWithText('div', 'empty-state', 'No automation events recorded yet.'));
      return;
    }
    logs.slice(0, 6).forEach((l) => {
      const item = document.createElement('div');
      item.className = 'event-item';
      const top = document.createElement('div');
      top.className = 'event-top';
      const left = document.createElement('div');
      left.style.display = 'flex';
      left.style.gap = '6px';
      left.style.alignItems = 'center';
      left.appendChild(elWithText('span', `badge ${badgeClassForStatus(l.status)}`, (l.status || '').toUpperCase()));
      left.appendChild(elWithText('strong', 'mono-sm', l.action || ''));
      top.appendChild(left);
      top.appendChild(elWithText('span', 'mono-xs', l.timestamp || l.ts || ''));
      item.appendChild(top);
      item.appendChild(elWithText('div', 'event-msg', l.message || ''));
      box.appendChild(item);
    });
  }

  /* =======================================================================
     HISTORY & CHARTS (OVERVIEW + ANALYTICS)
     ======================================================================= */
  async function loadHistory(dateStr, forceRefresh = false) {
    const dt = dateStr || state.historyDate;
    state.historyDate = dt;
    const dateInput = $('historyDate');
    if (dateInput) dateInput.value = dt;
    const exp = $('btnExportTelemetry');
    if (exp) exp.href = `/api/export/csv?type=telemetry&date=${encodeURIComponent(dt)}`;

    try {
      const data = await apiGet(`/api/history?date=${encodeURIComponent(dt)}&refresh=${forceRefresh ? 'true' : 'false'}`);
      state.historyData = data;
      renderHistoryStats(data);
      if (dt === (BOOT.todayDate || state.historyDate)) {
        renderOverviewChart(data);
      }
      renderAnalyticsCharts(data);
      if (forceRefresh) {
        const bf = data.backfill || {};
        showToast(`Synced ${data.count || 0} points for ${dt} (${bf.solar_kwh ?? 0} kWh)`, 'success');
      }
    } catch (err) {
      showToast(`History load failed: ${err.message}`, 'error');
    }
  }

  function renderHistoryStats(data) {
    const pts = data.points || [];
    const sum = data.day_summary || {};
    setText('historySourceTag', `${pts.length} samples • ${(data.database || {}).engine || 'sqlite'}`);

    const pvVals = pts.map((p) => p.pv_power).filter((v) => v != null);
    const loadVals = pts.map((p) => p.load_power).filter((v) => v != null);
    const tempVals = pts.map((p) => p.inverter_temp_c).filter((v) => v != null);
    const socVals = pts.map((p) => p.battery_soc).filter((v) => v != null);
    const voltVals = pts.map((p) => p.battery_voltage).filter((v) => v != null);

    const peakPv = sum.peak_pv_w ?? (pvVals.length ? Math.max(...pvVals) : null);
    const peakLoad = sum.peak_load_w ?? (loadVals.length ? Math.max(...loadVals) : null);
    const minT = sum.min_temp_c ?? (tempVals.length ? Math.min(...tempVals) : null);
    const maxT = sum.max_temp_c ?? (tempVals.length ? Math.max(...tempVals) : null);
    const minSoc = sum.min_soc ?? (socVals.length ? Math.min(...socVals) : null);
    const maxSoc = sum.max_soc ?? (socVals.length ? Math.max(...socVals) : null);
    const minV = sum.min_batt_v ?? (voltVals.length ? Math.min(...voltVals) : null);
    const maxV = sum.max_batt_v ?? (voltVals.length ? Math.max(...voltVals) : null);

    setText('anSolarKwh', sum.solar_kwh != null ? `${fmtNum(sum.solar_kwh, 2)} kWh` : '-- kWh');
    setText('anPeakPv', peakPv != null ? `${fmtNum(peakPv)} W` : '-- W');
    setText('anPeakLoad', peakLoad != null ? `${fmtNum(peakLoad)} W` : '-- W');
    setText('anTempRange', minT != null ? `${fmtNum(minT, 0)} – ${fmtNum(maxT, 0)} °C` : 'Live Poll Only');
    setText('anSocRange', minSoc != null ? `${minSoc}% – ${maxSoc}%` : '--%');
    setText('anVoltRange', minV != null ? `${fmtNum(minV, 1)} – ${fmtNum(maxV, 1)} V` : '-- V');
  }

  function makeOrReplaceChart(key, canvasId, config) {
    if (typeof Chart === 'undefined') return;
    const canvas = $(canvasId);
    if (!canvas) return;
    if (state.charts[key]) {
      state.charts[key].destroy();
    }
    state.charts[key] = new Chart(canvas.getContext('2d'), config);
  }

  function renderOverviewChart(data) {
    const pts = data.points || [];
    const c = getChartColors();
    const labels = pts.map((p) => shortTime(p.ts));
    setText('ovChartSub', `${data.date} • ${pts.length} data points (PV W, Load W, Battery SOC %)`);

    makeOrReplaceChart('overview', 'chartOverview', {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Solar PV (W)',
            data: pts.map((p) => p.pv_power),
            borderColor: '#f59e0b',
            backgroundColor: 'rgba(245, 158, 11, 0.16)',
            fill: true,
            tension: 0.3,
            pointRadius: 0,
            borderWidth: 2,
            yAxisID: 'y',
          },
          {
            label: 'Home Load (W)',
            data: pts.map((p) => p.load_power),
            borderColor: '#06b6d4',
            backgroundColor: 'rgba(6, 182, 212, 0.10)',
            fill: true,
            tension: 0.3,
            pointRadius: 0,
            borderWidth: 2,
            yAxisID: 'y',
          },
          {
            label: 'Battery SOC (%)',
            data: pts.map((p) => p.battery_soc),
            borderColor: '#10b981',
            borderDash: [4, 3],
            tension: 0.25,
            pointRadius: 0,
            borderWidth: 2,
            yAxisID: 'y1',
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { labels: { color: c.text, boxWidth: 12, font: { size: 11 } } },
        },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 10 }, grid: { color: c.grid } },
          y: {
            position: 'left',
            beginAtZero: true,
            ticks: { color: c.text },
            grid: { color: c.grid },
            title: { display: true, text: 'Watts (W)', color: c.text, font: { size: 11 } },
          },
          y1: {
            position: 'right',
            min: 0,
            max: 100,
            ticks: { color: '#10b981' },
            grid: { drawOnChartArea: false },
            title: { display: true, text: 'SOC %', color: '#10b981', font: { size: 11 } },
          },
        },
      },
    });
  }

  function renderAnalyticsCharts(data) {
    const pts = data.points || [];
    const sums = data.daily_summaries || [];
    const c = getChartColors();
    const labels = pts.map((p) => shortTime(p.ts));

    // Chart 1: PV vs Load Power
    makeOrReplaceChart('power', 'chartPower', {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Solar PV (W)',
            data: pts.map((p) => p.pv_power),
            borderColor: '#f59e0b',
            backgroundColor: 'rgba(245, 158, 11, 0.2)',
            fill: true,
            tension: 0.3,
            pointRadius: 0,
            borderWidth: 2,
          },
          {
            label: 'Home Load (W)',
            data: pts.map((p) => p.load_power),
            borderColor: '#06b6d4',
            backgroundColor: 'rgba(6, 182, 212, 0.14)',
            fill: true,
            tension: 0.3,
            pointRadius: 0,
            borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 12 } } },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 12 }, grid: { color: c.grid } },
          y: { beginAtZero: true, ticks: { color: c.text }, grid: { color: c.grid } },
        },
      },
    });

    // Chart 2: Battery SOC & Voltage
    makeOrReplaceChart('battery', 'chartBattery', {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Battery SOC (%)',
            data: pts.map((p) => p.battery_soc),
            borderColor: '#10b981',
            backgroundColor: 'rgba(16, 185, 129, 0.14)',
            fill: true,
            tension: 0.25,
            pointRadius: 0,
            borderWidth: 2,
            yAxisID: 'y',
          },
          {
            label: 'Battery Voltage (V)',
            data: pts.map((p) => p.battery_voltage),
            borderColor: '#3b82f6',
            tension: 0.25,
            pointRadius: 0,
            borderWidth: 2,
            yAxisID: 'y1',
          },
          {
            label: 'Guard 44.0V',
            data: labels.map(() => 44.0),
            borderColor: 'rgba(249, 115, 22, 0.65)',
            borderDash: [6, 4],
            pointRadius: 0,
            borderWidth: 1.5,
            yAxisID: 'y1',
          },
          {
            label: 'HW Comeback 43.0V',
            data: labels.map(() => 43.0),
            borderColor: 'rgba(239, 68, 68, 0.65)',
            borderDash: [4, 4],
            pointRadius: 0,
            borderWidth: 1.5,
            yAxisID: 'y1',
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 12 } } },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 12 }, grid: { color: c.grid } },
          y: {
            position: 'left',
            min: 0,
            max: 100,
            ticks: { color: '#10b981' },
            grid: { color: c.grid },
            title: { display: true, text: 'SOC %', color: '#10b981', font: { size: 11 } },
          },
          y1: {
            position: 'right',
            suggestedMin: 41,
            suggestedMax: 58,
            ticks: { color: '#3b82f6' },
            grid: { drawOnChartArea: false },
            title: { display: true, text: 'Voltage (V)', color: '#3b82f6', font: { size: 11 } },
          },
        },
      },
    });

    // Chart 3: Thermal (°C) & Grid Voltage (V)
    makeOrReplaceChart('thermalGrid', 'chartThermalGrid', {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Inverter Temp (°C, Reg 4557)',
            data: pts.map((p) => p.inverter_temp_c),
            borderColor: '#f97316',
            backgroundColor: 'rgba(249, 115, 22, 0.18)',
            fill: true,
            spanGaps: true,
            tension: 0.25,
            pointRadius: 2.5,
            borderWidth: 2.5,
            yAxisID: 'y',
          },
          {
            label: 'Warn 75°C',
            data: labels.map(() => 75),
            borderColor: 'rgba(245, 158, 11, 0.7)',
            borderDash: [5, 5],
            pointRadius: 0,
            borderWidth: 1.5,
            yAxisID: 'y',
          },
          {
            label: 'Critical 85°C',
            data: labels.map(() => 85),
            borderColor: 'rgba(239, 68, 68, 0.8)',
            borderDash: [4, 4],
            pointRadius: 0,
            borderWidth: 1.5,
            yAxisID: 'y',
          },
          {
            label: 'Grid Voltage (V)',
            data: pts.map((p) => p.grid_voltage),
            borderColor: '#8b5cf6',
            tension: 0.2,
            pointRadius: 0,
            borderWidth: 1.8,
            yAxisID: 'y1',
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 12 } } },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 12 }, grid: { color: c.grid } },
          y: {
            position: 'left',
            suggestedMin: 20,
            suggestedMax: 100,
            ticks: { color: '#f97316' },
            grid: { color: c.grid },
            title: { display: true, text: 'Temp (°C)', color: '#f97316', font: { size: 11 } },
          },
          y1: {
            position: 'right',
            suggestedMin: 180,
            suggestedMax: 260,
            ticks: { color: '#8b5cf6' },
            grid: { drawOnChartArea: false },
            title: { display: true, text: 'Grid (V)', color: '#8b5cf6', font: { size: 11 } },
          },
        },
      },
    });

    // Chart 4: Multi-Day Solar Yield (kWh) & Peak Temp (°C)
    makeOrReplaceChart('multiDay', 'chartMultiDay', {
      type: 'bar',
      data: {
        labels: sums.map((s) => s.date),
        datasets: [
          {
            type: 'bar',
            label: 'Daily Solar Yield (kWh)',
            data: sums.map((s) => s.solar_kwh),
            backgroundColor: 'rgba(245, 158, 11, 0.72)',
            borderColor: '#f59e0b',
            borderRadius: 6,
            yAxisID: 'y',
          },
          {
            type: 'line',
            label: 'Peak Temp (°C)',
            data: sums.map((s) => s.max_temp_c),
            borderColor: '#ef4444',
            backgroundColor: '#ef4444',
            tension: 0.25,
            borderWidth: 2.5,
            pointRadius: 4,
            yAxisID: 'y1',
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 12 } } },
        scales: {
          x: { ticks: { color: c.text }, grid: { color: c.grid } },
          y: {
            position: 'left',
            beginAtZero: true,
            ticks: { color: '#f59e0b' },
            grid: { color: c.grid },
            title: { display: true, text: 'Solar kWh', color: '#f59e0b', font: { size: 11 } },
          },
          y1: {
            position: 'right',
            suggestedMin: 20,
            suggestedMax: 100,
            ticks: { color: '#ef4444' },
            grid: { drawOnChartArea: false },
            title: { display: true, text: 'Peak °C', color: '#ef4444', font: { size: 11 } },
          },
        },
      },
    });
  }

  /* =======================================================================
     AUTOMATION, TIMELINE & MANUAL CONTROLS
     ======================================================================= */
  function renderControlsView(d) {
    const bg = d.billing_gate || {};
    const tlBadge = $('timelineStatusBadge');
    if (tlBadge) {
      if (bg.billing_period_active) {
        tlBadge.textContent = `Billing Period Active (Day ${bg.current_day} → 10:00 Solar)`;
        tlBadge.className = 'badge badge-amber';
      } else {
        tlBadge.textContent = `Normal Schedule Active (Day ${bg.current_day} → 04:00 Solar)`;
        tlBadge.className = 'badge badge-success';
      }
    }

    // Position red "now" marker on 24h timeline based on local time string HH:MM
    const m = String(d.current_time_local || '').match(/(\d{2}):(\d{2})/);
    if (m) {
      const mins = parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
      const pct = `${((mins / 1440) * 100).toFixed(2)}%`;
      const n1 = $('tlMarkerNormal');
      const n2 = $('tlMarkerBilling');
      if (n1) n1.style.left = pct;
      if (n2) n2.style.left = pct;
    }

    // Jobs Table
    const alive = $('schedAlivePill');
    if (alive) {
      alive.textContent = d.scheduler_thread_alive ? 'Thread Alive' : 'Stopped';
      alive.className = `badge ${d.scheduler_thread_alive ? 'badge-success' : 'badge-danger'}`;
    }
    const tbody = $('jobsTableBody');
    if (tbody) {
      tbody.textContent = '';
      const jobs = Object.values(d.next_scheduled_runs || {});
      if (!jobs.length) {
        const tr = document.createElement('tr');
        const td = elWithText('td', 'empty-cell', 'No scheduled jobs found');
        td.colSpan = 3;
        tr.appendChild(td);
        tbody.appendChild(tr);
      } else {
        jobs.forEach((j) => {
          const tr = document.createElement('tr');
          tr.appendChild(elWithText('td', '', j.name || '--'));
          tr.appendChild(elWithText('td', 'mono-sm', j.next_run || '--'));
          const tdC = document.createElement('td');
          tdC.appendChild(elWithText('span', 'badge badge-cyan', j.time_until || '--'));
          tr.appendChild(tdC);
          tbody.appendChild(tr);
        });
      }
    }

    // Safety Guards Matrix
    const g = d.safety_guards || {};
    const gm = $('guardsMatrix');
    if (gm) {
      renderKvGrid(gm, [
        ['Smart Battery Guard', g.battery_guard_enabled ? `ON (≤ ${g.battery_min_soc}% or ≤ ${g.battery_min_voltage}V)` : 'DISABLED'],
        ['Battery Guard Cooldown', `${g.battery_guard_cooldown_min ?? 60} min (Streak: ${g.low_battery_streak ?? 0}/2)`],
        ['2-Tier Thermal Guard', g.temp_alert_enabled ? `ON (Warn ≥ ${g.temp_warning_c}°C / Crit ≥ ${g.temp_critical_c}°C)` : 'DISABLED'],
        ['Thermal Alert Cooldown', `${g.temp_cooldown_min ?? 30} min (Recovery ≤ ${(g.temp_warning_c || 75) - 7}°C)`],
        ['Grid Outage LINE Alert', g.grid_alert_enabled ? 'ENABLED' : 'DISABLED'],
        ['Inverter Fault/Warn Alert', g.fault_alert_enabled ? 'ENABLED' : 'DISABLED'],
      ]);
    }
  }

  async function executeManualAction(action) {
    const force = Boolean($('chkForceBilling') && $('chkForceBilling').checked);
    showToast(`Sending command: ${action}...`, 'info');
    try {
      const res = await apiPost('/api/trigger', { action, force });
      showCommandOutput(`POST /api/trigger (${action}, force=${force})`, res);
      if (res.skipped) {
        showToast(res.reason || 'Skipped by billing gate', 'warn');
      } else if (res.success) {
        showToast(`Command '${action}' succeeded!`, 'success');
      } else {
        showToast(`Command '${action}' failed: ${res.error || 'Check output'}`, 'error');
      }
      await loadStatus();
    } catch (err) {
      showToast(`Action error: ${err.message}`, 'error');
    }
  }

  function showCommandOutput(title, payload) {
    const box = $('cmdOutputBox');
    if (!box) return;
    box.classList.remove('hidden');
    setText('cmdOutputTitle', title);
    setText('cmdOutputPre', JSON.stringify(payload, null, 2));
  }

  /* =======================================================================
     HARDWARE & MODBUS INSPECTOR
     ======================================================================= */
  async function loadHardware() {
    try {
      const data = await apiGet('/api/hardware');
      state.hardwareData = data;
      renderHardware();
    } catch (err) {
      showToast(`Hardware snapshot failed: ${err.message}`, 'error');
    }
  }

  async function loadControls() {
    try {
      const data = await apiGet('/api/controls');
      state.controlsData = data;
      renderControlsTable();
    } catch (err) {
      showToast(`Controls schema failed: ${err.message}`, 'error');
    }
  }

  function renderHardware() {
    const d = state.hardwareData;
    if (!d) return;
    const q = ($('hwSearch') ? $('hwSearch').value : '').trim().toLowerCase();
    const dev = d.device || {};

    setText('cntParams', String(d.param_count ?? 0));
    setText('cntModbus', String(d.modbus_count ?? 0));
    const snEl = $('hwMetaSn');
    if (snEl) snEl.textContent = `SN: ${dev.sn || '--'}`;
    const pnEl = $('hwMetaPn');
    if (pnEl) pnEl.textContent = `PN: ${dev.pn || '--'}`;
    const dvEl = $('hwMetaDev');
    if (dvEl) dvEl.textContent = `DEVCODE: ${dev.devcode || '--'} • ADDR: ${dev.devaddr || '--'}`;
    const tsEl = $('hwMetaTs');
    if (tsEl) tsEl.textContent = `Snapshot: ${d.timestamp || 'Live'}`;

    // Categories Grid
    const grid = $('hwCategoriesGrid');
    if (grid) {
      grid.textContent = '';
      const cats = d.categories || {};
      let shown = 0;
      Object.entries(cats).forEach(([catName, items]) => {
        const filtered = (items || []).filter((it) => {
          if (!q) return true;
          return (
            String(it.name || '').toLowerCase().includes(q) ||
            String(it.val || '').toLowerCase().includes(q) ||
            catName.toLowerCase().includes(q)
          );
        });
        if (!filtered.length) return;
        shown += filtered.length;

        const card = document.createElement('div');
        card.className = 'card';
        const head = document.createElement('div');
        head.className = 'card-header';
        head.appendChild(elWithText('h3', 'card-title', catName));
        head.appendChild(elWithText('span', 'badge badge-neutral', `${filtered.length}`));
        card.appendChild(head);

        filtered.forEach((it) => {
          const row = document.createElement('div');
          row.className = 'hw-param-row';
          row.appendChild(elWithText('span', 'hw-param-name', it.name || ''));
          const valStr = it.unit ? `${it.val} ${it.unit}` : String(it.val ?? '');
          row.appendChild(elWithText('span', 'hw-param-val', valStr));
          card.appendChild(row);
        });
        grid.appendChild(card);
      });
      if (!shown) {
        grid.appendChild(elWithText('div', 'card empty-state', 'No matching hardware parameters.'));
      }
    }

    // Raw Modbus Table
    const mBody = $('hwModbusBody');
    if (mBody) {
      mBody.textContent = '';
      const regs = (d.modbus_registers || []).filter((r) => {
        if (!q) return true;
        return (
          String(r.register).includes(q) ||
          String(r.hex || '').toLowerCase().includes(q) ||
          String(r.label || '').toLowerCase().includes(q)
        );
      });
      if (!regs.length) {
        const tr = document.createElement('tr');
        const td = elWithText('td', 'empty-cell', 'No matching Modbus registers.');
        td.colSpan = 5;
        tr.appendChild(td);
        mBody.appendChild(tr);
      } else {
        regs.forEach((r) => {
          const tr = document.createElement('tr');
          if (r.register === 4557 || r.register === 4517 || r.register === 4535) {
            tr.className = 'row-highlight';
          }
          tr.appendChild(elWithText('td', 'mono-sm', String(r.register)));
          tr.appendChild(elWithText('td', 'mono-sm', r.hex || ''));
          tr.appendChild(elWithText('td', 'mono-sm', String(r.dec)));
          tr.appendChild(elWithText('td', '', r.label || ''));
          tr.appendChild(elWithText('td', 'mono-xs', r.unit || ''));
          mBody.appendChild(tr);
        });
      }
    }
  }

  function renderControlsTable() {
    const d = state.controlsData;
    const body = $('hwControlsBody');
    if (!d || !body) return;
    setText('cntControls', String(d.count ?? 0));
    const q = ($('hwSearch') ? $('hwSearch').value : '').trim().toLowerCase();
    const fields = (d.fields || []).filter((f) => {
      if (!q) return true;
      return (
        String(f.id || '').toLowerCase().includes(q) ||
        String(f.name || '').toLowerCase().includes(q) ||
        String(f.options_summary || '').toLowerCase().includes(q)
      );
    });
    body.textContent = '';
    if (!fields.length) {
      const tr = document.createElement('tr');
      const td = elWithText('td', 'empty-cell', 'No matching controllable fields.');
      td.colSpan = 4;
      tr.appendChild(td);
      body.appendChild(tr);
      return;
    }
    fields.forEach((f) => {
      const tr = document.createElement('tr');
      tr.appendChild(elWithText('td', 'mono-sm', f.id || ''));
      tr.appendChild(elWithText('td', '', f.name || ''));
      tr.appendChild(elWithText('td', 'mono-sm', String(f.options_count ?? 0)));
      tr.appendChild(elWithText('td', 'mono-xs', f.options_summary || ''));
      body.appendChild(tr);
    });
  }

  /* =======================================================================
     ACTIVITY & AUDIT LOGS
     ======================================================================= */
  async function loadLogs() {
    const status = $('logFilterStatus') ? $('logFilterStatus').value : '';
    const action = $('logFilterAction') ? $('logFilterAction').value : '';
    const q = $('logSearch') ? $('logSearch').value.trim() : '';
    const params = new URLSearchParams({ limit: '150' });
    if (status) params.set('status', status);
    if (action) params.set('action', action);
    if (q) params.set('q', q);

    try {
      const data = await apiGet(`/api/logs?${params.toString()}`);
      state.logsData = data;
      renderLogsTable(data.logs || []);
      setText('logCountBadge', `${data.count || 0} rows`);
    } catch (err) {
      showToast(`Failed to load logs: ${err.message}`, 'error');
    }
  }

  function renderLogsTable(rows) {
    const body = $('logsTableBody');
    if (!body) return;
    body.textContent = '';
    if (!rows.length) {
      const tr = document.createElement('tr');
      const td = elWithText('td', 'empty-cell', 'No matching audit logs found.');
      td.colSpan = 5;
      tr.appendChild(td);
      body.appendChild(tr);
      return;
    }
    rows.forEach((r) => {
      const tr = document.createElement('tr');
      tr.appendChild(elWithText('td', 'mono-sm', r.ts || r.timestamp || ''));
      tr.appendChild(elWithText('td', 'mono-sm', r.action || ''));
      tr.appendChild(elWithText('td', 'mono-xs', r.trigger_type || r.trigger || ''));
      const tdSt = document.createElement('td');
      tdSt.appendChild(elWithText('span', `badge ${badgeClassForStatus(r.status)}`, (r.status || '').toUpperCase()));
      tr.appendChild(tdSt);
      tr.appendChild(elWithText('td', '', r.message || ''));
      body.appendChild(tr);
    });
  }

  /* =======================================================================
     PLATFORM HEALTH & FREE DB DIAGNOSTICS
     ======================================================================= */
  function renderKvGrid(container, pairs) {
    container.textContent = '';
    pairs.forEach(([k, v]) => {
      const box = document.createElement('div');
      box.className = 'kv-box';
      box.appendChild(elWithText('div', 'kv-k', k));
      box.appendChild(elWithText('div', 'kv-v', String(v ?? '--')));
      container.appendChild(box);
    });
  }

  function renderHealthView(d) {
    const rt = $('healthRuntimeGrid');
    const auth = d.auth || {};
    if (rt) {
      renderKvGrid(rt, [
        ['Service Uptime', d.uptime || '--'],
        ['Gunicorn Worker PID', d.worker_pid || '--'],
        ['Scheduler Thread', d.scheduler_thread_alive ? 'ALIVE (Healthy)' : 'INACTIVE'],
        ['External Pings (/ping)', `${d.external_pings_received ?? 0} (${d.last_external_source || 'Waiting'})`],
        ['Last External Ping', d.last_external_ping || 'None yet'],
        ['Internal Health Checks', d.internal_health_checks ?? 0],
        ['Auth Mode', auth.label || auth.mode || '--'],
        ['Auth Session Cached', auth.session_cached ? `Yes (TTL ${Math.round((auth.session_ttl_seconds || 0) / 60)}m)` : 'No'],
      ]);
    }

    const db = d.database || {};
    const dbBadge = $('healthDbBadge');
    if (dbBadge) {
      dbBadge.textContent = db.engine === 'postgresql' ? 'PostgreSQL (Permanent)' : 'SQLite + Cloud Backfill';
      dbBadge.className = `badge ${db.engine === 'postgresql' ? 'badge-success' : 'badge-cyan'}`;
    }
    const dbGrid = $('healthDbGrid');
    if (dbGrid) {
      renderKvGrid(dbGrid, [
        ['Active Engine', (db.engine || 'sqlite').toUpperCase()],
        ['Storage Target', db.location || '--'],
        ['Telemetry Rows', fmtNum(db.telemetry_rows ?? 0)],
        ['Audit Log Rows', fmtNum(db.activity_log_rows ?? 0)],
        ['Daily Summary Days', fmtNum(db.daily_summary_rows ?? 0)],
        ['DB Size / Date Span', `${db.size_kb != null ? db.size_kb + ' KB' : 'Cloud'} (${db.earliest_date || '--'} → ${db.latest_date || '--'})`],
      ]);
    }
  }

  /* =======================================================================
     EVENT BINDINGS & BOOTSTRAP
     ======================================================================= */
  function initBindings() {
    // Sync Live Button
    const btnRefresh = $('btnRefreshAll');
    if (btnRefresh) {
      btnRefresh.addEventListener('click', async () => {
        const sp = $('refreshSpinner');
        if (sp) sp.classList.add('spin');
        try {
          await apiGet('/api/telemetry?refresh=true');
          await loadStatus();
          await loadHistory(state.historyDate, false);
          showToast('Live telemetry & Modbus sensors synced!', 'success');
        } catch (err) {
          showToast(`Sync failed: ${err.message}`, 'error');
        } finally {
          if (sp) sp.classList.remove('spin');
        }
      });
    }

    // Analytics Date Controls
    const dateInput = $('historyDate');
    if (dateInput) dateInput.addEventListener('change', () => loadHistory(dateInput.value, false));
    const prevBtn = $('btnPrevDay');
    if (prevBtn) prevBtn.addEventListener('click', () => loadHistory(addDays(state.historyDate, -1), false));
    const nextBtn = $('btnNextDay');
    if (nextBtn) nextBtn.addEventListener('click', () => loadHistory(addDays(state.historyDate, 1), false));
    const todayBtn = $('btnToday');
    if (todayBtn) todayBtn.addEventListener('click', () => loadHistory(BOOT.todayDate || new Date().toISOString().slice(0, 10), false));
    const syncCloudBtn = $('btnSyncCloudDay');
    if (syncCloudBtn) syncCloudBtn.addEventListener('click', () => loadHistory(state.historyDate, true));

    // Manual Control Buttons
    document.querySelectorAll('[data-action]').forEach((btn) => {
      btn.addEventListener('click', () => executeManualAction(btn.dataset.action));
    });
    const btnCtrlTel = $('btnCtrlTelemetry');
    if (btnCtrlTel) {
      btnCtrlTel.addEventListener('click', async () => {
        showToast('Polling live cloud + Modbus telemetry...', 'info');
        const res = await apiGet('/api/telemetry?refresh=true');
        showCommandOutput('GET /api/telemetry?refresh=true', res);
        await loadStatus();
      });
    }
    const btnCtrlAuth = $('btnCtrlAuthTest');
    if (btnCtrlAuth) {
      btnCtrlAuth.addEventListener('click', async () => {
        showToast('Refreshing Dynamic SHA-1 session...', 'info');
        const res = await apiPost('/api/auth-test');
        showCommandOutput('POST /api/auth-test', res);
        showToast(res.message || res.error || 'Auth check complete', res.success ? 'success' : 'error');
        await loadStatus();
      });
    }
    const btnClear = $('btnClearCmd');
    if (btnClear) btnClear.addEventListener('click', () => $('cmdOutputBox').classList.add('hidden'));

    // Hardware Sub-tabs & Search
    document.querySelectorAll('.subtab').forEach((btn) => {
      btn.addEventListener('click', () => {
        const target = btn.dataset.hwtab;
        state.hwSubtab = target;
        document.querySelectorAll('.subtab').forEach((b) => b.classList.toggle('active', b === btn));
        $('hwPanelParams').classList.toggle('active', target === 'params');
        $('hwPanelControls').classList.toggle('active', target === 'controls');
        $('hwPanelModbus').classList.toggle('active', target === 'modbus');
      });
    });
    const hwSearch = $('hwSearch');
    if (hwSearch) {
      hwSearch.addEventListener('input', () => {
        renderHardware();
        renderControlsTable();
      });
    }
    const btnHwRef = $('btnRefreshHw');
    if (btnHwRef) {
      btnHwRef.addEventListener('click', async () => {
        showToast('Fetching live 60-param + 61-register Modbus snapshot...', 'info');
        await Promise.all([loadHardware(), loadControls()]);
        showToast('Hardware snapshot updated!', 'success');
      });
    }

    // Logs Filter Controls
    ['logFilterStatus', 'logFilterAction'].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener('change', loadLogs);
    });
    let searchTimer = null;
    const logSearch = $('logSearch');
    if (logSearch) {
      logSearch.addEventListener('input', () => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(loadLogs, 300);
      });
    }
    const btnRefLogs = $('btnRefreshLogs');
    if (btnRefLogs) btnRefLogs.addEventListener('click', loadLogs);

    // API Key Modal
    const btnKey = $('btnApiKey');
    const modal = $('apiKeyModal');
    if (btnKey && modal) {
      btnKey.addEventListener('click', () => {
        $('apiKeyInput').value = state.apiKey;
        modal.classList.remove('hidden');
      });
      $('btnCancelKey').addEventListener('click', () => modal.classList.add('hidden'));
      $('btnSaveKey').addEventListener('click', () => {
        state.apiKey = $('apiKeyInput').value.trim();
        localStorage.setItem('solaros_api_key', state.apiKey);
        modal.classList.add('hidden');
        showToast('API key saved in browser storage', 'success');
      });
    }
  }

  async function boot() {
    initTheme();
    initNavigation();
    initBindings();

    await loadStatus();
    await loadHistory(state.historyDate, false);

    // Silent background auto-refresh every 60 seconds
    setInterval(() => {
      if (document.hidden) return;
      loadStatus();
      if (state.activeView === 'overview' || state.activeView === 'analytics') {
        loadHistory(state.historyDate, false);
      } else if (state.activeView === 'logs') {
        loadLogs();
      }
    }, 60000);
  }

  document.addEventListener('DOMContentLoaded', boot);
})();
