"""Recuento de episodios de pánico por estado del crédito, SIN resultados.

Preregistro: wiki/PREREGISTRO_PANICO_CREDITO_SANO_V1.md (borrador).
Solo usa información hasta cada fecha t (volatilidad pasada y crédito publicado).
NO calcula ningún retorno ni caída posterior: eso queda para run.py, tras la firma.

    py -3 research/panic_credit_v1/counts.py        # descarga a _work/ y escribe counts.json
"""
import json, os, sys
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "_work")
os.makedirs(WORK, exist_ok=True)

W = 1260            # 5 años de sesiones para los percentiles
Q_PANIC = 0.90      # RV10 en o por encima de su percentil 90
GAP = 21            # sesiones sin condición para abrir un episodio nuevo
L_SANO = 0.80       # crédito sano: nivel por debajo de su percentil 80
LAG_TD = 5          # dato mensual usable desde la 5.ª sesión del mes siguiente
TIERS = [("B_1934_1985", None, "1985-12-31"),
         ("A_1986_2009", "1986-01-01", "2009-12-31"),
         ("A_2010_2026", "2010-01-01", "2026-08-31")]


def fred(series):
    p = os.path.join(WORK, f"{series}.csv")
    if not os.path.exists(p):
        import urllib.request
        urllib.request.urlretrieve(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}", p)
    s = pd.read_csv(p, index_col=0, parse_dates=True).iloc[:, 0]
    return pd.to_numeric(s, errors="coerce").dropna()


def gspc_close():
    p = os.path.join(WORK, "gspc.csv")
    if not os.path.exists(p):
        import yfinance as yf
        d = yf.download("^GSPC", start="1927-01-01", auto_adjust=False, progress=False)
        d["Close"].to_csv(p)
    s = pd.read_csv(p, index_col=0, parse_dates=True).iloc[:, 0]
    return pd.to_numeric(s, errors="coerce").dropna()


def trailing_pct(s):
    """Fracción de las W-1 sesiones anteriores por debajo del valor de hoy (sin incluir hoy)."""
    return s.rolling(W, min_periods=W).apply(lambda x: (x[:-1] < x[-1]).mean(), raw=True)


def monthly_credit_daily(idx):
    """Baa − Aaa mensual; el mes m se usa desde la sesión LAG_TD del mes m+1."""
    sp = (fred("BAA") - fred("AAA")).dropna()
    out = pd.Series(np.nan, index=idx)
    for m, v in sp.items():
        nxt = m + pd.offsets.MonthBegin(1)
        days = idx[(idx >= nxt) & (idx < nxt + pd.offsets.MonthBegin(1))]
        if len(days) >= LAG_TD:
            out.loc[days[LAG_TD - 1]] = v
    return out.ffill()


def episodes(mask):
    on, last, ids, cur = [], None, pd.Series(np.nan, index=mask.index), -1
    for i, (t, c) in enumerate(mask.items()):
        if c:
            if last is None or i - last > GAP:
                cur += 1
                on.append(t)
            last = i
        if last is not None and i - last <= GAP:
            ids.iloc[i] = cur
    return on, ids


def main():
    c = gspc_close()
    rv = np.log(c).diff().rolling(10).std() * np.sqrt(252)
    df = pd.DataFrame({"rvp": trailing_pct(rv)})
    df["lvl"] = trailing_pct(monthly_credit_daily(c.index))
    df = df.dropna()
    panic = df["rvp"] >= Q_PANIC
    onsets, ep = episodes(panic)
    df["ep"] = ep
    pdays = df[panic]
    out = {"sample": [str(df.index[0].date()), str(df.index[-1].date())], "tiers": {}}
    for name, s, e in TIERS:
        d = pdays.loc[s:e]
        on = [t for t in onsets if (s is None or t >= pd.Timestamp(s)) and t <= pd.Timestamp(e)]
        per_ep = d.groupby("ep")["lvl"].agg(lambda x: ((x < L_SANO).any(), (x >= L_SANO).any()))
        out["tiers"][name] = {
            "episodios": len(on),
            "dias_panico": int(len(d)),
            "dias_credito_sano": int((d["lvl"] < L_SANO).sum()),
            "dias_credito_no_sano": int((d["lvl"] >= L_SANO).sum()),
            "episodios_con_dias_sanos": int(sum(a for a, _ in per_ep)),
            "episodios_con_dias_no_sanos": int(sum(b for _, b in per_ep)),
        }
    with open(os.path.join(HERE, "counts.json"), "w") as f:
        json.dump(out, f, indent=1)
    json.dump(out, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
