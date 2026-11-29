// Series de indicadores calculadas con el código JS de producción (shared/quote-lib.js).
// Las funciones JS solo devuelven el último valor, así que se llaman sobre cada prefijo
// de la ventana: es lo que vería /api/quote si se hubiera consultado ese día.
// Uso: node research/indicator_parity_v1/js_series.js <cache.json> <window> <out.json>
const fs = require("fs");
const path = require("path");
const q = require(path.join(__dirname, "..", "..", "shared", "quote-lib.js"));

const [cachePath, windowArg, outPath] = process.argv.slice(2);
const WINDOW = parseInt(windowArg, 10);
const cache = JSON.parse(fs.readFileSync(cachePath, "utf8"));

// RSI de Wilder sin redondear: mismo algoritmo que calcRSI (que redondea a entero).
function rsiFloat(c, period = 14) {
  if (c.length < period + 1) return null;
  let g = 0, l = 0;
  for (let i = 1; i <= period; i++) { const d = c[i] - c[i - 1]; if (d > 0) g += d / period; else l += -d / period; }
  for (let i = period + 1; i < c.length; i++) {
    const d = c[i] - c[i - 1];
    g = (g * (period - 1) + Math.max(d, 0)) / period;
    l = (l * (period - 1) + Math.max(-d, 0)) / period;
  }
  return l === 0 ? 100 : 100 - 100 / (1 + g / l);
}

const out = {};
for (const [tk, v] of Object.entries(cache)) {
  const n = v.Close.length;
  const s = Math.max(0, n - WINDOW);
  const close = v.Close.slice(s), vol = v.Volume.slice(s), dates = v.Date.slice(s);
  const rsiInt = [], rsiF = [], hist = [], line = [], obv = [];
  for (let i = 0; i < close.length; i++) {
    const c = close.slice(0, i + 1);
    rsiInt.push(q.calcRSI(c));
    rsiF.push(rsiFloat(c));
    const m = q.calcMACD(c);
    hist.push(m.macdHist); line.push(m.macdLine);
    obv.push(q.calcOBV(c, vol.slice(0, i + 1)).obv);
  }
  out[tk] = { dates, rsi_int: rsiInt, rsi_float: rsiF, macd_hist: hist, macd_line: line, obv };
}
fs.writeFileSync(outPath, JSON.stringify(out));
console.log(`ok: ${Object.keys(out).length} tickers, ventana ${WINDOW}`);
