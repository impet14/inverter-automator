/* =========================================================================
   HELIOS V5 — Hand-Crafted Infographics
   1. Thermal Arc Gauge (20–100 °C with 75 / 85 °C zones)
   2. Radial 24-Hour Schedule Clock (Normal + Billing 24–26 rings + live hand)
   3. Monthly Solar Yield Calendar Heatmap (Gold scale)
   ========================================================================= */

const SVG_NS = 'http://www.w3.org/2000/svg';

function svgEl(tag, attrs = {}, text = null) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== null && v !== undefined) el.setAttribute(k, String(v));
  }
  if (text !== null) el.textContent = text;
  return el;
}

function polar(cx, cy, r, deg) {
  const rad = (deg * Math.PI) / 180;
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
}

function arcPath(cx, cy, r, startDeg, endDeg) {
  let span = endDeg - startDeg;
  if (span <= 0) span += 360;
  if (span >= 359.9) span = 359.8;
  const s = polar(cx, cy, r, startDeg);
  const e = polar(cx, cy, r, startDeg + span);
  const large = span > 180 ? 1 : 0;
  return `M ${s.x.toFixed(2)} ${s.y.toFixed(2)} A ${r} ${r} 0 ${large} 1 ${e.x.toFixed(2)} ${e.y.toFixed(2)}`;
}

/* -------------------------------------------------------------------------
   1. THERMAL ARC GAUGE (20 °C .. 100 °C)
   ------------------------------------------------------------------------- */
export function renderThermoGauge(host, currentC, warnC = 75, critC = 85, lang = 'en') {
  if (!host) return;
  host.textContent = '';

  const cx = 130;
  const cy = 122;
  const r = 88;
  const minT = 20;
  const maxT = 100;
  const startA = -200;
  const totalSpan = 220; // -200° .. +20°

  const tempToAngle = (t) => {
    const clamped = Math.max(minT, Math.min(maxT, Number(t)));
    return startA + ((clamped - minT) / (maxT - minT)) * totalSpan;
  };

  const svg = svgEl('svg', { viewBox: '0 0 260 162', role: 'img', 'aria-label': 'Inverter temperature gauge' });

  // 3 Background thermal zones (with 2° visual gap between zones)
  const aWarn = tempToAngle(warnC);
  const aCrit = tempToAngle(critC);
  const aEnd = startA + totalSpan;

  svg.appendChild(svgEl('path', { d: arcPath(cx, cy, r, startA, aWarn - 1.4), class: 'g-zone g-zone-ok' }));
  svg.appendChild(svgEl('path', { d: arcPath(cx, cy, r, aWarn + 1.4, aCrit - 1.4), class: 'g-zone g-zone-warn' }));
  svg.appendChild(svgEl('path', { d: arcPath(cx, cy, r, aCrit + 1.4, aEnd), class: 'g-zone g-zone-crit' }));

  // Tick labels around outer perimeter
  for (const tv of [20, 50, warnC, critC, 100]) {
    const ang = tempToAngle(tv);
    const pLbl = polar(cx, cy, r + 19, ang);
    svg.appendChild(svgEl('text', {
      x: pLbl.x.toFixed(1),
      y: (pLbl.y + 3).toFixed(1),
      'text-anchor': 'middle',
      class: 'g-tick',
    }, `${Math.round(tv)}°`));
  }

  // Active arc + needle dot
  const hasVal = currentC !== null && currentC !== undefined && !Number.isNaN(Number(currentC));
  if (hasVal) {
    const val = Number(currentC);
    const aVal = tempToAngle(val);
    const stroke = val >= critC ? 'var(--alert)' : val >= warnC ? 'var(--warn)' : 'var(--battery)';
    if (aVal > startA + 1.5) {
      svg.appendChild(svgEl('path', {
        d: arcPath(cx, cy, r, startA, aVal),
        class: 'g-val',
        stroke,
      }));
    }
    const pt = polar(cx, cy, r, aVal);
    svg.appendChild(svgEl('circle', {
      cx: pt.x.toFixed(1),
      cy: pt.y.toFixed(1),
      r: '6.5',
      class: 'g-needle',
    }));
  }

  // Center numeric readout
  svg.appendChild(svgEl('text', {
    x: cx,
    y: cy - 6,
    'text-anchor': 'middle',
    class: 'g-num',
  }, hasVal ? `${Math.round(Number(currentC))}°C` : '—'));

  const bandLbl = !hasVal
    ? (lang === 'th' ? 'รอข้อมูลรีจิสเตอร์ 4557' : 'Waiting for Reg 4557')
    : Number(currentC) >= critC
      ? (lang === 'th' ? 'ร้อนจัด · ใกล้จุดตัด 95°C' : 'Critical · near 95 °C trip')
      : Number(currentC) >= warnC
        ? (lang === 'th' ? 'เริ่มร้อน · เฝ้าระวัง' : 'Elevated · monitor airflow')
        : (lang === 'th' ? 'อุณหภูมิปกติ (Reg 4557)' : 'Normal range · Reg 4557');

  svg.appendChild(svgEl('text', {
    x: cx,
    y: cy + 16,
    'text-anchor': 'middle',
    class: 'g-unit',
  }, bandLbl));

  host.appendChild(svg);
}

/* -------------------------------------------------------------------------
   2. RADIAL 24-HOUR SCHEDULE CLOCK
   ------------------------------------------------------------------------- */
function parseHhMmToMin(str, fallback) {
  const m = String(str || '').match(/(\d{1,2}):(\d{2})/);
  if (!m) return fallback;
  return parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
}

export function renderScheduleClock(host, billingGate = {}, nowMin = 0, currentMode = '—', lang = 'en') {
  if (!host) return;
  host.textContent = '';

  const cx = 160;
  const cy = 160;
  const rOuter = 114;
  const rInner = 90;

  const minToDeg = (m) => -90 + ((m % 1440) / 1440) * 360;

  const normalSolarMin = parseHhMmToMin(billingGate.normal_solar_schedule, 4 * 60);
  const billingSolarMin = parseHhMmToMin(billingGate.billing_solar_schedule, 10 * 60);
  const sbuMin = parseHhMmToMin(billingGate.sbu_schedule, 18 * 60 + 30);
  const isBilling = Boolean(billingGate.billing_period_active);

  const svg = svgEl('svg', { viewBox: '0 0 320 320', role: 'img', 'aria-label': '24-hour schedule clock' });

  // Ring tracks
  svg.appendChild(svgEl('circle', { cx, cy, r: rOuter, class: 'sc-track', 'stroke-width': 16 }));
  svg.appendChild(svgEl('circle', { cx, cy, r: rInner, class: 'sc-track', 'stroke-width': 12 }));

  // Outer ring: Normal days (Solar 04:00 -> 18:30, SBU 18:30 -> 04:00)
  const outDim = isBilling ? ' is-dim' : '';
  svg.appendChild(svgEl('path', {
    d: arcPath(cx, cy, rOuter, minToDeg(normalSolarMin), minToDeg(sbuMin)),
    class: `sc-seg${outDim}`,
    'data-m': 'solar',
    'stroke-width': 16,
  }));
  svg.appendChild(svgEl('path', {
    d: arcPath(cx, cy, rOuter, minToDeg(sbuMin), minToDeg(normalSolarMin) + 360),
    class: `sc-seg${outDim}`,
    'data-m': 'sbu',
    'stroke-width': 16,
  }));

  // Inner ring: Billing days 24–26 (Solar 10:00 -> 18:30, SBU 18:30 -> 10:00)
  const inDim = isBilling ? '' : ' is-dim';
  svg.appendChild(svgEl('path', {
    d: arcPath(cx, cy, rInner, minToDeg(billingSolarMin), minToDeg(sbuMin)),
    class: `sc-seg${inDim}`,
    'data-m': 'solar',
    'stroke-width': 12,
  }));
  svg.appendChild(svgEl('path', {
    d: arcPath(cx, cy, rInner, minToDeg(sbuMin), minToDeg(billingSolarMin) + 360),
    class: `sc-seg${inDim}`,
    'data-m': 'sbu',
    'stroke-width': 12,
  }));

  // 24 hour ticks & labels
  for (let h = 0; h < 24; h += 1) {
    const deg = minToDeg(h * 60);
    const major = h % 6 === 0 || h === 4 || h === 10 || h === 18;
    const p1 = polar(cx, cy, 128, deg);
    const p2 = polar(cx, cy, major ? 135 : 132, deg);
    svg.appendChild(svgEl('line', {
      x1: p1.x.toFixed(1),
      y1: p1.y.toFixed(1),
      x2: p2.x.toFixed(1),
      y2: p2.y.toFixed(1),
      class: major ? 'sc-tick-major' : 'sc-tick',
    }));
    if (h % 4 === 0 || h === 10 || h === 18) {
      const pl = polar(cx, cy, 148, deg);
      const lbl = h === 18 ? '18:30' : `${String(h).padStart(2, '0')}`;
      svg.appendChild(svgEl('text', {
        x: pl.x.toFixed(1),
        y: (pl.y + 3.5).toFixed(1),
        'text-anchor': 'middle',
        class: 'sc-lbl',
      }, lbl));
    }
  }

  // Live sweeping clock hand
  const handDeg = minToDeg(nowMin);
  const pHandInner = polar(cx, cy, 62, handDeg);
  const pHandOuter = polar(cx, cy, 125, handDeg);
  svg.appendChild(svgEl('line', {
    x1: pHandInner.x.toFixed(1),
    y1: pHandInner.y.toFixed(1),
    x2: pHandOuter.x.toFixed(1),
    y2: pHandOuter.y.toFixed(1),
    class: 'sc-hand',
  }));
  svg.appendChild(svgEl('circle', { cx: pHandOuter.x.toFixed(1), cy: pHandOuter.y.toFixed(1), r: '3.8', class: 'sc-hub' }));

  // Center labels
  const hh = String(Math.floor(nowMin / 60) % 24).padStart(2, '0');
  const mm = String(Math.floor(nowMin % 60)).padStart(2, '0');
  svg.appendChild(svgEl('text', { x: cx, y: cy - 22, 'text-anchor': 'middle', class: 'sc-c1' },
    isBilling ? (lang === 'th' ? 'วันจดมิเตอร์' : 'Billing cycle') : (lang === 'th' ? 'ตารางปกติ' : 'Normal cycle')));
  svg.appendChild(svgEl('text', { x: cx, y: cy + 5, 'text-anchor': 'middle', class: 'sc-c2' }, currentMode || '—'));
  svg.appendChild(svgEl('text', { x: cx, y: cy + 25, 'text-anchor': 'middle', class: 'sc-c3' },
    `${hh}:${mm} · ${lang === 'th' ? `วันที่ ${billingGate.current_day ?? '—'}` : `Day ${billingGate.current_day ?? '—'}`}`));

  host.appendChild(svg);
}

/* -------------------------------------------------------------------------
   3. MONTHLY CALENDAR HEATMAP
   ------------------------------------------------------------------------- */
const DOW_EN = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const DOW_TH = ['จ', 'อ', 'พ', 'พฤ', 'ศ', 'ส', 'อา'];

export function formatMonthTitle(ym, lang = 'en') {
  const m = String(ym || '').match(/^(\d{4})-(\d{2})$/);
  if (!m) return ym || '—';
  const dt = new Date(Date.UTC(parseInt(m[1], 10), parseInt(m[2], 10) - 1, 15));
  return new Intl.DateTimeFormat(lang === 'th' ? 'th-TH' : 'en-US', {
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(dt);
}

export function renderCalendarHeatmap(gridEl, summaryEl, monthEl, calData, todayStr, lang = 'en', onSelectDate = null) {
  if (!gridEl || !calData) return;
  const ym = calData.month || (todayStr || '').slice(0, 7);
  if (monthEl) monthEl.textContent = formatMonthTitle(ym, lang);

  gridEl.textContent = '';
  const dows = lang === 'th' ? DOW_TH : DOW_EN;
  for (const d of dows) {
    const hd = document.createElement('div');
    hd.className = 'cal-dow';
    hd.textContent = d;
    gridEl.appendChild(hd);
  }

  const [yStr, mStr] = ym.split('-');
  const year = parseInt(yStr, 10);
  const monthIdx = parseInt(mStr, 10) - 1;
  if (Number.isNaN(year) || Number.isNaN(monthIdx)) return;

  const firstUtc = new Date(Date.UTC(year, monthIdx, 1));
  const daysInMonth = new Date(Date.UTC(year, monthIdx + 1, 0)).getUTCDate();
  // Convert Sunday=0..Saturday=6 to Monday=0..Sunday=6
  const leadEmpty = (firstUtc.getUTCDay() + 6) % 7;

  const byDate = new Map();
  for (const row of calData.days || []) {
    byDate.set(row.date, row);
  }

  for (let i = 0; i < leadEmpty; i += 1) {
    const empty = document.createElement('div');
    empty.className = 'cal-cell is-empty';
    gridEl.appendChild(empty);
  }

  const rate = Number(calData.rate_thb || 4.2);
  for (let day = 1; day <= daysInMonth; day += 1) {
    const dateStr = `${ym}-${String(day).padStart(2, '0')}`;
    const rec = byDate.get(dateStr);
    const kwh = rec ? Number(rec.solar_kwh || 0) : 0;

    const cell = document.createElement('div');
    let cls = 'cal-cell';
    if (todayStr && dateStr > todayStr) {
      cls += ' is-future';
    } else if (kwh > 0) {
      if (kwh >= 25) cls += ' l4';
      else if (kwh >= 18) cls += ' l3';
      else if (kwh >= 10) cls += ' l2';
      else cls += ' l1';
    }
    if (dateStr === todayStr) cls += ' is-today';
    cell.className = cls;
    cell.textContent = String(day);

    if (rec && (rec.samples || 0) > 0) {
      const thb = Math.round(kwh * rate);
      const peakT = rec.max_temp_c != null ? ` · ${Math.round(rec.max_temp_c)} °C` : '';
      cell.title = `${dateStr} · ${kwh.toFixed(2)} kWh (~฿${thb})${peakT}`;
      if (onSelectDate) {
        cell.style.cursor = 'pointer';
        cell.addEventListener('click', () => onSelectDate(dateStr));
      }
    } else if (!todayStr || dateStr <= todayStr) {
      cell.title = lang === 'th' ? `${dateStr} · ไม่มีข้อมูลที่บันทึก` : `${dateStr} · No recorded telemetry`;
    }
    gridEl.appendChild(cell);
  }

  if (summaryEl) {
    const count = (calData.days || []).filter((d) => Number(d.solar_kwh || 0) > 0).length;
    const tot = Number(calData.total_kwh || 0).toFixed(1);
    const avg = Number(calData.avg_kwh || 0).toFixed(1);
    summaryEl.textContent = lang === 'th'
      ? `รวม ${tot} kWh จาก ${count} วัน (เฉลี่ย ${avg} kWh/วัน)`
      : `${tot} kWh across ${count} recorded days (avg ${avg} kWh/day)`;
  }
}
