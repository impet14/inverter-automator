/* =========================================================================
   HELIOS V5 — Bilingual Dictionary & Plain-Language Narrative Engine (EN / ไทย)
   ========================================================================= */

export const DICT = {
  en: {
    'brand.sub': 'Home Energy',
    'nav.live': 'Live',
    'nav.energy': 'Energy',
    'nav.device': 'Device',
    'nav.automation': 'Automation',
    'nav.activity': 'Activity',

    'act.theme': 'Switch dark / light theme',
    'act.refresh': 'Refresh live telemetry',
    'act.apikey': 'Configure API key',
    'act.prev': 'Previous',
    'act.next': 'Next',
    'act.today': 'Today',
    'act.sync': 'Sync from cloud',
    'act.clear': 'Clear',
    'act.close': 'Close',
    'act.cancel': 'Cancel',
    'act.confirm': 'Confirm',
    'act.save': 'Save',
    'act.openDevice': 'Open device details',

    'status.loading': 'Connecting to your system…',
    'status.normal': 'All systems normal',
    'status.warm': 'Inverter running warm',
    'status.hot': 'High inverter temperature',
    'status.outage': 'Grid outage · running on backup',
    'status.warn': 'Device warning active',

    'fact.priority': 'Output priority',
    'fact.working': 'Running on',
    'fact.temp': 'Inverter',
    'fact.next': 'Next switch',

    'node.inverter': 'Inverter',
    'node.solar': 'Solar',
    'node.home': 'Home',
    'node.grid': 'Grid',
    'node.battery': 'Battery',

    'kpi.today': 'Today',
    'kpi.peak': 'Peak',
    'kpi.voltage': 'Voltage',
    'kpi.reserve': 'Reserve',
    'kpi.pf': 'Power factor',
    'kpi.imported': 'Imported today',

    'story.title': "Today's energy story",
    'lg.solar': 'Solar',
    'lg.home': 'Home',
    'lg.soc': 'Battery %',

    'bal.title': 'Energy balance',
    'bal.sub': 'Measured since midnight',
    'bal.selfpowered': 'self-powered',
    'bal.note': 'Share of home energy supplied by solar and battery',
    'bal.produced': 'Solar produced',
    'bal.toHome': 'To home',
    'bal.toBattery': 'To battery',
    'bal.toGrid': 'To grid (est.)',
    'bal.consumed': 'Home consumed',
    'bal.fromSolar': 'From solar',
    'bal.fromBattery': 'From battery',
    'bal.fromGrid': 'From grid',

    'sav.title': 'Savings & impact',
    'sav.month': 'Saved this month',
    'sav.today': 'Today',
    'sav.year': 'Projected / year',
    'sav.co2': 'CO₂ avoided (month)',
    'sav.trees': 'Tree equivalent / yr',
    'cal.less': 'Less',
    'cal.more': 'More',

    'hl.title': 'Device health',
    'hl.peak': 'Peak today',
    'hl.headroom': 'Headroom to fault',
    'hl.filter': 'until filter cleaning',

    'en.title': 'Energy',
    'en.sub': 'Production, consumption, storage and temperature by day',
    'an.yield': 'Solar yield',
    'an.peakpv': 'Peak solar',
    'an.peakload': 'Peak load',
    'an.temp': 'Inverter temp',
    'an.soc': 'Battery range',
    'an.volt': 'Voltage range',
    'an.power': 'Solar vs home load',
    'an.battery': 'Battery level & voltage',
    'an.batterySub': 'Guard 44.0 V · Utility comeback 43.0 V',
    'an.thermal': 'Inverter temperature & grid voltage',
    'an.thermalSub': 'Warning 75 °C · Critical 85 °C',
    'an.scatter': 'Temperature vs solar power',
    'an.scatterSub': 'Each dot is one sample — cooler at the same power means better airflow',
    'an.multi': 'Daily yield & peak temperature',
    'an.multiSub': 'Last 14 recorded days',

    'dv.title': 'Device',
    'dv.inverter': 'Inverter',
    'dv.inverterSub': 'Live mirror of the front panel',
    'dv.bank': 'Battery bank',
    'dv.bankSub': '4 × 12 V 200 Ah VRLA GEL in series · 9.6 kWh',
    'dv.bankNote': 'Per-block voltage is bank voltage ÷ 4 (individual blocks are not reported by the device).',
    'dv.programs': 'Settings 00–42',
    'dv.params': 'Live parameters',
    'dv.controls': 'Remote controls',
    'dv.modbus': 'Registers & codes',
    'dv.fAll': 'All sources',
    'dv.fLive': 'Readable remotely',
    'dv.fLocal': 'Local panel only',
    'dv.search': 'Search settings, registers…',
    'dv.gridtie': 'Grid-tie (operating mode #4)',
    'dv.local': 'Shown on the inverter screen only',
    'dv.faults': 'Fault codes',
    'dv.warns': 'Warning codes',

    'tb.setting': 'Setting',
    'tb.value': 'Current value',
    'tb.range': 'Default · range',
    'tb.source': 'Source',
    'tb.options': 'Options',
    'tb.values': 'Values',
    'tb.register': 'Register',
    'tb.dec': 'Value',
    'tb.signal': 'Signal',
    'tb.unit': 'Unit',
    'st.loading': 'Loading…',

    'care.title': 'Care & recommendations',
    'care.sub': 'Based on your telemetry and the PowMr manual',
    'care.c1t': 'Cooling is working',
    'care.c1b': 'Cleaning both side dust filters on 27 Dec lowered the midday peak from 89 °C to 81–82 °C. Clean them every 30 days.',
    'care.c2t': 'Gentler charging for GEL',
    'care.c2b': 'In tropical heat, consider float 54.0–54.4 V (P27), bulk 56.4–56.8 V (P26) and low cut-off 42.0 V (P29) to extend GEL life.',
    'care.c3t': 'Protections enabled',
    'care.c3b': 'Overload restart (P06), over-temperature restart (P07) and overload bypass (P23) are confirmed ON (register 4535 = 0x01FC).',

    'au.title': 'Automation',
    'au.sub': 'Daily priority schedule, safety guards and manual control',
    'au.clock': '24-hour schedule',
    'au.clockSub': 'Outer ring: normal days · Inner ring: billing days (24–26)',
    'au.solarFirst': 'Solar first',
    'au.sbu': 'SBU (battery first)',
    'au.manual': 'Manual control',
    'au.manualSub': "Changes the inverter's output priority immediately",
    'au.force': 'Override billing days',
    'au.toSolar': 'Solar first',
    'au.toSolarD': 'Use solar, then the grid. The battery is saved for the evening.',
    'au.toSbu': 'SBU · battery first',
    'au.toSbuD': 'Solar, then battery, then grid. Best after sunset.',
    'au.read': 'Read current priority',
    'au.poll': 'Poll telemetry',
    'au.auth': 'Refresh cloud session',
    'au.jobs': 'Scheduled jobs',
    'au.guards': 'Safety guards',
    'au.guardsSub': 'Checked every 5 minutes',

    'ac.title': 'Activity',
    'ac.sub': 'Every switch, alert and check — stored permanently',
    'ac.timeline': 'Timeline',
    'ac.fAll': 'All results',
    'ac.fOk': 'Success',
    'ac.fFail': 'Failed / alert',
    'ac.fSkip': 'Skipped',
    'ac.aAll': 'All actions',
    'ac.search': 'Search…',
    'ac.runtime': 'Service',
    'ac.runtimeSub': 'Render free tier · kept awake by UptimeRobot',
    'ac.alerts': 'Alerts',
    'ac.alertsSub': 'Telegram (unlimited) + LINE',
    'ac.test': 'Send test',
    'ac.db': 'Database',
    'ac.asset': 'Installation',

    'key.title': 'API key',
    'key.body': 'Required for control actions. Stored only in this browser.',
  },

  th: {
    'brand.sub': 'พลังงานภายในบ้าน',
    'nav.live': 'สดตอนนี้',
    'nav.energy': 'พลังงาน',
    'nav.device': 'อุปกรณ์',
    'nav.automation': 'อัตโนมัติ',
    'nav.activity': 'ประวัติ',

    'act.theme': 'สลับโหมดมืด / สว่าง',
    'act.refresh': 'อัปเดตข้อมูลล่าสุด',
    'act.apikey': 'ตั้งค่า API key',
    'act.prev': 'ก่อนหน้า',
    'act.next': 'ถัดไป',
    'act.today': 'วันนี้',
    'act.sync': 'ซิงก์จากคลาวด์',
    'act.clear': 'ล้าง',
    'act.close': 'ปิด',
    'act.cancel': 'ยกเลิก',
    'act.confirm': 'ยืนยัน',
    'act.save': 'บันทึก',
    'act.openDevice': 'ดูรายละเอียดอุปกรณ์',

    'status.loading': 'กำลังเชื่อมต่อระบบ…',
    'status.normal': 'ระบบทำงานปกติ',
    'status.warm': 'อุณหภูมิอินเวอร์เตอร์เริ่มสูง',
    'status.hot': 'อุณหภูมิอินเวอร์เตอร์สูงมาก',
    'status.outage': 'ไฟหลวงดับ · ใช้ไฟสำรอง',
    'status.warn': 'มีการแจ้งเตือนจากอุปกรณ์',

    'fact.priority': 'ลำดับการจ่ายไฟ',
    'fact.working': 'แหล่งจ่ายตอนนี้',
    'fact.temp': 'อินเวอร์เตอร์',
    'fact.next': 'สลับโหมดถัดไป',

    'node.inverter': 'อินเวอร์เตอร์',
    'node.solar': 'โซลาร์',
    'node.home': 'บ้าน',
    'node.grid': 'ไฟหลวง',
    'node.battery': 'แบตเตอรี่',

    'kpi.today': 'วันนี้',
    'kpi.peak': 'สูงสุด',
    'kpi.voltage': 'แรงดัน',
    'kpi.reserve': 'สำรองใช้ได้',
    'kpi.pf': 'Power factor',
    'kpi.imported': 'ดึงไฟหลวงวันนี้',

    'story.title': 'เรื่องราวพลังงานวันนี้',
    'lg.solar': 'โซลาร์',
    'lg.home': 'บ้านใช้ไฟ',
    'lg.soc': 'แบตเตอรี่ %',

    'bal.title': 'สมดุลพลังงาน',
    'bal.sub': 'วัดจริงตั้งแต่เที่ยงคืน',
    'bal.selfpowered': 'พึ่งพาตนเอง',
    'bal.note': 'สัดส่วนไฟบ้านที่มาจากโซลาร์และแบตเตอรี่',
    'bal.produced': 'โซลาร์ผลิตได้',
    'bal.toHome': 'จ่ายเข้าบ้าน',
    'bal.toBattery': 'ชาร์จแบตเตอรี่',
    'bal.toGrid': 'ส่งออกไฟหลวง (ประมาณ)',
    'bal.consumed': 'บ้านใช้ไฟทั้งหมด',
    'bal.fromSolar': 'จากโซลาร์โดยตรง',
    'bal.fromBattery': 'จากแบตเตอรี่',
    'bal.fromGrid': 'จากไฟหลวง',

    'sav.title': 'ผลประหยัดและสิ่งแวดล้อม',
    'sav.month': 'ประหยัดเดือนนี้',
    'sav.today': 'วันนี้',
    'sav.year': 'คาดการณ์ต่อปี',
    'sav.co2': 'ลดคาร์บอน (เดือนนี้)',
    'sav.trees': 'เทียบเท่าปลูกต้นไม้ / ปี',
    'cal.less': 'น้อย',
    'cal.more': 'มาก',

    'hl.title': 'สุขภาพอุปกรณ์',
    'hl.peak': 'สูงสุดวันนี้',
    'hl.headroom': 'ระยะปลอดภัยก่อนตัด',
    'hl.filter': 'ครบกำหนดล้างฟิลเตอร์',

    'en.title': 'พลังงาน',
    'en.sub': 'การผลิต การใช้ไฟ แบตเตอรี่ และอุณหภูมิรายวัน',
    'an.yield': 'ผลิตได้ทั้งวัน',
    'an.peakpv': 'โซลาร์สูงสุด',
    'an.peakload': 'โหลดสูงสุด',
    'an.temp': 'อุณหภูมิเครื่อง',
    'an.soc': 'ช่วงแบตเตอรี่',
    'an.volt': 'ช่วงแรงดัน',
    'an.power': 'โซลาร์เทียบกับการใช้ไฟบ้าน',
    'an.battery': 'ระดับแบตเตอรี่และแรงดัน',
    'an.batterySub': 'การ์ดป้องกัน 44.0 V · กลับไฟหลวง 43.0 V',
    'an.thermal': 'อุณหภูมิอินเวอร์เตอร์และแรงดันไฟหลวง',
    'an.thermalSub': 'เตือน 75 °C · วิกฤต 85 °C',
    'an.scatter': 'อุณหภูมิเทียบกับกำลังโซลาร์',
    'an.scatterSub': 'แต่ละจุดคือ 1 ตัวอย่าง — เย็นกว่าที่กำลังเท่าเดิมแปลว่าระบายอากาศดีขึ้น',
    'an.multi': 'ผลผลิตรายวันและอุณหภูมิสูงสุด',
    'an.multiSub': 'ย้อนหลัง 14 วันที่บันทึกไว้',

    'dv.title': 'อุปกรณ์',
    'dv.inverter': 'อินเวอร์เตอร์',
    'dv.inverterSub': 'จำลองหน้าจอจริงของเครื่องแบบสด',
    'dv.bank': 'ชุดแบตเตอรี่',
    'dv.bankSub': '4 × 12 V 200 Ah VRLA GEL ต่ออนุกรม · 9.6 kWh',
    'dv.bankNote': 'แรงดันต่อลูกคำนวณจากแรงดันรวม ÷ 4 (ตัวเครื่องไม่ได้ส่งค่าแยกรายลูก)',
    'dv.programs': 'โปรแกรม 00–42',
    'dv.params': 'ค่าพารามิเตอร์สด',
    'dv.controls': 'คำสั่งควบคุมระยะไกล',
    'dv.modbus': 'รีจิสเตอร์ & รหัสเตือน',
    'dv.fAll': 'ทุกแหล่งข้อมูล',
    'dv.fLive': 'อ่านค่าผ่านคลาวด์ได้',
    'dv.fLocal': 'ดูได้เฉพาะหน้าเครื่อง',
    'dv.search': 'ค้นหาโปรแกรม รีจิสเตอร์…',
    'dv.gridtie': 'โหมดออนกริดผสม (#4 Grid-Tie)',
    'dv.local': 'ค่าที่แสดงเฉพาะหน้าจอเครื่องเท่านั้น',
    'dv.faults': 'รหัสความผิดปกติ (Fault)',
    'dv.warns': 'รหัสแจ้งเตือน (Warning)',

    'tb.setting': 'รายการ',
    'tb.value': 'ค่าปัจจุบัน',
    'tb.range': 'ค่าเริ่มต้น · ช่วงที่ตั้งได้',
    'tb.source': 'แหล่งข้อมูล',
    'tb.options': 'ตัวเลือก',
    'tb.values': 'ค่าที่รองรับ',
    'tb.register': 'รีจิสเตอร์',
    'tb.dec': 'ค่าตัวเลข',
    'tb.signal': 'สัญญาณ',
    'tb.unit': 'หน่วย',
    'st.loading': 'กำลังโหลด…',

    'care.title': 'การดูแลและคำแนะนำ',
    'care.sub': 'วิเคราะห์จากข้อมูลจริงและคู่มือ PowMr',
    'care.c1t': 'ระบบระบายความร้อนดีขึ้นชัดเจน',
    'care.c1b': 'หลังล้างฟิลเตอร์กันฝุ่นทั้งสองข้างเมื่อ 27 ธ.ค. อุณหภูมิสูงสุดช่วงเที่ยงลดจาก 89 °C เหลือ 81–82 °C แนะนำล้างทุก 30 วัน',
    'care.c2t': 'ถนอมแบตเตอรี่ GEL ในอากาศร้อน',
    'care.c2b': 'สำหรับเมืองร้อน แนะนำปรับ Float เป็น 54.0–54.4 V (P27), Bulk 56.4–56.8 V (P26) และตัดต่ำ 42.0 V (P29) เพื่อยืดอายุแบต',
    'care.c3t': 'ระบบป้องกันเปิดครบแล้ว',
    'care.c3b': 'รีสตาร์ทเมื่อโหลดเกิน (P06), รีสตาร์ทเมื่อร้อนเกิน (P07) และบายพาสไปไฟหลวงอัตโนมัติ (P23) เปิดใช้งานแล้ว (4535 = 0x01FC)',

    'au.title': 'อัตโนมัติ',
    'au.sub': 'ตารางสลับโหมดรายวัน ระบบป้องกัน และสั่งงานด้วยตนเอง',
    'au.clock': 'ตารางเวลา 24 ชั่วโมง',
    'au.clockSub': 'วงนอก: วันปกติ · วงใน: วันจดมิเตอร์ (24–26)',
    'au.solarFirst': 'Solar first',
    'au.sbu': 'SBU (ใช้แบตก่อน)',
    'au.manual': 'สั่งงานด้วยตนเอง',
    'au.manualSub': 'เปลี่ยนลำดับการจ่ายไฟของอินเวอร์เตอร์ทันที',
    'au.force': 'ข้ามเงื่อนไขวันจดมิเตอร์',
    'au.toSolar': 'Solar first',
    'au.toSolarD': 'ใช้โซลาร์ก่อน ตามด้วยไฟหลวง เก็บแบตเตอรี่ไว้ใช้ช่วงค่ำ',
    'au.toSbu': 'SBU · ใช้แบตเตอรี่ก่อน',
    'au.toSbuD': 'ใช้โซลาร์ ตามด้วยแบตเตอรี่ แล้วจึงใช้ไฟหลวง เหมาะสำหรับหลังพระอาทิตย์ตก',
    'au.read': 'อ่านโหมดปัจจุบัน',
    'au.poll': 'ดึงข้อมูลสดทันที',
    'au.auth': 'ต่ออายุเซสชันคลาวด์',
    'au.jobs': 'งานตามตารางเวลา',
    'au.guards': 'ระบบป้องกันอัตโนมัติ',
    'au.guardsSub': 'ตรวจสอบทุก 5 นาที',

    'ac.title': 'ประวัติการทำงาน',
    'ac.sub': 'ทุกการสลับโหมด แจ้งเตือน และตรวจสอบ — บันทึกถาวร',
    'ac.timeline': 'ไทม์ไลน์',
    'ac.fAll': 'ทุกผลลัพธ์',
    'ac.fOk': 'สำเร็จ',
    'ac.fFail': 'ล้มเหลว / แจ้งเตือน',
    'ac.fSkip': 'ข้าม',
    'ac.aAll': 'ทุกคำสั่ง',
    'ac.search': 'ค้นหา…',
    'ac.runtime': 'บริการระบบ',
    'ac.runtimeSub': 'Render ฟรี · ปลุกตลอดเวลาด้วย UptimeRobot',
    'ac.alerts': 'ช่องทางแจ้งเตือน',
    'ac.alertsSub': 'Telegram (ไม่จำกัด) + LINE',
    'ac.test': 'ส่งข้อความทดสอบ',
    'ac.db': 'ฐานข้อมูล',
    'ac.asset': 'ข้อมูลการติดตั้ง',

    'key.title': 'API key',
    'key.body': 'ใช้สำหรับคำสั่งควบคุม เก็บไว้เฉพาะในเบราว์เซอร์นี้เท่านั้น',
  },
};

export function tr(lang, key, fallback = '') {
  const table = DICT[lang] || DICT.en;
  return table[key] ?? DICT.en[key] ?? fallback ?? key;
}

export function applyStaticI18n(lang) {
  document.documentElement.setAttribute('lang', lang === 'th' ? 'th' : 'en');
  document.querySelectorAll('[data-i18n]').forEach((el) => {
    const k = el.getAttribute('data-i18n');
    const v = tr(lang, k, null);
    if (v !== null) el.textContent = v;
  });
  document.querySelectorAll('[data-i18n-title]').forEach((el) => {
    const k = el.getAttribute('data-i18n-title');
    const v = tr(lang, k, null);
    if (v !== null) el.setAttribute('title', v);
  });
  document.querySelectorAll('[data-i18n-ph]').forEach((el) => {
    const k = el.getAttribute('data-i18n-ph');
    const v = tr(lang, k, null);
    if (v !== null) el.setAttribute('placeholder', v);
  });
}

export function buildGreeting(hour, lang) {
  if (lang === 'th') {
    if (hour < 5) return 'สวัสดียามดึก';
    if (hour < 12) return 'สวัสดีตอนเช้า';
    if (hour < 17) return 'สวัสดีตอนบ่าย';
    if (hour < 21) return 'สวัสดีตอนเย็น';
    return 'สวัสดียามค่ำ';
  }
  if (hour < 5) return 'Quiet night.';
  if (hour < 12) return 'Good morning.';
  if (hour < 17) return 'Good afternoon.';
  if (hour < 21) return 'Good evening.';
  return 'Good night.';
}

function fmtPower(w) {
  const n = Number(w || 0);
  if (n >= 1000) return `${(n / 1000).toFixed(2)} kW`;
  return `${Math.round(n)} W`;
}

/**
 * Builds an XSS-safe array of segments [{text, cls?}] for the hero narrative sentence.
 */
export function buildNarrativeSegments(d, lang) {
  const t = (d && d.telemetry) || {};
  const sun = (d && d.sun) || {};
  const econ = (d && d.economics) || {};
  const mode = ((d && d.inverter_mode) || {}).mode || '';
  const pvW = Number(t.pv_power || 0);
  const loadW = Number(t.load_power || 0);
  const soc = t.battery_soc;
  const chgA = Number(t.battery_charge_current || 0);
  const disA = Number(t.battery_discharge_current || 0);
  const battV = Number(t.battery_voltage || 48);
  const chgW = Math.round(chgA * battV);
  const disW = Math.round(disA * battV);
  const expW = Number(t.est_grid_export_w || econ.est_grid_export_w || 0);
  const gridOnline = t.grid_online !== false;
  const work = String(t.working_state || '').toLowerCase();
  const sunrise = sun.sunrise || '06:30';

  if (!d || !d.telemetry) {
    return [{ text: lang === 'th' ? 'กำลังซิงก์ข้อมูลสดจากอินเวอร์เตอร์ของคุณ…' : 'Syncing live readings from your inverter…' }];
  }

  if (!gridOnline) {
    return lang === 'th'
      ? [
          { text: 'ขณะนี้ไฟหลวงดับ บ้านใช้ไฟ ' },
          { text: fmtPower(loadW), cls: 'hl-home' },
          { text: ' จากชุดแบตเตอรี่ (' },
          { text: `${soc ?? '—'}%`, cls: 'hl-battery' },
          { text: ')' },
        ]
      : [
          { text: 'Utility power is offline. Your home is drawing ' },
          { text: fmtPower(loadW), cls: 'hl-home' },
          { text: ' from the battery bank at ' },
          { text: `${soc ?? '—'}%`, cls: 'hl-battery' },
          { text: '.' },
        ];
  }

  // Daytime active solar generation
  if (pvW >= 80) {
    if (lang === 'th') {
      const segs = [
        { text: 'แผงโซลาร์กำลังผลิต ' },
        { text: fmtPower(pvW), cls: 'hl-solar' },
        { text: ' จ่ายให้บ้าน ' },
        { text: fmtPower(loadW), cls: 'hl-home' },
      ];
      if (chgW > 40) {
        segs.push({ text: ' พร้อมชาร์จแบตเตอรี่ ' }, { text: fmtPower(chgW), cls: 'hl-battery' }, { text: ` (${soc ?? '—'}%)` });
      } else if (expW > 120) {
        segs.push({ text: ' และส่งไฟส่วนเกินออกกริดราว ' }, { text: fmtPower(expW), cls: 'hl-grid' });
      } else if (soc != null) {
        segs.push({ text: ' · แบตเตอรี่อยู่ที่ ' }, { text: `${soc}%`, cls: 'hl-battery' });
      }
      return segs;
    }
    const segs = [
      { text: 'Solar is producing ' },
      { text: fmtPower(pvW), cls: 'hl-solar' },
      { text: ', powering your home at ' },
      { text: fmtPower(loadW), cls: 'hl-home' },
    ];
    if (chgW > 40) {
      segs.push({ text: ' and charging the battery with ' }, { text: fmtPower(chgW), cls: 'hl-battery' }, { text: ` (${soc ?? '—'}%).` });
    } else if (expW > 120) {
      segs.push({ text: ' and exporting ~' }, { text: fmtPower(expW), cls: 'hl-grid' }, { text: ' to the grid.' });
    } else {
      segs.push({ text: `. Battery is at ` }, { text: `${soc ?? '—'}%`, cls: 'hl-battery' }, { text: '.' });
    }
    return segs;
  }

  // Evening / Night on Battery (SBU discharging)
  if (disW > 40 || work.includes('battery')) {
    return lang === 'th'
      ? [
          { text: 'บ้านกำลังใช้ไฟ ' },
          { text: fmtPower(loadW), cls: 'hl-home' },
          { text: ' จากแบตเตอรี่ (' },
          { text: `${soc ?? '—'}%`, cls: 'hl-battery' },
          { text: `) · โซลาร์จะเริ่มผลิตอีกครั้งเวลา ${sunrise}` },
        ]
      : [
          { text: 'Your home is running quietly on battery — drawing ' },
          { text: fmtPower(loadW), cls: 'hl-home' },
          { text: ' with ' },
          { text: `${soc ?? '—'}%`, cls: 'hl-battery' },
          { text: ` remaining. Sunrise at ${sunrise}.` },
        ];
  }

  // Night / Low-PV on Grid (Line Mode — e.g. SBU resting above comeback or Solar-first overnight)
  const sbuNoteEn = mode === 'SBU'
    ? ` (priority is SBU, resting on grid until battery reaches comeback voltage)`
    : '';
  const sbuNoteTh = mode === 'SBU'
    ? ` (ตั้งโหมด SBU แต่พักใช้ไฟหลวงเพื่อถนอมแบตจนถึงระดับชาร์จกลับ)`
    : '';

  return lang === 'th'
    ? [
        { text: 'บ้านกำลังใช้ไฟ ' },
        { text: fmtPower(loadW), cls: 'hl-home' },
        { text: ' จากไฟหลวง' },
        { text: sbuNoteTh },
        { text: ' · แบตเตอรี่พักอยู่ที่ ' },
        { text: `${soc ?? '—'}%`, cls: 'hl-battery' },
        { text: ` และพระอาทิตย์ขึ้นเวลา ${sunrise}` },
      ]
    : [
        { text: 'Your home is drawing ' },
        { text: fmtPower(loadW), cls: 'hl-home' },
        { text: ' from the grid' },
        { text: sbuNoteEn },
        { text: '. Battery is resting at ' },
        { text: `${soc ?? '—'}%`, cls: 'hl-battery' },
        { text: ` and solar resumes at ${sunrise}.` },
      ];
}

export function translateWorkingState(raw, lang) {
  const s = String(raw || '').toLowerCase();
  if (!s) return '—';
  if (s.includes('line')) return lang === 'th' ? 'ไฟหลวง / ผสม (Line)' : 'Grid / Line mode';
  if (s.includes('battery')) return lang === 'th' ? 'แบตเตอรี่ (Inverter)' : 'Battery mode';
  if (s.includes('fault')) return lang === 'th' ? 'ขัดข้อง (Fault)' : 'Fault';
  return raw;
}

export function translatePriority(modeName, lang) {
  const m = String(modeName || '').toUpperCase();
  if (m === 'SOLAR') return lang === 'th' ? 'Solar first (โซลาร์ก่อน)' : 'Solar first';
  if (m === 'SBU') return lang === 'th' ? 'SBU (โซลาร์ · แบต · ไฟหลวง)' : 'SBU · battery first';
  if (m === 'UTILITY') return lang === 'th' ? 'Utility first (ไฟหลวงก่อน)' : 'Utility first';
  return modeName || '—';
}

export function translateDeduction(key, lang) {
  const map = {
    en: {
      temp_critical: 'Inverter temperature above 85 °C',
      temp_warning: 'Inverter temperature above 75 °C',
      soc_low: 'Battery reserve below 35%',
      filter_overdue: 'Dust filter cleaning overdue',
      filter_due: 'Dust filter cleaning due soon',
      grid_offline: 'Utility grid offline',
      device_warnings: 'Active inverter warning reported',
      all_good: 'No deductions — temperature, battery, grid and filters are all healthy',
    },
    th: {
      temp_critical: 'อุณหภูมิอินเวอร์เตอร์สูงเกิน 85 °C',
      temp_warning: 'อุณหภูมิอินเวอร์เตอร์เกิน 75 °C',
      soc_low: 'ระดับแบตเตอรี่ต่ำกว่า 35%',
      filter_overdue: 'เลยกำหนดล้างฟิลเตอร์กันฝุ่น',
      filter_due: 'ใกล้ถึงกำหนดล้างฟิลเตอร์กันฝุ่น',
      grid_offline: 'ไฟหลวงขัดข้อง',
      device_warnings: 'มีการแจ้งเตือนจากตัวเครื่อง',
      all_good: 'ไม่มีรายการหักคะแนน — อุณหภูมิ แบตเตอรี่ ไฟหลวง และฟิลเตอร์อยู่ในเกณฑ์ดีทั้งหมด',
    },
  };
  return (map[lang] || map.en)[key] || key;
}
