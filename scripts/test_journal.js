// Pruebas del Journal (almacén + evaluador). node scripts/test_journal.js
const fs = require("fs"), os = require("os"), path = require("path");
const { createJournal } = require("../shared/journal-store");
const { evaluateHypothesis } = require("../shared/journal-eval");

let ok = 0, fail = 0;
const check = (name, cond, info) => { if (cond) { ok++; console.log("OK   " + name); } else { fail++; console.log("FAIL " + name + (info ? ": " + JSON.stringify(info) : "")); } };
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "journal-test-"));
const J = createJournal(path.join(tmp, "j.sqlite"));

// ── Almacén ─────────────────────────────────────────────────────────────
const note = J.create({ kind: "note", asset: "TSLA", payload: { text: "Primera nota", category: "fundamental", tf: "D" } });
check("alta de nota", note.rev === 1 && note.payload.text === "Primera nota");
const n2 = J.revise(note.id, { payload: { text: "Nota revisada" }, reason: "corrección" });
const h = J.history(note.id);
check("revisión conserva el original", n2.rev === 2 && h.revisions[0].payload.text === "Primera nota" && h.revisions[1].payload.text === "Nota revisada");
let threw = false;
try { J.db.exec(`UPDATE revisions SET payload='{}' WHERE item_id='${note.id}'`); } catch { threw = true; }
check("trigger: las revisiones no se pueden modificar", threw);
threw = false;
try { J.db.exec(`DELETE FROM revisions WHERE item_id='${note.id}'`); } catch { threw = true; }
check("trigger: las revisiones no se pueden borrar", threw);
threw = false;
try { J.db.exec(`UPDATE items SET asset='X' WHERE id='${note.id}'`); } catch { threw = true; }
check("trigger: los items son inmutables", threw);
J.revise(note.id, { payload: { _deleted: true }, reason: "ya no aplica" });
check("borrado lógico con historial", J.list({ asset: "TSLA", kind: "note" }).length === 0
  && J.list({ asset: "TSLA", kind: "note", includeDeleted: true }).length === 1 && J.history(note.id).revisions.length === 3);

const md = J.create({ kind: "manual_div", asset: "TSLA", payload: { tf: "D", indicator: "rsi", origin: "variant", base_event_id: "abc",
  price_a: { t: "2026-10-16", v: 410 }, price_b: { t: "2026-11-05", v: 398 }, osc_a: { t: "2026-10-16", v: 30 }, osc_b: { t: "2026-11-06", v: 35 } } });
check("divergencia manual con pivotes del indicador independientes", md.payload.osc_b.t === "2026-11-06");
threw = false;
try { J.create({ kind: "manual_div", asset: "TSLA", payload: { tf: "D", indicator: "rsi", price_a: { t: "2026-11-05", v: 1 }, price_b: { t: "2026-10-01", v: 1 }, osc_a: { t: "2026-10-01", v: 1 }, osc_b: { t: "2026-10-02", v: 1 } } }); } catch (e) { threw = e.code === 400; }
check("rechaza pivote b anterior al a", threw);

const hyp = J.create({ kind: "hypothesis", asset: "TSLA", payload: { description: "Rebote a 450", type: "quantitative",
  initial_price: 400, initial_price_date: "2026-11-27", deadline: "2027-01-29",
  condition: { type: "touch_above", level: 450 }, invalidation_level: 360 } });
check("hipótesis registrada con fecha de formulación", !!hyp.payload.formulated_at && hyp.status === "pendiente");
threw = false;
try { J.revise(hyp.id, { payload: { condition: { type: "touch_above", level: 440 } } }); } catch (e) { threw = e.code === 409; }
check("no se puede cambiar el objetivo de una hipótesis registrada", threw);
threw = false;
try { J.revise(hyp.id, { payload: { deadline: "2027-06-01" } }); } catch (e) { threw = e.code === 409; }
check("no se puede cambiar la fecha límite", threw);
const hr = J.revise(hyp.id, { payload: { notes: "Añado contexto" } });
check("sí se pueden añadir notas", hr.payload.notes === "Añado contexto" && hr.payload.condition.level === 450);
J.addEvaluation(hyp.id, { status: "pendiente", method: "auto:test", data_as_of: "2026-11-27" });
threw = false;
try { J.db.exec(`DELETE FROM evaluations`); } catch { threw = true; }
check("trigger: las evaluaciones no se pueden borrar", threw);
const exp = J.exportAll();
check("exportación completa", exp.items.length === 3 && exp.revisions.length >= 6);
const bk = path.join(tmp, "copia", "journal.sqlite");
J.backup(bk);
check("copia de seguridad", fs.existsSync(bk) && fs.statSync(bk).size > 0);

// ── Evaluador ───────────────────────────────────────────────────────────
const B = (t, o, h, l, c) => ({ t, o, h, l, c });
const base = { type: "quantitative", initial_price: 100, initial_price_date: "2026-01-02", formulated_at: "2026-01-02T15:00:00Z",
               deadline: "2026-01-20" };
const bars = [B("2026-01-02", 100, 130, 90, 100),      // día de formulación: se ignora aunque toque niveles
              B("2026-01-05", 100, 104, 97, 103), B("2026-01-06", 103, 111, 101, 109), B("2026-01-07", 109, 112, 95, 96)];
let r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 110 } }, bars);
check("alcanzar un precio (intradía), ignorando el día de formulación", r.status === "cumplida" && r.resolved_at === "2026-01-06" && r.sessions_to_resolution === 2, r);
r = evaluateHypothesis({ ...base, condition: { type: "close_above", level: 110 } }, bars);
check("cerrar por encima: aún pendiente", r.status === "pendiente", r);
r = evaluateHypothesis({ ...base, condition: { type: "pct_down", pct: 4 } }, bars);
check("variación porcentual a la baja", r.status === "cumplida" && r.resolved_at === "2026-01-07", r);
r = evaluateHypothesis({ ...base, condition: { type: "target_before_invalidation", target: 112, invalidation: 95 } }, bars);
check("objetivo e invalidación en la misma vela → no evaluable (ambigua)", r.status === "no_evaluable" && /misma vela/.test(r.reason), r);
const bars2 = [B("2026-01-05", 100, 104, 99, 103), B("2026-01-06", 103, 111, 98, 109)];
r = evaluateHypothesis({ ...base, condition: { type: "close_above", level: 108 }, invalidation_level: 98.5 }, bars2);
check("objetivo de cierre con invalidación intradía en la misma vela → invalidada", r.status === "invalidada" && r.resolved_at === "2026-01-06", r);
r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 150 }, deadline: "2026-01-06" }, bars);
check("fecha límite superada → incumplida", r.status === "incumplida", r);
r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 150 } }, bars);
check("MFE y MAE", r.mfe_pct === 12 && r.mae_pct === -5, r);
r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 150 } }, bars.map(b => ({ ...b, h: b.h / 10, l: b.l / 10, c: b.c / 10, o: b.o / 10 })));
check("precios reajustados (split) → no evaluable", r.status === "no_evaluable" && r.factor === 0.1, r);
r = evaluateHypothesis({ ...base, type: "qualitative" }, bars);
check("cualitativa: no se evalúa automáticamente", r.status === "pendiente" && /manual/.test(r.reason));

// ── Reglas v2 del evaluador ─────────────────────────────────────────────
r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 110 } }, bars, { formLocalDate: "2026-01-05" });
check("fecha de formulación en la zona de la bolsa: la sesión de ese día no entra", r.resolved_at === "2026-01-06" && r.sessions_to_resolution === 1, r);
r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 150 }, deadline: "2026-01-09" }, bars, { today: "2026-01-12" });
check("vencida pero sin datos hasta la fecha límite → pendiente (no incumplida)", r.status === "pendiente" && /no llegan/.test(r.reason), r);
const gappy = [B("2026-01-05", 100, 101, 99, 100), B("2026-01-20", 100, 101, 99, 100)];
r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 150 }, deadline: "2026-01-20" }, gappy);
check("hueco en los datos → pendiente (no incumplida)", r.status === "pendiente" && /hueco/.test(r.reason), r);
r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 150 } }, bars.map(b => ({ ...b, h: b.h / 10, l: b.l / 10, c: b.c / 10, o: b.o / 10 })));
check("discrepancia >25 %: posible revisión de escala, sin afirmar split", r.status === "no_evaluable" && /posible revisión de escala/.test(r.reason) && /sin confirmar/.test(r.reason));
r = evaluateHypothesis({ ...base, condition: { type: "touch_above", level: 110 } }, bars);
check("MFE/MAE hasta la vela de resolución (excursion_until)", r.excursion_until === "2026-01-06" && r.mae_pct === -3 && r.mfe_pct === 11 && r.rule === "journal-eval-v2", r);
threw = false;
try { J.create({ kind: "hypothesis", asset: "X", payload: { description: "d", type: "qualitative", deadline: "2020-01-01" } }); } catch (e) { threw = e.code === 400; }
check("hipótesis prospectiva con fecha límite pasada: rechazada", threw);
const retro = J.create({ kind: "hypothesis", asset: "X", mode: "retrospective", payload: { description: "d", type: "qualitative", deadline: "2020-01-01" } });
check("observación retrospectiva con fecha pasada: aceptada y marcada", retro.mode === "retrospective");

// ── Exportación, copia y restauración ───────────────────────────────────
const { restoreFromExport, verifyDatabase } = require("../shared/journal-store");
const dump = J.exportAll();
const restored = restoreFromExport(JSON.parse(JSON.stringify(dump)), path.join(tmp, "restaurada.sqlite"));
const R2 = createJournal(path.join(tmp, "restaurada.sqlite"));
const same = JSON.stringify(R2.exportAll().revisions) === JSON.stringify(dump.revisions)
  && JSON.stringify(R2.exportAll().evaluations) === JSON.stringify(dump.evaluations)
  && JSON.stringify(R2.exportAll().items) === JSON.stringify(dump.items);
check("restauración desde exportación: items, revisiones y evaluaciones idénticos", restored.ok && same, restored);
check("…con notas, divergencias manuales e hipótesis", restored.kinds.note === 1 && restored.kinds.manual_div === 1 && restored.kinds.hypothesis === 2, restored.kinds);
R2.close();
const bk2 = path.join(tmp, "copia2", "j.sqlite");
J.backup(bk2);
const vb = verifyDatabase(bk2), vs = verifyDatabase(path.join(tmp, "j.sqlite"));
const R3 = createJournal(bk2);
check("copia de seguridad restaurable y con los mismos recuentos", vb.ok && vb.items === vs.items && vb.revisions === vs.revisions
  && vb.evaluations === vs.evaluations && R3.list({ includeDeleted: true }).length === vs.items, { vb, vs });
R3.close();
const { rotate } = require("./journal_daily");
const rdir = path.join(tmp, "rot"); fs.mkdirSync(rdir);
for (let i = 0; i < 60; i++) {
  const d = new Date(Date.UTC(2026, 0, 1) + i * 7 * 864e5).toISOString().slice(0, 10);
  fs.writeFileSync(path.join(rdir, `journal_${d}_000000.sqlite`), "x");
}
rotate(rdir);
const left = fs.readdirSync(rdir).sort();
check("rotación: 14 más recientes + última de cada mes (12 meses)", left.length >= 14 && left.length <= 26
  && left.includes(`journal_${new Date(Date.UTC(2026, 0, 1) + 59 * 7 * 864e5).toISOString().slice(0, 10)}_000000.sqlite`), left.length);

J.close();
fs.rmSync(tmp, { recursive: true, force: true });
console.log(`${ok}/${ok + fail} OK`);
process.exit(fail ? 1 : 0);
