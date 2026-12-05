"""Aviso de valores que dejan de cotizar (2026-12-05).

Motivo: VAL (Valaris) dejó de cotizar el 1-dic y siguió en portfolio.json y en el universo del motor hasta que lo
detectó por casualidad el piloto E3. Este paso del pipeline revisa cada día los tickers de portfolio.json y
docs/data/universe.json con Yahoo y avisa por Telegram de los que han dejado de cotizar.

Cómo lo detecta. Cuando un valor se da de baja, Yahoo borra casi todo su historial y deja 1-2 filas, a veces con una
fecha reciente (AES aparecía con «4-dic» tras dejar de cotizar el 1-dic), así que la última fecha sola no basta.
Se compara cada ticker con los de su misma bolsa (sufijo de Yahoo; sin sufijo = EE. UU.):
- `no_data`: Yahoo no devuelve nada en los últimos 2 meses;
- `sparse`: tiene menos de la mitad de sesiones que la mediana de su bolsa (historial borrado);
- `stale`: su última sesión es 3 o más días hábiles anterior a la última de su bolsa.
Aparte, como precursor y sin que sea una baja: `pinned` = las últimas 10 sesiones dentro de un 0,5 % (precio clavado,
lo típico de una opa en efectivo pendiente; AES y TECH estuvieron así antes de su baja).

Avisa una vez por ticker y estado (estado en docs/data/delisting_watch_state.json), y una vez cuando vuelve a cotizar.
No quita nada de ningún fichero: retirar un ticker es una decisión manual.

Uso: python scripts/delisting_watch.py [--dry-run] [--tickers A,B]
"""
import argparse
import json
import statistics
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"
OUT = DATA / "delisting_watch.json"
STATE = DATA / "delisting_watch_state.json"

PERIOD = "2mo"
STALE_BDAYS = 3          # días hábiles por detrás de la última sesión de su bolsa
SPARSE_FRACTION = 0.5    # menos de la mitad de sesiones que la mediana de su bolsa
PIN_SESSIONS = 10
PIN_RANGE_PCT = 0.5
MIN_GROUP = 3            # con menos tickers en su bolsa se compara con todos
LABELS = {"no_data": "sin datos en Yahoo", "sparse": "historial borrado (pocas sesiones)",
          "stale": "sin cotizar desde hace días", "pinned": "precio clavado (posible opa en efectivo)"}
DELISTED = ("no_data", "sparse", "stale")


def _walk_tickers(obj, found: set):
    if isinstance(obj, dict):
        if isinstance(obj.get("ticker"), str):
            found.add(obj["ticker"].strip())
        for v in obj.values():
            _walk_tickers(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _walk_tickers(v, found)


def load_tickers() -> dict:
    """{ticker: [orígenes]} de portfolio.json y docs/data/universe.json."""
    src = {}
    for name, path in (("portfolio", ROOT / "portfolio.json"), ("universe", DATA / "universe.json")):
        found = set()
        _walk_tickers(json.loads(path.read_text(encoding="utf-8")), found)
        for t in found:
            if t:
                src.setdefault(t, []).append(name)
    return src


def market_of(t: str) -> str:
    if t.startswith("^"):
        return "index"
    if t.endswith("=F") or t.endswith("=X"):
        return "futures_fx"
    if t.endswith("-USD"):
        return "crypto"
    return t.rsplit(".", 1)[1] if "." in t else "US"


def fetch(tickers: list) -> dict:
    """{ticker: DataFrame(close, volume)} con las sesiones con cierre válido."""
    import yfinance as yf
    out = {}
    for i in range(0, len(tickers), 100):
        chunk = tickers[i:i + 100]
        df = yf.download(chunk, period=PERIOD, auto_adjust=False, progress=False, group_by="ticker", threads=True)
        for t in chunk:
            try:
                sub = df[t] if len(chunk) > 1 else df
                s = sub[["Close", "Volume"]].dropna(subset=["Close"])
            except Exception:  # noqa: BLE001
                s = pd.DataFrame(columns=["Close", "Volume"])
            out[t] = s
    return out


def bdays_between(a: date, b: date) -> int:
    return int(np.busday_count(a, b))


def classify(data: dict) -> dict:
    """{ticker: {status, sessions, last, group_last, group_median, range10_pct}}."""
    groups = {}
    for t, s in data.items():
        groups.setdefault(market_of(t), []).append(t)
    all_counts = [len(s) for s in data.values() if len(s)]
    all_last = [s.index[-1].date() for s in data.values() if len(s)]
    res = {}
    for t, s in data.items():
        g = groups[market_of(t)]
        peers = [data[p] for p in g if len(data[p])]
        if len(peers) >= MIN_GROUP:
            med = statistics.median(len(p) for p in peers)
            glast = max(p.index[-1].date() for p in peers)
        else:
            med = statistics.median(all_counts) if all_counts else 0
            glast = max(all_last) if all_last else None
        r = {"market": market_of(t), "sessions": len(s), "group_median": med,
             "group_last": glast.isoformat() if glast else None, "last": None, "range10_pct": None}
        if not len(s):
            r["status"] = "no_data"
            res[t] = r
            continue
        last = s.index[-1].date()
        r["last"] = last.isoformat()
        tail = s["Close"].tail(PIN_SESSIONS)
        if len(tail) == PIN_SESSIONS and tail.mean() > 0:
            r["range10_pct"] = round(float((tail.max() - tail.min()) / tail.mean() * 100), 3)
        if med and len(s) < SPARSE_FRACTION * med:
            r["status"] = "sparse"
        elif glast and bdays_between(last, glast) >= STALE_BDAYS:
            r["status"] = "stale"
        elif r["range10_pct"] is not None and r["range10_pct"] < PIN_RANGE_PCT and r["market"] not in (
                "index", "futures_fx", "crypto"):
            r["status"] = "pinned"
        else:
            r["status"] = "ok"
        res[t] = r
    return res


def _src(src: dict, t: str) -> str:
    return f" ({', '.join(src[t])})" if src.get(t) else ""


def build_messages(res: dict, src: dict, state: dict) -> tuple:
    """(mensajes, estado nuevo). Avisa al cambiar de estado; 'ok' tras un aviso = vuelve a cotizar."""
    new_state, alerts, recovered = {}, [], []
    for t, r in sorted(res.items()):
        prev = state.get(t, {}).get("status", "ok")
        st = r["status"]
        if st != "ok":
            since = state.get(t, {}).get("since") if prev == st else date.today().isoformat()
            new_state[t] = {"status": st, "since": since}
            if st != prev:
                alerts.append((t, r))
        elif prev != "ok":
            recovered.append(t)
    lines = []
    dl = [(t, r) for t, r in alerts if r["status"] in DELISTED]
    pin = [(t, r) for t, r in alerts if r["status"] == "pinned"]
    if dl:
        lines.append("⚠️ <b>Valores que parecen haber dejado de cotizar</b>")
        for t, r in dl:
            lines.append(f"• <b>{t}</b>{_src(src, t)}: {LABELS[r['status']]} — "
                         f"{r['sessions']} sesiones en 2 meses (su bolsa ~{int(r['group_median'])}), "
                         f"última {r['last'] or '—'}")
        lines.append("Revisa si hay que quitarlos de portfolio.json / universe.json / individual_stocks.yaml.")
    if pin:
        if lines:
            lines.append("")
        lines.append("📌 <b>Precio clavado (posible opa en efectivo pendiente)</b>")
        for t, r in pin:
            lines.append(f"• <b>{t}</b>{_src(src, t)}: últimas {PIN_SESSIONS} sesiones dentro de "
                         f"un {r['range10_pct']} %")
    if recovered:
        if lines:
            lines.append("")
        lines.append("✅ Vuelven a cotizar con normalidad: " + ", ".join(recovered))
    return ("\n".join(lines) if lines else ""), new_state


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="no envía Telegram ni guarda el estado")
    ap.add_argument("--tickers", help="lista separada por comas en vez del universo completo")
    a = ap.parse_args()
    src = load_tickers()
    tickers = sorted(a.tickers.split(",")) if a.tickers else sorted(src)
    data = fetch(tickers)
    res = classify(data)
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if a.tickers:  # una prueba parcial no debe dar por recuperados los demás
        state = {t: v for t, v in state.items() if t in res}
    msg, new_state = build_messages(res, src, state)
    counts = {}
    for r in res.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(f"{len(res)} tickers: {counts}")
    for t, r in sorted(res.items()):
        if r["status"] != "ok":
            print(f"  {t:12s} {r['status']:8s} sesiones {r['sessions']} (bolsa ~{r['group_median']}) "
                  f"última {r['last']} rango10 {r['range10_pct']}")
    if msg:
        print("\n" + msg)
    if a.dry_run:
        return 0
    OUT.write_text(json.dumps({"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               "counts": counts,
                               "flagged": {t: {**r, "sources": src.get(t, [])} for t, r in sorted(res.items())
                                           if r["status"] != "ok"}},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    if msg:
        import os
        token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        if not token or not chat:
            print("ERROR: hay avisos pero faltan TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID")
            return 1
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from notify_telegram import send_telegram
        if not send_telegram(token, chat, msg):
            print("ERROR: Telegram no aceptó el aviso; no se guarda el estado para reintentarlo")
            return 1
    if a.tickers:
        full = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
        full = {t: v for t, v in full.items() if t not in res}
        new_state = {**full, **new_state}
    STATE.write_text(json.dumps(new_state, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
