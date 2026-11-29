"""Informe de verificación de un día del archivo de opciones (lista de comprobación de la resolución del 29-nov).

    py -3 scripts/options_archive/day_report.py [--date AAAA-MM-DD]      (archivo: OPTIONS_ARCHIVE_DIR)

Por sesión y subyacente: estado y duración, peticiones y errores HTTP (límites de la API), páginas y contratos sin
foto, OI y su fecha efectiva, vencimientos y 0DTE, multiplicadores y raíces (contratos ajustados), cotizaciones
indicativas (presencia, antigüedad, cruzadas), IV y griegas, marcas de tiempo, espacio y reconstrucción del GEX.

Solo da recuentos, proporciones, tiempos y tamaños, nunca precios: el informe no contiene datos de Alpaca.
Se guarda en <archivo>/checks/day_report_<fecha>.md (fuera del repositorio).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive as A  # noqa: E402

ET = ZoneInfo("America/New_York")


def load_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()] if p.exists() else []


def pct(n, d):
    return f"{100 * n / d:.1f} %" if d else "—"


def age_minutes(ts: pd.Series, ref: pd.Series) -> pd.Series:
    a = pd.to_datetime(ts, utc=True, errors="coerce", format="ISO8601")
    b = pd.to_datetime(ref, utc=True, errors="coerce", format="ISO8601")
    return (b - a).dt.total_seconds() / 60


def file_checks(p: Path, trading_date: str) -> dict:
    df = pd.read_parquet(p)
    n = len(df)
    exp = df["expiration_date"].astype("string")
    zero = df[exp == trading_date]
    q_age = age_minutes(df["quote_ts"], df["captured_utc"]).dropna()
    bidask = df[["bid", "ask"]].notna().all(axis=1)
    crossed = (df["bid"] > df["ask"]) & bidask
    std = df["multiplier"].fillna(100) == 100
    first = lambda c: (None if c not in df.columns or not n or pd.isna(df[c].iloc[0]) else str(df[c].iloc[0]))
    out = {
        "rows": n, "has_contract": int(df["has_contract"].sum()), "has_snapshot": int(df["has_snapshot"].sum()),
        "dup_symbols": int(df["symbol"].duplicated().sum()),
        "expirations": int(exp.nunique()), "first_exp": exp.min(), "last_exp": exp.max(),
        "zero_dte": len(zero), "zero_dte_oi": int(zero["open_interest"].notna().sum()),
        "zero_dte_iv": int(zero["iv"].notna().sum()),
        "oi_null": int(df["open_interest"].isna().sum()),
        "oi_dates": dict(Counter(df["open_interest_date"].fillna("None").astype(str)).most_common(4)),
        "roots": dict(Counter(df["root_symbol"].fillna("None").astype(str))),
        "multipliers": dict(Counter(df["multiplier"].fillna(-1).astype(float).astype(str))),
        "non_standard": int((~std).sum()),
        "styles": dict(Counter(df["style"].fillna("None").astype(str))),
        "bidask": int(bidask.sum()), "crossed": int(crossed.sum()),
        "quote_age_p50": round(float(q_age.median()), 1) if len(q_age) else None,
        "quote_age_p95": round(float(q_age.quantile(0.95)), 1) if len(q_age) else None,
        "iv": int(df["iv"].notna().sum()), "gamma": int(df["gamma"].notna().sum()),
        "captured_utc": first("captured_utc"),
        "und_alpaca_ts": first("und_alpaca_last_ts") or "sin precio de Alpaca (índice: solo Yahoo)",
        "und_yahoo_ts": first("und_yahoo_ts"),
        "ctx_missing": [c for c in ("ctx_vix9d", "ctx_vix", "ctx_vix3m", "ctx_vxn", "ctx_rvx") if not first(c)],
    }
    # IV/griegas: ¿faltan sobre todo lejos del dinero?
    if n and df["und_yahoo_price"].notna().any():
        s = float(df["und_yahoo_price"].dropna().iloc[0])
        near = (df["strike"] / s - 1).abs() <= 0.05
        out["iv_near_money"] = pct(int(df.loc[near, "iv"].notna().sum()), int(near.sum()))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now(ET).date().isoformat())
    a = ap.parse_args()
    env = A._load_env()
    root = A.archive_root(env)
    d = a.date
    runs = [r for r in load_jsonl(root / "manifest" / "runs.jsonl") if r.get("trading_date") == d]
    ticks = [t for t in load_jsonl(root / "manifest" / "ticks.jsonl") if t.get("et", "").startswith(d)]
    probes = [p for p in load_jsonl(root / "manifest" / "oi_probe.jsonl") if p.get("trading_date") == d]
    L = [f"# Archivo de opciones — verificación del {d}", "",
         f"Generado {datetime.now(timezone.utc).isoformat(timespec='seconds')}. Solo recuentos y tiempos: sin precios.", ""]
    L += ["## Ejecución de la tarea", f"- Ticks registrados ese día (hora de Nueva York): {len(ticks)}."]
    acts = Counter(t.get("action", "")[:40] for t in ticks)
    L += [f"  - {k or '—'}: {v}" for k, v in acts.most_common(8)]
    if ticks:
        L.append(f"- Primer tick {ticks[0]['et']}, último {ticks[-1]['et']}. Huecos de más de 30 min entre ticks:")
        ts = [datetime.fromisoformat(t["utc"]) for t in ticks]
        gaps = [(ts[i - 1], ts[i]) for i in range(1, len(ts)) if (ts[i] - ts[i - 1]).total_seconds() > 1800]
        L += [f"  - {g0.astimezone(ET):%H:%M} → {g1.astimezone(ET):%H:%M} ET" for g0, g1 in gaps] or ["  - ninguno"]
    L += ["", "## Publicación del OI (sondeo de la mañana)"]
    if probes:
        first_pub = next((p for p in probes if p.get("published_oi_date") == p.get("expected_oi_date")), None)
        L.append(f"- Sondeos: {len(probes)}; OI esperado: {probes[0].get('expected_oi_date')}.")
        L.append(f"- Primera vez publicado: {first_pub['et'] if first_pub else 'no se vio publicado en los sondeos'}.")
        L.append(f"- Errores de sondeo: {sum(1 for p in probes if p.get('published_oi_date') is None)}.")
    else:
        L.append("- Sin sondeos ese día.")
    L += ["", "## Capturas"]
    if not runs:
        L.append("- Ninguna captura registrada.")
    for r in runs:
        q = r.get("quality", {})
        L.append(f"### {r['session']} · {r['underlying']} · {r['status']}")
        L.append(f"- Inicio {r.get('started_utc', '')[:19]} UTC · {r.get('seconds')} s · {r.get('requests')} peticiones · "
                 f"errores HTTP {r.get('http_errors', 'no registrado (versión anterior)')} · {r.get('bytes', 0) / 1e6:.2f} MB")
        if r["status"] == "missed":
            L.append("- Captura perdida (equipo apagado o fuera de ventana): no se reconstruye.")
            continue
        if r["status"] != "ok":
            L.append(f"- Error: {r.get('error')}")
            continue
        L.append(f"- Páginas: contratos {q.get('contract_pages')}, fotos {q.get('snapshot_pages')}; contratos sin foto "
                 f"{q.get('contracts_without_snapshot')}; fotos sin contrato {q.get('snapshots_without_contract')}; "
                 f"duplicados de página {q.get('snapshot_page_duplicates')}.")
        L.append(f"- OI: fecha principal {q.get('oi_date_main')} (esperada {q.get('oi_expected_date')}, fresco: "
                 f"{q.get('oi_fresh')}); sin OI {q.get('oi_null')} de {q.get('n_contracts')}.")
        p = root / r["file"]
        if not p.exists():
            L.append("- **El fichero registrado no existe.**")
            continue
        fc = file_checks(p, d)
        L.append(f"- Contratos {fc['rows']} (duplicados {fc['dup_symbols']}); vencimientos {fc['expirations']} "
                 f"({fc['first_exp']} → {fc['last_exp']}); estilos {fc['styles']}.")
        L.append(f"- 0DTE: {fc['zero_dte']} contratos, con OI {fc['zero_dte_oi']}, con IV {fc['zero_dte_iv']}.")
        L.append(f"- Raíces {fc['roots']}; multiplicadores {fc['multipliers']}; no estándar {fc['non_standard']}.")
        L.append(f"- Cotización indicativa con bid y ask: {pct(fc['bidask'], fc['rows'])}; cruzadas {fc['crossed']}; "
                 f"antigüedad respecto a la captura p50 {fc['quote_age_p50']} min, p95 {fc['quote_age_p95']} min.")
        L.append(f"- IV {pct(fc['iv'], fc['rows'])}, gamma {pct(fc['gamma'], fc['rows'])}; IV a ±5 % del precio: "
                 f"{fc.get('iv_near_money', '—')}.")
        L.append(f"- Marcas: captura {fc['captured_utc']}; subyacente Alpaca {fc['und_alpaca_ts']}, Yahoo "
                 f"{fc['und_yahoo_ts']}; contexto sin dato: {fc['ctx_missing'] or 'ninguno'}.")
    L += ["", "## Espacio"]
    day_dir = root / "chains" / d[:4] / d[5:7] / d[8:10]
    size = sum(f.stat().st_size for f in day_dir.rglob("*.parquet")) if day_dir.exists() else 0
    total = sum(f.stat().st_size for f in (root / "chains").rglob("*.parquet")) if (root / "chains").exists() else 0
    L.append(f"- Ese día: {size / 1e6:.1f} MB · archivo completo: {total / 1e6:.1f} MB.")
    L += ["", "## Reconstrucción del GEX (gex_check.py)"]
    for s in sorted({r["session"] for r in runs if r["status"] == "ok"}):
        res = subprocess.run([sys.executable, str(Path(__file__).with_name("gex_check.py")), "--date", d, "--session", s],
                             capture_output=True, text=True, encoding="utf-8",
                             env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        for line in res.stdout.splitlines():
            try:
                j = json.loads(line)
            except ValueError:
                continue
            # Solo estado y recuentos: el precio, la curva y el nivel del flip derivan de datos con licencia personal.
            keep = {k: v for k, v in j.items() if k in ("underlying", "status", "rows", "missing_columns", "rows_for_engine",
                    "contracts_oi_missing_or_zero", "am_settled_contracts_treated_as_pm", "multiplier_not_100",
                    "per_contract_iv_available_pct")}
            L.append(f"- {s}: {keep}")
    L += ["", "## Derechos", "- Datos de Alpaca: uso personal; no se publican, no salen del equipo y no alimentan "
          "ningún LLM. Este informe solo contiene recuentos y tiempos."]
    out = root / "checks" / f"day_report_{d}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    print(f"\n(guardado en {out})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
