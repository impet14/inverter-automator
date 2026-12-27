/* =========================================================================
   HELIOS SCADA — Precision Instrument Controller
   Vanilla ES6 + Chart.js 4 | Zero UI Emojis | Interactive Hardware Drawer
   ========================================================================= */
(() => {
  'use strict';

  const BOOT = window.APP_BOOT || { timezone: 'Asia/Bangkok', todayDate: '', apiKeyRequired: false };

  const VIEW_TITLES = {
    overview: 'Energy Topology & Telemetry',
    analytics: 'Analytics, Charts & History',
    controls: 'Automation & Manual Control',
    hardware: 'Hardware Parameters & Modbus',
    logs: 'Audit & Event Logs',
    health: 'Platform, Free DB & Alerts',
  };

  const SUBSYSTEM_IMG = {
    solar: '/static/img/hw-solar.webp',
    grid: '/static/img/hw-grid.webp',
    inverter: '/static/img/hw-inverter.webp',
    load: '/static/img/hw-home.webp',
    battery: '/static/img/hw-battery.webp',
  };

  const state = {
    activeView: 'overview',
    status: null,
    historyDate: BOOT.todayDate || new Date().toISOString().slice(0, 10),
    historyData: null,
    hardwareData: null,
    controlsData: null,
    logsData: null,
    charts: {},
    apiKey: localStorage.getItem('helios_api_key') || '',
  };

  const $ = (id) => document.getElementById(id);

  /* =======================================================================
     UTILITIES & XSS-SAFE DOM BUILDERS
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

  function setArc(id, pct) {
    const el = $(id);
    if (!el) return;
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    el.setAttribute('stroke-dashoffset', String((100 - clamped).toFixed(2)));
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
    const h = { Accept: 'application/json' };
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
    return ts ? String(ts).slice(11, 16) || String(ts) : '';
  }

  function chipClassForStatus(st) {
    const s = String(st || '').toLowerCase();
    if (s === 'success') return 'chip-emerald';
    if (s === 'skipped') return 'chip-amber';
    return 'chip-danger';
  }

  function elWithText(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    el.textContent = text;
    return el;
  }

  /* =======================================================================
     THEME, DENSITY & NAVIGATION
     ======================================================================= */
  function initThemeAndDensity() {
    const savedTheme = localStorage.getItem('helios_theme') || 'dark';
    applyTheme(savedTheme);
    const btnTheme = $('btnTheme');
    if (btnTheme) {
      btnTheme.addEventListener('click', () => {
        const cur = document.documentElement.getAttribute('data-theme') || 'dark';
        const next = cur === 'dark' ? 'light' : 'dark';
        applyTheme(next);
        localStorage.setItem('helios_theme', next);
        if (state.historyData) {
          renderOverviewChart(state.historyData);
          renderAnalyticsCharts(state.historyData);
        }
      });
    }

    const savedDensity = localStorage.getItem('helios_density') || 'executive';
    applyDensity(savedDensity);
    document.querySelectorAll('.seg-btn[data-density]').forEach((b) => {
      b.addEventListener('click', () => {
        applyDensity(b.dataset.density);
        localStorage.setItem('helios_density', b.dataset.density);
      });
    });
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    const svg = $('themeIconSvg');
    if (svg) {
      const use = svg.querySelector('use');
      if (use) use.setAttribute('href', theme === 'dark' ? '#ico-sun' : '#ico-moon');
    }
  }

  function applyDensity(density) {
    document.documentElement.setAttribute('data-density', density);
    document.querySelectorAll('.seg-btn[data-density]').forEach((b) => {
      b.classList.toggle('active', b.dataset.density === density);
    });
  }

  function getChartColors() {
    const isLight = document.documentElement.getAttribute('data-theme') === 'light';
    return {
      grid: isLight ? 'rgba(15, 23, 42, 0.07)' : 'rgba(255, 255, 255, 0.06)',
      text: isLight ? '#52525b' : '#a1a1aa',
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
     SLIDE-OVER HARDWARE SUBSYSTEM INSPECTOR DRAWER
     ======================================================================= */
  function openSubsystemDrawer(sub) {
    const d = state.status || {};
    const t = d.telemetry || {};
    const temp = d.temperature || {};
    const energy = d.daily_energy || {};
    const econ = d.economics || {};
    const warn = d.warnings || {};
    const mode = d.inverter_mode || {};
    const guards = d.safety_guards || {};
    const dev = d.device || {};

    const specs = {
      solar: {
        kicker: 'PV GENERATION SUBSYSTEM',
        title: 'Monocrystalline Solar Array',
        rows: [
          ['Live PV Power', `${fmtNum(t.pv_power)} W`],
          ['PV String Voltage', `${fmtNum(t.pv_voltage, 1)} V DC`],
          ['Max Rated Array', '6,500 W (500V Voc)'],
          ['Today Solar Yield', `${fmtNum(energy.kwh ?? 0, 2)} kWh`],
          ['Est. Savings Today', `฿${fmtNum(econ.est_savings_thb ?? 0, 2)}`],
          ['CO2 Offset Today', `${fmtNum(econ.co2_avoided_kg ?? 0, 2)} kg`],
        ],
      },
      battery: {
        kicker: 'ENERGY STORAGE SUBSYSTEM (9.6 kWh)',
        title: '48V 200Ah GEL Battery Bank (4×12V)',
        rows: [
          ['State of Charge', t.battery_soc != null ? `${t.battery_soc}%` : '--'],
          ['Terminal Voltage', t.battery_voltage != null ? `${fmtNum(t.battery_voltage, 1)} V` : '--'],
          ['Bank Configuration', '4×12V 200Ah GEL (9.60 kWh)'],
          ['Charge / Discharge', `+${fmtNum(t.battery_charge_current, 1)} A / -${fmtNum(t.battery_discharge_current, 1)} A`],
          ['Est. Autonomy', econ.est_autonomy_hours != null ? `${econ.est_autonomy_hours} hrs` : '--'],
          ['Smart Guard Cutoff', `${guards.battery_min_soc ?? 25}% / ${guards.battery_min_voltage ?? 44.0} V`],
          ['HW Comeback Voltage', `${t.comeback_utility_voltage ?? 43.0} V`],
        ],
      },
      inverter: {
        kicker: 'POWMR HYBRID CORE',
        title: 'POW-HVM6.2M-48V-N (6.2kW)',
        rows: [
          ['Output Priority', `${mode.mode || '--'} (${mode.description || '--'})`],
          ['Working State', t.working_state || '--'],
          ['RGB LED Status', econ.inverter_rgb_label || '--'],
          ['Core Temp (Reg 4557)', temp.current_c != null ? `${temp.current_c} °C [${(temp.band || '').toUpperCase()}]` : '--'],
          ['Today Temp Range', temp.min_today_c != null ? `${temp.min_today_c} – ${temp.max_today_c} °C` : '--'],
          ['Internal DC Bus (4517)', temp.bus_voltage != null ? `${fmtNum(temp.bus_voltage, 0)} V DC` : '--'],
          ['Serial Number', dev.sn || '--'],
        ],
      },
      load: {
        kicker: 'AC DISTRIBUTION SUBSYSTEM',
        title: 'Residence AC Output Load',
        rows: [
          ['Active Load Power', `${fmtNum(t.load_power)} W`],
          ['Apparent Load Power', `${fmtNum(t.load_apparent_power)} VA`],
          ['Inverter Load Ratio', `${t.load_percent ?? '--'}% of 6.2kW`],
          ['AC Output Voltage', `${fmtNum(t.output_voltage, 1)} V AC`],
          ['AC Output Frequency', `${fmtNum(t.output_frequency, 1)} Hz`],
          ['Waveform', 'Pure Sine Wave'],
        ],
      },
      grid: {
        kicker: 'UTILITY MAINS & GRID-TIE (MODE #4)',
        title: 'Utility Power Grid',
        rows: [
          ['Grid Connection', t.grid_online === true ? 'ONLINE' : (t.grid_online === false ? 'OFFLINE' : 'UNKNOWN')],
          ['AC Input Voltage', `${fmtNum(t.grid_voltage, 1)} V AC`],
          ['AC Input Frequency', `${fmtNum(t.grid_frequency, 1)} Hz`],
          ['Grid-Tie Mode (Prog 37)', `${econ.grid_tie_mode || 'HYd'} (Local HMI Only)`],
          ['Feed-in Limit (Prog 38)', `${econ.grid_tie_current_a || '18–22 A'} (Local HMI Only)`],
          ['Est. Grid Export Now', (econ.est_grid_export_w || 0) > 100 ? `~${fmtNum(econ.est_grid_export_w)} W (~${fmtNum(econ.est_grid_export_a, 1)} A)` : '0 W (No Surplus)'],
          ['Active Warnings', `${warn.count || 0} Active`],
          ['Tariff Rate Used', `฿${fmtNum(econ.electricity_rate_thb ?? 4.2, 2)} / kWh`],
        ],
      },
    };

    const cfg = specs[sub];
    if (!cfg) return;
    setText('drawerKicker', cfg.kicker);
    setText('drawerTitle', cfg.title);
    const img = $('drawerImg');
    if (img) { img.src = SUBSYSTEM_IMG[sub] || ''; img.alt = cfg.title; }

    const box = $('drawerMetrics');
    if (box) {
      box.textContent = '';
      cfg.rows.forEach(([k, v]) => {
        const row = document.createElement('div');
        row.className = 'drawer-row';
        row.appendChild(elWithText('span', '', k));
        row.appendChild(elWithText('span', '', String(v)));
        box.appendChild(row);
      });
    }

    $('drawerBackdrop').classList.remove('hidden');
    $('inspectDrawer').classList.add('open');
    $('inspectDrawer').setAttribute('aria-hidden', 'false');
  }

  function closeSubsystemDrawer() {
    $('drawerBackdrop').classList.add('hidden');
    $('inspectDrawer').classList.remove('open');
    $('inspectDrawer').setAttribute('aria-hidden', 'true');
  }

  /* =======================================================================
     LOAD & RENDER STATUS, TOPOLOGY, GAUGES & IMPACT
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
    const econ = d.economics || {};
    const notif = d.notifications || {};
    const warn = d.warnings || {};
    const mode = d.inverter_mode || {};
    const bg = d.billing_gate || {};
    const guards = d.safety_guards || {};
    const db = d.database || {};
    const dev = d.device || {};

    // Topbar & Sidebar Meta
    setText('liveClock', d.current_time_local || '--');
    setText('deviceSnPill', `SN ${dev.sn || '--'}`);
    setText('sideUptime', d.uptime || '--');
    setText('sideDbEngine', db.engine === 'postgresql' ? 'Supabase PG' : 'SQLite');
    setText('sideNotifyCh', notif.telegram_configured ? 'Telegram' : (notif.line_configured ? 'LINE' : 'None'));

    const liveBadge = $('badgeLive');
    if (liveBadge) {
      liveBadge.className = `status-tag ${d.scheduler_thread_alive ? 'tag-ok' : ''}`;
      setText('badgeLiveText', d.scheduler_thread_alive ? '24/7 ACTIVE' : 'CHECK');
    }
    setText('badgeModeTop', `${mode.mode || 'UNKNOWN'} • ${bg.billing_period_active ? 'BILLING' : 'NORMAL'}`);

    // Thermal Advisory Strip
    const banner = $('thermalBanner');
    const navDot = $('navConcernDot');
    const curTemp = temp.current_c;
    const warnT = temp.warning_threshold_c || 75;
    const critT = temp.critical_threshold_c || 85;
    if (banner && curTemp != null && curTemp >= warnT) {
      banner.classList.remove('hidden');
      const isCrit = curTemp >= critT;
      banner.classList.toggle('critical', isCrit);
      setText(
        'thermalBannerTitle',
        isCrit
          ? `CRITICAL Core Temperature: ${curTemp}°C (Today Peak: ${temp.max_today_c ?? curTemp}°C)`
          : `Elevated Core Temperature: ${curTemp}°C (Warning ≥ ${warnT}°C)`
      );
      setText(
        'thermalBannerDesc',
        isCrit
          ? `Modbus Reg 4557 is nearing the ~95–100°C Error 02 thermal cutoff under ${fmtNum(t.pv_power)} W PV. Inspect fans, clean dust mesh, and add airflow.`
          : `Monitor chassis airflow during midday PV peak (${fmtNum(t.pv_power)} W).`
      );
      if (navDot) navDot.classList.remove('hidden');
    } else if (banner) {
      banner.classList.add('hidden');
      if (navDot) navDot.classList.toggle('hidden', (warn.count || 0) === 0);
    }

    // 1. Studio Hardware Power Topology
    renderTopology(t, temp, energy, econ, warn, mode);

    // 2. Executive Impact Ribbon
    setText('impSolarKwh', `${fmtNum(econ.solar_kwh ?? energy.kwh ?? 0, 2)} kWh`);
    setText('impSavingsThb', `฿${fmtNum(econ.est_savings_thb ?? 0, 2)}`);
    setText('impRateSub', `At ฿${fmtNum(econ.electricity_rate_thb ?? 4.2, 2)} / kWh`);
    setText('impCo2Kg', `${fmtNum(econ.co2_avoided_kg ?? 0, 2)} kg`);
    setText('impAutonomy', econ.est_autonomy_hours != null ? `${fmtNum(econ.est_autonomy_hours, 1)} hrs` : '-- hrs');
    const nextSolar = d.next_solar_run || {};
    const nextSbu = (d.next_scheduled_runs || {}).job_set_sbu || {};
    setText('impNextSwitch', mode.mode === 'SOLAR'
      ? `SBU ${nextSbu.time_until || '--'}`
      : `Solar ${nextSolar.time_until || '--'}`);

    // 3. Four Calibrated SVG Arc Gauges
    const pvW = Number(t.pv_power || 0);
    setArc('arcPv', (pvW / 6500) * 100);
    setText('gPvNum', t.pv_power != null ? fmtNum(pvW) : '--');
    setText('gPvVolt', `PV String: ${fmtNum(t.pv_voltage, 1)} V`);
    setText('gPvKwh', `${fmtNum(energy.kwh ?? 0, 2)} kWh`);

    const soc = Number(t.battery_soc || 0);
    const chgA = Number(t.battery_charge_current || 0);
    const disA = Number(t.battery_discharge_current || 0);
    setArc('arcBatt', soc);
    setText('gBattNum', t.battery_soc != null ? `${soc}%` : '--%');
    setText('gBattVoltUnit', t.battery_voltage != null ? `${fmtNum(t.battery_voltage, 1)} V DC` : '-- V DC');
    setText('gBattCur', `Chg ${fmtNum(chgA, 1)}A / Dis ${fmtNum(disA, 1)}A`);
    setText('gBattGuard', `Guard ${guards.battery_min_voltage ?? 44.0}V`);
    const gBattTag = $('gBattTag');
    if (gBattTag) {
      if (chgA > 0.5) { gBattTag.textContent = 'CHARGING'; gBattTag.className = 'chip chip-emerald'; }
      else if (disA > 0.5) { gBattTag.textContent = 'DISCHARGING'; gBattTag.className = 'chip chip-amber'; }
      else { gBattTag.textContent = 'STANDBY'; gBattTag.className = 'chip chip-neutral'; }
    }

    const loadW = Number(t.load_power || 0);
    setArc('arcLoad', (loadW / 6200) * 100);
    setText('gLoadNum', t.load_power != null ? fmtNum(loadW) : '--');
    setText('gLoadVaUnit', `WATTS / ${fmtNum(t.load_apparent_power)} VA`);
    setText('gLoadTag', `${t.load_percent ?? '--'}% LOAD`);
    setText('gOutSpec', `AC Out: ${fmtNum(t.output_voltage, 1)} V / ${fmtNum(t.output_frequency, 1)} Hz`);

    // Thermal Arc (20°C .. 100°C -> 0 .. 100%)
    const tPct = curTemp != null ? ((Number(curTemp) - 20) / 80) * 100 : 0;
    setArc('arcTemp', tPct);
    setText('gTempNum', curTemp != null ? `${fmtNum(curTemp, 0)}°C` : '--°C');
    setText('gTempBus', temp.bus_voltage != null ? `DC BUS ${fmtNum(temp.bus_voltage, 0)} V` : 'DC BUS -- V');
    setText('gTempMinMax', temp.min_today_c != null ? `Today: ${fmtNum(temp.min_today_c, 0)} – ${fmtNum(temp.max_today_c, 0)}°C` : 'Today: --');
    setText('gTempLimits', `${warnT}° / ${critT}°C`);

    const band = temp.band || 'unknown';
    const arcTemp = $('arcTemp');
    const gTempTag = $('gTempTag');
    const bandStyles = {
      cool: ['NORMAL', 'chip-emerald', ''],
      warm: ['WARM', 'chip-amber', 't-warm'],
      warning: ['WARNING', 'chip-amber', 't-warn'],
      critical: ['CRITICAL', 'chip-danger', 't-crit'],
      unknown: ['PENDING', 'chip-neutral', ''],
    };
    const [bLbl, bChip, arcMod] = bandStyles[band] || bandStyles.unknown;
    if (gTempTag) { gTempTag.textContent = bLbl; gTempTag.className = `chip ${bChip}`; }
    if (arcTemp) arcTemp.setAttribute('class', `arc-val stroke-temp ${arcMod}`);

    // 4. Engineer Mode LCD Mimic
    setText('lcdRgbTag', `RGB LED: ${(econ.inverter_rgb_label || 'Standby').toUpperCase()}`);
    setText('lcdGrid', `${fmtNum(t.grid_voltage, 1)} V / ${fmtNum(t.grid_frequency, 1)} Hz`);
    setText('lcdPv', `${fmtNum(t.pv_voltage, 1)} V / ${fmtNum(pvW)} W`);
    setText('lcdBatt', `${fmtNum(t.battery_voltage, 1)} V / ${t.battery_soc ?? '--'}%`);
    setText('lcdOut', `${fmtNum(t.output_voltage, 1)} V / ${fmtNum(loadW)} W`);
    setText('lcdBus', temp.bus_voltage != null ? `${fmtNum(temp.bus_voltage, 0)} V DC` : '-- V DC');
    setText('lcdTemp', curTemp != null ? `${fmtNum(curTemp, 0)} °C` : '-- °C');

    // 5. Recent Events, Controls View & Health View
    renderOverviewEvents(d.recent_activities || []);
    renderControlsView(d);
    renderHealthView(d);
  }

  function renderTopology(t, temp, energy, econ, warn, mode) {
    const pvW = Number(t.pv_power || 0);
    const loadW = Number(t.load_power || 0);
    const chgA = Number(t.battery_charge_current || 0);
    const disA = Number(t.battery_discharge_current || 0);
    const battV = Number(t.battery_voltage || 0);
    const soc = Number(t.battery_soc || 0);
    const gridOnline = t.grid_online === true;

    // Hardware Station Readouts
    setText('nodePvWatts', t.pv_power != null ? `${fmtNum(pvW)} W` : '-- W');
    setText('nodePvSub', `${fmtNum(t.pv_voltage, 1)} V DC`);
    setText('nodePvToday', `Today: ${fmtNum(energy.kwh ?? 0, 2)} kWh`);

    setText('nodeGridStatus', gridOnline ? 'ONLINE' : (t.grid_online === false ? 'OFFLINE' : '--'));
    setText('nodeGridSub', `${fmtNum(t.grid_voltage, 1)} V / ${fmtNum(t.grid_frequency, 1)} Hz`);
    setText('nodeGridWarn', `${warn.count || 0} Active Warnings`);

    setText('nodeLoadWatts', t.load_power != null ? `${fmtNum(loadW)} W` : '-- W');
    setText('nodeLoadSub', `${fmtNum(t.load_apparent_power)} VA / ${t.load_percent ?? '--'}% Cap`);
    setText('nodeOutVolt', `Out: ${fmtNum(t.output_voltage, 1)} V / ${fmtNum(t.output_frequency, 1)} Hz`);

    setText('nodeBattSoc', t.battery_soc != null ? `${soc}%` : '--%');
    setText('nodeBattSub', `${fmtNum(battV, 1)} V / +${fmtNum(chgA, 0)}A -${fmtNum(disA, 0)}A`);
    const bBar = $('nodeBattBar');
    if (bBar) bBar.style.width = `${Math.max(0, Math.min(100, soc))}%`;

    // Center PowMr Hub + Authentic RGB Ring
    const hub = $('hubInverterBtn');
    const rgbMode = econ.inverter_rgb_mode || 'standby';
    if (hub) hub.className = `hw-hub rgb-${rgbMode}`;
    setText('hubModeVal', mode.mode || '--');
    setText('hubRgbPill', rgbMode.toUpperCase());
    setText('hubWorkState', t.working_state || 'Standby');
    setText('hubTempVal', temp.current_c != null ? `${fmtNum(temp.current_c, 0)}°C` : '--°C');
    setText('hubBusVal', temp.bus_voltage != null ? `${fmtNum(temp.bus_voltage, 0)}V` : '--V');

    const tChip = $('hubTempChip');
    if (tChip) {
      const b = temp.band;
      tChip.className = `sensor-chip ${b === 'critical' ? 'temp-crit' : b === 'warning' ? 'temp-warn' : b === 'cool' ? 'temp-cool' : ''}`;
    }

    // Animated Busbar Conduits (dynamic speed proportional to Watts!)
    const pPv = $('pathPvToInv');
    const pGrid = $('pathGridToInv');
    const pLoad = $('pathInvToLoad');
    const pBatt = $('pathInvToBatt');

    if (pPv) {
      pPv.setAttribute('class', `bus-flow flow-pv ${pvW > 15 ? '' : 'idle'}`);
      pPv.style.animationDuration = pvW > 2500 ? '0.65s' : pvW > 800 ? '0.95s' : '1.4s';
    }
    setText('lblFlowPv', `${fmtNum(pvW)} W`);

    const workLower = String(t.working_state || '').toLowerCase();
    const expW = Number(t.est_grid_export_w || econ.est_grid_export_w || 0);
    const expA = Number(t.est_grid_export_a || econ.est_grid_export_a || 0);
    const gridActive = gridOnline && (workLower.includes('line') || (pvW < loadW && disA < 0.5));
    if (pGrid) {
      if (gridOnline && expW > 100) {
        pGrid.setAttribute('class', 'bus-flow flow-export reverse');
        pGrid.style.animationDuration = expW > 2500 ? '0.7s' : '1.1s';
        setText('lblFlowGrid', `EXP ~${fmtNum(expW)} W`);
        setText('nodeGridStatus', `EXP ~${fmtNum(expW / 1000, 1)}kW`);
        setText('nodeGridWarn', `Grid-Tie ~${fmtNum(expA, 1)}A • ${warn.count || 0} Warn`);
      } else {
        pGrid.setAttribute('class', `bus-flow flow-grid ${gridActive ? '' : 'idle'}`);
        setText('lblFlowGrid', gridOnline ? `${fmtNum(t.grid_voltage, 0)} V` : 'OFFLINE');
      }
    }

    if (pLoad) {
      pLoad.setAttribute('class', `bus-flow flow-load ${loadW > 10 ? '' : 'idle'}`);
      pLoad.style.animationDuration = loadW > 1500 ? '0.7s' : '1.2s';
    }
    setText('lblFlowLoad', `${fmtNum(loadW)} W`);

    if (pBatt) {
      if (chgA > 0.5) {
        pBatt.setAttribute('class', 'bus-flow flow-batt');
        setText('lblFlowBatt', `+${fmtNum(chgA * battV)} W`);
      } else if (disA > 0.5) {
        pBatt.setAttribute('class', 'bus-flow flow-batt reverse');
        setText('lblFlowBatt', `-${fmtNum(disA * battV)} W`);
      } else {
        pBatt.setAttribute('class', 'bus-flow flow-batt idle');
        setText('lblFlowBatt', 'Standby');
      }
    }
  }

  function renderOverviewEvents(logs) {
    const box = $('overviewEvents');
    if (!box) return;
    box.textContent = '';
    if (!logs || !logs.length) {
      box.appendChild(elWithText('div', 'empty-state', 'No automation events logged yet.'));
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
      left.appendChild(elWithText('span', `chip ${chipClassForStatus(l.status)}`, (l.status || '').toUpperCase()));
      left.appendChild(elWithText('strong', 'mono-sm', l.action || ''));
      top.appendChild(left);
      top.appendChild(elWithText('span', 'mono-xs', l.timestamp || l.ts || ''));
      item.appendChild(top);
      item.appendChild(elWithText('div', 'event-msg', l.message || ''));
      box.appendChild(item);
    });
  }

  /* =======================================================================
     HISTORY & CHARTS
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
        if (data.day_summary && data.day_summary.peak_pv_w != null) {
          setText('impSolarPeak', `Peak PV: ${fmtNum(data.day_summary.peak_pv_w)} W`);
        }
      }
      renderAnalyticsCharts(data);
      if (forceRefresh) {
        const bf = data.backfill || {};
        showToast(`Synced ${data.count || 0} samples for ${dt} (${bf.solar_kwh ?? 0} kWh)`, 'success');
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
    if (state.charts[key]) state.charts[key].destroy();
    state.charts[key] = new Chart(canvas.getContext('2d'), config);
  }

  function renderOverviewChart(data) {
    const pts = data.points || [];
    const c = getChartColors();
    const labels = pts.map((p) => shortTime(p.ts));
    setText('ovChartSub', `${data.date} • ${pts.length} synchronized samples (PV W, Load W, Battery SOC %)`);

    makeOrReplaceChart('overview', 'chartOverview', {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Solar PV (W)',
            data: pts.map((p) => p.pv_power),
            borderColor: '#f59e0b',
            backgroundColor: 'rgba(245, 158, 11, 0.14)',
            fill: true, tension: 0.3, pointRadius: 0, borderWidth: 2, yAxisID: 'y',
          },
          {
            label: 'Home Load (W)',
            data: pts.map((p) => p.load_power),
            borderColor: '#38bdf8',
            backgroundColor: 'rgba(56, 189, 248, 0.09)',
            fill: true, tension: 0.3, pointRadius: 0, borderWidth: 1.8, yAxisID: 'y',
          },
          {
            label: 'Battery SOC (%)',
            data: pts.map((p) => p.battery_soc),
            borderColor: '#10b981',
            borderDash: [4, 3], tension: 0.25, pointRadius: 0, borderWidth: 1.8, yAxisID: 'y1',
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 10, font: { size: 11 } } } },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 10 }, grid: { color: c.grid } },
          y: { position: 'left', beginAtZero: true, ticks: { color: c.text }, grid: { color: c.grid } },
          y1: { position: 'right', min: 0, max: 100, ticks: { color: '#10b981' }, grid: { drawOnChartArea: false } },
        },
      },
    });
  }

  function renderAnalyticsCharts(data) {
    const pts = data.points || [];
    const sums = data.daily_summaries || [];
    const c = getChartColors();
    const labels = pts.map((p) => shortTime(p.ts));

    makeOrReplaceChart('power', 'chartPower', {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Solar PV (W)', data: pts.map((p) => p.pv_power),
            borderColor: '#f59e0b', backgroundColor: 'rgba(245, 158, 11, 0.16)',
            fill: true, tension: 0.3, pointRadius: 0, borderWidth: 2,
          },
          {
            label: 'Residence Load (W)', data: pts.map((p) => p.load_power),
            borderColor: '#38bdf8', backgroundColor: 'rgba(56, 189, 248, 0.11)',
            fill: true, tension: 0.3, pointRadius: 0, borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 10 } } },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 12 }, grid: { color: c.grid } },
          y: { beginAtZero: true, ticks: { color: c.text }, grid: { color: c.grid } },
        },
      },
    });

    makeOrReplaceChart('battery', 'chartBattery', {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'SOC (%)', data: pts.map((p) => p.battery_soc),
            borderColor: '#10b981', backgroundColor: 'rgba(16, 185, 129, 0.12)',
            fill: true, tension: 0.25, pointRadius: 0, borderWidth: 2, yAxisID: 'y',
          },
          {
            label: 'Voltage (V)', data: pts.map((p) => p.battery_voltage),
            borderColor: '#38bdf8', tension: 0.25, pointRadius: 0, borderWidth: 1.8, yAxisID: 'y1',
          },
          {
            label: 'Guard 44.0V', data: labels.map(() => 44.0),
            borderColor: 'rgba(249, 115, 22, 0.65)', borderDash: [6, 4], pointRadius: 0, borderWidth: 1.3, yAxisID: 'y1',
          },
          {
            label: 'Comeback 43.0V', data: labels.map(() => 43.0),
            borderColor: 'rgba(239, 68, 68, 0.65)', borderDash: [4, 4], pointRadius: 0, borderWidth: 1.3, yAxisID: 'y1',
          },
        ],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 10 } } },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 12 }, grid: { color: c.grid } },
          y: { position: 'left', min: 0, max: 100, ticks: { color: '#10b981' }, grid: { color: c.grid } },
          y1: { position: 'right', suggestedMin: 41, suggestedMax: 58, ticks: { color: '#38bdf8' }, grid: { drawOnChartArea: false } },
        },
      },
    });

    makeOrReplaceChart('thermalGrid', 'chartThermalGrid', {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Core Temp (°C, Reg 4557)', data: pts.map((p) => p.inverter_temp_c),
            borderColor: '#f97316', backgroundColor: 'rgba(249, 115, 22, 0.16)',
            fill: true, spanGaps: true, tension: 0.25, pointRadius: 2.5, borderWidth: 2.2, yAxisID: 'y',
          },
          {
            label: 'Warn 75°C', data: labels.map(() => 75),
            borderColor: 'rgba(245, 158, 11, 0.65)', borderDash: [5, 5], pointRadius: 0, borderWidth: 1.3, yAxisID: 'y',
          },
          {
            label: 'Redline 85°C', data: labels.map(() => 85),
            borderColor: 'rgba(239, 68, 68, 0.8)', borderDash: [4, 4], pointRadius: 0, borderWidth: 1.3, yAxisID: 'y',
          },
          {
            label: 'Grid Voltage (V)', data: pts.map((p) => p.grid_voltage),
            borderColor: '#94a3b8', tension: 0.2, pointRadius: 0, borderWidth: 1.6, yAxisID: 'y1',
          },
        ],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 10 } } },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 12 }, grid: { color: c.grid } },
          y: { position: 'left', suggestedMin: 20, suggestedMax: 100, ticks: { color: '#f97316' }, grid: { color: c.grid } },
          y1: { position: 'right', suggestedMin: 180, suggestedMax: 260, ticks: { color: '#94a3b8' }, grid: { drawOnChartArea: false } },
        },
      },
    });

    makeOrReplaceChart('multiDay', 'chartMultiDay', {
      type: 'bar',
      data: {
        labels: sums.map((s) => s.date),
        datasets: [
          {
            type: 'bar', label: 'Daily Yield (kWh)', data: sums.map((s) => s.solar_kwh),
            backgroundColor: 'rgba(245, 158, 11, 0.7)', borderColor: '#f59e0b', borderRadius: 5, yAxisID: 'y',
          },
          {
            type: 'line', label: 'Peak Temp (°C)', data: sums.map((s) => s.max_temp_c),
            borderColor: '#ef4444', backgroundColor: '#ef4444', tension: 0.25, borderWidth: 2, pointRadius: 3.5, yAxisID: 'y1',
          },
        ],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: c.text, boxWidth: 10 } } },
        scales: {
          x: { ticks: { color: c.text }, grid: { color: c.grid } },
          y: { position: 'left', beginAtZero: true, ticks: { color: '#f59e0b' }, grid: { color: c.grid } },
          y1: { position: 'right', suggestedMin: 20, suggestedMax: 100, ticks: { color: '#ef4444' }, grid: { drawOnChartArea: false } },
        },
      },
    });
  }

  /* =======================================================================
     AUTOMATION, CONTROLS, HARDWARE, LOGS & PLATFORM HEALTH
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

  function renderControlsView(d) {
    const bg = d.billing_gate || {};
    const tlBadge = $('timelineStatusBadge');
    if (tlBadge) {
      if (bg.billing_period_active) {
        tlBadge.textContent = `Billing Cycle Active (Day ${bg.current_day} — 10:00 Solar)`;
        tlBadge.className = 'chip chip-amber';
      } else {
        tlBadge.textContent = `Standard Cycle Active (Day ${bg.current_day} — 04:00 Solar)`;
        tlBadge.className = 'chip chip-emerald';
      }
    }

    const m = String(d.current_time_local || '').match(/(\d{2}):(\d{2})/);
    if (m) {
      const pct = `${(((parseInt(m[1], 10) * 60 + parseInt(m[2], 10)) / 1440) * 100).toFixed(2)}%`;
      const n1 = $('tlMarkerNormal');
      const n2 = $('tlMarkerBilling');
      if (n1) n1.style.left = pct;
      if (n2) n2.style.left = pct;
    }

    const alive = $('schedAlivePill');
    if (alive) {
      alive.textContent = d.scheduler_thread_alive ? 'THREAD ALIVE' : 'STOPPED';
      alive.className = `chip ${d.scheduler_thread_alive ? 'chip-emerald' : 'chip-danger'}`;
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
          tdC.appendChild(elWithText('span', 'chip chip-sky', j.time_until || '--'));
          tr.appendChild(tdC);
          tbody.appendChild(tr);
        });
      }
    }

    const g = d.safety_guards || {};
    const gm = $('guardsMatrix');
    if (gm) {
      renderKvGrid(gm, [
        ['Smart Battery Guard', g.battery_guard_enabled ? `ON (≤ ${g.battery_min_soc}% / ≤ ${g.battery_min_voltage}V)` : 'DISABLED'],
        ['Battery Debounce / Cooldown', `${g.low_battery_streak ?? 0}/2 streak • ${g.battery_guard_cooldown_min ?? 60}m`],
        ['2-Tier Thermal Guard', g.temp_alert_enabled ? `Warn ${g.temp_warning_c}°C / Crit ${g.temp_critical_c}°C` : 'DISABLED'],
        ['Thermal Recovery Hysteresis', `Cool-down ≤ ${(g.temp_warning_c || 75) - 7}°C (${g.temp_cooldown_min ?? 30}m)`],
        ['Grid Outage Monitor', g.grid_alert_enabled ? 'ENABLED' : 'DISABLED'],
        ['Hardware Fault Monitor', g.fault_alert_enabled ? 'ENABLED' : 'DISABLED'],
      ]);
    }
  }

  function renderHealthView(d) {
    const rt = $('healthRuntimeGrid');
    const auth = d.auth || {};
    if (rt) {
      renderKvGrid(rt, [
        ['Service Uptime', d.uptime || '--'],
        ['Gunicorn Worker PID', d.worker_pid || '--'],
        ['Scheduler Thread', d.scheduler_thread_alive ? 'ALIVE' : 'INACTIVE'],
        ['External Pings (/ping)', `${d.external_pings_received ?? 0} (${d.last_external_source || 'Waiting'})`],
        ['Last External Ping', d.last_external_ping || 'Pending'],
        ['Internal Health Probes', d.internal_health_checks ?? 0],
        ['Authentication Mode', auth.label || auth.mode || '--'],
        ['Session Cache', auth.session_cached ? `Active (TTL ${Math.round((auth.session_ttl_seconds || 0) / 60)}m)` : 'Pending'],
      ]);
    }

    const notif = d.notifications || {};
    const ng = $('healthNotifyGrid');
    if (ng) {
      renderKvGrid(ng, [
        ['Active Router', notif.primary_channel || 'Unconfigured'],
        ['Telegram Bot (Unlimited)', notif.telegram_configured ? 'CONNECTED ($0/mo)' : 'NOT CONFIGURED'],
        ['LINE Messaging API', notif.line_configured ? (notif.line_critical_only ? 'CRITICAL ONLY' : 'ALL ALERTS') : 'NOT CONFIGURED'],
        ['Telegram 2-Way Webhook', '/api/telegram/webhook'],
      ]);
    }

    const db = d.database || {};
    const dbBadge = $('healthDbBadge');
    if (dbBadge) {
      dbBadge.textContent = db.provider || (db.engine || 'SQLite').toUpperCase();
      dbBadge.className = `chip ${db.engine === 'postgresql' ? 'chip-emerald' : 'chip-sky'}`;
    }
    const dbGrid = $('healthDbGrid');
    if (dbGrid) {
      renderKvGrid(dbGrid, [
        ['Active Engine', (db.engine || 'sqlite').toUpperCase()],
        ['Provider', db.provider || '--'],
        ['Deploy Persistence', db.persistent_across_deploys ? 'PERMANENT (Cloud DB)' : 'Ephemeral + Cloud Backfill'],
        ['Telemetry Samples', fmtNum(db.telemetry_rows ?? 0)],
        ['Audit Log Entries', fmtNum(db.activity_log_rows ?? 0)],
        ['Size / Date Span', `${db.size_kb != null ? db.size_kb + ' KB' : 'Cloud'} (${db.earliest_date || '--'} → ${db.latest_date || '--'})`],
      ]);
    }
  }

  async function executeManualAction(action) {
    const force = Boolean($('chkForceBilling') && $('chkForceBilling').checked);
    showToast(`Dispatching ${action}...`, 'info');
    try {
      const res = await apiPost('/api/trigger', { action, force });
      showCommandOutput(`POST /api/trigger (${action}, force=${force})`, res);
      if (res.skipped) showToast(res.reason || 'Skipped by billing cycle rule', 'warn');
      else if (res.success) showToast(`Command '${action}' confirmed.`, 'success');
      else showToast(`Command failed: ${res.error || 'See console'}`, 'error');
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

  async function loadHardware() {
    try {
      state.hardwareData = await apiGet('/api/hardware');
      renderHardware();
    } catch (err) {
      showToast(`Hardware snapshot failed: ${err.message}`, 'error');
    }
  }

  async function loadControls() {
    try {
      state.controlsData = await apiGet('/api/controls');
      renderControlsTable();
    } catch (err) {
      showToast(`Controls schema failed: ${err.message}`, 'error');
    }
  }

  function renderHardware() {
    const d = state.hardwareData;
    if (!d) return;
    const q = ($('hwSearch') ? $('hwSearch').value : '').trim().toLowerCase();
    const statusFilter = $('hwStatusFilter') ? $('hwStatusFilter').value : '';
    const dev = d.device || {};

    setText('cntPrograms', String(d.lcd_program_count ?? (d.lcd_programs || []).length));
    setText('cntParams', String(d.param_count ?? 0));
    setText('cntModbus', String(d.modbus_count ?? 0));
    setText('hwMetaSn', `SN: ${dev.sn || '--'}`);
    setText('hwMetaPn', `PN: ${dev.pn || '--'}`);
    setText('hwMetaDev', `DEVCODE: ${dev.devcode || '--'} / ADDR: ${dev.devaddr || '--'}`);
    setText('hwMetaReg4535', `Reg 4535: ${d.reg4535_hex || '--'}`);
    setText('hwMetaTs', `Synced: ${d.timestamp || 'Live'}`);

    // Tab 1: Complete Official Manual 32-Program Matrix (00..42)
    const pBody = $('hwProgramsBody');
    if (pBody) {
      pBody.textContent = '';
      const progs = (d.lcd_programs || []).filter((p) => {
        if (statusFilter === 'live' && p.telemetry_status === 'local_hmi_only') return false;
        if (statusFilter === 'local_hmi_only' && p.telemetry_status !== 'local_hmi_only') return false;
        if (!q) return true;
        return (
          String(p.program).toLowerCase().includes(q) ||
          String(p.category).toLowerCase().includes(q) ||
          String(p.name).toLowerCase().includes(q) ||
          String(p.value).toLowerCase().includes(q) ||
          String(p.modbus_reg).toLowerCase().includes(q) ||
          String(p.notes || '').toLowerCase().includes(q)
        );
      });
      if (!progs.length) {
        const tr = document.createElement('tr');
        const td = elWithText('td', 'empty-cell', 'No manual parameters match the active filter.');
        td.colSpan = 7;
        tr.appendChild(td);
        pBody.appendChild(tr);
      } else {
        progs.forEach((p) => {
          const tr = document.createElement('tr');
          if (p.program === '37' || p.program === '38') tr.className = 'row-highlight';
          tr.appendChild(elWithText('td', 'mono-sm', `P${p.program}`));
          tr.appendChild(elWithText('td', 'mono-xs', p.category || ''));
          const tdName = document.createElement('td');
          tdName.appendChild(elWithText('div', '', p.name || ''));
          if (p.notes) tdName.appendChild(elWithText('div', 'mono-xs', p.notes));
          tr.appendChild(tdName);
          tr.appendChild(elWithText('td', 'mono-sm', p.value || '--'));
          const tdRange = document.createElement('td');
          tdRange.appendChild(elWithText('div', 'mono-xs', `Def: ${p.default_val || '--'}`));
          tdRange.appendChild(elWithText('div', 'mono-xs', p.range || ''));
          tr.appendChild(tdRange);
          tr.appendChild(elWithText('td', 'mono-xs', p.modbus_reg || '--'));

          const tdSt = document.createElement('td');
          const stMap = {
            live_cloud: ['LIVE TELEMETRY', 'chip-emerald'],
            modbus_decoded: ['MODBUS DECODED', 'chip-sky'],
            local_hmi_only: ['LOCAL HMI ONLY — NO API', 'chip-neutral'],
            pending: ['TELEMETRY PENDING', 'chip-amber'],
          };
          const [stLbl, stCls] = stMap[p.telemetry_status] || ['UNSPECIFIED', 'chip-neutral'];
          tdSt.appendChild(elWithText('span', `chip ${stCls}`, stLbl));
          tr.appendChild(tdSt);
          pBody.appendChild(tr);
        });
      }
    }

    // Grid-Tie Specifications (Manual Table 5)
    const gtBox = $('hwGridTieSpecs');
    if (gtBox) {
      renderKvGrid(gtBox, (d.grid_tie_specs || []).map((s) => [s.name, s.val]));
    }

    // Local HMI-Only Sensors & Protocol Boundaries
    const lsBox = $('hwLocalSensors');
    if (lsBox) {
      lsBox.textContent = '';
      (d.local_hmi_sensors || []).forEach((s) => {
        const item = document.createElement('div');
        item.className = 'event-item';
        const top = document.createElement('div');
        top.className = 'event-top';
        top.appendChild(elWithText('strong', 'mono-sm', s.name || ''));
        const badgeCls = s.status === 'estimated' ? 'chip-amber' : 'chip-neutral';
        const badgeTxt = s.status === 'estimated' ? 'DERIVED ESTIMATE' : 'LOCAL HMI ONLY';
        top.appendChild(elWithText('span', `chip ${badgeCls}`, badgeTxt));
        item.appendChild(top);
        item.appendChild(elWithText('div', 'event-msg', `${s.manual_ref || ''} — ${s.notes || ''}`));
        lsBox.appendChild(item);
      });
    }

    // Tab 2: Live Categorized Cloud + True Reg 4535 Parameters
    const grid = $('hwCategoriesGrid');
    if (grid) {
      grid.textContent = '';
      let shown = 0;
      Object.entries(d.categories || {}).forEach(([catName, items]) => {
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
        card.className = 'panel';
        const head = document.createElement('div');
        head.className = 'panel-head';
        head.appendChild(elWithText('h3', 'panel-title', catName));
        head.appendChild(elWithText('span', 'chip chip-neutral', String(filtered.length)));
        card.appendChild(head);

        filtered.forEach((it) => {
          const row = document.createElement('div');
          row.className = 'hw-param-row';
          row.appendChild(elWithText('span', 'hw-param-name', it.name || ''));
          row.appendChild(elWithText('span', 'hw-param-val', it.unit ? `${it.val} ${it.unit}` : String(it.val ?? '')));
          card.appendChild(row);
        });
        grid.appendChild(card);
      });
      if (!shown) grid.appendChild(elWithText('div', 'panel empty-state', 'No matching parameters.'));
    }

    // Tab 4: Raw Modbus Registers + Official Fault & Warning Tables
    const mBody = $('hwModbusBody');
    if (mBody) {
      mBody.textContent = '';
      const regs = (d.modbus_registers || []).filter((r) => {
        if (!q) return true;
        return String(r.register).includes(q) || String(r.hex || '').toLowerCase().includes(q) || String(r.label || '').toLowerCase().includes(q);
      });
      if (!regs.length) {
        const tr = document.createElement('tr');
        const td = elWithText('td', 'empty-cell', 'No matching registers.');
        td.colSpan = 5;
        tr.appendChild(td);
        mBody.appendChild(tr);
      } else {
        regs.forEach((r) => {
          const tr = document.createElement('tr');
          if (r.register === 4557 || r.register === 4517 || r.register === 4535) tr.className = 'row-highlight';
          tr.appendChild(elWithText('td', 'mono-sm', String(r.register)));
          tr.appendChild(elWithText('td', 'mono-sm', r.hex || ''));
          tr.appendChild(elWithText('td', 'mono-sm', String(r.dec)));
          tr.appendChild(elWithText('td', '', r.label || ''));
          tr.appendChild(elWithText('td', 'mono-xs', r.unit || ''));
          mBody.appendChild(tr);
        });
      }
    }

    const fBody = $('hwFaultCodesBody');
    if (fBody) {
      fBody.textContent = '';
      (d.fault_codes || []).forEach((f) => {
        const tr = document.createElement('tr');
        if (f.code === '02') tr.className = 'row-highlight';
        tr.appendChild(elWithText('td', 'mono-sm', `ERR ${f.code}`));
        tr.appendChild(elWithText('td', '', f.event || ''));
        fBody.appendChild(tr);
      });
    }

    const wBody = $('hwWarningCodesBody');
    if (wBody) {
      wBody.textContent = '';
      (d.warning_codes || []).forEach((w) => {
        const tr = document.createElement('tr');
        tr.appendChild(elWithText('td', 'mono-sm', `WARN ${w.code}`));
        tr.appendChild(elWithText('td', '', w.event || ''));
        tr.appendChild(elWithText('td', 'mono-xs', w.alarm || ''));
        wBody.appendChild(tr);
      });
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
      return String(f.id || '').toLowerCase().includes(q) || String(f.name || '').toLowerCase().includes(q) || String(f.options_summary || '').toLowerCase().includes(q);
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

  async function loadLogs() {
    const params = new URLSearchParams({ limit: '150' });
    const status = $('logFilterStatus') ? $('logFilterStatus').value : '';
    const action = $('logFilterAction') ? $('logFilterAction').value : '';
    const q = $('logSearch') ? $('logSearch').value.trim() : '';
    if (status) params.set('status', status);
    if (action) params.set('action', action);
    if (q) params.set('q', q);

    try {
      const data = await apiGet(`/api/logs?${params.toString()}`);
      state.logsData = data;
      const body = $('logsTableBody');
      if (body) {
        body.textContent = '';
        const rows = data.logs || [];
        if (!rows.length) {
          const tr = document.createElement('tr');
          const td = elWithText('td', 'empty-cell', 'No audit logs match the current filter.');
          td.colSpan = 5;
          tr.appendChild(td);
          body.appendChild(tr);
        } else {
          rows.forEach((r) => {
            const tr = document.createElement('tr');
            tr.appendChild(elWithText('td', 'mono-sm', r.ts || r.timestamp || ''));
            tr.appendChild(elWithText('td', 'mono-sm', r.action || ''));
            tr.appendChild(elWithText('td', 'mono-xs', r.trigger_type || r.trigger || ''));
            const tdSt = document.createElement('td');
            tdSt.appendChild(elWithText('span', `chip ${chipClassForStatus(r.status)}`, (r.status || '').toUpperCase()));
            tr.appendChild(tdSt);
            tr.appendChild(elWithText('td', '', r.message || ''));
            body.appendChild(tr);
          });
        }
      }
      setText('logCountBadge', `${data.count || 0} rows`);
    } catch (err) {
      showToast(`Failed to load logs: ${err.message}`, 'error');
    }
  }

  /* =======================================================================
     EVENT BINDINGS & BOOTSTRAP
     ======================================================================= */
  function initBindings() {
    // Clickable Hardware Topology Nodes -> Open Slide-Over Inspector Drawer
    document.querySelectorAll('[data-inspect]').forEach((el) => {
      el.addEventListener('click', () => openSubsystemDrawer(el.dataset.inspect));
    });
    const btnClose = $('btnCloseDrawer');
    const drawerBd = $('drawerBackdrop');
    if (btnClose) btnClose.addEventListener('click', closeSubsystemDrawer);
    if (drawerBd) drawerBd.addEventListener('click', closeSubsystemDrawer);
    const btnDeep = $('btnDrawerDeep');
    if (btnDeep) {
      btnDeep.addEventListener('click', () => {
        closeSubsystemDrawer();
        switchView('hardware');
      });
    }
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeSubsystemDrawer();
    });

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
          showToast('Live hardware & Modbus telemetry synced.', 'success');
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
    if ($('btnPrevDay')) $('btnPrevDay').addEventListener('click', () => loadHistory(addDays(state.historyDate, -1), false));
    if ($('btnNextDay')) $('btnNextDay').addEventListener('click', () => loadHistory(addDays(state.historyDate, 1), false));
    if ($('btnToday')) $('btnToday').addEventListener('click', () => loadHistory(BOOT.todayDate || new Date().toISOString().slice(0, 10), false));
    if ($('btnSyncCloudDay')) $('btnSyncCloudDay').addEventListener('click', () => loadHistory(state.historyDate, true));

    // Manual Controls
    document.querySelectorAll('[data-action]').forEach((btn) => {
      btn.addEventListener('click', () => executeManualAction(btn.dataset.action));
    });
    if ($('btnCtrlTelemetry')) {
      $('btnCtrlTelemetry').addEventListener('click', async () => {
        showToast('Polling live telemetry + Modbus registers...', 'info');
        const res = await apiGet('/api/telemetry?refresh=true');
        showCommandOutput('GET /api/telemetry?refresh=true', res);
        await loadStatus();
      });
    }
    if ($('btnCtrlAuthTest')) {
      $('btnCtrlAuthTest').addEventListener('click', async () => {
        showToast('Refreshing Dynamic SHA-1 session...', 'info');
        const res = await apiPost('/api/auth-test');
        showCommandOutput('POST /api/auth-test', res);
        showToast(res.message || res.error || 'Auth check complete', res.success ? 'success' : 'error');
        await loadStatus();
      });
    }
    if ($('btnClearCmd')) $('btnClearCmd').addEventListener('click', () => $('cmdOutputBox').classList.add('hidden'));

    // Notification Test Button
    if ($('btnTestNotify')) {
      $('btnTestNotify').addEventListener('click', async () => {
        showToast('Sending test notification to active channels...', 'info');
        const res = await apiPost('/api/notify-test');
        if (res.success) {
          showToast(`Test delivered (Telegram: ${res.delivery.telegram}, LINE: ${res.delivery.line})`, 'success');
        } else {
          showToast('No channel delivered — verify TELEGRAM_BOT_TOKEN / LINE credentials in Render.', 'warn');
        }
      });
    }

    // Hardware Sub-tabs & Search
    document.querySelectorAll('.tab-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const target = btn.dataset.hwtab;
        document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b === btn));
        if ($('hwPanelPrograms')) $('hwPanelPrograms').classList.toggle('active', target === 'programs');
        if ($('hwPanelParams')) $('hwPanelParams').classList.toggle('active', target === 'params');
        if ($('hwPanelControls')) $('hwPanelControls').classList.toggle('active', target === 'controls');
        if ($('hwPanelModbus')) $('hwPanelModbus').classList.toggle('active', target === 'modbus');
      });
    });
    if ($('hwStatusFilter')) {
      $('hwStatusFilter').addEventListener('change', renderHardware);
    }
    if ($('hwSearch')) {
      $('hwSearch').addEventListener('input', () => {
        renderHardware();
        renderControlsTable();
      });
    }
    if ($('btnRefreshHw')) {
      $('btnRefreshHw').addEventListener('click', async () => {
        showToast('Fetching 59 parameters + 61 Modbus registers...', 'info');
        await Promise.all([loadHardware(), loadControls()]);
        showToast('Hardware snapshot updated.', 'success');
      });
    }

    // Logs Filter Controls
    ['logFilterStatus', 'logFilterAction'].forEach((id) => {
      if ($(id)) $(id).addEventListener('change', loadLogs);
    });
    let searchTimer = null;
    if ($('logSearch')) {
      $('logSearch').addEventListener('input', () => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(loadLogs, 280);
      });
    }
    if ($('btnRefreshLogs')) $('btnRefreshLogs').addEventListener('click', loadLogs);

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
        localStorage.setItem('helios_api_key', state.apiKey);
        modal.classList.add('hidden');
        showToast('API key saved locally.', 'success');
      });
    }
  }

  async function boot() {
    initThemeAndDensity();
    initNavigation();
    initBindings();

    await loadStatus();
    await loadHistory(state.historyDate, false);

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
