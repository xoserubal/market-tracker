// Tarea diaria local (sin LLM ni tokens): actualización del Divergence Engine, evaluación de hipótesis y copia de
// seguridad del Journal. La lanza la tarea programada de Windows «MicroJournalDaily».
//
//   node scripts/journal_daily.js [--scan] [--no-eval] [--no-backup]
//
// 1. --scan: py -3 scripts/divergence_scan.py (descarga de Yahoo y cálculo, ~6 min). Si falla, se anota y se sigue.
// 2. Evaluación de las hipótesis cuantitativas prospectivas abiertas (shared/journal-eval.js), solo con velas cerradas.
// 3. Copia del SQLite (VACUUM INTO) en JOURNAL_BACKUP_DIR, fuera del repositorio; se verifica (integridad y
//    recuentos iguales al origen) y se rota: las 14 más recientes y la última de cada mes durante 12 meses.
// Registro: <JOURNAL_BACKUP_DIR>/backup_log.jsonl y private/journal/daily_log.jsonl. Código de salida 1 si algo falló.
const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawnSync } = require("child_process");
require("dotenv").config({ path: path.join(__dirname, "..", ".env") });
const { createJournal, verifyDatabase } = require("../shared/journal-store");
const { evaluateOpen } = require("../shared/journal-routes");

const ROOT = path.join(__dirname, "..");
const DB = process.env.JOURNAL_DB || path.join(ROOT, "private", "journal", "journal.sqlite");
const KEEP_DAILY = 14, KEEP_MONTHLY = 12;

function backupDir() {
  if (process.env.JOURNAL_BACKUP_DIR) return process.env.JOURNAL_BACKUP_DIR;
  const d = "D:/backup market tracker/journal_backups";
  return fs.existsSync("D:/backup market tracker") ? d : path.join(os.homedir(), "market_tracker_backups", "journal");
}

function appendLog(file, rec) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.appendFileSync(file, JSON.stringify(rec) + "\n");
}

function rotate(dir) {
  const files = fs.readdirSync(dir).filter(f => /^journal_\d{4}-\d{2}-\d{2}_\d{6}\.sqlite$/.test(f)).sort().reverse();
  const keep = new Set(files.slice(0, KEEP_DAILY));
  const months = new Set();
  for (const f of files) {
    const m = f.slice(8, 15);
    if (!months.has(m) && months.size < KEEP_MONTHLY) { months.add(m); keep.add(f); }
  }
  const removed = files.filter(f => !keep.has(f));
  removed.forEach(f => fs.unlinkSync(path.join(dir, f)));
  return removed;
}

async function main() {
  const args = process.argv.slice(2);
  const rec = { run_at: new Date().toISOString(), steps: {} };
  let failed = false;

  if (args.includes("--scan")) {
    const t0 = Date.now();
    const r = spawnSync(process.platform === "win32" ? "py" : "python3",
      [...(process.platform === "win32" ? ["-3"] : []), path.join(ROOT, "scripts", "divergence_scan.py")],
      { cwd: ROOT, encoding: "utf-8", env: { ...process.env, PYTHONIOENCODING: "utf-8" }, timeout: 45 * 60 * 1000 });
    rec.steps.scan = { ok: r.status === 0, seconds: Math.round((Date.now() - t0) / 1000),
                       error: r.status === 0 ? null : (r.stderr || String(r.error || "")).slice(-600) };
    if (r.status !== 0) failed = true;
  }

  if (!fs.existsSync(DB)) {
    rec.steps.journal = { ok: true, note: "todavía no hay Journal: nada que evaluar ni copiar" };
  } else {
    const J = createJournal(DB, { defaultAuthor: "auto" });
    if (!args.includes("--no-eval")) {
      try {
        const ev = await evaluateOpen(J, { author: "auto:journal_daily" });
        rec.steps.evaluate = { ok: !ev.some(e => e.error), evaluated: ev.length, changed: ev.filter(e => e.changed).length,
                               errors: ev.filter(e => e.error).map(e => `${e.asset}: ${e.error}`) };
        if (ev.some(e => e.error)) failed = true;
      } catch (e) { rec.steps.evaluate = { ok: false, error: e.message }; failed = true; }
    }
    if (!args.includes("--no-backup")) {
      const dir = backupDir();
      const bl = path.join(dir, "backup_log.jsonl");
      try {
        if (path.resolve(dir).toLowerCase().startsWith(path.resolve(ROOT).toLowerCase())) throw new Error("el destino de las copias está dentro del repositorio");
        fs.mkdirSync(dir, { recursive: true });
        const stamp = new Date().toISOString().replace(/[-:]/g, "").replace("T", "_").slice(0, 15);
        const name = `journal_${stamp.slice(0, 4)}-${stamp.slice(4, 6)}-${stamp.slice(6, 8)}_${stamp.slice(9, 15)}.sqlite`;
        const dest = path.join(dir, name);
        J.backup(dest);
        const src = verifyDatabase(DB), cp = verifyDatabase(dest);
        const same = cp.ok && cp.items === src.items && cp.revisions === src.revisions && cp.evaluations === src.evaluations;
        if (!same) throw new Error(`copia no verificada: origen ${JSON.stringify(src)} copia ${JSON.stringify(cp)}`);
        const removed = rotate(dir);
        rec.steps.backup = { ok: true, file: name, bytes: fs.statSync(dest).size, counts: cp, removed };
        appendLog(bl, { at: rec.run_at, ok: true, file: name, counts: cp, removed });
      } catch (e) {
        rec.steps.backup = { ok: false, error: e.message }; failed = true;
        try { appendLog(bl, { at: rec.run_at, ok: false, error: e.message }); } catch { /* sin acceso al destino */ }
      }
    }
    J.close();
  }
  rec.ok = !failed;
  appendLog(path.join(ROOT, "private", "journal", "daily_log.jsonl"), rec);
  console.log(JSON.stringify(rec, null, 1));
  process.exit(failed ? 1 : 0);
}

if (require.main === module) main();
module.exports = { rotate, backupDir };
