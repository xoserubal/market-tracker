// ── Rutas del Journal (/api/journal/*): solo en local; en la nube no se montan ───────────────────────────────
// Interfaz sencilla para la página y para futuros agentes: cada escritura lleva `author` (por defecto
// JOURNAL_AUTHOR o "usuario"; un agente debería identificarse, p. ej. "agent:sol").
const { createJournal, JournalError } = require("./journal-store");
const { evaluateHypothesis } = require("./journal-eval");
const { fetchYahooChartRaw } = require("./quote-lib");

async function dailyBars(symbol) {
  const r = await fetchYahooChartRaw(symbol, "5y", "1d");
  if (!r.ok || !r.result) throw new Error(`Yahoo ${r.status || "sin datos"}`);
  const res = r.result, q = res.indicators?.quote?.[0] || {};
  const off = res.meta?.gmtoffset || 0;   // fecha en la zona de la bolsa, no en UTC
  const out = [];
  (res.timestamp || []).forEach((ts, i) => {
    const c = q.close?.[i], h = q.high?.[i], l = q.low?.[i], o = q.open?.[i];
    if ([c, h, l].some(v => v == null || !Number.isFinite(v))) return;
    out.push({ t: new Date((ts + off) * 1000).toISOString().slice(0, 10), o, h, l, c });
  });
  // La vela de hoy puede estar a medias: se excluye (la evaluación se repite cada día).
  const today = new Date(Date.now() + off * 1000).toISOString().slice(0, 10);
  return out.filter(b => b.t < today);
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
  // Evaluación automática de las cuantitativas (de un activo o de todas). Solo añade una evaluación si cambia algo.
  app.post("/api/journal/evaluate", json, wrap(async req => {
    const asset = req.body?.asset;
    const hyps = J.list({ kind: "hypothesis", asset }).filter(h => h.payload.type === "quantitative" && h.mode === "prospective");
    const byAsset = {};
    hyps.forEach(h => (byAsset[h.asset] = byAsset[h.asset] || []).push(h));
    const out = [];
    for (const [a, list] of Object.entries(byAsset)) {
      let bars;
      try { bars = await dailyBars(a); } catch (e) { list.forEach(h => out.push({ id: h.id, error: e.message })); continue; }
      for (const h of list) {
        if (["cumplida", "incumplida", "invalidada"].includes(h.status)) { out.push({ id: h.id, status: h.status, unchanged: true }); continue; }
        const r = evaluateHypothesis(h.payload, bars);
        const prev = h.evaluation?.details || {};
        const same = h.evaluation && h.evaluation.status === r.status && prev.resolved_at === r.resolved_at
          && prev.mfe_pct === r.mfe_pct && prev.mae_pct === r.mae_pct && h.evaluation.data_as_of === r.data_as_of;
        if (!same) J.addEvaluation(h.id, { status: r.status, method: "auto:journal-eval-v1", data_as_of: r.data_as_of, details: r });
        out.push({ id: h.id, status: r.status, changed: !same });
      }
    }
    return { evaluated: out };
  }));
  // Consulta agregada (feedback v1): estados por activo, tiempos hasta resolución y excursiones.
  app.get("/api/journal/hypotheses", wrap(() => {
    const hyps = J.list({ kind: "hypothesis" });
    const counts = {};
    hyps.forEach(h => { counts[h.status] = (counts[h.status] || 0) + 1; });
    return { counts, hypotheses: hyps };
  }));
  app.get("/api/journal/export", wrap(() => J.exportAll()));
  return J;
}

module.exports = { mountJournalRoutes, dailyBars };
