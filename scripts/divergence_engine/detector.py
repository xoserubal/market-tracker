"""Detector de divergencias (modalidad V1: el oscilador se lee en las barras de los pivotes de precio).

Para cada pivote de precio b (candidato o confirmado) se compara con los `max_lookback_pivots` pivotes anteriores
del mismo tipo ya confirmados al cierre de b, a una distancia entre max(min_bars, right) y max_bars. Como el
emparejamiento solo usa datos hasta b, la lista de pares no cambia después.

Familias:
- regular alcista: precio con mínimo más bajo y oscilador con mínimo más alto;
- oculta alcista: precio con mínimo más alto y oscilador con mínimo más bajo;
- regular bajista: precio con máximo más alto y oscilador con máximo más bajo;
- oculta bajista: precio con máximo más bajo y oscilador con máximo más alto.

Estados de un evento:
- provisional: desde la barra b, mientras el pivote b no tiene las `right` barras;
- confirmado: cuando b se confirma;
- invalidado: si b se rompe antes de confirmarse ("pivot_superseded"), o si después un cierre rompe su precio
  ("pivot_broken", si `invalidate_on_break`).

Dos caminos que deben coincidir (`tests/test_divergence_engine.py`): `batch_transitions` (una pasada sobre toda la
serie) y `state_at` (solo datos hasta t, para reconstruir paso a paso). Es solo descriptivo: no genera
recomendaciones.
"""
from __future__ import annotations

import bisect
import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import ALGO_VERSION, BEARISH, BULLISH, EngineConfig
from .pivots import Pivot, find_pivots


@dataclass(frozen=True)
class Pair:
    family: str
    a: Pivot
    b: Pivot


def _price_arrays(bars: pd.DataFrame, cfg: EngineConfig):
    c = bars["close"].to_numpy(dtype=float)
    if cfg.price_source == "hl":
        return bars["low"].to_numpy(dtype=float), bars["high"].to_numpy(dtype=float)
    return c, c


def _families_for(kind: str, cfg: EngineConfig):
    pool = BULLISH if kind == "low" else BEARISH
    return [f for f in pool if f in cfg.families]


def _cmp(x: float, y: float, op: str, allow_equal: bool) -> bool:
    if op == "<":
        return x <= y if allow_equal else x < y
    return x >= y if allow_equal else x > y


def _family_holds(family: str, pa, pb, oa, ob, allow_equal) -> bool:
    if family == "regular_bullish":
        return _cmp(pb, pa, "<", allow_equal) and _cmp(ob, oa, ">", allow_equal)
    if family == "hidden_bullish":
        return _cmp(pb, pa, ">", allow_equal) and _cmp(ob, oa, "<", allow_equal)
    if family == "regular_bearish":
        return _cmp(pb, pa, ">", allow_equal) and _cmp(ob, oa, "<", allow_equal)
    if family == "hidden_bearish":
        return _cmp(pb, pa, "<", allow_equal) and _cmp(ob, oa, ">", allow_equal)
    raise ValueError(family)


def _clean_line(x: np.ndarray, a: int, b: int, kind: str) -> bool:
    if b - a < 2:
        return True
    k = np.arange(a + 1, b)
    line = x[a] + (x[b] - x[a]) * (k - a) / (b - a)
    seg = x[a + 1:b]
    return bool(np.all(seg > line)) if kind == "low" else bool(np.all(seg < line))


def find_pairs(pivots: list[Pivot], price: np.ndarray, osc: np.ndarray, cfg: EngineConfig) -> list[Pair]:
    kind = pivots[0].kind if pivots else None
    if kind is None:
        return []
    confirmed = [p for p in pivots if p.status == "confirmed" and p.index >= cfg.warmup
                 and not np.isnan(osc[p.index])]          # ordenados por índice
    conf_idx = [p.index for p in confirmed]
    min_d = max(cfg.min_bars, cfg.right)
    out = []
    for b in pivots:
        if b.index < cfg.warmup or np.isnan(osc[b.index]):
            continue
        lo = bisect.bisect_left(conf_idx, b.index - cfg.max_bars)
        hi = bisect.bisect_right(conf_idx, b.index - min_d)
        prev = []
        for a in reversed(confirmed[lo:hi]):            # del más cercano al más lejano
            if a.end_index <= b.index:
                prev.append(a)
                if len(prev) == cfg.max_lookback_pivots:
                    break
        for a in prev:
            pa, pb = price[a.index], price[b.index]
            if pa == 0 or abs(pb - pa) / abs(pa) * 100 < cfg.min_price_change_pct:
                continue
            if cfg.require_clean_price_line and not _clean_line(price, a.index, b.index, kind):
                continue
            for fam in _families_for(kind, cfg):
                if _family_holds(fam, pa, pb, osc[a.index], osc[b.index], cfg.allow_equal):
                    out.append(Pair(fam, a, b))
    return out


_HASHES: dict[int, tuple] = {}


def _cfg_hash(cfg: EngineConfig) -> str:
    """Huella de la configuración, memorizada por objeto (EngineConfig no es hashable por el campo `extra`)."""
    hit = _HASHES.get(id(cfg))
    if hit is None or hit[0] is not cfg:
        hit = _HASHES[id(cfg)] = (cfg, cfg.config_hash())
    return hit[1]


def _event_key(ticker, timeframe, indicator, family, a_date, b_date, chash) -> str:
    key = "|".join([ALGO_VERSION, chash, str(ticker), str(timeframe), indicator, family, a_date, b_date])
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def event_id(meta: dict, cfg: EngineConfig, indicator: str, pair: Pair, dates: pd.DatetimeIndex) -> str:
    return _event_key(meta.get("ticker"), meta.get("timeframe"), indicator, pair.family,
                      str(dates[pair.a.index].date()), str(dates[pair.b.index].date()), _cfg_hash(cfg))


def _break_index(price: np.ndarray, pair: Pair, start: int, stop: int) -> int | None:
    """Primera barra en (start, stop] que rompe el precio del pivote b."""
    ref = price[pair.b.index]
    seg = price[start + 1:stop + 1]
    hits = np.where(seg < ref)[0] if pair.b.kind == "low" else np.where(seg > ref)[0]
    return int(start + 1 + hits[0]) if len(hits) else None


def _status_timeline(pair: Pair, price: np.ndarray, cfg: EngineConfig, upto: int) -> list[tuple[int, str, str]]:
    """[(barra, estado, motivo)] del evento con datos hasta `upto` (los pivotes ya calculados hasta `upto`)."""
    b = pair.b
    tl = [(b.index, "provisional", "")]
    if b.status == "invalidated":
        tl.append((b.end_index, "invalidated", "pivot_superseded"))
    elif b.status == "confirmed":
        tl.append((b.end_index, "confirmed", ""))
        if cfg.invalidate_on_break:
            k = _break_index(price, pair, b.end_index, upto)
            if k is not None:
                tl.append((k, "invalidated", "pivot_broken"))
    return tl


def _intensity(pair: Pair, price: np.ndarray, osc: np.ndarray, cfg: EngineConfig) -> dict:
    a, b = pair.a.index, pair.b.index
    w = osc[max(0, b - cfg.intensity_window + 1): b + 1]
    w = w[~np.isnan(w)]
    sd = float(np.std(w)) if len(w) >= 20 else float("nan")
    oc = float(osc[b] - osc[a])
    return {
        "bars_between": int(b - a),
        "price_change_pct": float((price[b] / price[a] - 1) * 100) if price[a] else None,
        "osc_change": oc,
        "osc_change_z": (oc / sd) if sd and np.isfinite(sd) and sd > 0 else None,
    }


def _ctx(bars: pd.DataFrame) -> dict:
    """Fechas como texto, calculadas una vez por serie (indexar pandas en cada evento es lo más lento)."""
    ds = [str(x)[:10] for x in bars.index.values.astype("datetime64[D]")]
    fd = None
    if "first_date" in bars.columns:
        fd = [str(x)[:10] for x in pd.DatetimeIndex(bars["first_date"]).values.astype("datetime64[D]")]
    return {"d": ds, "fd": fd}


def _record(pair, bar, status, reason, *, bars, price, osc, indicator, cfg, meta, ctx=None) -> dict:
    ctx = ctx or _ctx(bars)
    d = ctx["d"]
    a, b = pair.a.index, pair.b.index
    chash = _cfg_hash(cfg)
    rec = {
        "event_id": _event_key(meta.get("ticker"), meta.get("timeframe"), indicator, pair.family, d[a], d[b], chash),
        "algo_version": ALGO_VERSION, "config_hash": chash,
        "source": meta.get("source"), "ticker": meta.get("ticker"), "timeframe": meta.get("timeframe"),
        "bar_scheme": meta.get("bar_scheme"),
        "indicator": indicator, "family": pair.family, "pivot_kind": pair.b.kind,
        "a_date": d[a], "a_price": float(price[a]), "a_osc": float(osc[a]),
        "b_date": d[b], "b_price": float(price[b]), "b_osc": float(osc[b]),
        "status": status, "reason": reason or None,
        "transition_bar": d[bar],
        **_intensity(pair, price, osc, cfg),
    }
    if ctx["fd"] is not None:
        rec["b_first_date"] = ctx["fd"][b]
    if status == "confirmed":
        # Primera sesión operable: calendario real de la bolsa del ticker (sessions.make_next_session, que se pasa
        # en meta["next_session"]). Sin él, siguiente día laborable marcado como aproximado.
        fn = meta.get("next_session")
        if fn is not None:
            nxt, src = fn(d[bar])
        else:
            nxt, src = str(np.busday_offset(np.datetime64(d[bar]), 1, roll="forward")), "approx"
        rec["first_operable_session"] = nxt
        rec["first_operable_source"] = src
    return rec


def _all_pairs(bars, osc, cfg, upto):
    lo, hi = _price_arrays(bars, cfg)
    pairs = []
    for kind, price in (("low", lo), ("high", hi)):
        if not _families_for(kind, cfg):
            continue
        piv = find_pivots(price, kind, cfg.left, cfg.right, cfg.tie_policy, upto=upto)
        pairs += [(p, price) for p in find_pairs(piv, price, osc, cfg)]
    return pairs


def batch_transitions(bars: pd.DataFrame, osc: np.ndarray, indicator: str, cfg: EngineConfig,
                      meta: dict) -> list[dict]:
    """Todas las transiciones de la serie completa, en el orden en que se habrían producido."""
    n = len(bars)
    out = []
    ctx = _ctx(bars)
    for pair, price in _all_pairs(bars, osc, cfg, n - 1):
        for bar, st, why in _status_timeline(pair, price, cfg, n - 1):
            out.append(_record(pair, bar, st, why, bars=bars, price=price, osc=osc, indicator=indicator,
                               cfg=cfg, meta=meta, ctx=ctx))
    return sorted(out, key=lambda r: (r["transition_bar"], r["event_id"], r["status"] != "provisional"))


def state_at(bars: pd.DataFrame, osc: np.ndarray, indicator: str, cfg: EngineConfig, meta: dict,
             t: int) -> dict[str, dict]:
    """Estado de cada evento usando solo las barras 0..t (y el oscilador hasta t)."""
    sub = bars.iloc[: t + 1]
    o = osc[: t + 1]
    out = {}
    ctx = _ctx(sub)
    for pair, price in _all_pairs(sub, o, cfg, t):
        bar, st, why = _status_timeline(pair, price[: t + 1], cfg, t)[-1]
        rec = _record(pair, bar, st, why, bars=sub, price=price, osc=o, indicator=indicator, cfg=cfg, meta=meta,
                      ctx=ctx)
        out[rec["event_id"]] = rec
    return out


def incremental_transitions(bars, osc_fn, indicator, cfg, meta, start: int = 0) -> list[dict]:
    """Reconstrucción barra a barra: en cada t recalcula el oscilador con datos hasta t (`osc_fn(bars[:t+1])`) y
    anota los cambios de estado. Es lenta; sirve para comprobar que `batch_transitions` no mira al futuro."""
    prev: dict[str, str] = {}
    out = []
    for t in range(start, len(bars)):
        sub = bars.iloc[: t + 1]
        cur = state_at(sub, osc_fn(sub), indicator, cfg, meta, t)
        for eid, rec in cur.items():
            if prev.get(eid) != rec["status"]:
                out.append(rec)
        prev = {e: r["status"] for e, r in cur.items()}
    return sorted(out, key=lambda r: (r["transition_bar"], r["event_id"], r["status"] != "provisional"))


def confluence(states: list[dict], groups: dict[str, str] | None = None) -> list[dict]:
    """Agrupa los eventos vivos del mismo ticker, vela, familia y pivote b en distintos indicadores (cada indicador
    puede emparejar b con un pivote anterior distinto). Es un recuento, no una probabilidad.
    `n_groups` cuenta familias informativas distintas (momentum, volumen, relativa); `n_indicators`, indicadores."""
    if groups is None:
        from .oscillators import GROUP as groups
    g: dict[tuple, dict] = {}
    for r in states:
        if r["status"] == "invalidated":
            continue
        k = (r["ticker"], r["timeframe"], r["family"], r["b_date"])
        e = g.setdefault(k, {"ticker": k[0], "timeframe": k[1], "family": k[2], "b_date": k[3],
                             "indicators": [], "statuses": {}})
        if r["indicator"] not in e["statuses"]:
            e["indicators"].append(r["indicator"])
        e["statuses"][r["indicator"]] = r["status"]
    for e in g.values():
        e["indicators"].sort()
        e["n_indicators"] = len(e["indicators"])
        e["groups"] = sorted({groups.get(i, i) for i in e["indicators"]})
        e["n_groups"] = len(e["groups"])
    return sorted(g.values(), key=lambda e: (-e["n_groups"], -e["n_indicators"], e["b_date"]))
