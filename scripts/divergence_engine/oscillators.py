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

# Historia mínima, en barras de la temporalidad, a partir de la cual el valor ya no depende de dónde empieza la
# serie: un cambio de inicio de 300 barras (60 en semanal) deja la diferencia por debajo de 0,5 puntos (RSI, MFI,
# Koncorde) o del 1 % de la mediana de |línea MACD|. Percentil 99 medido sobre los 117 tickers del Portfolio Tracker
# en D y W (2026-11-29), redondeado al alza. Antes de esa barra, el oscilador vale NaN: N/D, sin eliminar el activo.
# OBV y RS no lo necesitan: solo se comparan diferencias o cocientes del mismo día.
MIN_HISTORY = {"rsi": 85, "mfi": 15, "macd_line": 120, "macd_hist": 110, "koncorde_blue": 130, "obv": 2, "rs": 1}

# Familias informativas, para separar la confluencia entre indicadores parecidos de la confluencia entre fuentes
# distintas.
GROUP = {"macd_line": "momentum", "macd_hist": "momentum", "rsi": "momentum",
         "obv": "volume", "mfi": "volume", "koncorde_blue": "volume", "rs": "relative"}


def compute(name: str, bars: pd.DataFrame, benchmark: pd.Series | None = None) -> np.ndarray:
    """Oscilador `name` con NaN en las barras anteriores a su historia mínima."""
    x = np.asarray(INDICATORS[name](bars, benchmark=benchmark), dtype=float).copy()
    x[: MIN_HISTORY.get(name, 0)] = np.nan
    return x
