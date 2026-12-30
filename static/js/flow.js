/* =========================================================================
   HELIOS V5 — Signature Living Energy Flow & Time-Aware Sun Arc Engine
   ========================================================================= */

const SVG_NS = 'http://www.w3.org/2000/svg';

function fmtFlowPower(w) {
  if (w == null || Number.isNaN(Number(w))) return '—';
  const n = Math.abs(Number(w));
  if (n >= 1000) return `${(n / 1000).toFixed(2)} kW`;
  return `${Math.round(n)} W`;
}

export class FlowScene {
  constructor() {
    this.branches = {
      solar:   { pathId: 'flSolar', color: 'var(--solar)',   watts: 0, dir: 1, particles: [] },
      grid:    { pathId: 'flGrid',  color: 'var(--grid)',    watts: 0, dir: 1, particles: [] },
      home:    { pathId: 'flHome',  color: 'var(--home)',    watts: 0, dir: 1, particles: [] },
      battery: { pathId: 'flBatt',  color: 'var(--battery)', watts: 0, dir: 1, particles: [] },
    };
    this.rafId = null;
    this.lastTs = 0;
    this.paused = false;
    this.reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  setPaused(flag) {
    this.paused = Boolean(flag);
    if (!this.paused && !this.rafId && !this.reducedMotion) {
      this.lastTs = performance.now();
      this.rafId = requestAnimationFrame((t) => this._tick(t));
    }
  }

  update(statusData, lang = 'en') {
    if (!statusData) return;
    const t = statusData.telemetry || {};
    const temp = statusData.temperature || {};
    const econ = statusData.economics || {};
    const eng = statusData.engineering || {};
    const pq = eng.power_quality || {};
    const pv = eng.pv_performance || {};
    const sun = statusData.sun || {};
    const wx = statusData.weather || {};
    const mode = statusData.inverter_mode || {};

    // 1. Sky phase & Sun Arc
    const hero = document.getElementById('hero');
    if (hero && sun.phase) {
      hero.setAttribute('data-phase', sun.phase);
    }
    this._renderSunArc(sun, wx, lang);

    // 2. Compute true branch flows & directions
    const pvW = Math.max(0, Number(t.pv_power || 0));
    const loadW = Math.max(0, Number(t.load_power || 0));
    const battV = Number(t.battery_voltage || 48);
    const chgA = Math.max(0, Number(t.battery_charge_current || 0));
    const disA = Math.max(0, Number(t.battery_discharge_current || 0));
    const chgW = Math.round(chgA * battV);
    const disW = Math.round(disA * battV);
    const expW = Math.max(0, Number(t.est_grid_export_w || econ.est_grid_export_w || 0));
    const gridOnline = t.grid_online === true;
    const work = String(t.working_state || '').toLowerCase();

    // Estimate grid import when online and load exceeds PV + battery discharge
    let gridImportW = 0;
    if (gridOnline && expW <= 80) {
      if (pvW + disW < loadW) {
        gridImportW = Math.max(0, loadW - pvW - disW);
      } else if (work.includes('line') && pvW < 30 && disW < 30) {
        gridImportW = loadW;
      }
    }

    const solarActive = pvW >= 18;
    const homeActive = loadW >= 15;
    const battActive = chgW >= 25 || disW >= 25;
    const battWatts = chgW >= disW ? chgW : disW;
    const battDir = chgW >= disW ? 1 : -1; // 1: Inv -> Batt (charge), -1: Batt -> Inv (discharge)

    const gridExporting = gridOnline && expW > 100;
    const gridActive = gridExporting || gridImportW >= 18;
    const gridWatts = gridExporting ? expW : gridImportW;
    const gridDir = gridExporting ? -1 : 1; // 1: Grid -> Inv (import), -1: Inv -> Grid (export)

    this._configureBranch('solar',   solarActive ? pvW : 0, 1);
    this._configureBranch('home',    homeActive ? loadW : 0, 1);
    this._configureBranch('battery', battActive ? battWatts : 0, battDir);
    this._configureBranch('grid',    gridActive ? gridWatts : 0, gridDir);

    // 3. Node states & clean readouts
    this._setNode('nodeSolar', solarActive, 'nvSolar', t.pv_power != null ? fmtFlowPower(pvW) : '—', 'nsSolar',
      solarActive
        ? `${Math.round(Number(t.pv_voltage || 0))} V · ${(pv.pv_current_a ?? 0).toFixed(1)} A`
        : (sun.is_day
            ? (lang === 'th' ? 'แสงน้อย' : 'Low light')
            : (lang === 'th' ? `เริ่ม ${sun.sunrise || '06:30'}` : `Resumes ${sun.sunrise || '06:30'}`)));

    this._setNode('nodeHome', homeActive, 'nvHome', t.load_power != null ? fmtFlowPower(loadW) : '—', 'nsHome',
      pq.load_apparent_va != null
        ? `${Math.round(pq.load_apparent_va)} VA · PF ${pq.power_factor != null ? pq.power_factor.toFixed(2) : '—'}`
        : '');

    let gridMain = '—';
    let gridSub = '';
    if (t.grid_online === false) {
      gridMain = lang === 'th' ? 'ไฟดับ' : 'Offline';
      gridSub = lang === 'th' ? 'ใช้ไฟสำรอง' : 'Backup active';
    } else if (gridExporting) {
      gridMain = `−${fmtFlowPower(expW)}`;
      gridSub = lang === 'th' ? 'ส่งออกกริด (HYd)' : 'Exporting (HYd)';
    } else if (gridImportW >= 18) {
      gridMain = fmtFlowPower(gridImportW);
      gridSub = `${Number(t.grid_voltage || 0).toFixed(0)} V · ${Number(t.grid_frequency || 50).toFixed(1)} Hz`;
    } else if (gridOnline) {
      gridMain = `${Number(t.grid_voltage || 0).toFixed(0)} V`;
      gridSub = lang === 'th' ? 'สแตนด์บายพร้อมใช้' : 'Standby · online';
    }
    this._setNode('nodeGrid', gridActive, 'nvGrid', gridMain, 'nsGrid', gridSub);

    const soc = t.battery_soc != null ? Math.max(0, Math.min(100, Number(t.battery_soc))) : null;
    let battSub = '';
    if (chgW >= 25) battSub = `+${fmtFlowPower(chgW)} · ${Number(t.battery_voltage || 0).toFixed(1)} V`;
    else if (disW >= 25) battSub = `−${fmtFlowPower(disW)} · ${Number(t.battery_voltage || 0).toFixed(1)} V`;
    else if (t.battery_voltage != null) battSub = `${Number(t.battery_voltage).toFixed(1)} V · ${lang === 'th' ? 'พัก' : 'Resting'}`;
    this._setNode('nodeBatt', battActive, 'nvBatt', soc != null ? `${soc}%` : '—', 'nsBatt', battSub);

    const socArc = document.getElementById('socArc');
    if (socArc && soc != null) {
      socArc.setAttribute('stroke-dasharray', `${soc} 100`);
      socArc.classList.toggle('is-crit', soc < 20);
      socArc.classList.toggle('is-low', soc >= 20 && soc < 38);
    }

    // 4. Central Inverter Card
    const led = document.getElementById('coreLed');
    if (led) led.setAttribute('data-rgb', econ.inverter_rgb_mode || 'standby');
    const coreMode = document.getElementById('coreMode');
    if (coreMode) coreMode.textContent = mode.mode || '—';
    const coreSub = document.getElementById('coreSub');
    if (coreSub) {
      const tc = temp.current_c != null ? `${Math.round(temp.current_c)}°C` : '—°C';
      const bv = temp.bus_voltage != null ? `${Math.round(temp.bus_voltage)}V` : '';
      coreSub.textContent = bv ? `${tc} · ${bv}` : tc;
    }

    if (!this.rafId && !this.paused && !this.reducedMotion) {
      this.lastTs = performance.now();
      this.rafId = requestAnimationFrame((ts) => this._tick(ts));
    }
  }

  _renderSunArc(sun, wx, lang) {
    const sr = document.getElementById('sunriseLbl');
    const sn = document.getElementById('noonLbl');
    const ss = document.getElementById('sunsetLbl');
    const arc = document.getElementById('sunArcDone');
    const dot = document.getElementById('sunDot');
    const cap = document.getElementById('sunCaption');

    if (sr) sr.textContent = sun.sunrise || '06:35';
    if (sn) sn.textContent = sun.solar_noon || '12:20';
    if (ss) ss.textContent = sun.sunset || '18:05';

    if (arc && dot) {
      if (sun.is_day && sun.progress != null) {
        const p = Math.max(0, Math.min(1, Number(sun.progress)));
        arc.setAttribute('stroke-dasharray', `${(p * 100).toFixed(1)} 100`);
        try {
          const len = arc.getTotalLength();
          const pt = arc.getPointAtLength(p * len);
          dot.setAttribute('transform', `translate(${pt.x.toFixed(1)} ${pt.y.toFixed(1)})`);
        } catch (_e) {
          // Fallback parametric point if SVG hidden during layout
          const ang = Math.PI * (1 - p);
          const x = 180 + 162 * Math.cos(ang);
          const y = 100 - 86 * Math.sin(ang);
          dot.setAttribute('transform', `translate(${x.toFixed(1)} ${y.toFixed(1)})`);
        }
        dot.classList.remove('is-night');
      } else {
        arc.setAttribute('stroke-dasharray', '0 100');
        dot.classList.add('is-night');
      }
    }

    if (cap) {
      const irr = wx && wx.irradiance_wm2 != null && wx.irradiance_wm2 > 0
        ? ` · ${Math.round(wx.irradiance_wm2)} W/m²`
        : '';
      if (sun.is_day && sun.progress != null) {
        const pct = Math.round(Number(sun.progress) * 100);
        cap.textContent = lang === 'th'
          ? `ช่วงกลางวัน (${pct}% ของเส้นทางดวงอาทิตย์) · ตกเวลา ${sun.sunset || '—'}${irr}`
          : `Daylight · ${pct}% across the sky · sunset ${sun.sunset || '—'}${irr}`;
      } else {
        const mins = Number(sun.minutes_to_sunrise || 0);
        const h = Math.floor(mins / 60);
        const m = Math.round(mins % 60);
        const waitEn = mins > 0 ? ` · in ${h > 0 ? `${h}h ` : ''}${m}m` : '';
        const waitTh = mins > 0 ? ` · อีก ${h > 0 ? `${h} ชม. ` : ''}${m} นาที` : '';
        cap.textContent = lang === 'th'
          ? `เวลากลางคืน · พระอาทิตย์ขึ้น ${sun.sunrise || '06:35'}${waitTh}`
          : `Night · sunrise ${sun.sunrise || '06:35'}${waitEn}`;
      }
    }
  }

  _setNode(nodeId, isOn, valId, valTxt, subId, subTxt) {
    const g = document.getElementById(nodeId);
    if (g) g.classList.toggle('is-on', Boolean(isOn));
    const v = document.getElementById(valId);
    if (v) v.textContent = valTxt;
    const s = document.getElementById(subId);
    if (s) s.textContent = subTxt || '\u00A0';
  }

  _configureBranch(key, watts, dir) {
    const b = this.branches[key];
    if (!b) return;
    b.watts = watts;
    b.dir = dir;
    const pathEl = document.getElementById(b.pathId);
    if (pathEl) {
      pathEl.classList.toggle('is-on', watts > 0);
    }

    const host = document.getElementById('flParticles');
    if (!host) return;

    const targetCount = watts <= 0 || this.reducedMotion
      ? 0
      : watts < 180 ? 1
      : watts < 900 ? 2
      : watts < 2400 ? 3
      : 4;

    while (b.particles.length > targetCount) {
      const p = b.particles.pop();
      p.el.remove();
    }
    while (b.particles.length < targetCount) {
      const c = document.createElementNS(SVG_NS, 'circle');
      c.setAttribute('class', 'particle');
      c.setAttribute('fill', b.color);
      c.style.color = b.color;
      host.appendChild(c);
      b.particles.push({ el: c, t: b.particles.length / Math.max(1, targetCount) });
    }

    const radius = watts > 2200 ? 3.8 : watts > 600 ? 3.2 : 2.6;
    b.particles.forEach((p, idx) => {
      p.el.setAttribute('r', String(radius));
      // Evenly space phases when count changes
      if (targetCount > 1) p.t = (p.t + idx / targetCount) % 1;
    });
  }

  _tick(now) {
    if (this.paused || document.hidden || this.reducedMotion) {
      this.rafId = null;
      return;
    }
    const dt = Math.min(0.08, Math.max(0.001, (now - this.lastTs) / 1000));
    this.lastTs = now;

    let anyActive = false;
    for (const key of Object.keys(this.branches)) {
      const b = this.branches[key];
      if (!b.watts || !b.particles.length) continue;
      const pathEl = document.getElementById(b.pathId);
      if (!pathEl) continue;
      let total = 0;
      try {
        total = pathEl.getTotalLength();
      } catch (_e) {
        continue;
      }
      if (total <= 0) continue;
      anyActive = true;

      const speed = 0.24 + Math.min(0.58, (b.watts / 4500) * 0.58);
      for (const p of b.particles) {
        p.t = (p.t + dt * speed) % 1;
        const pos = b.dir === 1 ? p.t : (1 - p.t);
        const pt = pathEl.getPointAtLength(pos * total);
        p.el.setAttribute('cx', pt.x.toFixed(1));
        p.el.setAttribute('cy', pt.y.toFixed(1));
        // Smooth fade at endpoints
        const edge = Math.min(p.t, 1 - p.t);
        const alpha = edge < 0.12 ? (edge / 0.12) : 1;
        p.el.setAttribute('opacity', alpha.toFixed(2));
      }
    }

    if (anyActive) {
      this.rafId = requestAnimationFrame((t) => this._tick(t));
    } else {
      this.rafId = null;
    }
  }
}
