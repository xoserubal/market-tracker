"""Pruebas del Divergence Engine (sin pytest: py -3 scripts/test_divergence_engine.py; también vale con pytest).

Cubren: las cuatro familias, estados y transiciones, empates, extremos consecutivos, series incompletas, velas
no cerradas, anclaje del 3D, invariancia de prefijo, pasada completa ≡ reconstrucción barra a barra,
determinismo, invariancia de escala (splits ajustados), deduplicación y revisiones en el registro, y regresión
contra Trullás sobre datos reales.
"""
from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from divergence_engine import EngineConfig, analyze  # noqa: E402
from divergence_engine import registry  # noqa: E402
from divergence_engine.bars import resample  # noqa: E402
from divergence_engine.detector import batch_transitions, incremental_transitions, state_at  # noqa: E402
from divergence_engine.oscillators import INDICATORS  # noqa: E402
from divergence_engine.pivots import find_pivots  # noqa: E402
import trullas_lib as tl  # noqa: E402

CFG = EngineConfig(left=3, right=3, warmup=0, min_bars=3, max_bars=200, max_lookback_pivots=3)


def _bars(close, start="2024-01-01", volume=None) -> pd.DataFrame:
    close = np.asarray(close, dtype=float)
    idx = pd.bdate_range(start, periods=len(close))
    v = np.full(len(close), 1000.0) if volume is None else np.asarray(volume, dtype=float)
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": v}, index=idx)


def _path(points, n):
    """Serie lineal a trozos por los puntos {barra: valor}."""
    xs = sorted(points)
    return np.interp(np.arange(n), xs, [points[x] for x in xs])


def _keys(trs):
    return [(r["event_id"], r["status"], r["transition_bar"]) for r in trs]


def _run(close, osc, cfg=CFG, ind="osc"):
    bars = _bars(close)
    return bars, batch_transitions(bars, np.asarray(osc, float), ind, cfg, {"ticker": "T", "timeframe": "D"})


# ── Familias ──────────────────────────────────────────────────────────────

def test_four_families():
    n = 60
    lows_regular = _path({0: 20, 10: 10, 20: 15, 30: 9, 40: 14, 59: 14}, n)
    osc_regular = _path({0: 0, 10: -5, 20: 0, 30: -3, 40: 0, 59: 0}, n)
    _, tr = _run(lows_regular, osc_regular)
    fam = {(r["family"], r["status"]) for r in tr}
    assert ("regular_bullish", "confirmed") in fam and not any(f == "hidden_bullish" for f, _ in fam), fam

    _, tr = _run(_path({0: 20, 10: 10, 20: 15, 30: 11, 40: 14, 59: 14}, n),
                 _path({0: 0, 10: -5, 20: 0, 30: -6, 40: 0, 59: 0}, n))
    assert {r["family"] for r in tr} == {"hidden_bullish"}, tr

    _, tr = _run(_path({0: 10, 10: 20, 20: 15, 30: 21, 40: 16, 59: 16}, n),
                 _path({0: 0, 10: 5, 20: 0, 30: 3, 40: 0, 59: 0}, n))
    assert {r["family"] for r in tr} == {"regular_bearish"}, tr

    _, tr = _run(_path({0: 10, 10: 20, 20: 15, 30: 19, 40: 16, 59: 16}, n),
                 _path({0: 0, 10: 5, 20: 0, 30: 6, 40: 0, 59: 0}, n))
    assert {r["family"] for r in tr} == {"hidden_bearish"}, tr


def test_states_and_coordinates():
    n = 60
    bars, tr = _run(_path({0: 20, 10: 10, 20: 15, 30: 9, 40: 14, 59: 14}, n),
                    _path({0: 0, 10: -5, 20: 0, 30: -3, 40: 0, 59: 0}, n))
    d = bars.index
    # En la bajada lineal la barra 29 también es candidata (y la 30 la invalida): solo miramos el pivote 30.
    ev = [r for r in tr if r["family"] == "regular_bullish" and r["b_date"] == str(d[30].date())]
    assert [r["status"] for r in ev] == ["provisional", "confirmed"], ev
    sup = [(r["status"], r["reason"]) for r in tr if r["b_date"] == str(d[29].date())]
    assert sup == [("provisional", None), ("invalidated", "pivot_superseded")], sup
    assert ev[0]["transition_bar"] == str(d[30].date()) and ev[1]["transition_bar"] == str(d[33].date())
    assert ev[0]["a_date"] == str(d[10].date()) and ev[0]["b_date"] == str(d[30].date())
    assert ev[0]["a_price"] == 10 and ev[0]["b_price"] == 9 and ev[0]["a_osc"] == -5 and ev[0]["b_osc"] == -3
    assert ev[1]["first_operable_session"] == str(d[34].date())
    assert ev[0]["bars_between"] == 20 and ev[0]["osc_change"] == 2


def test_superseded_and_broken():
    n = 70
    # Mínimo b en 30 (9) roto por otro más bajo en 32 (8.5) antes de confirmarse.
    close = _path({0: 20, 10: 10, 20: 15, 30: 9, 31: 9.5, 32: 8.5, 45: 14, 69: 14}, n)
    osc = _path({0: 0, 10: -5, 20: 0, 30: -3, 31: -2, 32: -2.5, 45: 0, 69: 0}, n)
    bars, tr = _run(close, osc)
    by = {}
    for r in tr:
        by.setdefault(r["b_date"], []).append((r["status"], r["reason"]))
    d = bars.index
    assert by[str(d[30].date())] == [("provisional", None), ("invalidated", "pivot_superseded")], by
    assert by[str(d[32].date())][:2] == [("provisional", None), ("confirmed", None)], by

    # Confirmado y roto después.
    close = _path({0: 20, 10: 10, 20: 15, 30: 9, 40: 14, 50: 8, 69: 8}, n)
    osc = _path({0: 0, 10: -5, 20: 0, 30: -3, 40: 0, 50: -1, 69: -1}, n)
    bars, tr = _run(close, osc)
    ev = [(r["status"], r["reason"]) for r in tr if r["b_date"] == str(bars.index[30].date())]
    assert ev == [("provisional", None), ("confirmed", None), ("invalidated", "pivot_broken")], ev


# ── Pivotes ───────────────────────────────────────────────────────────────

def test_ties_and_consecutive():
    x = np.array([5, 4, 3, 2, 2, 3, 4, 5, 4, 3, 1.5, 3, 1.8, 4, 5, 6], float)
    first = [p.index for p in find_pivots(x, "low", 3, 3, "first") if p.status == "confirmed"]
    unique = [p.index for p in find_pivots(x, "low", 3, 3, "unique") if p.status == "confirmed"]
    assert first[0] == 3 and 3 not in unique and 4 not in unique, (first, unique)
    # 10 y 12 son dos mínimos casi seguidos; el 12 no es pivote porque el 10 está a su izquierda y es menor.
    assert 10 in first and 12 not in first
    # Extremos consecutivos sin máximo intermedio: dos mínimos fractales seguidos.
    y = np.array([9, 8, 7, 6, 7, 8, 9, 8, 7, 5, 7, 8, 9, 9], float)
    lows = [p.index for p in find_pivots(y, "low", 2, 2) if p.status == "confirmed"]
    assert lows == [3, 9], lows


def test_open_pivot_at_end():
    x = np.array([5, 4, 3, 2, 3], float)
    p = [q for q in find_pivots(x, "low", 3, 3) if q.index == 3][0]
    assert p.status == "open" and p.end_index == 4


# ── Velas ─────────────────────────────────────────────────────────────────

def test_resample_closed_bars_and_anchor():
    daily = _bars(np.arange(1, 31, dtype=float), start="2024-03-04")  # lunes
    wk = resample(daily, "W")
    last = daily.index[-1]
    assert last.weekday() == 4 and wk.index[-1] == last          # 30 días hábiles: termina en viernes
    wk2 = resample(daily.iloc[:-2], "W")                          # termina en miércoles: semana abierta fuera
    assert wk2.index[-1] < daily.index[-3] and len(wk2) == len(wk) - 1
    # 3D anclado: añadir sesiones no cambia los bloques ya cerrados.
    a = resample(daily.iloc[:20], "3D")
    b = resample(daily, "3D")
    common = a.index.intersection(b.index)
    assert len(common) == len(a) and (a.loc[common, "close"] == b.loc[common, "close"]).all()
    m = resample(daily, "M")
    assert all(i.month == 3 for i in m.index)                     # abril (abierto) fuera


def test_incomplete_series():
    close = _path({0: 20, 10: 10, 20: 15, 30: 9, 40: 14, 59: 14}, 60)
    close[[5, 25]] = np.nan
    bars = resample(_bars(close), "D")
    assert len(bars) == 58 and not bars["close"].isna().any()
    out = analyze(_bars(close), "T", timeframes=("D",), indicators=("rsi",), cfg=replace(CFG, warmup=15))
    assert isinstance(out, list)


# ── Propiedades sobre series reales de indicadores ────────────────────────

def _walk(n=320, seed=7):
    rng = np.random.default_rng(seed)
    return 50 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))


def test_batch_equals_incremental():
    cfg = replace(CFG, warmup=40, left=4, right=4)
    for ind in ("rsi", "macd_line", "obv"):
        for seed in (1, 2):
            close = _walk(240, seed)
            vol = np.random.default_rng(seed + 10).integers(500, 5000, len(close))
            bars = _bars(close, volume=vol)
            fn = lambda b, ind=ind: INDICATORS[ind](b)
            meta = {"ticker": "T", "timeframe": "D"}
            full = batch_transitions(bars, fn(bars), ind, cfg, meta)
            inc = incremental_transitions(bars, fn, ind, cfg, meta, start=cfg.warmup)
            assert _keys(full) == _keys(inc), (ind, seed, set(_keys(full)) ^ set(_keys(inc)))
            assert len(full) > 0, (ind, seed)


def test_prefix_invariance():
    cfg = replace(CFG, warmup=40)
    close = _walk(320, 3)
    bars = _bars(close)
    full = batch_transitions(bars, INDICATORS["rsi"](bars), "rsi", cfg, {"ticker": "T", "timeframe": "D"})
    for t in (120, 200, 260, 319):
        sub = bars.iloc[: t + 1]
        part = batch_transitions(sub, INDICATORS["rsi"](sub), "rsi", cfg, {"ticker": "T", "timeframe": "D"})
        cut = str(bars.index[t].date())
        assert _keys(part) == [k for k in _keys(full) if k[2] <= cut], t
        # El estado en t coincide con el último registro de cada evento hasta t.
        st = state_at(bars, INDICATORS["rsi"](bars), "rsi", cfg, {"ticker": "T", "timeframe": "D"}, t)
        last = {}
        for r in part:
            last[r["event_id"]] = r["status"]
        assert {e: r["status"] for e, r in st.items()} == last, t


def test_determinism_and_scale_invariance():
    close = _walk(400, 5)
    vol = np.random.default_rng(9).integers(100, 9000, len(close))
    d1 = analyze(_bars(close, volume=vol), "X", timeframes=("D", "W"), cfg=replace(CFG, warmup=40))
    d2 = analyze(_bars(close, volume=vol), "X", timeframes=("D", "W"), cfg=replace(CFG, warmup=40))
    assert json.dumps(d1, sort_keys=True) == json.dumps(d2, sort_keys=True) and d1
    # Un split ajustado (precio ×1/3, volumen ×3) no cambia ningún evento.
    d3 = analyze(_bars(close / 3, volume=vol * 3), "X", timeframes=("D", "W"), cfg=replace(CFG, warmup=40))
    assert [(r["event_id"], r["status"]) for r in d1] == [(r["event_id"], r["status"]) for r in d3]


def test_config_changes_ids():
    close = _walk(300, 4)
    a = analyze(_bars(close), "X", timeframes=("D",), indicators=("rsi",), cfg=replace(CFG, warmup=40))
    b = analyze(_bars(close), "X", timeframes=("D",), indicators=("rsi",),
                cfg=replace(CFG, warmup=40, max_bars=199))
    assert a and not ({r["event_id"] for r in a} & {r["event_id"] for r in b})


# ── Registro ──────────────────────────────────────────────────────────────

def test_registry_dedup_and_revision():
    cfg = replace(CFG, warmup=40)
    close = _walk(300, 6)
    bars = _bars(close)
    meta = {"ticker": "T", "timeframe": "D"}
    tr = batch_transitions(bars, INDICATORS["rsi"](bars), "rsi", cfg, meta)
    scope = {"ticker": "T", "timeframe": "D", "indicator": "rsi", "config_hash": cfg.config_hash()}
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "reg.jsonl"
        s1 = registry.sync(p, tr, scope, "2025-01-01")
        s2 = registry.sync(p, tr, scope, "2025-01-01")
        assert s1["added"] == len(tr) and s2 == {"added": 0, "retracted": 0, "late": 0}
        n_lines = len(registry.load(p))
        # Revisión de datos: se corrige un tramo del pasado y desaparecen eventos.
        rev = close.copy()
        rev[100:140] = rev[100]
        b2 = _bars(rev)
        tr2 = batch_transitions(b2, INDICATORS["rsi"](b2), "rsi", cfg, meta)
        s3 = registry.sync(p, tr2, scope, "2025-01-02")
        rows = registry.load(p)
        assert len(rows) == n_lines + s3["added"] + s3["retracted"] and s3["retracted"] > 0
        assert rows[:n_lines] == registry.load(p)[:n_lines]           # nada reescrito
        live = registry.replay(rows)
        assert {e: r["status"] for e, r in live.items()} == {r["event_id"]: r["status"] for r in
                                                           sorted(tr2, key=lambda r: r["transition_bar"])}


def test_registry_two_files_and_effective_date():
    cfg = replace(CFG, warmup=40)
    bars = _bars(_walk(300, 8))
    tr = batch_transitions(bars, INDICATORS["rsi"](bars), "rsi", cfg, {"ticker": "T", "timeframe": "D"})
    scope = {"ticker": "T", "timeframe": "D", "indicator": "rsi", "config_hash": cfg.config_hash()}
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "reg.jsonl"
        registry.sync(p, tr, scope, "2025-01-01")
        rows = registry.load(p)
        evs = registry.load(registry.events_path(p))
        assert len(evs) == len({r["event_id"] for r in tr}) and len({e["event_id"] for e in evs}) == len(evs)
        assert all("a_price" not in r and r["effective_date"] == r["transition_bar"] and r["backfill"] for r in rows)
        assert all("a_price" in e and "family" in e for e in evs)
        # `since` acota lo que se registra sin cambiar el cálculo.
        p2 = Path(tmp) / "reg2.jsonl"
        cut = sorted({r["transition_bar"] for r in tr})[len(tr) // 2]
        registry.sync(p2, tr, scope, "2025-01-01", since=cut)
        assert all(r["transition_bar"] >= cut for r in registry.load(p2))


def test_min_history_and_groups():
    from divergence_engine.oscillators import GROUP, MIN_HISTORY, compute
    from divergence_engine.detector import confluence
    bars = _bars(_walk(400, 9))
    for ind in ("rsi", "macd_line", "mfi", "obv", "koncorde_blue"):
        x = compute(ind, bars)
        assert np.isnan(x[: MIN_HISTORY[ind]]).all() and not np.isnan(x[MIN_HISTORY[ind] + 5:]).all(), ind
    # Historia insuficiente: todo N/D, sin error.
    assert np.isnan(compute("macd_line", bars.iloc[:100])).all()
    st = [{"ticker": "T", "timeframe": "D", "family": "regular_bullish", "b_date": "2025-01-10", "indicator": i,
           "status": "confirmed"} for i in ("rsi", "macd_line", "obv")]
    c = confluence(st, GROUP)[0]
    assert c["n_indicators"] == 3 and c["n_groups"] == 2 and c["groups"] == ["momentum", "volume"]


def test_first_operable_session_real_calendar():
    """Regresión del caso TSLA semanal: confirmada el viernes 4-sep-2026, Labor Day el lunes 7 → martes 8."""
    from divergence_engine.sessions import make_next_session
    assert make_next_session("TSLA")("2026-09-04") == ("2026-09-08", "calendar")
    assert make_next_session("TSLA")("2026-11-25") == ("2026-11-27", "calendar")      # Acción de Gracias
    assert make_next_session("SHOP.TO")("2026-09-04")[0] == "2026-09-08"               # Labour Day canadiense
    assert make_next_session("BHP.AX")("2026-01-23")[0] == "2026-01-27"                 # Australia Day (lunes 26)
    assert make_next_session("III.L")("2026-08-28")[0] == "2026-09-01"                  # Summer bank holiday (lunes 31)
    assert make_next_session("BTC-USD")("2026-09-04")[0] == "2026-09-05"                # cripto: todos los días
    nx, src = make_next_session("XXX.ZZ", ["2026-09-04", "2026-09-09"])("2026-09-04")    # sin calendario: los datos
    assert (nx, src) == ("2026-09-09", "data")
    # En el motor: la transición confirmada lleva la sesión y su fuente.
    n = 60
    close = _path({0: 20, 10: 10, 20: 15, 30: 9, 40: 14, 59: 14}, n)
    bars = _bars(close, start="2026-07-01")
    meta = {"ticker": "TSLA", "timeframe": "D", "next_session": make_next_session("TSLA")}
    tr = batch_transitions(bars, _path({0: 0, 10: -5, 20: 0, 30: -3, 40: 0, 59: 0}, n), "osc", CFG, meta)
    conf = [r for r in tr if r["status"] == "confirmed"]
    assert conf and all(r["first_operable_source"] == "calendar" for r in conf)
    for r in conf:
        import exchange_calendars as xc
        assert xc.get_calendar("XNYS").is_session(r["first_operable_session"]), r


def test_weekly_mas_no_lookahead_js():
    """Las medias semanales que se pintan en otras temporalidades solo usan semanas ya cerradas en la fecha de la vela."""
    import re
    import subprocess
    src = (ROOT / "shared" / "technical-explorer.jsx").read_text(encoding="utf-8")
    fn = re.search(r"function asofMap\([\s\S]*?\n}\n", src).group(0)
    js = fn + r"""
      const W = ['2026-09-04', '2026-09-11', '2026-09-18'];   // semanas cerradas (última sesión)
      const D = ['2026-09-03', '2026-09-04', '2026-09-08', '2026-09-10', '2026-09-11', '2026-09-14'];
      console.log(JSON.stringify(asofMap(D, W, [1, 2, 3])));"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True).stdout.strip()
    assert out == "[null,1,1,1,2,2]", out


# ── Regresión contra Trullás ─────────────────────────────────────────────

def test_regression_trullas():
    cache = ROOT / "research" / "trullas_divergence_backtest_v1" / "ohlcv_cache.json"
    if not cache.exists():
        print("  (sin caché OHLCV: regresión omitida)")
        return
    data = json.loads(cache.read_text(encoding="utf-8"))
    cfg = EngineConfig(left=tl.PIVOT_WINDOW, right=tl.PIVOT_WINDOW, tie_policy="unique",
                       families=("regular_bullish",), max_lookback_pivots=1, min_bars=1, max_bars=100000,
                       require_clean_price_line=False, min_price_change_pct=tl.MIN_SWING_PCT, warmup=0,
                       invalidate_on_break=False)
    total = mismatch = 0
    for tk, v in data.items():
        df = pd.DataFrame(v)
        bars = pd.DataFrame({k.lower(): df[k].astype(float).to_numpy() for k in
                             ("Open", "High", "Low", "Close", "Volume")}, index=pd.DatetimeIndex(df["Date"]))
        close = bars["close"].to_numpy()
        macd = tl.macd_full(bars["close"])[0].to_numpy()
        piv = tl.find_pivots_low(close)
        want = set()
        for a, b in zip(piv, piv[1:]):
            r = tl.evaluate_pivot_pair(close, macd, tl.rsi(bars["close"]).to_numpy(),
                                       bars["volume"].to_numpy(), a, b)
            if r.get("reason") is None and b + tl.PIVOT_WINDOW < len(close):
                want.add((str(bars.index[a].date()), str(bars.index[b].date())))
        got = {(r["a_date"], r["b_date"]) for r in
               batch_transitions(bars, macd, "macd_line", cfg, {"ticker": tk, "timeframe": "D"})
               if r["status"] == "confirmed"}
        total += len(want)
        mismatch += len(want ^ got)
    assert total > 100 and mismatch == 0, (total, mismatch)
    print(f"  regresión Trullás: {total} señales, 0 diferencias")


def main():
    tests = [(k, v) for k, v in globals().items() if k.startswith("test_") and callable(v)]
    fails = 0
    for name, fn in tests:
        try:
            fn()
            print(f"OK   {name}")
        except AssertionError as e:
            fails += 1
            print(f"FAIL {name}: {e}")
    print(f"{len(tests) - fails}/{len(tests)} OK")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
