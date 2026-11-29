"""Contraste de indicadores Python frente a JS sobre las mismas series.

Paso previo al Divergence Engine (wiki/RESOLUCION_AUDITORIA_EXTERNO_V1.md, §2):
documentar las variantes que hay y medir si sus diferencias cambian cruces, umbrales,
pivotes o señales de Trullás. No unifica nada.

Entrada: research/trullas_divergence_backtest_v1/ohlcv_cache.json (117 tickers del
Portfolio Tracker, 2019→2026) recortado a las últimas `WINDOW` barras, que es lo que
descargan /api/quote (3 años) y los scripts de Python. Las series JS salen de
js_series.js (código de producción llamado sobre cada prefijo).

Uso: py -3 research/indicator_parity_v1/audit.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import trullas_lib as tl  # noqa: E402
import koncorde_calculator as kc  # noqa: E402
import relative_flow_lib as rfl  # noqa: E402
from backtest.src.rotation import indicators as bt  # noqa: E402

HERE = Path(__file__).resolve().parent
WORK = HERE / "_work"
CACHE = ROOT / "research" / "trullas_divergence_backtest_v1" / "ohlcv_cache.json"
WINDOW = 756
WARMUP = 100          # barras descartadas al principio de la ventana
TOL = {"rsi": 0.5, "macd_rel": 0.01}


def pcs_rsi(close: pd.Series) -> pd.Series:
    """RSI14 de pcs_calculator.fetch_daily_metrics (y de
    reconstruct_extension_risk_historical._rsi14): medias simples de 14 barras."""
    d = close.diff()
    g = d.clip(lower=0).rolling(14).mean()
    l = (-d).clip(lower=0).rolling(14).mean()
    out = 100 - 100 / (1 + g / l)
    out[(l == 0) & (g > 0)] = 100.0
    return out


def stats(a: np.ndarray, b: np.ndarray, tol: float) -> dict:
    m = ~(np.isnan(a) | np.isnan(b))
    d = np.abs(a[m] - b[m])
    if not len(d):
        return {"n": 0}
    over = np.where(np.abs(a - b) > tol)[0]
    over = over[over >= 0]
    return {
        "n": int(m.sum()), "max": float(d.max()), "p99": float(np.percentile(d, 99)),
        "median": float(np.median(d)), "share_over_tol": float((d > tol).mean()),
    }


def threshold_disagree(a: np.ndarray, b: np.ndarray, thr: float) -> float:
    m = ~(np.isnan(a) | np.isnan(b))
    return float(((a[m] > thr) != (b[m] > thr)).mean()) if m.any() else float("nan")


def band_disagree(a, b, lo, hi):
    m = ~(np.isnan(a) | np.isnan(b))
    ia = (a[m] >= lo) & (a[m] <= hi)
    ib = (b[m] >= lo) & (b[m] <= hi)
    return float((ia != ib).mean()) if m.any() else float("nan")


def pivots_low(x: np.ndarray, w: int = 5) -> set[int]:
    out = set()
    for i in range(w, len(x) - w):
        seg = x[i - w:i + w + 1]
        if np.isnan(seg).any():
            continue
        if x[i] == seg.min() and (seg == x[i]).sum() == 1:
            out.add(i)
    return out


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if (a | b) else 1.0


def sign_cross_events(h: np.ndarray) -> set[int]:
    s = np.sign(h)
    return {i for i in range(1, len(h)) if not np.isnan(h[i]) and not np.isnan(h[i - 1])
            and s[i] != s[i - 1] and s[i] != 0}


def trullas_signals(close, macd, rsi, vol) -> dict:
    """Pares de pivotes consecutivos que pasan el gate y su tier (lo que mira Trullás)."""
    piv = tl.find_pivots_low(close)
    out = {}
    for a, b in zip(piv, piv[1:]):
        r = tl.evaluate_pivot_pair(close, macd, rsi, vol, a, b)
        out[(a, b)] = (r.get("reason"), r.get("tier"))
    return out


def main() -> None:
    WORK.mkdir(exist_ok=True)
    js_path = WORK / "js_series.json"
    if not js_path.exists():
        subprocess.run(["node", str(HERE / "js_series.js"), str(CACHE), str(WINDOW), str(js_path)], check=True)
    js = json.loads(js_path.read_text(encoding="utf-8"))
    cache = json.loads(CACHE.read_text(encoding="utf-8"))

    rows = []
    agg = {}
    for tk, v in cache.items():
        df = pd.DataFrame(v).iloc[-WINDOW:].reset_index(drop=True)
        close = df["Close"].astype(float)
        vol = df["Volume"].astype(float)
        j = js[tk]
        f = lambda key: np.array([np.nan if x is None else x for x in j[key]], dtype=float)
        rsi_js, rsi_js_int, hist_js, line_js, obv_js = (f("rsi_float"), f("rsi_int"), f("macd_hist"),
                                                        f("macd_line"), f("obv"))
        s = slice(WARMUP, None)
        variants = {
            "rsi_js_int (/api/quote)": rsi_js_int,
            "rsi bt.rsi_wilder_explicit": bt.rsi_wilder_explicit(close).to_numpy(),
            "rsi rfl.wilder_rsi_expanding": rfl.wilder_rsi_expanding(close).to_numpy(),
            "rsi tl.rsi (Trullás)": tl.rsi(close).to_numpy(),
            "rsi bt.rsi (ewm)": bt.rsi(close).to_numpy(),
            "rsi kc._rsi sobre close": kc._rsi(close.to_numpy()),
            "rsi PCS (medias simples)": pcs_rsi(close).to_numpy(),
        }
        hist_tl = tl.macd_full(close)[2].to_numpy()
        line_tl = tl.macd_full(close)[0].to_numpy()
        bt_seed = bt.macd_sma_seeded(close)
        macd_vars = {
            "hist bt.macd_sma_seeded": bt_seed["histogram"].to_numpy(),
            "hist tl.macd_full (ewm)": hist_tl,
        }
        line_vars = {
            "line bt.macd_sma_seeded": bt_seed["macd"].to_numpy(),
            "line tl.macd_full (ewm)": line_tl,
        }
        obv_bt = bt.obv(close, vol).to_numpy()

        for name, x in variants.items():
            st = stats(rsi_js[s], x[s], TOL["rsi"])
            st.update({
                "dis_30": threshold_disagree(rsi_js[s], x[s], 30),
                "dis_70": threshold_disagree(rsi_js[s], x[s], 70),
                "dis_78": threshold_disagree(rsi_js[s], x[s], 78),
                "dis_85": threshold_disagree(rsi_js[s], x[s], 85),
                "dis_band_45_65": band_disagree(rsi_js[s], x[s], 45, 65),
                "pivot_jaccard": jaccard(pivots_low(rsi_js[s]), pivots_low(x[s])),
            })
            agg.setdefault(name, []).append(st)

        scale = np.nanmedian(np.abs(line_js[s])) or 1.0
        for name, x in {**macd_vars, **line_vars}.items():
            ref = hist_js if name.startswith("hist") else line_js
            st = stats(ref[s] / scale, x[s] / scale, TOL["macd_rel"])
            m = ~(np.isnan(ref[s]) | np.isnan(x[s]))
            st["sign_disagree"] = float((np.sign(ref[s][m]) != np.sign(x[s][m])).mean())
            ca, cb = sign_cross_events(ref[s]), sign_cross_events(x[s])
            st["cross_jaccard"] = jaccard(ca, cb)
            st["n_cross_ref"] = len(ca)
            agg.setdefault(name, []).append(st)

        agg.setdefault("obv bt.obv", []).append(
            {"n": int(len(obv_js)), "max": float(np.nanmax(np.abs(obv_js - obv_bt))),
             "median": 0.0, "share_over_tol": float((np.abs(obv_js - obv_bt) > 0.5).mean())})

        # Regresión Trullás: ¿cambian las señales si MACD/RSI fueran los de JS?
        c, vv = close.to_numpy(), vol.to_numpy()
        base = trullas_signals(c, line_tl, tl.rsi(close).to_numpy(), vv)
        alt = trullas_signals(c, line_js, rsi_js, vv)
        pairs = [p for p in base if p[1] >= WARMUP]
        changed = [p for p in pairs if base[p] != alt.get(p)]
        q_base = [p for p in pairs if base[p][0] is None]
        q_alt = [p for p in pairs if alt.get(p, (1,))[0] is None]
        rows.append({"ticker": tk, "pairs": len(pairs), "changed": len(changed),
                     "qual_base": len(q_base), "qual_alt": len(q_alt),
                     "qual_both": len(set(q_base) & set(q_alt))})

    summary = {}
    for name, lst in agg.items():
        keys = [k for k in lst[0] if isinstance(lst[0][k], (int, float))]
        summary[name] = {k: (float(np.nanmax([d[k] for d in lst if k in d])) if k in ("max",)
                             else float(np.nanmean([d[k] for d in lst if k in d])))
                         for k in keys}
    tr = pd.DataFrame(rows)
    summary["trullas_regression"] = {
        "pairs": int(tr.pairs.sum()), "changed": int(tr.changed.sum()),
        "qual_base": int(tr.qual_base.sum()), "qual_alt": int(tr.qual_alt.sum()),
        "qual_both": int(tr.qual_both.sum()),
        "tickers_with_change": int((tr.changed > 0).sum()),
    }
    out = HERE / "results.json"
    out.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    for k, v in summary.items():
        print(k, {a: round(b, 4) for a, b in v.items()})


if __name__ == "__main__":
    main()
