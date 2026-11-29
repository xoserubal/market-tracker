"""Primera sesión operable tras una confirmación, con el calendario real de la bolsa de cada ticker.

Orden de fuentes (el campo `first_operable_source` dice cuál se usó):
1. `calendar`: calendario de `exchange_calendars` de la bolsa del ticker (por su sufijo de Yahoo). Incluye festivos
   (p. ej. Labor Day: tras el viernes 4-sep-2026 la siguiente sesión de NYSE es el martes 8-sep);
2. `data`: si no hay calendario para esa bolsa, la siguiente vela diaria del propio ticker, si ya existe;
3. `approx`: siguiente día laborable (lunes-viernes, sin festivos). Se marca para no darlo por bueno.

Las criptomonedas (`-USD`) cotizan todos los días: la siguiente sesión es el día natural siguiente.
"""
from __future__ import annotations

import bisect
from functools import lru_cache

import numpy as np
import pandas as pd

# Sufijo de Yahoo → calendario de exchange_calendars. Sin sufijo: EE.UU. (NYSE; Nasdaq comparte festivos).
SUFFIX_CALENDAR = {
    "": "XNYS", ".TO": "XTSE", ".V": "XTSX", ".CN": "XTSE", ".NE": "XTSE", ".AX": "XASX", ".XA": "XASX",
    ".L": "XLON", ".DE": "XETR", ".F": "XETR", ".HM": "XETR", ".AS": "XAMS", ".MI": "XMIL", ".ST": "XSTO",
    ".PA": "XPAR", ".MC": "XMAD", ".HK": "XHKG", ".NZ": "XNZE", ".BA": "XBUE", ".SW": "XSWX", ".CO": "XCSE",
    ".HE": "XHEL", ".OL": "XOSL", ".VI": "XWBO", ".BR": "XBRU", ".LS": "XLIS", ".IR": "XDUB", ".T": "XTKS",
    ".MX": "XMEX",
}
# Bolsas alemanas regionales (.F Fráncfort, .HM Hamburgo) se aproximan con Xetra: mismos festivos nacionales.
APPROX_CALENDARS = {".F", ".HM", ".CN", ".NE", ".XA"}


def _suffix(ticker: str) -> str:
    if ticker.endswith("-USD"):
        return "-USD"
    if ticker.startswith("^") or ticker.endswith("=F") or "=" in ticker:
        return "^"
    i = ticker.rfind(".")
    return ticker[i:].upper() if i > 0 else ""


def calendar_name(ticker: str) -> str | None:
    s = _suffix(ticker)
    if s == "^":
        return "XNYS"   # índices y futuros de EE.UU. en el universo: aproximación con NYSE
    return SUFFIX_CALENDAR.get(s)


@lru_cache(maxsize=None)
def _calendar(name: str):
    try:
        import exchange_calendars as xc
        return xc.get_calendar(name, start="2000-01-01")
    except Exception:
        return None


@lru_cache(maxsize=200_000)
def _cal_next(name: str, day: str) -> str | None:
    cal = _calendar(name)
    if cal is None:
        return None
    try:
        ts = pd.Timestamp(day)
        if ts < cal.first_session or ts >= cal.last_session:
            return None
        if cal.is_session(ts):
            return str(cal.next_session(ts).date())
        return str(cal.date_to_session(ts, direction="next").date())
    except Exception:
        return None


def make_next_session(ticker: str, daily_dates: list[str] | None = None):
    """Función fecha → (siguiente sesión, fuente) para un ticker."""
    s = _suffix(ticker)
    name = calendar_name(ticker)
    dates = sorted(daily_dates or [])

    def nxt(day: str) -> tuple[str, str]:
        if s == "-USD":
            return str((pd.Timestamp(day) + pd.Timedelta(days=1)).date()), "calendar"
        if name:
            r = _cal_next(name, day)
            if r:
                return r, "calendar_approx" if s in APPROX_CALENDARS or s == "^" else "calendar"
        i = bisect.bisect_right(dates, day)
        if i < len(dates):
            return dates[i], "data"
        return str(np.busday_offset(np.datetime64(day), 1, roll="forward")), "approx"
    return nxt
