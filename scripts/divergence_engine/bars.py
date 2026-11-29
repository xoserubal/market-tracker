"""Velas D, 3D, W y M a partir de velas diarias ya cerradas.

Contrato de entrada: DataFrame con índice de fechas (sesiones) y columnas open/high/low/close/volume, precios
**ajustados** por splits y dividendos y **sin la vela del día en curso** si la sesión no ha terminado.

- **3D:** bloques de 3 días hábiles anclados a una fecha fija (2000-01-03). Así un dato nuevo nunca cambia los
  bloques anteriores. Es a propósito distinto de `koncorde_calculator._resample_3d`, que ancla el último bloque
  en la última sesión y por eso redibuja todo su 3D cada día. Un festivo deja un bloque de 2 sesiones.
- **W:** semana de lunes a viernes. **M:** mes natural.
- **Vela abierta:** la última vela agregada se descarta si el siguiente día hábil (sin contar festivos) cae en
  la misma vela. Una semana que acaba en jueves por festivo se publica cuando llega la semana siguiente.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

EPOCH_3D = np.datetime64("2000-01-03")
TIMEFRAMES = ("D", "3D", "W", "M")
# Identificador de cada esquema de velas, guardado en cada evento. "3D-fixed" no es el 3D de Koncorde
# ("3D-trailing" en koncorde_calculator: el último bloque son las 3 últimas sesiones y todos se desplazan cada día).
BAR_SCHEME = {"D": "D", "3D": "3D-fixed@2000-01-03", "W": "W-mon-fri", "M": "M-calendar"}


def _keys(dates: np.ndarray, tf: str) -> np.ndarray:
    d = dates.astype("datetime64[D]")
    if tf == "3D":
        return np.busday_count(EPOCH_3D, d) // 3
    if tf == "W":
        return (d - ((d.astype("datetime64[D]").view("int64") - 4) % 7)).view("int64")  # lunes de esa semana
    if tf == "M":
        return d.astype("datetime64[M]").view("int64")
    raise ValueError(tf)


def resample(daily: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Velas cerradas de la temporalidad `tf`. Índice = última sesión de cada vela; columna first_date."""
    df = daily.dropna(subset=["close"]).sort_index()
    if tf == "D":
        out = df[["open", "high", "low", "close", "volume"]].copy()
        out["first_date"] = out.index
        return out
    if df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume", "first_date"])
    dates = df.index.values
    keys = _keys(dates, tf)
    g = df.assign(_k=keys, _d=df.index).groupby("_k", sort=True)
    out = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
        "close": g["close"].last(), "volume": g["volume"].sum(),
        "first_date": g["_d"].first(), "last_date": g["_d"].last(),
    })
    last_day = np.datetime64(pd.Timestamp(dates[-1]).date())
    nxt = np.busday_offset(last_day, 1, roll="forward")
    if _keys(np.array([nxt]), tf)[0] == keys[-1]:
        out = out.iloc[:-1]
    out.index = pd.DatetimeIndex(out.pop("last_date"))
    return out
