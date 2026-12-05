"""Pruebas sin red de delisting_watch.py (2026-12-05). Uso: python scripts/test_delisting_watch.py"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import delisting_watch as W  # noqa: E402

FAILS = []


def check(name, ok):
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        FAILS.append(name)


def series(n, end="2026-12-04", flat=False, start_price=100.0):
    idx = pd.bdate_range(end=end, periods=n)
    close = [start_price] * n if flat else [start_price + (i % 7) for i in range(n)]
    return pd.DataFrame({"Close": close, "Volume": [1e6] * n}, index=idx)


data = {"AAPL": series(42), "MSFT": series(42), "KO": series(42), "JNJ": series(42),
        "GONE": series(1),                       # historial borrado
        "OLD": series(40, end="2026-11-27"),      # 5 días hábiles por detrás
        "DEAL": series(42, flat=True),            # precio clavado
        "NONE": pd.DataFrame(columns=["Close", "Volume"]),
        "SAN.MC": series(42), "BBVA.MC": series(42),  # bolsa con 2 tickers: se compara con todos
        "GC=F": series(42, flat=True)}            # futuros: nunca 'pinned'
r = W.classify(data)
check("normal = ok", r["AAPL"]["status"] == "ok")
check("historial borrado = sparse", r["GONE"]["status"] == "sparse")
check("sin datos = no_data", r["NONE"]["status"] == "no_data")
check("5 días hábiles por detrás = stale", r["OLD"]["status"] == "stale")
check("precio clavado = pinned", r["DEAL"]["status"] == "pinned")
check("futuro plano no es pinned", r["GC=F"]["status"] == "ok")
check("bolsa pequeña se compara con todos", r["SAN.MC"]["status"] == "ok")

src = {"GONE": ["portfolio"], "DEAL": ["universe"]}
msg, st = W.build_messages(r, src, {})
check("avisa la baja y el precio clavado", "GONE" in msg and "DEAL" in msg and "AAPL" not in msg)
msg2, st2 = W.build_messages(r, src, st)
check("mismo estado al día siguiente: no repite", msg2 == "" and st2.keys() == st.keys())
r2 = dict(r)
r2["DEAL"] = {**r["DEAL"], "status": "ok"}
msg3, st3 = W.build_messages(r2, src, st)
check("vuelve a cotizar: aviso de recuperación", "Vuelven a cotizar" in msg3 and "DEAL" not in st3)
r3 = dict(r)
r3["DEAL"] = {**r["DEAL"], "status": "sparse", "sessions": 1}
msg4, _ = W.build_messages(r3, src, st)
check("de clavado a baja: vuelve a avisar", "DEAL" in msg4 and "dejado de cotizar" in msg4)

print(f"\n{11 - len(FAILS)}/11 passed")
sys.exit(1 if FAILS else 0)
