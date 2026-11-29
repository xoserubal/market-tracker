"""Adaptadores de series: cada uno devuelve un array alineado con las velas que recibe.

Reutilizan las implementaciones del proyecto, sin copiarlas. Todas son causales: el valor de la barra t solo usa
datos hasta t. Contraste de variantes en `research/indicator_parity_v1/README.md`. No se usa el RSI redondeado de
`/api/quote`: los empates por el redondeo cambian el 19 % de los pivotes.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import koncorde_calculator as _kc  # noqa: E402
import relative_flow_lib as _rfl  # noqa: E402
import trullas_lib as _tl  # noqa: E402


def macd_line(bars: pd.DataFrame, **_) -> np.ndarray:
    """Línea MACD 12/26 (ewm, la de Trullás). Equivale al MACD con semilla SMA de JS tras ~100 barras."""
    return _tl.macd_full(bars["close"].astype(float))[0].to_numpy()


def macd_hist(bars: pd.DataFrame, **_) -> np.ndarray:
    return _tl.macd_full(bars["close"].astype(float))[2].to_numpy()


def rsi(bars: pd.DataFrame, **_) -> np.ndarray:
    """RSI 14 de Wilder con semilla de media simple: el mismo algoritmo que `calcRSI` de JS, sin redondear."""
    return _rfl.wilder_rsi_expanding(bars["close"].astype(float).reset_index(drop=True)).to_numpy()


def obv(bars: pd.DataFrame, **_) -> np.ndarray:
    """OBV acumulado desde la primera barra: idéntico a `calcOBV` (JS) y a `backtest/src` (comprobado).
    Su nivel depende de dónde empiece la serie; las comparaciones entre dos pivotes, no."""
    c = bars["close"].astype(float)
    return (np.sign(c.diff()) * bars["volume"].astype(float)).fillna(0).cumsum().to_numpy()


def mfi(bars: pd.DataFrame, **_) -> np.ndarray:
    return _kc._mfi(*(bars[k].astype(float).to_numpy() for k in ("high", "low", "close", "volume")), 14)


def koncorde_blue(bars: pd.DataFrame, **_) -> np.ndarray:
    """Azul de Koncorde Plus calculado sobre estas velas. En 3D no coincide con `koncorde_data.json`, que ancla
    los bloques de otra forma (ver bars.py)."""
    a = [bars[k].astype(float).to_numpy() for k in ("open", "high", "low", "close", "volume")]
    return _kc._calc_koncorde_plus(*a)[0]


def rs_line(bars: pd.DataFrame, benchmark: pd.Series | None = None, **_) -> np.ndarray:
    """Logaritmo de cierre / cierre del índice de referencia en la misma fecha. Sin referencia, todo NaN
    (se muestra N/D; nunca se inventa una)."""
    if benchmark is None:
        return np.full(len(bars), np.nan)
    b = benchmark.reindex(bars.index)
    return np.log(bars["close"].astype(float) / b.astype(float)).to_numpy()


INDICATORS = {
    "macd_line": macd_line, "macd_hist": macd_hist, "rsi": rsi, "obv": obv, "mfi": mfi,
    "koncorde_blue": koncorde_blue, "rs": rs_line,
}
