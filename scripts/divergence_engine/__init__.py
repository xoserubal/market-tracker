"""Divergence Engine V1: pivotes, divergencias, registro. Solo descriptivo, no genera recomendaciones.

Piezas separadas, con interfaces pequeñas:
- `bars.resample`: velas D/3D/W/M cerradas;
- `pivots.find_pivots`: pivotes causales (también para soportes, resistencias y estructuras);
- `oscillators.INDICATORS`: adaptadores de series del proyecto;
- `detector`: divergencias y su ciclo de estados;
- `registry`: registro de transiciones que solo crece.
"""
from __future__ import annotations

import pandas as pd

from .bars import BAR_SCHEME, resample
from .config import ALGO_VERSION, EngineConfig
from .detector import batch_transitions, confluence
from .oscillators import compute

__all__ = ["ALGO_VERSION", "EngineConfig", "analyze"]


def analyze(daily: pd.DataFrame, ticker: str, *, timeframes=("D", "3D", "W"),
            indicators=("macd_line", "rsi", "obv"), cfg: EngineConfig | None = None,
            source: str = "yfinance", benchmark: pd.Series | None = None) -> list[dict]:
    """Transiciones de todas las combinaciones temporalidad × indicador para un ticker."""
    cfg = cfg or EngineConfig()
    out = []
    for tf in timeframes:
        bars = resample(daily, tf)
        if len(bars) < cfg.left + cfg.right + 1:
            continue
        bench = None
        if benchmark is not None:
            bench = resample(pd.DataFrame({"open": benchmark, "high": benchmark, "low": benchmark,
                                           "close": benchmark, "volume": 0.0}), tf)["close"]
        for ind in indicators:
            osc = compute(ind, bars, benchmark=bench)
            meta = {"ticker": ticker, "timeframe": tf, "source": source, "bar_scheme": BAR_SCHEME[tf]}
            out += batch_transitions(bars, osc, ind, cfg, meta)
    return out
