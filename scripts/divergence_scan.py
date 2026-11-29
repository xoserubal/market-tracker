"""Divergence Engine: pasada sobre el universo del Portfolio Tracker.

Genera, en DIVERGENCE_DIR (por defecto `private/divergence/`, fuera de git y no servido en la nube):
- `registry.jsonl`: registro técnico completo de transiciones desde REGISTRY_SINCE (solo crece);
- `index.json`: índice compacto del estado reciente, el que lee el Screener;
- `detail/<TICKER>.json`: velas, osciladores y eventos de cada ticker para el gráfico (se carga bajo demanda);
- `run_log.jsonl`: una línea por pasada (tiempos, tamaños, fallos).

Los datos salen de Yahoo (yfinance). Se guardan fuera del repositorio público: sus condiciones son de uso
personal, y estos ficheros contienen velas y series derivadas.

Uso:
  py -3 scripts/divergence_scan.py                 # descarga y calcula todo
  py -3 scripts/divergence_scan.py --tickers NVDA,JD
  py -3 scripts/divergence_scan.py --no-fetch      # reutiliza la caché de precios de la última descarga
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from divergence_engine import ALGO_VERSION, EngineConfig, registry  # noqa: E402
from divergence_engine.bars import BAR_SCHEME, TIMEFRAMES, resample  # noqa: E402
from divergence_engine.detector import batch_transitions, confluence  # noqa: E402
from divergence_engine.oscillators import GROUP, MIN_HISTORY, compute  # noqa: E402
from divergence_engine.sessions import calendar_name, make_next_session  # noqa: E402
import trullas_lib as tl  # noqa: E402

OUT = Path(os.environ.get("DIVERGENCE_DIR") or ROOT / "private" / "divergence")
START = "2000-01-01"            # inicio fijo de la descarga: reproducibilidad (ver divergence_engine/README.md)
REGISTRY_SINCE = "2026-01-01"   # el registro técnico guarda transiciones desde esta vela (tamaño)
INDICATORS = ("macd_line", "rsi", "obv", "mfi", "koncorde_blue", "rs")
BENCHMARK = "SPY"
DETAIL_BARS = {"D": 750, "3D": 600, "W": 520, "M": 400}
RECENT_INVALIDATED_DAYS = 60    # las invalidadas recientes también van al índice (filtro «invalidadas»)
ACTIVE_BARS = 10                # una confirmada es «vigente» durante 10 velas de su temporalidad si no se invalida
SOURCE = "yfinance:auto_adjust=False"   # cierres ajustados por splits (Yahoo), sin ajuste por dividendos
# Cuarentena: se calculan pero no cuentan en el Screener y el gráfico avisa. Motivo documentado (no se corrige la
# fuente automáticamente).
QUARANTINE = {
    "FXPO.L": "Yahoo alterna la escala GBX/GBP (saltos de x100 que se revierten, desde 2026-05): precios no fiables",
}
SCALE_JUMP = 2.5   # salto de cierre a cierre de x2,5 o más (o 1/2,5) en una sesión: aviso de calidad de datos
# Política de índices de referencia para la fuerza relativa (resolución 2026-11-28): EE.UU. frente a SPY; fuera de
# EE.UU., un índice por mercado verificado antes de asignarlo. Ese registro aún no existe, así que N/D.
RS_POLICY_US = "cotiza en EE.UU. (sin sufijo): SPY"


def universe() -> list[str]:
    pf = json.loads((ROOT / "portfolio.json").read_text(encoding="utf-8"))
    out = []
    for sec in pf.get("sections", []):
        for it in sec.get("items", []):
            t = (it.get("ticker") or "").strip()
            if t and t not in out:
                out.append(t)
    return out


def is_us(t: str) -> bool:
    return "." not in t and not t.startswith("^") and "=" not in t and not t.endswith("-USD")


def download(tickers: list[str]) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    out = {}
    for i in range(0, len(tickers), 40):
        batch = tickers[i:i + 40]
        raw = yf.download(batch, start=START, auto_adjust=False, progress=False, group_by="ticker", threads=True)
        for tk in batch:
            try:
                sub = raw[tk] if len(batch) > 1 else raw
                df = sub[["Open", "High", "Low", "Close", "Volume"]].copy()
                df.columns = ["open", "high", "low", "close", "volume"]
                df = df.dropna(subset=["close"])
                if df.empty:
                    continue
                df.index = pd.DatetimeIndex(df.index).tz_localize(None)
                tl.apply_gbx_scale_fix(tk, df, ["open", "high", "low", "close"], log_fn=lambda *_: None)
                out[tk] = df
            except Exception:
                continue
    return out


def drop_open_session(df: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Quita la vela de hoy si puede no estar cerrada (antes de las 21:00 UTC). Conservador para Asia/Europa."""
    if len(df) and df.index[-1].date() == now.date() and now.hour < 21:
        return df.iloc[:-1]
    return df


def _r(x, nd=4):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    return float(f"{x:.{nd}g}") if abs(x) >= 1 else round(float(x), nd + 2)


def collapse(trs: list[dict]) -> dict[str, dict]:
    """Un registro por evento con su historia de estados (en el orden en que ocurrieron)."""
    ev: dict[str, dict] = {}
    for r in trs:
        e = ev.get(r["event_id"])
        if e is None:
            e = ev[r["event_id"]] = {k: r[k] for k in (
                "event_id", "timeframe", "indicator", "family", "pivot_kind", "a_date", "a_price", "a_osc",
                "b_date", "b_price", "b_osc", "bars_between", "price_change_pct", "osc_change", "osc_change_z")}
            e["history"] = []
        e["history"].append([r["status"], r["transition_bar"], r["reason"]])
        e["status"], e["status_date"], e["reason"] = r["status"], r["transition_bar"], r["reason"]
        if r["status"] == "confirmed":
            e["confirmed_date"] = r["transition_bar"]
            e["first_operable_session"] = r.get("first_operable_session")
            e["first_operable_source"] = r.get("first_operable_source")
    return ev


def scale_jumps(daily: pd.DataFrame) -> list[dict]:
    """Sesiones con un salto de cierre a cierre de x2,5 o más: posible error de escala, split no ajustado o
    movimiento real extremo. Solo se avisa; los precios no se tocan."""
    c = daily["close"].astype(float)
    r = c / c.shift(1)
    hit = r[(r >= SCALE_JUMP) | (r <= 1 / SCALE_JUMP)]
    return [{"date": str(i.date()), "ratio": _r(float(v), 4)} for i, v in hit.items()]


def rs_reference(tk: str) -> dict:
    if is_us(tk):
        return {"benchmark": "SPY", "policy": RS_POLICY_US}
    return {"benchmark": None, "policy": f"fuera de EE.UU. ({calendar_name(tk) or 'mercado sin calendario'}): "
                                         "sin índice verificado en el registro de referencias; N/D"}


def compact(e: dict, today: pd.Timestamp, refs: int, conf: dict | None) -> dict:
    ref_date = e.get("confirmed_date") or e["b_date"]
    return {
        "id": e["event_id"], "tf": e["timeframe"], "ind": e["indicator"], "fam": e["family"],
        "st": e["status"], "a": e["a_date"], "b": e["b_date"], "conf": e.get("confirmed_date"),
        "op": e.get("first_operable_session"), "ops": e.get("first_operable_source"),
        "eff": e["status_date"], "why": e["reason"], "dq": e.get("dq"),
        "bars": e["bars_between"], "pchg": _r(e["price_change_pct"], 3), "z": _r(e["osc_change_z"], 3),
        "age": int((today - pd.Timestamp(ref_date)).days), "age_bars": e["age_bars"], "vig": e["vigente"],
        "refs": refs,
        "cn": conf["n_indicators"] if conf else 1, "cg": conf["n_groups"] if conf else 1,
        "cgl": conf["groups"] if conf else [GROUP.get(e["indicator"], e["indicator"])],
    }


def process(tk: str, daily: pd.DataFrame, bench: pd.Series | None, cfg: EngineConfig, today: pd.Timestamp):
    dates_by_tf: dict[str, list[str]] = {}
    daily_dates = [str(x)[:10] for x in daily.index.values.astype("datetime64[D]")]
    next_session = make_next_session(tk, daily_dates)
    trs_all, detail, coverage = [], {"ticker": tk, "algo_version": ALGO_VERSION, "config_hash": cfg.config_hash(),
                                     "source": SOURCE, "timeframes": {}}, {}
    for tf in TIMEFRAMES:
        bars = resample(daily, tf)
        if len(bars) < cfg.left + cfg.right + 1:
            coverage[tf] = {"bars": len(bars), "nd": list(INDICATORS)}
            continue
        b_close = None
        if bench is not None:
            bb = resample(pd.DataFrame({"open": bench, "high": bench, "low": bench, "close": bench,
                                        "volume": 0.0}), tf)["close"]
            b_close = bb
        meta = {"ticker": tk, "timeframe": tf, "source": SOURCE, "bar_scheme": BAR_SCHEME[tf],
                "next_session": next_session}
        dates_by_tf[tf] = [str(x)[:10] for x in bars.index.values.astype("datetime64[D]")]
        oscs, nd = {}, []
        for ind in INDICATORS:
            if ind == "rs" and b_close is None:
                nd.append(ind)
                continue
            osc = compute(ind, bars, benchmark=b_close)
            if np.isnan(osc).all():
                nd.append(ind)
                continue
            oscs[ind] = osc
            trs_all += batch_transitions(bars, osc, ind, cfg, meta)
        coverage[tf] = {"bars": len(bars), "nd": nd}
        n = DETAIL_BARS[tf]
        sl = slice(max(0, len(bars) - n), len(bars))
        tfd = {
            "bar_scheme": BAR_SCHEME[tf],
            "t": [str(d.date()) for d in bars.index[sl]],
            "o": [_r(x, 6) for x in bars["open"].to_numpy()[sl]], "h": [_r(x, 6) for x in bars["high"].to_numpy()[sl]],
            "l": [_r(x, 6) for x in bars["low"].to_numpy()[sl]], "c": [_r(x, 6) for x in bars["close"].to_numpy()[sl]],
            "v": [int(x) if np.isfinite(x) else None for x in bars["volume"].to_numpy()[sl]],
            "osc": {k: [_r(x, 5) for x in v[sl]] for k, v in oscs.items()},
            "nd": nd,
        }
        if tf == "W":
            c = bars["close"]
            tfd["sma10"] = [_r(x, 6) for x in c.rolling(10).mean().to_numpy()[sl]]
            tfd["sma30"] = [_r(x, 6) for x in c.rolling(30).mean().to_numpy()[sl]]
        detail["timeframes"][tf] = tfd
    ev = collapse(trs_all)
    # Aviso de calidad de datos: el tramo entre el pivote a y la confirmación (o hoy) contiene un salto de escala.
    jumps = scale_jumps(daily)
    jd = [j["date"] for j in jumps]
    for e in ev.values():
        end = e.get("confirmed_date") or e["status_date"]
        lo = bisect.bisect_left(jd, e["a_date"])
        e["dq"] = "salto_escala" if lo < len(jd) and jd[lo] <= end else None
    # Antigüedad en velas de su temporalidad y vigencia (solo para el índice; el registro no cambia).
    for e in ev.values():
        ds = dates_by_tf[e["timeframe"]]
        ref = e.get("confirmed_date") or e["b_date"]
        e["age_bars"] = len(ds) - 1 - bisect.bisect_left(ds, ref)
        e["vigente"] = e["status"] == "confirmed" and e["age_bars"] <= ACTIVE_BARS
    # Detalle: sin las provisionales que un mínimo/máximo nuevo invalidó antes de confirmarse (se cuentan; siguen
    # en el registro técnico) y con el pivote b dentro de la ventana de velas mostrada.
    # Confluencia de cada evento: indicadores (y familias informativas) con la misma divergencia en el mismo pivote b
    # y no invalidada antes de confirmarse. Recuento, no probabilidad.
    by_b: dict[tuple, set] = {}
    for e in ev.values():
        if e["reason"] != "pivot_superseded":
            by_b.setdefault((e["timeframe"], e["family"], e["b_date"]), set()).add(e["indicator"])
    for e in ev.values():
        inds = by_b.get((e["timeframe"], e["family"], e["b_date"]), {e["indicator"]})
        e["cn"], e["cg"] = len(inds), len({GROUP.get(i, i) for i in inds})
    for tf, tfd in detail["timeframes"].items():
        first = tfd["t"][0] if tfd["t"] else "9999"
        mine = [e for e in ev.values() if e["timeframe"] == tf and e["b_date"] >= first]
        tfd["superseded"] = sum(e["reason"] == "pivot_superseded" for e in mine)
        tfd["events"] = [{k: (_r(v, 5) if isinstance(v, float) else v) for k, v in e.items()}
                         for e in mine if e["reason"] != "pivot_superseded"]
    # Índice: provisionales vivas, confirmadas vigentes e invalidadas recientes por ruptura del pivote, agrupadas
    # por (tf, indicador, familia, pivote b): el par con el pivote anterior más cercano y cuántos pivotes anteriores
    # dan la misma divergencia (refs).
    cut = str((today - pd.Timedelta(days=RECENT_INVALIDATED_DAYS)).date())
    recent = [e for e in ev.values() if e["status"] == "provisional" or e["vigente"]
              or (e["reason"] == "pivot_broken" and e["status_date"] >= cut)]
    groups: dict[tuple, list] = {}
    for e in recent:
        groups.setdefault((e["timeframe"], e["indicator"], e["family"], e["b_date"]), []).append(e)
    live_states = [{"ticker": tk, "timeframe": e["timeframe"], "family": e["family"], "b_date": e["b_date"],
                    "indicator": e["indicator"], "status": e["status"]} for e in recent]
    conf = {(c["timeframe"], c["family"], c["b_date"]): c for c in confluence(live_states)}
    idx_events = []
    for (tf, ind, fam, b), lst in groups.items():
        prim = max(lst, key=lambda e: e["a_date"])
        c = compact(prim, today, len(lst), conf.get((tf, fam, b)))
        idx_events.append({k: v for k, v in c.items() if v is not None})
    d = daily
    last = d.iloc[-1]
    h252 = d["high"].iloc[-252:].max()
    l65 = d["low"].iloc[-65:].min()
    summary = {"last": str(d.index[-1].date()), "close": _r(float(last["close"]), 6),
               "d52h": _r((last["close"] / h252 - 1) * 100, 3) if h252 else None,
               "d13l": _r((last["close"] / l65 - 1) * 100, 3) if l65 else None,
               "cov": coverage, "rs_ref": rs_reference(tk), "q": QUARANTINE.get(tk),
               "jumps": [j for j in jumps if j["date"] >= str((today - pd.Timedelta(days=5 * 365)).date())],
               "ev": sorted(idx_events, key=lambda e: e["eff"], reverse=True)}
    detail["summary"] = {k: summary[k] for k in ("last", "close", "d52h", "d13l", "cov", "rs_ref", "q", "jumps")}
    return trs_all, detail, summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers")
    ap.add_argument("--no-fetch", action="store_true")
    args = ap.parse_args()
    t0 = time.time()
    now = datetime.now(timezone.utc)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "detail").mkdir(exist_ok=True)
    tickers = args.tickers.split(",") if args.tickers else universe()
    cache = OUT / "_prices.pkl"
    if args.no_fetch and cache.exists():
        prices = pd.read_pickle(cache)
    else:
        prices = download(sorted(set(tickers + [BENCHMARK])))
        pd.to_pickle(prices, cache)
    t_fetch = time.time() - t0
    cfg = EngineConfig()
    bench = prices.get(BENCHMARK)
    bench_close = drop_open_session(bench, now)["close"] if bench is not None else None
    index = {"generated_at": now.isoformat(timespec="seconds"), "algo_version": ALGO_VERSION,
             "config_hash": cfg.config_hash(), "config": cfg.to_dict(), "source": SOURCE,
             "min_history": MIN_HISTORY, "groups": GROUP, "bar_scheme": BAR_SCHEME,
             "registry_since": REGISTRY_SINCE, "active_bars": ACTIVE_BARS, "tickers": {}, "missing": []}
    all_trs, scopes, n_trs = [], [], 0
    for tk in tickers:
        df = prices.get(tk)
        if df is None or len(df) < 30:
            index["missing"].append(tk)
            continue
        df = drop_open_session(df, now)
        today = pd.Timestamp(df.index[-1].date())
        trs, detail, summary = process(tk, df, bench_close if is_us(tk) else None, cfg, today)
        n_trs += len(trs)
        all_trs += [r for r in trs if r["transition_bar"] >= REGISTRY_SINCE]   # solo lo que se registra (memoria)
        for tf, cov in summary["cov"].items():
            for ind in INDICATORS:
                if ind not in cov["nd"]:
                    scopes.append({"ticker": tk, "timeframe": tf, "indicator": ind, "config_hash": cfg.config_hash()})
        index["tickers"][tk] = summary
        (OUT / "detail" / f"{tk}.json").write_text(json.dumps(detail, separators=(",", ":")), encoding="utf-8")
    t_calc = time.time() - t0 - t_fetch
    as_of = max((s["last"] for s in index["tickers"].values()), default=str(now.date()))
    reg = registry.sync(OUT / "registry.jsonl", all_trs, scopes, as_of, since=REGISTRY_SINCE)
    tmp = OUT / "index.json.tmp"
    tmp.write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    tmp.replace(OUT / "index.json")
    sizes = {"index_kb": round((OUT / "index.json").stat().st_size / 1024, 1),
             "detail_mb": round(sum(p.stat().st_size for p in (OUT / "detail").glob("*.json")) / 2**20, 2),
             "registry_mb": round((OUT / "registry.jsonl").stat().st_size / 2**20, 2)
             if (OUT / "registry.jsonl").exists() else 0}
    log = {"run_at": now.isoformat(timespec="seconds"), "tickers": len(index["tickers"]),
           "missing": index["missing"], "transitions": n_trs, "transitions_since": len(all_trs), "registry": reg,
           "seconds": {"fetch": round(t_fetch, 1), "calc": round(t_calc, 1), "total": round(time.time() - t0, 1)},
           **sizes}
    with (OUT / "run_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(log) + "\n")
    print(json.dumps(log, indent=1))


if __name__ == "__main__":
    main()
