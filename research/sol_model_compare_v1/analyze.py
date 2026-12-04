"""Análisis de las salidas de compare.py (sin red, sin gasto). Escribe out/analysis.json e imprime resumen.

Usa también, solo para leer, el informe oficial de producción de cada fecha
(docs/data/market_analysis_llm.jsonl), como tercera referencia.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = HERE / "out"
sys.path.insert(0, str(ROOT / "scripts"))
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from market_analysis_llm import _subject_keys  # noqa: E402

DATES = ["2026-12-02", "2026-12-03", "2026-12-04"]
MODELS = ["gpt-5.6-sol", "gpt-6.2-sol"]
FIELDS = ["subject", "event_type", "conviction", "signal", "interpretation", "action", "trigger",
          "invalidation", "confidence_pct", "change_vs_prev"]
CONVICTIONS = {"WATCH", "EARLY", "CONFIRMED", "MATURE", "EXTENDED", "DISTRIBUTION", "INVALIDATED"}
CHANGES = {"NEW", "STRENGTHENED", "UNCHANGED", "WEAKENED", "INVALIDATED"}
REGIMES = {"risk-on expansion", "late bull", "late-cycle rotation", "stagflationary squeeze",
           "correction", "risk-off", "systemic stress"}
COLS = ["Ticker", "Precio", "1D", "1W", "1M", "3M", "RSI", "MACD", "ATR%", "Konc", "Flow",
        "ΔFlow1d", "Early", "ΔEarly1d", "Mecánico", "Vela"]


def parse_tables(user_msg: str) -> dict[str, list[dict]]:
    """ticker -> lista de filas (una por tabla en la que aparece)."""
    rows: dict[str, list[dict]] = {}
    section = None
    for line in user_msg.splitlines():
        if line.startswith("### "):
            section = line[4:].strip()
        if not line.startswith("| ") or line.startswith("| Ticker") or line.startswith("|---"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != len(COLS):
            continue
        r = dict(zip(COLS, cells))
        r["_section"] = section
        rows.setdefault(r["Ticker"], []).append(r)
    return rows


def parse_memory(user_msg: str) -> dict:
    """Subjects del último análisis previo y de HIPÓTESIS VIVAS."""
    prev_day, live, cur = [], [], None
    blocks = re.split(r"\n(?=### \d{4}-\d{2}-\d{2}|## HIPÓTESIS VIVAS|## MACRO)", user_msg)
    day_blocks = [b for b in blocks if re.match(r"### \d{4}-\d{2}-\d{2}", b)]
    if day_blocks:
        cur = day_blocks[-1]
        for line in cur.splitlines():
            if line.startswith("| ") and not line.startswith("| Subject"):
                c = [x.strip() for x in line.strip("|").split("|")]
                prev_day.append({"subject": c[0], "conviction": c[1]})
    for b in blocks:
        if b.startswith("## HIPÓTESIS VIVAS"):
            for line in b.splitlines():
                if line.startswith("| 20"):
                    c = [x.strip() for x in line.strip("|").split("|")]
                    live.append({"date": c[0], "subject": c[1], "conviction": c[2]})
    return {"prev_day": prev_day, "live": live}


def resolve(subject: str, tables: dict) -> list[str]:
    keys = _subject_keys(subject)
    return [k for k in keys if k in tables]


def mech_tags(tk: str, tables: dict) -> set[str]:
    return {r["Mecánico"] for r in tables.get(tk, [])}


def official_row(date: str) -> dict | None:
    for line in (ROOT / "docs/data/market_analysis_llm.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["date"] == date:
            return r
    return None


def analyze_one(rec: dict, tables: dict, memory: dict) -> dict:
    st = rec.get("structured") or {}
    sigs = st.get("signals") or []
    prose = rec.get("prose") or ""
    head = re.sub(r"[#*_>\s]+", " ", prose[:300]).strip().upper()
    fmt = {
        "json_ok": rec.get("structured_parse_ok", rec.get("structured") is not None),
        "n_signals": len(sigs),
        "missing_fields": sum(1 for s in sigs for f in FIELDS if s.get(f) in (None, "")),
        "bad_conviction": [s.get("conviction") for s in sigs if s.get("conviction") not in CONVICTIONS],
        "bad_change": [s.get("change_vs_prev") for s in sigs if s.get("change_vs_prev") not in CHANGES],
        "conf_not_mult5": [s.get("confidence_pct") for s in sigs
                           if not isinstance(s.get("confidence_pct"), int) or s["confidence_pct"] % 5],
        "regime": (st.get("market_regime") or {}).get("label"),
        "regime_conf": (st.get("market_regime") or {}).get("confidence_pct"),
        "regime_valid": (st.get("market_regime") or {}).get("label") in REGIMES,
        "opens_with_que_ha_cambiado": "QUÉ HA CAMBIADO HOY" in head or "QUE HA CAMBIADO HOY" in head,
        "prose_chars": len(prose),
        "conviction_counts": dict(Counter(s.get("conviction") for s in sigs)),
        "change_counts": dict(Counter(s.get("change_vs_prev") for s in sigs)),
    }
    mech = []
    for s in sigs:
        conv = s.get("conviction")
        if conv not in ("EARLY", "CONFIRMED"):
            continue
        tks = resolve(s.get("subject", ""), tables)
        tags = {tk: sorted(mech_tags(tk, tables)) for tk in tks}
        alltags = " ".join(t for v in tags.values() for t in v)
        need = "INFL" if conv == "EARLY" else "CONT"
        mech.append({
            "subject": s.get("subject"), "conviction": conv, "change": s.get("change_vs_prev"),
            "tickers": tags, "has_required_event": need in alltags,
            "veto": ("KONC✗" in alltags) or ("TEMA✗" in alltags),
            "unresolved": not tks,
        })
    sig_keys = set()
    for s in sigs:
        sig_keys |= _subject_keys(s.get("subject", ""))
    prose_up = prose.upper()

    def covered(subj: str) -> dict:
        k = _subject_keys(subj)
        in_json = bool(k & sig_keys)
        in_prose = any(re.search(r"(?<![A-Z0-9])" + re.escape(x) + r"(?![A-Z0-9])", prose_up) for x in k)
        return {"subject": subj, "in_json": in_json, "in_prose": in_prose}

    cont = {
        "prev_day": [covered(h["subject"]) for h in memory["prev_day"]],
        "live": [covered(h["subject"]) | {"conviction": h["conviction"], "date": h["date"]} for h in memory["live"]],
    }
    return {"format": fmt, "mecanico": mech, "continuity": cont,
            "subjects": [(s.get("subject"), s.get("conviction"), s.get("change_vs_prev"), s.get("confidence_pct"))
                         for s in sigs]}


def main() -> int:
    result = {}
    for date in DATES:
        um = (OUT / f"{date}_user_message.md").read_text(encoding="utf-8")
        tables, memory = parse_tables(um), parse_memory(um)
        result[date] = {"memory": memory}
        recs = {}
        for m in MODELS:
            p = OUT / f"{date}_{m}.json"
            if p.exists():
                recs[m] = json.loads(p.read_text(encoding="utf-8"))
        off = official_row(date)
        if off:
            recs["oficial-produccion"] = off
        prod_path = OUT / f"{date}_user_message_produccion.md"
        prod_tables = parse_tables(prod_path.read_text(encoding="utf-8")) if prod_path.exists() else tables
        for name, rec in recs.items():
            # El oficial se juzga contra la columna Mecánico que vio producción (sin recorte por fecha).
            a = analyze_one(rec, prod_tables if name == "oficial-produccion" else tables, memory)
            if name != "oficial-produccion":
                a["cost"] = {k: rec.get(k) for k in ("input_tokens", "output_tokens", "reasoning_tokens",
                                                       "cached_input_tokens", "cost_usd_real",
                                                       "cost_usd_model_pricing", "latency_ms", "finish_reason",
                                                       "cost_details")}
            else:
                a["cost"] = {k: off.get(k) for k in ("input_tokens", "output_tokens", "cost_usd")}
            result[date][name] = a
            f = a["format"]
            c = a.get("cost", {})
            print(f"\n[{date}] {name}: régimen={f['regime']} ({f['regime_conf']}), señales={f['n_signals']}, "
                  f"JSON={f['json_ok']}, faltan={f['missing_fields']}, conf no x5={f['conf_not_mult5']}, "
                  f"abre QHCH={f['opens_with_que_ha_cambiado']}, prosa={f['prose_chars']}")
            print(f"   coste real={c.get('cost_usd_real')} MP={c.get('cost_usd_model_pricing')} "
                  f"in={c.get('input_tokens')} out={c.get('output_tokens')} razon={c.get('reasoning_tokens')} "
                  f"cache={c.get('cached_input_tokens')} lat={c.get('latency_ms')}")
            print(f"   convicción={f['conviction_counts']} cambio={f['change_counts']}")
            for x in a["mecanico"]:
                flag = []
                if not x["has_required_event"]:
                    flag.append("SIN-EVENTO")
                if x["veto"]:
                    flag.append("VETO")
                if x["unresolved"]:
                    flag.append("NO-RESUELTO")
                print(f"   {x['conviction']:9} {x['change']:12} {x['subject'][:45]:45} {x['tickers']} {' '.join(flag)}")
            pd_, lv = a["continuity"]["prev_day"], a["continuity"]["live"]
            print(f"   continuidad: día previo {sum(h['in_json'] or h['in_prose'] for h in pd_)}/{len(pd_)} "
                  f"(json {sum(h['in_json'] for h in pd_)}); vivas {sum(h['in_json'] or h['in_prose'] for h in lv)}/{len(lv)} "
                  f"(json {sum(h['in_json'] for h in lv)})")
            miss = [h["subject"] for h in lv if not (h["in_json"] or h["in_prose"])]
            if miss:
                print(f"   vivas no mencionadas: {miss}")
    (OUT / "analysis.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
