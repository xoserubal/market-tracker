// ── Evaluación determinista de hipótesis cuantitativas ──────────────────────────────────────────────────────
// Función pura: hipótesis (formulación congelada) + velas diarias CERRADAS {t, o, h, l, c} → estado y medidas.
// Sin probabilidades ni LLM. Versión de la regla: journal-eval-v2.
//
// Reglas:
// - Ventana: desde la primera sesión POSTERIOR a la fecha de formulación en la zona horaria de la bolsa
//   (opts.formLocalDate; por defecto, la fecha UTC). La sesión del día de formulación nunca entra: o terminó antes
//   (información ya conocida) o no se sabe qué parte ocurrió antes de formular. Hasta la fecha límite incluida.
// - Condiciones intradía (alcanzar un precio o una variación) usan máximos y mínimos; las de cierre, el cierre.
// - Invalidación (nivel opcional, o el de target_before_invalidation): intradía, en sentido contrario al objetivo.
//   Objetivo e invalidación en la misma vela sin forma de saber el orden → «no_evaluable» (ambigua). Objetivo de
//   cierre con invalidación intradía en la misma vela → «invalidada» (la invalidación ocurrió antes del cierre).
// - Vencimiento: «incumplida» solo si los datos llegan hasta la fecha límite (o más allá) y no hay huecos de más de
//   7 días naturales entre velas de la ventana. Si faltan datos, sigue «pendiente» con el motivo.
// - Si el cierre de la fecha del precio inicial en los datos actuales difiere más de un 25 % del precio inicial
//   guardado, la escala de precios ha cambiado (split, contra-split o corrección de la fuente; no se sabe cuál) y
//   los niveles ya no son comparables → «no_evaluable» con el factor observado.
// - MFE/MAE (%, sentido de la hipótesis) desde el precio inicial, sobre la ventana hasta la vela de resolución
//   incluida; si sigue abierta, hasta la última vela cerrada. `excursion_until` dice la fecha.

const RULE_VERSION = "journal-eval-v2";
const ADJ_TOL = 0.25;
const MAX_GAP_DAYS = 7;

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

const daysBetween = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5);

function evaluateHypothesis(h, bars, opts = {}) {
  const base = { rule: RULE_VERSION };
  if (h.type !== "quantitative") return { ...base, status: "pendiente", reason: "cualitativa: evaluación manual" };
  const formDate = opts.formLocalDate || (h.formulated_at || "").slice(0, 10);
  const dir = direction(h);
  const inv = invalidationLevel(h);
  const p0 = h.initial_price;
  const ref = bars.find(b => b.t === h.initial_price_date);
  const asOf = bars.length ? bars[bars.length - 1].t : null;
  if (ref && Math.abs(ref.c / p0 - 1) > ADJ_TOL) {
    return { ...base, status: "no_evaluable", data_as_of: asOf, factor: +(ref.c / p0).toFixed(4),
             reason: "posible revisión de escala de los precios desde la formulación (split, contra-split o corrección de la fuente; sin confirmar)" };
  }
  const win = bars.filter(b => b.t > formDate && b.t <= h.deadline);
  let mfe = 0, mae = 0, resolved = null, maxGap = 0;
  for (let i = 0; i < win.length; i++) {
    const b = win[i];
    if (i > 0) maxGap = Math.max(maxGap, daysBetween(win[i - 1].t, b.t));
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
  const until = resolved ? resolved.at : (win.length ? win[win.length - 1].t : null);
  const out = { ...base, data_as_of: asOf, formulation_local_date: formDate, sessions_evaluated: resolved ? resolved.i + 1 : win.length,
                mfe_pct: +mfe.toFixed(2), mae_pct: +mae.toFixed(2), excursion_until: until };
  if (resolved) {
    return { ...out, status: resolved.status, resolved_at: resolved.at, reason: resolved.reason || null,
             sessions_to_resolution: resolved.i + 1, days_to_resolution: daysBetween(formDate, resolved.at) };
  }
  if (!win.length && asOf && asOf >= h.deadline) {
    return { ...out, status: "pendiente", reason: "sin velas cerradas entre la formulación y la fecha límite" };
  }
  if (!asOf || asOf < h.deadline) {
    const today = opts.today || null;
    const reason = today && today > h.deadline ? "fecha límite superada, pero los datos no llegan hasta ella" : null;
    return { ...out, status: "pendiente", reason };
  }
  if (maxGap > MAX_GAP_DAYS) {
    return { ...out, status: "pendiente", reason: `datos incompletos: hueco de ${maxGap} días entre velas` };
  }
  return { ...out, status: "incumplida" };
}

if (typeof module !== "undefined" && module.exports) module.exports = { evaluateHypothesis, direction, RULE_VERSION };
