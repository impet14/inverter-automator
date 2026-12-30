/* =========================================================================
   HELIOS V5 — True 24-Hour Time-Axis Chart Engine (Chart.js 4)
   Fixed 00:00–24:00 linear axes · Sunrise/Sunset night bands · Switch markers
   ========================================================================= */

const instances = new Map();

function themePalette() {
  const isLight = document.documentElement.getAttribute('data-theme') === 'light';
  return {
    isLight,
    text: isLight ? '#4a5363' : '#9aa3b2',
    muted: isLight ? '#8a93a3' : '#5e6675',
    grid: isLight ? 'rgba(12, 18, 28, 0.065)' : 'rgba(255, 255, 255, 0.055)',
    night: isLight ? 'rgba(15, 23, 42, 0.045)' : 'rgba(0, 0, 0, 0.26)',
    nowLine: isLight ? 'rgba(11, 15, 23, 0.32)' : 'rgba(236, 239, 244, 0.32)',
    switchLine: isLight ? 'rgba(91, 92, 230, 0.28)' : 'rgba(139, 140, 248, 0.28)',
    solar: isLight ? '#d48a00' : '#f5b83d',
    solarFill: isLight ? 'rgba(212, 138, 0, 0.16)' : 'rgba(245, 184, 61, 0.18)',
    home: isLight ? '#2a3342' : '#e9eef5',
    homeFill: isLight ? 'rgba(42, 51, 66, 0.10)' : 'rgba(233, 238, 245, 0.10)',
    battery: isLight ? '#0b9f6c' : '#2fd69b',
    batteryFill: isLight ? 'rgba(11, 159, 108, 0.13)' : 'rgba(47, 214, 155, 0.14)',
    gridCol: isLight ? '#5b5ce6' : '#8b8cf8',
    gridFill: isLight ? 'rgba(91, 92, 230, 0.12)' : 'rgba(139, 140, 248, 0.13)',
    alert: isLight ? '#e5483b' : '#ff6b5e',
    alertFill: isLight ? 'rgba(229, 72, 59, 0.13)' : 'rgba(255, 107, 94, 0.14)',
    warn: isLight ? '#c97a00' : '#ffb547',
    tooltipBg: isLight ? 'rgba(255, 255, 255, 0.96)' : 'rgba(14, 17, 23, 0.95)',
    tooltipText: isLight ? '#0b0f17' : '#eceff4',
    tooltipBorder: isLight ? 'rgba(12, 18, 28, 0.12)' : 'rgba(255, 255, 255, 0.12)',
  };
}

export function tsToMinutes(ts) {
  const m = String(ts || '').match(/(\d{2}):(\d{2})(?::(\d{2}))?/);
  if (!m) return null;
  return parseInt(m[1], 10) * 60 + parseInt(m[2], 10) + (parseInt(m[3] || '0', 10) / 60);
}

export function minToHhMm(min) {
  const clamped = Math.max(0, Math.min(1440, Math.round(Number(min || 0))));
  if (clamped === 1440) return '24:00';
  const h = String(Math.floor(clamped / 60)).padStart(2, '0');
  const m = String(clamped % 60).padStart(2, '0');
  return `${h}:${m}`;
}

function mountChart(key, canvasId, config) {
  if (typeof window.Chart === 'undefined') return null;
  const canvas = document.getElementById(canvasId);
  if (!canvas) return null;
  const prev = instances.get(key);
  if (prev) prev.destroy();
  const chart = new window.Chart(canvas.getContext('2d'), config);
  instances.set(key, chart);
  return chart;
}

/**
 * Custom Chart.js backdrop plugin for 24h charts:
 * - Shades pre-sunrise and post-sunset night bands
 * - Draws schedule switch markers (Solar 04:00/10:00 & SBU 18:30)
 * - Draws subtle "Now" vertical hairline when viewing today
 */
const dayContextPlugin = {
  id: 'heliosDayContext',
  beforeDatasetsDraw(chart, _args, opts) {
    if (!opts || !opts.enabled) return;
    const { ctx, chartArea, scales } = chart;
    const x = scales.x;
    if (!chartArea || !x) return;

    const { top, bottom, left, right } = chartArea;
    ctx.save();

    // 1. Night bands
    if (opts.sunriseMin != null && opts.sunsetMin != null) {
      ctx.fillStyle = opts.nightColor || 'rgba(0,0,0,0.22)';
      const xSr = Math.max(left, Math.min(right, x.getPixelForValue(opts.sunriseMin)));
      const xSs = Math.max(left, Math.min(right, x.getPixelForValue(opts.sunsetMin)));
      if (xSr > left) ctx.fillRect(left, top, xSr - left, bottom - top);
      if (right > xSs) ctx.fillRect(xSs, top, right - xSs, bottom - top);
    }

    // 2. Schedule switch markers
    if (Array.isArray(opts.switches)) {
      ctx.strokeStyle = opts.switchColor || 'rgba(139,140,248,0.26)';
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 4]);
      ctx.font = "500 9.5px 'Geist Mono', monospace";
      ctx.fillStyle = opts.labelColor || '#8a93a3';
      for (const sw of opts.switches) {
        const px = x.getPixelForValue(sw.min);
        if (px >= left && px <= right) {
          ctx.beginPath();
          ctx.moveTo(px, top);
          ctx.lineTo(px, bottom);
          ctx.stroke();
          if (sw.label) {
            ctx.fillText(sw.label, px + 4, top + 11);
          }
        }
      }
      ctx.setLineDash([]);
    }

    // 3. "Now" hairline
    if (opts.nowMin != null && opts.isToday) {
      const px = x.getPixelForValue(opts.nowMin);
      if (px >= left && px <= right) {
        ctx.strokeStyle = opts.nowColor || 'rgba(255,255,255,0.32)';
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(px, top);
        ctx.lineTo(px, bottom);
        ctx.stroke();
      }
    }

    ctx.restore();
  },
};

function toSeries(points, getter) {
  const out = [];
  for (const p of points || []) {
    const x = tsToMinutes(p.ts || p.timestamp);
    if (x === null) continue;
    const y = getter(p);
    if (y === null || y === undefined || Number.isNaN(Number(y))) continue;
    out.push({ x, y: Number(y) });
  }
  out.sort((a, b) => a.x - b.x);
  return out;
}

function base24hScale(pal, step = 240) {
  return {
    type: 'linear',
    min: 0,
    max: 1440,
    ticks: {
      stepSize: step,
      color: pal.muted,
      font: { family: "'Geist Mono', monospace", size: 10 },
      callback: (v) => minToHhMm(v),
      maxRotation: 0,
    },
    grid: { color: pal.grid },
    border: { display: false },
  };
}

function baseTooltip(pal) {
  return {
    backgroundColor: pal.tooltipBg,
    titleColor: pal.tooltipText,
    bodyColor: pal.tooltipText,
    borderColor: pal.tooltipBorder,
    borderWidth: 1,
    padding: 10,
    cornerRadius: 10,
    titleFont: { family: "'Geist Mono', monospace", size: 11, weight: '600' },
    bodyFont: { family: "'Inter Tight', sans-serif", size: 12 },
    callbacks: {
      title: (items) => (items.length && items[0].parsed ? minToHhMm(items[0].parsed.x) : ''),
    },
  };
}

/* -------------------------------------------------------------------------
   KPI SPARKLINES (Fixed 00:00–24:00 axis + "Now" endpoint dot)
   ------------------------------------------------------------------------- */
export function renderKpiSparklines(points, context = {}) {
  const pal = themePalette();
  const defs = [
    { key: 'spSolar', id: 'spSolar', color: pal.solar, fill: pal.solarFill, yOpt: { beginAtZero: true }, fn: (p) => (p.pv_power != null ? p.pv_power / 1000 : null) },
    { key: 'spBatt',  id: 'spBatt',  color: pal.battery, fill: pal.batteryFill, yOpt: { min: 0, max: 100 }, fn: (p) => p.battery_soc },
    { key: 'spHome',  id: 'spHome',  color: pal.home, fill: pal.homeFill, yOpt: { beginAtZero: true }, fn: (p) => (p.load_power != null ? p.load_power / 1000 : null) },
    { key: 'spGrid',  id: 'spGrid',  color: pal.gridCol, fill: pal.gridFill, yOpt: { suggestedMin: 215, suggestedMax: 248 }, fn: (p) => p.grid_voltage },
  ];

  for (const d of defs) {
    const series = toSeries(points, d.fn);
    const lastIdx = series.length - 1;
    mountChart(d.key, d.id, {
      type: 'line',
      plugins: [dayContextPlugin],
      data: {
        datasets: [
          {
            data: series,
            borderColor: d.color,
            backgroundColor: d.fill,
            fill: true,
            tension: 0.3,
            borderWidth: 1.6,
            pointRadius: (ctx) => (ctx.dataIndex === lastIdx ? 2.8 : 0),
            pointBackgroundColor: d.color,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 350 },
        interaction: { mode: 'nearest', axis: 'x', intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: { enabled: false },
          heliosDayContext: {
            enabled: true,
            isToday: Boolean(context.isToday),
            nowMin: context.nowMin,
            nowColor: pal.nowLine,
          },
        },
        scales: {
          x: { type: 'linear', min: 0, max: 1440, display: false },
          y: { ...d.yOpt, display: false },
        },
      },
    });
  }
}

/* -------------------------------------------------------------------------
   TODAY'S ENERGY STORY (24h Fixed Axis + Night Shading + Schedule Switches)
   ------------------------------------------------------------------------- */
export function renderStoryChart(points, context = {}, lang = 'en') {
  const pal = themePalette();
  const pvSeries = toSeries(points, (p) => p.pv_power);
  const loadSeries = toSeries(points, (p) => p.load_power);
  const socSeries = toSeries(points, (p) => p.battery_soc);

  const solarSwitchMin = context.isBilling ? 10 * 60 : 4 * 60;
  const switches = [
    { min: solarSwitchMin, label: 'SOLAR' },
    { min: 18 * 60 + 30, label: 'SBU' },
  ];

  mountChart('storyChart', 'storyChart', {
    type: 'line',
    plugins: [dayContextPlugin],
    data: {
      datasets: [
        {
          label: lang === 'th' ? 'โซลาร์ (W)' : 'Solar (W)',
          data: pvSeries,
          borderColor: pal.solar,
          backgroundColor: pal.solarFill,
          fill: true,
          tension: 0.28,
          pointRadius: 0,
          borderWidth: 2,
          yAxisID: 'y',
        },
        {
          label: lang === 'th' ? 'บ้านใช้ไฟ (W)' : 'Home load (W)',
          data: loadSeries,
          borderColor: pal.home,
          backgroundColor: pal.homeFill,
          fill: true,
          tension: 0.28,
          pointRadius: 0,
          borderWidth: 1.6,
          yAxisID: 'y',
        },
        {
          label: lang === 'th' ? 'แบตเตอรี่ (%)' : 'Battery (%)',
          data: socSeries,
          borderColor: pal.battery,
          borderDash: [4, 4],
          fill: false,
          tension: 0.25,
          pointRadius: 0,
          borderWidth: 1.6,
          yAxisID: 'y1',
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      layout: { padding: { left: 2, right: 6 } },
      interaction: { mode: 'nearest', axis: 'x', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: baseTooltip(pal),
        heliosDayContext: {
          enabled: true,
          sunriseMin: context.sunriseMin ?? 395,
          sunsetMin: context.sunsetMin ?? 1085,
          nightColor: pal.night,
          switches,
          switchColor: pal.switchLine,
          labelColor: pal.muted,
          isToday: Boolean(context.isToday),
          nowMin: context.nowMin,
          nowColor: pal.nowLine,
        },
      },
      scales: {
        x: base24hScale(pal, 240),
        y: {
          position: 'left',
          beginAtZero: true,
          suggestedMax: 2000,
          ticks: {
            color: pal.muted,
            maxTicksLimit: 5,
            font: { family: "'Geist Mono', monospace", size: 10 },
            callback: (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}k` : `${v}`),
          },
          grid: { color: pal.grid },
          border: { display: false },
        },
        y1: {
          position: 'right',
          min: 0,
          max: 100,
          ticks: {
            color: pal.battery,
            stepSize: 25,
            font: { family: "'Geist Mono', monospace", size: 10 },
            callback: (v) => `${v}%`,
          },
          grid: { drawOnChartArea: false },
          border: { display: false },
        },
      },
    },
  });
}

/* -------------------------------------------------------------------------
   ENERGY VIEW — 5 DEEP ANALYTICS CHARTS
   ------------------------------------------------------------------------- */
export function renderEnergyCharts(historyData, context = {}, lang = 'en') {
  if (!historyData) return;
  const pal = themePalette();
  const pts = historyData.points || [];
  const sums = historyData.daily_summaries || [];
  const mono = { family: "'Geist Mono', monospace", size: 10 };

  const dayPluginCfg = {
    enabled: true,
    sunriseMin: context.sunriseMin ?? 395,
    sunsetMin: context.sunsetMin ?? 1085,
    nightColor: pal.night,
    isToday: Boolean(context.isToday),
    nowMin: context.nowMin,
    nowColor: pal.nowLine,
  };

  // 1. Solar vs Home Load (24h)
  mountChart('chPower', 'chPower', {
    type: 'line',
    plugins: [dayContextPlugin],
    data: {
      datasets: [
        { label: lang === 'th' ? 'โซลาร์ (W)' : 'Solar (W)', data: toSeries(pts, (p) => p.pv_power), borderColor: pal.solar, backgroundColor: pal.solarFill, fill: true, tension: 0.25, pointRadius: 0, borderWidth: 2 },
        { label: lang === 'th' ? 'โหลดบ้าน (W)' : 'Home load (W)', data: toSeries(pts, (p) => p.load_power), borderColor: pal.home, backgroundColor: pal.homeFill, fill: true, tension: 0.25, pointRadius: 0, borderWidth: 1.6 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      layout: { padding: { left: 2, right: 6 } },
      interaction: { mode: 'nearest', axis: 'x', intersect: false },
      plugins: { legend: { labels: { color: pal.text, boxWidth: 10, font: mono } }, tooltip: baseTooltip(pal), heliosDayContext: dayPluginCfg },
      scales: {
        x: base24hScale(pal, 240),
        y: { beginAtZero: true, ticks: { color: pal.muted, font: mono }, grid: { color: pal.grid }, border: { display: false } },
      },
    },
  });

  // 2. Battery SOC % & Terminal Voltage (with 44.0 V Guard & 43.0 V Comeback bands)
  mountChart('chBattery', 'chBattery', {
    type: 'line',
    plugins: [dayContextPlugin],
    data: {
      datasets: [
        { label: 'SOC (%)', data: toSeries(pts, (p) => p.battery_soc), borderColor: pal.battery, backgroundColor: pal.batteryFill, fill: true, tension: 0.25, pointRadius: 0, borderWidth: 2, yAxisID: 'y' },
        { label: lang === 'th' ? 'แรงดัน (V)' : 'Voltage (V)', data: toSeries(pts, (p) => p.battery_voltage), borderColor: pal.gridCol, tension: 0.25, pointRadius: 0, borderWidth: 1.7, yAxisID: 'y1' },
        { label: 'Guard 44.0 V', data: [{ x: 0, y: 44.0 }, { x: 1440, y: 44.0 }], borderColor: pal.warn, borderDash: [5, 4], pointRadius: 0, borderWidth: 1.1, yAxisID: 'y1' },
        { label: 'Comeback 43.0 V', data: [{ x: 0, y: 43.0 }, { x: 1440, y: 43.0 }], borderColor: pal.alert, borderDash: [3, 4], pointRadius: 0, borderWidth: 1.1, yAxisID: 'y1' },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      layout: { padding: { left: 2, right: 6 } },
      interaction: { mode: 'nearest', axis: 'x', intersect: false },
      plugins: { legend: { labels: { color: pal.text, boxWidth: 10, font: mono } }, tooltip: baseTooltip(pal), heliosDayContext: dayPluginCfg },
      scales: {
        x: base24hScale(pal, 240),
        y: { position: 'left', min: 0, max: 100, ticks: { color: pal.battery, font: mono }, grid: { color: pal.grid }, border: { display: false } },
        y1: { position: 'right', suggestedMin: 41, suggestedMax: 58, ticks: { color: pal.gridCol, font: mono }, grid: { drawOnChartArea: false }, border: { display: false } },
      },
    },
  });

  // 3. Inverter Core Temperature (Reg 4557) & Grid Voltage
  mountChart('chThermal', 'chThermal', {
    type: 'line',
    plugins: [dayContextPlugin],
    data: {
      datasets: [
        { label: lang === 'th' ? 'อุณหภูมิ (°C)' : 'Inverter temp (°C)', data: toSeries(pts, (p) => p.inverter_temp_c), borderColor: pal.alert, backgroundColor: pal.alertFill, fill: true, spanGaps: true, tension: 0.25, pointRadius: 2, borderWidth: 2, yAxisID: 'y' },
        { label: '75 °C', data: [{ x: 0, y: 75 }, { x: 1440, y: 75 }], borderColor: pal.warn, borderDash: [5, 4], pointRadius: 0, borderWidth: 1.1, yAxisID: 'y' },
        { label: '85 °C', data: [{ x: 0, y: 85 }, { x: 1440, y: 85 }], borderColor: pal.alert, borderDash: [3, 4], pointRadius: 0, borderWidth: 1.1, yAxisID: 'y' },
        { label: lang === 'th' ? 'ไฟหลวง (V)' : 'Grid (V)', data: toSeries(pts, (p) => p.grid_voltage), borderColor: pal.gridCol, tension: 0.25, pointRadius: 0, borderWidth: 1.4, yAxisID: 'y1' },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      layout: { padding: { left: 2, right: 6 } },
      interaction: { mode: 'nearest', axis: 'x', intersect: false },
      plugins: { legend: { labels: { color: pal.text, boxWidth: 10, font: mono } }, tooltip: baseTooltip(pal), heliosDayContext: dayPluginCfg },
      scales: {
        x: base24hScale(pal, 240),
        y: { position: 'left', suggestedMin: 20, suggestedMax: 95, ticks: { color: pal.alert, font: mono }, grid: { color: pal.grid }, border: { display: false } },
        y1: { position: 'right', suggestedMin: 195, suggestedMax: 255, ticks: { color: pal.gridCol, font: mono }, grid: { drawOnChartArea: false }, border: { display: false } },
      },
    },
  });

  // 4. Temperature (°C) vs Solar Power (W) Scatter — Thermal Airflow Signature
  const scatterPts = [];
  for (const p of pts) {
    if (p.inverter_temp_c != null && p.pv_power != null) {
      scatterPts.push({ x: Number(p.pv_power), y: Number(p.inverter_temp_c) });
    }
  }
  mountChart('chScatter', 'chScatter', {
    type: 'scatter',
    data: {
      datasets: [
        {
          label: lang === 'th' ? 'อุณหภูมิเทียบกำลังโซลาร์' : 'Temp vs Solar W',
          data: scatterPts,
          backgroundColor: scatterPts.map((pt) => (pt.y >= 85 ? pal.alert : pt.y >= 75 ? pal.warn : pal.solar)),
          pointRadius: 4,
          pointHoverRadius: 6,
        },
        {
          type: 'line',
          label: '85 °C',
          data: [{ x: 0, y: 85 }, { x: 5500, y: 85 }],
          borderColor: pal.alert,
          borderDash: [4, 4],
          pointRadius: 0,
          borderWidth: 1.1,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: pal.tooltipBg,
          titleColor: pal.tooltipText,
          bodyColor: pal.tooltipText,
          borderColor: pal.tooltipBorder,
          borderWidth: 1,
          callbacks: {
            label: (ctx) => `${Math.round(ctx.parsed.x)} W → ${ctx.parsed.y.toFixed(0)} °C`,
          },
        },
      },
      scales: {
        x: {
          type: 'linear',
          min: 0,
          suggestedMax: 5000,
          title: { display: true, text: lang === 'th' ? 'กำลังโซลาร์ (W)' : 'Solar power (W)', color: pal.muted, font: mono },
          ticks: { color: pal.muted, font: mono },
          grid: { color: pal.grid },
          border: { display: false },
        },
        y: {
          suggestedMin: 25,
          suggestedMax: 95,
          title: { display: true, text: '°C', color: pal.muted, font: mono },
          ticks: { color: pal.muted, font: mono },
          grid: { color: pal.grid },
          border: { display: false },
        },
      },
    },
  });

  // 5. Multi-day Daily Yield (kWh) & Peak Temperature (°C)
  mountChart('chMulti', 'chMulti', {
    type: 'bar',
    data: {
      labels: sums.map((s) => String(s.date || '').slice(5)),
      datasets: [
        {
          type: 'bar',
          label: lang === 'th' ? 'ผลิตได้ (kWh)' : 'Solar yield (kWh)',
          data: sums.map((s) => s.solar_kwh),
          backgroundColor: pal.solarFill,
          borderColor: pal.solar,
          borderWidth: 1.5,
          borderRadius: 6,
          maxBarThickness: 38,
          yAxisID: 'y',
        },
        {
          type: 'line',
          label: lang === 'th' ? 'อุณหภูมิสูงสุด (°C)' : 'Peak temp (°C)',
          data: sums.map((s) => s.max_temp_c),
          borderColor: pal.alert,
          backgroundColor: pal.alert,
          tension: 0.25,
          borderWidth: 2,
          pointRadius: 3.5,
          yAxisID: 'y1',
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { labels: { color: pal.text, boxWidth: 10, font: mono } },
        tooltip: {
          backgroundColor: pal.tooltipBg,
          titleColor: pal.tooltipText,
          bodyColor: pal.tooltipText,
          borderColor: pal.tooltipBorder,
          borderWidth: 1,
        },
      },
      scales: {
        x: { ticks: { color: pal.muted, font: mono }, grid: { display: false }, border: { display: false } },
        y: { position: 'left', beginAtZero: true, ticks: { color: pal.solar, font: mono }, grid: { color: pal.grid }, border: { display: false } },
        y1: { position: 'right', suggestedMin: 25, suggestedMax: 95, ticks: { color: pal.alert, font: mono }, grid: { drawOnChartArea: false }, border: { display: false } },
      },
    },
  });
}
