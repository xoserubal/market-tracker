// ── Journal: almacén privado común para el análisis del usuario ─────────────────────────────────────────────
// Divergencias manuales, ocultaciones de eventos automáticos, cuaderno por activo e hipótesis. Base del futuro
// Decision Journal. Un solo SQLite (node:sqlite), fuera del repositorio: JOURNAL_DB o private/journal/journal.sqlite.
//
// Modelo (nada se reescribe):
// - items: identidad inmutable (id, tipo, activo, autor, fecha de creación, modo prospectivo/retrospectivo).
// - revisions: cada cambio es una revisión nueva con su fecha, autor y motivo. El estado vigente es la última.
//   Borrar = revisión con `_deleted: true`. Los triggers impiden UPDATE y DELETE en revisions, evaluations e items.
// - evaluations: resultados de evaluar hipótesis (automáticos o manuales), también solo por añadido.
// Hipótesis: los campos de la formulación quedan congelados tras crearla (FROZEN_HYPOTHESIS_KEYS); una revisión
// solo puede añadir notas o retirarla. Así no se puede mover un objetivo después de conocer el resultado.
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const KINDS = ["note", "hypothesis", "manual_div", "hide_auto"];
const NOTE_CATEGORIES = ["tecnico", "fundamental", "catalizador", "general"];
const HYP_EDITABLE_KEYS = ["notes", "_deleted"];
const CONDITION_TYPES = ["touch_above", "touch_below", "close_above", "close_below", "pct_up", "pct_down",
                         "target_before_invalidation"];
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const ASSET_RE = /^[A-Za-z0-9.^=\-]{1,20}$/;

function openJournal(dbPath) {
  const { DatabaseSync } = require("node:sqlite");
  fs.mkdirSync(path.dirname(dbPath), { recursive: true });
  const db = new DatabaseSync(dbPath);
  db.exec(`
    PRAGMA journal_mode = WAL;
    CREATE TABLE IF NOT EXISTS items (
      id TEXT PRIMARY KEY, kind TEXT NOT NULL, asset TEXT NOT NULL, created_at TEXT NOT NULL,
      author TEXT NOT NULL, mode TEXT NOT NULL DEFAULT 'prospective');
    CREATE TABLE IF NOT EXISTS revisions (
      item_id TEXT NOT NULL REFERENCES items(id), rev INTEGER NOT NULL, created_at TEXT NOT NULL,
      author TEXT NOT NULL, reason TEXT, payload TEXT NOT NULL, PRIMARY KEY (item_id, rev));
    CREATE TABLE IF NOT EXISTS evaluations (
      item_id TEXT NOT NULL REFERENCES items(id), evaluated_at TEXT NOT NULL, status TEXT NOT NULL,
      method TEXT NOT NULL, data_as_of TEXT, details TEXT, author TEXT, PRIMARY KEY (item_id, evaluated_at, method));
    CREATE INDEX IF NOT EXISTS items_asset ON items(asset, kind);
    CREATE TRIGGER IF NOT EXISTS items_no_update BEFORE UPDATE ON items BEGIN SELECT RAISE(ABORT, 'items: inmutable'); END;
    CREATE TRIGGER IF NOT EXISTS items_no_delete BEFORE DELETE ON items BEGIN SELECT RAISE(ABORT, 'items: inmutable'); END;
    CREATE TRIGGER IF NOT EXISTS rev_no_update BEFORE UPDATE ON revisions BEGIN SELECT RAISE(ABORT, 'revisions: solo se añaden'); END;
    CREATE TRIGGER IF NOT EXISTS rev_no_delete BEFORE DELETE ON revisions BEGIN SELECT RAISE(ABORT, 'revisions: solo se añaden'); END;
    CREATE TRIGGER IF NOT EXISTS ev_no_update BEFORE UPDATE ON evaluations BEGIN SELECT RAISE(ABORT, 'evaluations: solo se añaden'); END;
    CREATE TRIGGER IF NOT EXISTS ev_no_delete BEFORE DELETE ON evaluations BEGIN SELECT RAISE(ABORT, 'evaluations: solo se añaden'); END;
  `);
  return db;
}

class JournalError extends Error {
  constructor(code, msg) { super(msg); this.code = code; }
}

const isNum = v => typeof v === "number" && Number.isFinite(v);
const point = p => p && DATE_RE.test(p.t) && isNum(p.v);

function validate(kind, payload, { isCreate, mode }) {
  if (!payload || typeof payload !== "object") throw new JournalError(400, "payload vacío");
  if (payload._deleted) return;
  if (kind === "note") {
    if (!payload.text || typeof payload.text !== "string" || payload.text.length > 20000) throw new JournalError(400, "texto obligatorio (máx. 20 000)");
    if (payload.category && !NOTE_CATEGORIES.includes(payload.category)) throw new JournalError(400, "categoría no válida");
  } else if (kind === "manual_div") {
    for (const k of ["price_a", "price_b", "osc_a", "osc_b"]) if (!point(payload[k])) throw new JournalError(400, `punto ${k} no válido: {t: AAAA-MM-DD, v: número}`);
    if (!payload.tf || !payload.indicator) throw new JournalError(400, "temporalidad e indicador obligatorios");
    if (!(payload.price_a.t < payload.price_b.t)) throw new JournalError(400, "el pivote a debe ser anterior al b");
  } else if (kind === "hide_auto") {
    if (!payload.event_id) throw new JournalError(400, "event_id obligatorio");
  } else if (kind === "hypothesis") {
    if (!isCreate) return;
    if (!payload.description) throw new JournalError(400, "descripción obligatoria");
    if (!["quantitative", "qualitative"].includes(payload.type)) throw new JournalError(400, "tipo: quantitative o qualitative");
    if (!DATE_RE.test(payload.deadline || "")) throw new JournalError(400, "fecha límite obligatoria (AAAA-MM-DD)");
    if (mode !== "retrospective" && payload.deadline <= new Date().toISOString().slice(0, 10))
      throw new JournalError(400, "una hipótesis prospectiva necesita una fecha límite futura");
    if (payload.type === "quantitative") {
      const c = payload.condition || {};
      if (!CONDITION_TYPES.includes(c.type)) throw new JournalError(400, "condición no válida");
      if (!isNum(payload.initial_price) || !DATE_RE.test(payload.initial_price_date || "")) throw new JournalError(400, "precio inicial y su fecha obligatorios");
      if (c.type.startsWith("pct_") ? !isNum(c.pct) : c.type === "target_before_invalidation" ? !(isNum(c.target) && isNum(c.invalidation)) : !isNum(c.level))
        throw new JournalError(400, "faltan los niveles de la condición");
    }
  }
}

function createJournal(dbPath, { defaultAuthor = "usuario" } = {}) {
  const db = openJournal(dbPath);
  const now = () => new Date().toISOString();
  const latest = id => db.prepare("SELECT * FROM revisions WHERE item_id = ? ORDER BY rev DESC LIMIT 1").get(id);
  const itemRow = id => db.prepare("SELECT * FROM items WHERE id = ?").get(id);

  function view(item) {
    const r = latest(item.id);
    const payload = JSON.parse(r.payload);
    const out = { ...item, rev: r.rev, updated_at: r.created_at, updated_by: r.author, payload,
                  deleted: !!payload._deleted };
    if (item.kind === "hypothesis") {
      const e = db.prepare("SELECT * FROM evaluations WHERE item_id = ? ORDER BY evaluated_at DESC LIMIT 1").get(item.id);
      out.evaluation = e ? { ...e, details: e.details ? JSON.parse(e.details) : null } : null;
      out.status = e ? e.status : "pendiente";
    }
    return out;
  }

  function create({ kind, asset, payload, author, mode, reason }) {
    if (!KINDS.includes(kind)) throw new JournalError(400, "tipo no válido");
    if (!ASSET_RE.test(asset || "")) throw new JournalError(400, "activo no válido");
    const m = mode === "retrospective" ? "retrospective" : "prospective";
    validate(kind, payload, { isCreate: true, mode: m });
    const id = crypto.randomUUID();
    const t = now();
    const who = author || defaultAuthor;
    db.exec("BEGIN");
    try {
      db.prepare("INSERT INTO items (id, kind, asset, created_at, author, mode) VALUES (?,?,?,?,?,?)").run(id, kind, asset, t, who, m);
      db.prepare("INSERT INTO revisions (item_id, rev, created_at, author, reason, payload) VALUES (?,?,?,?,?,?)")
        .run(id, 1, t, who, reason || "alta", JSON.stringify({ ...payload, formulated_at: kind === "hypothesis" ? t : payload.formulated_at }));
      db.exec("COMMIT");
    } catch (e) { db.exec("ROLLBACK"); throw e; }
    return view(itemRow(id));
  }

  function revise(id, { payload, author, reason }) {
    const item = itemRow(id);
    if (!item) throw new JournalError(404, "no existe");
    const prev = JSON.parse(latest(id).payload);
    let next;
    if (item.kind === "hypothesis") {
      const bad = Object.keys(payload || {}).filter(k => !HYP_EDITABLE_KEYS.includes(k));
      if (bad.length) throw new JournalError(409, `una hipótesis registrada no se puede modificar (${bad.join(", ")}); solo notas o retirada`);
      next = { ...prev, ...payload };
    } else {
      next = { ...prev, ...payload };
      validate(item.kind, next, { isCreate: false });
    }
    const r = latest(id).rev + 1;
    db.prepare("INSERT INTO revisions (item_id, rev, created_at, author, reason, payload) VALUES (?,?,?,?,?,?)")
      .run(id, r, now(), author || defaultAuthor, reason || "revisión", JSON.stringify(next));
    return view(item);
  }

  function history(id) {
    if (!itemRow(id)) throw new JournalError(404, "no existe");
    return {
      item: itemRow(id),
      revisions: db.prepare("SELECT * FROM revisions WHERE item_id = ? ORDER BY rev").all(id)
        .map(r => ({ ...r, payload: JSON.parse(r.payload) })),
      evaluations: db.prepare("SELECT * FROM evaluations WHERE item_id = ? ORDER BY evaluated_at").all(id)
        .map(e => ({ ...e, details: e.details ? JSON.parse(e.details) : null })),
    };
  }

  function list({ asset, kind, includeDeleted = false } = {}) {
    let sql = "SELECT * FROM items WHERE 1=1"; const args = [];
    if (asset) { sql += " AND asset = ?"; args.push(asset); }
    if (kind) { sql += " AND kind = ?"; args.push(kind); }
    sql += " ORDER BY created_at";
    return db.prepare(sql).all(...args).map(view).filter(v => includeDeleted || !v.deleted);
  }

  function addEvaluation(id, { status, method, data_as_of, details, author }) {
    const item = itemRow(id);
    if (!item || item.kind !== "hypothesis") throw new JournalError(404, "hipótesis no encontrada");
    if (!["pendiente", "cumplida", "incumplida", "invalidada", "no_evaluable"].includes(status)) throw new JournalError(400, "estado no válido");
    db.prepare("INSERT INTO evaluations (item_id, evaluated_at, status, method, data_as_of, details, author) VALUES (?,?,?,?,?,?,?)")
      .run(id, now(), status, method, data_as_of || null, JSON.stringify(details || {}), author || defaultAuthor);
    return view(item);
  }

  function exportAll() {
    return {
      exported_at: now(),
      items: db.prepare("SELECT * FROM items ORDER BY created_at").all(),
      revisions: db.prepare("SELECT * FROM revisions ORDER BY item_id, rev").all(),
      evaluations: db.prepare("SELECT * FROM evaluations ORDER BY item_id, evaluated_at").all(),
    };
  }

  function backup(dest) {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    if (fs.existsSync(dest)) throw new JournalError(409, "el destino ya existe");
    db.exec(`VACUUM INTO '${dest.replace(/'/g, "''")}'`);
    return dest;
  }

  return { db, create, revise, history, list, addEvaluation, exportAll, backup, close: () => db.close() };
}

// Restaura una exportación JSON (exportAll) en una base nueva. Copia las filas tal cual (ids, fechas, autores):
// las revisiones y evaluaciones se restauran, no se recrean.
function restoreFromExport(exp, destPath) {
  if (fs.existsSync(destPath)) throw new JournalError(409, "el destino ya existe");
  const db = openJournal(destPath);
  db.exec("BEGIN");
  try {
    const ins = (table, cols, rows) => {
      const st = db.prepare(`INSERT INTO ${table} (${cols.join(",")}) VALUES (${cols.map(() => "?").join(",")})`);
      rows.forEach(r => st.run(...cols.map(c => r[c] ?? null)));
    };
    ins("items", ["id", "kind", "asset", "created_at", "author", "mode"], exp.items);
    ins("revisions", ["item_id", "rev", "created_at", "author", "reason", "payload"], exp.revisions);
    ins("evaluations", ["item_id", "evaluated_at", "status", "method", "data_as_of", "details", "author"], exp.evaluations);
    db.exec("COMMIT");
  } catch (e) { db.exec("ROLLBACK"); db.close(); throw e; }
  db.close();
  return verifyDatabase(destPath);
}

// Comprobación de una copia: integridad de SQLite y recuento por tabla y tipo.
function verifyDatabase(dbPath) {
  const { DatabaseSync } = require("node:sqlite");
  const db = new DatabaseSync(dbPath, { readOnly: true });
  try {
    const integrity = db.prepare("PRAGMA integrity_check").get();
    const count = t => db.prepare(`SELECT COUNT(*) AS n FROM ${t}`).get().n;
    const kinds = {};
    db.prepare("SELECT kind, COUNT(*) AS n FROM items GROUP BY kind").all().forEach(r => { kinds[r.kind] = r.n; });
    return { ok: Object.values(integrity)[0] === "ok", items: count("items"), revisions: count("revisions"),
             evaluations: count("evaluations"), kinds };
  } finally { db.close(); }
}

module.exports = { createJournal, restoreFromExport, verifyDatabase, JournalError, KINDS, NOTE_CATEGORIES,
                   CONDITION_TYPES, HYP_EDITABLE_KEYS };
