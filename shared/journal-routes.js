// ── Rutas del Journal (/api/journal/*): solo en local y solo desde este equipo (ver server.js) ────────────────
// Interfaz sencilla para la página y para futuros agentes: cada escritura lleva `author` (por defecto
// JOURNAL_AUTHOR o "usuario"; un agente debería identificarse, p. ej. "agent:sol").
const { createJournal, JournalError } = require("./journal-store");
const { evaluateHypothesis } = require("./journal-eval");
const { fetchYahooChartRaw } = require("./quote-lib");

// Velas diarias cerradas de Yahoo, con la fecha en la zona horaria de la bolsa. La vela de hoy solo entra si la
// sesión regular ya ha terminado (meta.currentTradingPeriod); si no se sabe, no entra.
async function dailyBars(symbol, now = Date.now()) {
  const r = await fetchYahooChartRaw(symbol, "5y", "1d");
  if (!r.ok || !r.result) throw new Error(`Yahoo ${r.status || "sin datos"}`);
  const res = r.result, q = res.indicators?.quote?.[0] || {};
  const off = res.meta?.gmtoffset || 0;
  const localDate = ms => new Date(ms + off * 1000).toISOString().slice(0, 10);
  const out = [];
  (res.timestamp || []).forEach((ts, i) => {
    const c = q.close?.[i], h = q.high?.[i], l = q.low?.[i], o = q.open?.[i];
    if ([c, h, l].some(v => v == null || !Number.isFinite(v))) return;
    out.push({ t: localDate(ts * 1000), o, h, l, c });
  });
  const today = localDate(now);
  const end = res.meta?.currentTradingPeriod?.regular?.end;
  const todayClosed = end != null && now / 1000 > end + 15 * 60 && localDate(end * 1000) === today;
  return { bars: out.filter(b => b.t < today || (b.t === today && todayClosed)), gmtoffset: off, today };
}

// Evalúa las hipótesis cuantitativas prospectivas aún abiertas. Solo añade una evaluación si cambia algo.
// Lo usan la ruta /api/journal/evaluate y la tarea diaria (scripts/journal_daily.js), sin servidor.
async function evaluateOpen(J, { asset, author = "auto", barsFn = dailyBars } = {}) {
  const hyps = J.list({ kind: "hypothesis", asset }).filter(h => h.payload.type === "quantitative" && h.mode === "prospective");
  const byAsset = {};
  hyps.forEach(h => (byAsset[h.asset] = byAsset[h.asset] || []).push(h));
  const out = [];
  for (const [a, list] of Object.entries(byAsset)) {
    let data;
    try { data = await barsFn(a); } catch (e) { list.forEach(h => out.push({ id: h.id, asset: a, error: e.message })); continue; }
    for (const h of list) {
      if (["cumplida", "incumplida", "invalidada"].includes(h.status)) { out.push({ id: h.id, asset: a, status: h.status, unchanged: true }); continue; }
      const formLocalDate = new Date(Date.parse(h.payload.formulated_at) + data.gmtoffset * 1000).toISOString().slice(0, 10);
      const r = evaluateHypothesis(h.payload, data.bars, { formLocalDate, today: data.today });
      const prev = h.evaluation?.details || {};
      const same = h.evaluation && h.evaluation.status === r.status && prev.resolved_at === r.resolved_at
        && prev.mfe_pct === r.mfe_pct && prev.mae_pct === r.mae_pct && h.evaluation.data_as_of === r.data_as_of
        && prev.reason === r.reason;
      if (!same) J.addEvaluation(h.id, { status: r.status, method: "auto:" + r.rule, data_as_of: r.data_as_of, details: r, author });
      out.push({ id: h.id, asset: a, status: r.status, changed: !same, from: h.status });
    }
  }
  return out;
}

function mountJournalRoutes(app, express, dbPath) {
  const J = createJournal(dbPath, { defaultAuthor: process.env.JOURNAL_AUTHOR || "usuario" });
  const json = express.json({ limit: "2mb" });
  const wrap = fn => async (req, res) => {
    try { res.json(await fn(req)); }
    catch (e) { res.status(e instanceof JournalError ? e.code : 500).json({ error: e.message }); }
  };

  app.get("/api/journal/items", wrap(req => ({ items: J.list({ asset: req.query.asset, kind: req.query.kind,
    includeDeleted: req.query.deleted === "1" }) })));
  app.post("/api/journal/items", json, wrap(req => J.create(req.body || {})));
  app.post("/api/journal/items/:id/revise", json, wrap(req => J.revise(req.params.id, req.body || {})));
  app.get("/api/journal/items/:id/history", wrap(req => J.history(req.params.id)));
  // Evaluación manual: solo para hipótesis cualitativas (las cuantitativas las decide la regla determinista).
  app.post("/api/journal/items/:id/evaluate-manual", json, wrap(req => {
    const it = J.list({}).find(x => x.id === req.params.id);
    if (!it || it.kind !== "hypothesis") throw new JournalError(404, "hipótesis no encontrada");
    if (it.payload.type !== "qualitative") throw new JournalError(409, "las hipótesis cuantitativas se evalúan con su regla");
    return J.addEvaluation(req.params.id, { status: req.body.status, method: "manual",
      details: { comment: req.body.comment || "" }, author: req.body.author });
  }));
  app.post("/api/journal/evaluate", json, wrap(async req => ({ evaluated: await evaluateOpen(J, { asset: req.body?.asset }) })));
  // Consulta agregada (feedback v1): estados, cambios de estado, tiempos hasta resolución y excursiones.
  app.get("/api/journal/hypotheses", wrap(() => {
    const hyps = J.list({ kind: "hypothesis" }).map(h => {
      const evs = J.history(h.id).evaluations;
      let changedAt = null, prevStatus = "pendiente";
      for (let i = 0; i < evs.length; i++) {
        const before = i > 0 ? evs[i - 1].status : "pendiente";
        if (evs[i].status !== before) { changedAt = evs[i].evaluated_at; prevStatus = before; }
      }
      return { ...h, status_changed_at: changedAt, prev_status: changedAt ? prevStatus : null };
    });
    const counts = {};
    hyps.forEach(h => { counts[h.status] = (counts[h.status] || 0) + 1; });
    return { counts, hypotheses: hyps };
  }));
  app.get("/api/journal/export", wrap(() => J.exportAll()));
  return J;
}

module.exports = { mountJournalRoutes, dailyBars, evaluateOpen };
