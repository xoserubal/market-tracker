#!/usr/bin/env node
// Pruebas de shared/treasury-tga.js y de la lectura del TGA (shared/market-macro.js).
//   node scripts/test_treasury_tga.js          # sin red
//   node scripts/test_treasury_tga.js --live   # además llama a la API del Tesoro
const assert = require("assert");
const lib = require("../shared/treasury-tga.js");
const { STATUS } = require("../shared/market-macro.js");

let n = 0;
function t(name, fn) { fn(); n++; console.log("ok -", name); }

t("nearestPrior: valor del mismo día o anterior, null si no hay", () => {
  const rows = [{ date: "2026-11-18", v: 1 }, { date: "2026-11-25", v: 2 }];
  assert.strictEqual(lib.nearestPrior(rows, "2026-11-17"), null);
  assert.strictEqual(lib.nearestPrior(rows, "2026-11-18"), 1);
  assert.strictEqual(lib.nearestPrior(rows, "2026-11-24"), 1);
  assert.strictEqual(lib.nearestPrior(rows, "2026-12-01"), 2);
});

t("buildDailyNetLiq: RRP en miles de millones se pasa a millones", () => {
  const walcl = [{ date: "2026-11-25", v: 6732044 }];
  const rrp = [{ date: "2026-11-27", v: 0.35 }];          // 350 millones
  const tga = [{ date: "2026-11-24", v: 958390 }, { date: "2026-11-27", v: 965602 }];
  const out = lib.buildDailyNetLiq(walcl, rrp, tga);
  assert.strictEqual(out.length, 1, "el 24-nov no tiene WALCL anterior");
  assert.strictEqual(out[0].date, "2026-11-27");
  assert.strictEqual(out[0].v, 6732044 - 350 - 965602);
});

t("buildDailyNetLiq: sin RRP anterior cuenta como 0", () => {
  const out = lib.buildDailyNetLiq([{ date: "2026-01-01", v: 100 }], [], [{ date: "2026-01-02", v: 10 }]);
  assert.strictEqual(out[0].v, 90);
});

t("summarizeDaily: retrocesos en sesiones (5/21/63/126/252) y último dato", () => {
  const rows = Array.from({ length: 300 }, (_, i) => ({ date: `d${String(i).padStart(3, "0")}`, v: i }));
  const s = lib.summarizeDaily(rows);
  assert.strictEqual(s.current, 299);
  assert.strictEqual(s.date, "d299");
  assert.deepStrictEqual([s.v1w, s.v1m, s.v3m, s.v6m, s.v1y], [294, 278, 236, 173, 47]);
  assert.strictEqual(s.history.length, 90);
  assert.strictEqual(s.history[89].value, 299);
});

t("summarizeDaily: historia corta deja null los retrocesos sin dato", () => {
  const s = lib.summarizeDaily([{ date: "a", v: 1 }, { date: "b", v: 2 }]);
  assert.strictEqual(s.v1w, null);
  assert.strictEqual(lib.summarizeDaily([]), null);
});

t("lectura del TGA: sube, baja, estable, sin dato", () => {
  assert.strictEqual(STATUS.tga(950000, 0, 120000)[0], "TGA sube: retira liquidez");
  assert.strictEqual(STATUS.tga(950000, 0, -150000)[0], "TGA baja: aporta liquidez");
  assert.strictEqual(STATUS.tga(950000, 0, 40000)[0], "TGA estable");
  assert.strictEqual(STATUS.tga(950000, 0, 100000)[0], "TGA sube: retira liquidez", "el umbral cuenta");
  assert.strictEqual(STATUS.tga(950000, 0, null), null);
});

async function live() {
  const fetch = require("node-fetch");
  const rows = await lib.fetchTgaDaily(fetch);
  assert.ok(rows.length > 250, "al menos un año de cierres");
  const last = rows[rows.length - 1];
  assert.ok(last.v > 100000 && last.v < 3000000, "TGA entre 0,1 y 3 billones");
  for (let i = 1; i < rows.length; i++) assert.ok(rows[i].date > rows[i - 1].date, "fechas ascendentes y únicas");
  // La media de 7 días naturales (jueves-miércoles, fin de semana = viernes)
  // reproduce WTREGEN. Semana del 25-nov-2026 = 902038 (FRED).
  const byDate = new Map(rows.map(r => [r.date, r.v]));
  const days = []; const end = new Date("2026-11-25T00:00:00Z");
  for (let k = 6; k >= 0; k--) {
    const d = new Date(end.getTime() - k * 86400000).toISOString().slice(0, 10);
    days.push(lib.nearestPrior(rows, d));
  }
  if (byDate.has("2026-11-25")) {
    const avg = Math.round(days.reduce((a, b) => a + b, 0) / 7);
    assert.strictEqual(avg, 902038, `media semanal ${avg} ≠ WTREGEN 902038`);
  }
  n++; console.log(`ok - API del Tesoro: ${rows.length} cierres, último ${last.date} = ${last.v}`);
}

(async () => {
  if (process.argv.includes("--live")) await live();
  console.log(`\n${n} pruebas correctas`);
})().catch(e => { console.error("FALLO:", e.message); process.exit(1); });
