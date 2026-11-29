// ── Evaluación determinista de hipótesis cuantitativas ──────────────────────────────────────────────────────
// Función pura: hipótesis (formulación congelada) + velas diarias {t, o, h, l, c} → estado y medidas.
// Sin probabilidades ni LLM.
//
// Reglas:
// - Se evalúa desde la primera sesión POSTERIOR a la fecha de formulación: de la vela de ese día no se sabe qué
//   parte ocurrió antes o después de formular la hipótesis.
// - Hasta la fecha límite incluida. Pasada sin cumplirse: «incumplida». Si aún no ha llegado: «pendiente».
// - Condiciones intradía (alcanzar un precio o una variación) usan máximos y mínimos; las de cierre, el cierre.
// - Invalidación (nivel opcional, o el de target_before_invalidation): se mide intradía, en sentido contrario al
//   objetivo. Si objetivo e invalidación ocurren en la misma vela y no se puede saber el orden → «no_evaluable»
//   (ambigua). Excepción: objetivo de cierre con invalidación intradía en la misma vela → la invalidación ocurrió
//   antes del cierre → «invalidada».
// - Si el cierre de la fecha del precio inicial en los datos actuales difiere más de un 25 % del precio inicial
//   guardado, los precios se han reajustado (split u otro) y los niveles ya no son comparables → «no_evaluable».
// - Excursiones máxima favorable y desfavorable (MFE/MAE, %) desde el precio inicial hasta la resolución o hasta hoy.

const ADJ_TOL = 0.25;

function direction(h) {
  const c = h.condition, p0 = h.initial_price;
  switch (c.type) {
    case "touch_above": case "close_above": case "pct_up": return "up";
    case "touch_below": case "close_below": case "pct_down": return "down";
    case "target_before_invalidation": return c.target >= p0 ? "up" : "down";
    default: return null;
  }
}

function targetHit(h, b) {
  const c = h.condition, p0 = h.initial_price;
  switch (c.type) {
    case "touch_above": return { hit: b.h >= c.level, close: false };
    case "touch_below": return { hit: b.l <= c.level, close: false };
    case "close_above": return { hit: b.c > c.level, close: true };
    case "close_below": return { hit: b.c < c.level, close: true };
    case "pct_up": return { hit: b.h >= p0 * (1 + c.pct / 100), close: false };
    case "pct_down": return { hit: b.l <= p0 * (1 - c.pct / 100), close: false };
    case "target_before_invalidation":
      return { hit: c.target >= p0 ? b.h >= c.target : b.l <= c.target, close: false };
    default: return { hit: false, close: false };
  }
}

function invalidationLevel(h) {
  if (h.condition.type === "target_before_invalidation") return h.condition.invalidation;
  return typeof h.invalidation_level === "number" ? h.invalidation_level : null;
}

function evaluateHypothesis(h, bars, today) {
  if (h.type !== "quantitative") return { status: "pendiente", reason: "cualitativa: evaluación manual" };
  const formDate = (h.formulated_at || "").slice(0, 10);
  const dir = direction(h);
  const inv = invalidationLevel(h);
  const p0 = h.initial_price;
  const ref = bars.find(b => b.t === h.initial_price_date);
  const asOf = bars.length ? bars[bars.length - 1].t : null;
  if (ref && Math.abs(ref.c / p0 - 1) > ADJ_TOL) {
    return { status: "no_evaluable", reason: "precios reajustados desde la formulación (¿split?)",
             factor: +(ref.c / p0).toFixed(4), data_as_of: asOf };
  }
  const win = bars.filter(b => b.t > formDate && b.t <= h.deadline);
  let mfe = 0, mae = 0, resolved = null;
  for (let i = 0; i < win.length; i++) {
    const b = win[i];
    const up = (b.h / p0 - 1) * 100, dn = (b.l / p0 - 1) * 100;
    if (dir === "up") { mfe = Math.max(mfe, up); mae = Math.min(mae, dn); }
    else { mfe = Math.max(mfe, -dn); mae = Math.min(mae, -up); }
    const t = targetHit(h, b);
    const iv = inv != null && (dir === "up" ? b.l <= inv : b.h >= inv);
    if (t.hit && iv) {
      resolved = t.close ? { status: "invalidada", at: b.t, i, reason: "invalidación intradía antes del cierre objetivo" }
                         : { status: "no_evaluable", at: b.t, i, reason: "ambigua: objetivo e invalidación en la misma vela" };
    } else if (t.hit) resolved = { status: "cumplida", at: b.t, i };
    else if (iv) resolved = { status: "invalidada", at: b.t, i };
    if (resolved) break;
  }
  const out = { data_as_of: asOf, sessions_evaluated: resolved ? resolved.i + 1 : win.length,
                mfe_pct: +mfe.toFixed(2), mae_pct: +mae.toFixed(2) };
  if (resolved) {
    return { ...out, status: resolved.status, resolved_at: resolved.at, reason: resolved.reason || null,
             sessions_to_resolution: resolved.i + 1,
             days_to_resolution: Math.round((Date.parse(resolved.at) - Date.parse(formDate)) / 864e5) };
  }
  const deadlinePassed = (asOf && asOf >= h.deadline) || (today && today > h.deadline && asOf && asOf >= h.deadline);
  return { ...out, status: deadlinePassed ? "incumplida" : "pendiente" };
}

if (typeof module !== "undefined" && module.exports) module.exports = { evaluateHypothesis, direction };
