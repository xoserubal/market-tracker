// TGA diario del Tesoro y liquidez neta diaria (2026-12-01).
//
// El TGA de FRED (WTREGEN) es SEMANAL y es la media de 7 días naturales que
// acaba el miércoles. El dato diario sale del Daily Treasury Statement (DTS)
// del Tesoro, API pública FiscalData, sin clave:
//   /v1/accounting/dts/operating_cash_balance
//   account_type = "Treasury General Account (TGA) Closing Balance"
//   valor en el campo open_today_bal (así lo publica el Tesoro desde oct-2021),
//   en millones de dólares. Se publica hacia las 16:00 ET del día hábil
//   siguiente.
// Comprobado: la media de los cierres diarios del DTS de jueves a miércoles
// (fines de semana con el cierre del viernes) reproduce WTREGEN al millón
// (semana del 25-nov-2026: 902.038).
//
// Liquidez neta diaria = WALCL − RRPONTSYD − TGA diario.
//   WALCL: millones, semanal (nivel del miércoles), el más reciente anterior.
//   RRPONTSYD: MILES DE MILLONES en FRED (no millones): se multiplica por 1000.
//   TGA: millones, diario (DTS).
// Las fechas son las del DTS (días hábiles del Tesoro).
//
// Lo usan server.js (/api/treasury-tga, /api/netliq-daily) y
// scripts/market_daily_snapshot.js, para que la web y la captura diaria no
// puedan divergir.

const DTS_URL = 'https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance';
const TGA_CLOSING = 'Treasury General Account (TGA) Closing Balance';
const RRP_BILLIONS_TO_MILLIONS = 1000;

function isoDaysAgo(days, now = new Date()) {
  return new Date(now.getTime() - days * 86400000).toISOString().slice(0, 10);
}

// Cierres diarios del TGA, ascendentes: [{date, v}] en millones de USD.
async function fetchTgaDaily(fetchImpl, { days = 420, now } = {}) {
  const params = new URLSearchParams({
    filter: `account_type:eq:${TGA_CLOSING},record_date:gte:${isoDaysAgo(days, now)}`,
    fields: 'record_date,open_today_bal',
    sort: 'record_date',
    'page[size]': '1000',
  });
  const r = await fetchImpl(`${DTS_URL}?${params}`, { headers: { Accept: 'application/json' } });
  if (!r.ok) throw new Error(`Tesoro (DTS) respondió ${r.status}`);
  const data = await r.json();
  const rows = (data.data || [])
    .map(o => ({ date: o.record_date, v: parseFloat(o.open_today_bal) }))
    .filter(o => o.date && Number.isFinite(o.v));
  if (!rows.length) throw new Error('El Tesoro no devolvió saldos del TGA');
  return rows;
}

// Valor más reciente con fecha <= target en una serie ascendente.
function nearestPrior(rows, target) {
  let lo = 0, hi = rows.length - 1, found = null;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (rows[mid].date <= target) { found = rows[mid].v; lo = mid + 1; } else hi = mid - 1;
  }
  return found;
}

// walcl y tga en millones; rrp tal cual viene de FRED (miles de millones).
// Todas ascendentes. Una fila por fecha del DTS que tenga WALCL anterior.
function buildDailyNetLiq(walcl, rrp, tga) {
  const out = [];
  for (const { date, v: tgaV } of tga) {
    const w = nearestPrior(walcl, date);
    if (w == null) continue;
    const rrpB = nearestPrior(rrp, date) ?? 0;
    out.push({ date, v: w - rrpB * RRP_BILLIONS_TO_MILLIONS - tgaV });
  }
  return out;
}

// Mismo formato que /api/fred/:series para series diarias (sesiones hábiles).
function summarizeDaily(rows, { historyLen = 90 } = {}) {
  if (!rows.length) return null;
  const n = rows.length;
  const back = k => (n - 1 - k >= 0 ? rows[n - 1 - k].v : null);
  return {
    current: rows[n - 1].v,
    date: rows[n - 1].date,
    v1w: back(5), v1m: back(21), v3m: back(63), v6m: back(126), v1y: back(252),
    history: rows.slice(-historyLen).map(r => ({ date: r.date, value: r.v })),
  };
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    DTS_URL, TGA_CLOSING, RRP_BILLIONS_TO_MILLIONS,
    fetchTgaDaily, nearestPrior, buildDailyNetLiq, summarizeDaily,
  };
}
