"""Pruebas de integración del Divergence Engine: generador → índice/detalle → filtros JS del Screener → rutas HTTP.

  py -3 scripts/test_divergence_integration.py            # usa el caché OHLCV de research/ (sin red)
  py -3 scripts/test_divergence_integration.py --http     # además arranca server.js en un puerto libre

No toca private/divergence: escribe en un directorio temporal (DIVERGENCE_DIR).
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
CACHE = ROOT / "research" / "trullas_divergence_backtest_v1" / "ohlcv_cache.json"
TICKERS = ["NVDA", "JD", "FDR.AX", "GGAL"]
fails = 0


def check(name, ok, info=""):
    global fails
    print(("OK   " if ok else "FAIL ") + name + ("" if ok else f": {info}"))
    fails += 0 if ok else 1


def _daily(v):
    df = pd.DataFrame(v)
    return pd.DataFrame({k.lower(): df[k].astype(float).to_numpy() for k in ("Open", "High", "Low", "Close", "Volume")},
                        index=pd.DatetimeIndex(df["Date"]))


def main():
    if not CACHE.exists():
        print("Sin caché OHLCV (research/trullas_divergence_backtest_v1/ohlcv_cache.json): nada que probar.")
        return
    data = json.loads(CACHE.read_text(encoding="utf-8"))
    tmp = Path(tempfile.mkdtemp(prefix="div_int_"))
    os.environ["DIVERGENCE_DIR"] = str(tmp)
    import importlib
    import divergence_scan as S
    importlib.reload(S)
    from divergence_engine import EngineConfig
    cfg = EngineConfig()
    prices = {t: _daily(data[t]) for t in TICKERS + ["SPY"] if t in data}
    pd.to_pickle(prices, tmp / "_prices.pkl")
    t0 = time.time()
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "divergence_scan.py"), "--no-fetch",
                        "--tickers", ",".join(TICKERS)], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    check("el generador termina sin error", r.returncode == 0, r.stderr[-800:])
    elapsed = time.time() - t0
    idx = json.loads((tmp / "index.json").read_text(encoding="utf-8"))
    check("índice con los 4 tickers", set(idx["tickers"]) == set(TICKERS), list(idx["tickers"]))
    # Índice ↔ detalle: cada evento del índice existe en el detalle, con el mismo estado.
    bad = []
    for tk, s in idx["tickers"].items():
        det = json.loads((tmp / "detail" / f"{tk}.json").read_text(encoding="utf-8"))
        ids = {e["event_id"]: e for tfd in det["timeframes"].values() for e in tfd["events"]}
        for e in s["ev"]:
            d = ids.get(e["id"])
            if d is None or d["status"] != e["st"]:
                bad.append((tk, e["id"]))
        sup = [e for tfd in det["timeframes"].values() for e in tfd["events"] if e["reason"] == "pivot_superseded"]
        if sup:
            bad.append((tk, "superseded en detalle"))
        for e in s["ev"]:
            if e["st"] == "confirmed" and not (e["vig"] and e["age_bars"] <= idx["active_bars"]):
                bad.append((tk, "confirmada no vigente en el índice", e["id"]))
            if e["st"] == "invalidated" and e.get("why") != "pivot_broken":
                bad.append((tk, "invalidada no por ruptura", e["id"]))
    check("índice coherente con el detalle (estado, vigencia, sin provisionales superadas)", not bad, bad[:5])
    # Velas abiertas: ninguna vela agregada termina después de la última diaria.
    last = {tk: s["last"] for tk, s in idx["tickers"].items()}
    late = [(tk, tf) for tk in TICKERS for tf, tfd in json.loads((tmp / "detail" / f"{tk}.json").read_text(
        encoding="utf-8"))["timeframes"].items() if tfd["t"] and tfd["t"][-1] > last[tk]]
    check("ninguna vela agregada posterior a la última sesión", not late, late)
    # N/D: FDR.AX (Australia) no tiene RS frente a SPY.
    cov = idx["tickers"]["FDR.AX"]["cov"]
    check("RS N/D fuera de EE.UU. sin excluir el activo", all("rs" in c["nd"] for c in cov.values())
          and len(idx["tickers"]["FDR.AX"]["ev"]) > 0, cov)
    # Primera sesión operable: sesión real de la bolsa (calendario), nunca un festivo.
    import exchange_calendars as xc
    cals = {"NVDA": "XNYS", "JD": "XNYS", "GGAL": "XNYS", "FDR.AX": "XASX"}
    bad_ops = []
    for tk, cal in cals.items():
        det = json.loads((tmp / "detail" / f"{tk}.json").read_text(encoding="utf-8"))
        c = xc.get_calendar(cal)
        for tfd in det["timeframes"].values():
            for e in tfd["events"]:
                op = e.get("first_operable_session")
                if op and (e.get("first_operable_source") != "calendar" or not c.is_session(op) or op <= e["confirmed_date"]):
                    bad_ops.append((tk, e["confirmed_date"], op, e.get("first_operable_source")))
    check("primera sesión operable = siguiente sesión real de la bolsa", not bad_ops, bad_ops[:5])
    check("referencia de RS explícita en cada ticker", all(s.get("rs_ref") and "policy" in s["rs_ref"] for s in idx["tickers"].values())
          and idx["tickers"]["FDR.AX"]["rs_ref"]["benchmark"] is None and idx["tickers"]["NVDA"]["rs_ref"]["benchmark"] == "SPY")
    # Registro: dos ficheros, segunda pasada sin duplicados.
    n1 = sum(1 for _ in (tmp / "registry.jsonl").open(encoding="utf-8"))
    subprocess.run([sys.executable, str(ROOT / "scripts" / "divergence_scan.py"), "--no-fetch",
                    "--tickers", ",".join(TICKERS)], capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    n2 = sum(1 for _ in (tmp / "registry.jsonl").open(encoding="utf-8"))
    check("segunda pasada no duplica el registro", n1 == n2 and n1 > 0, (n1, n2))
    check("registro de atributos por evento", (tmp / "registry_events.jsonl").exists())
    # Filtros JS del Screener sobre el índice real.
    js = r"""
      const L = require(process.argv[1]); const idx = require(process.argv[2]);
      const ev = Object.values(idx.tickers).flatMap(s => s.ev);
      const n = p => L.divMatch(ev, p).length;
      const out = {
        all: n({ state: 'todas' }), vig: n({}), prov: n({ state: 'provisionales' }),
        inval: n({ state: 'invalidadas' }), both: n({ state: 'con_provisionales' }),
        rsiD: n({ state: 'todas', indicators: ['rsi'], timeframes: ['D'] }),
        cn2: n({ state: 'todas', cnMin: 2 }), z1: n({ state: 'todas', zMin: 1 }),
        expect: { vig: ev.filter(e => e.st === 'confirmed' && e.vig).length, prov: ev.filter(e => e.st === 'provisional').length,
                  inval: ev.filter(e => e.st === 'invalidated').length,
                  rsiD: ev.filter(e => e.ind === 'rsi' && e.tf === 'D').length, cn2: ev.filter(e => (e.cn || 1) >= 2).length,
                  z1: ev.filter(e => e.z != null && Math.abs(e.z) >= 1).length },
      };
      const q = { _div: { events: ev, matched: L.divMatch(ev, {}) } };
      out.evalPass = L.evalDivergenceMatch(q).pass; out.noData = L.evalDivergenceMatch({}).status;
      console.log(JSON.stringify(out));"""
    p = subprocess.run(["node", "-e", js, str(ROOT / "shared" / "screener-lib.js"), str(tmp / "index.json")],
                       capture_output=True, text=True, encoding="utf-8")
    o = json.loads(p.stdout or "{}")
    ex = o.get("expect", {})
    check("filtros JS: estados, indicador, temporalidad, confluencia, |z|",
          o.get("vig") == ex.get("vig") and o.get("prov") == ex.get("prov") and o.get("inval") == ex.get("inval")
          and o.get("both") == ex.get("vig", 0) + ex.get("prov", 0) and o.get("all") == o.get("vig") + o.get("prov") + o.get("inval")
          and o.get("rsiD") == ex.get("rsiD") and o.get("cn2") == ex.get("cn2") and o.get("z1") == ex.get("z1")
          and o.get("noData") == "no_data", p.stdout + p.stderr)
    sizes = {"index_kb": round((tmp / "index.json").stat().st_size / 1024, 1),
             "detail_kb_por_ticker": round(sum(f.stat().st_size for f in (tmp / "detail").glob("*.json")) / 1024 / 4, 1)}
    print(f"     tiempo del generador {elapsed:.1f} s para {len(TICKERS)} tickers · {sizes}")
    if "--http" in sys.argv:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        srv = subprocess.Popen(["node", str(ROOT / "server.js")], cwd=str(ROOT),
                               env={**os.environ, "PORT": str(port), "DIVERGENCE_DIR": str(tmp), "NO_STARTUP_SYNC": "1",
                                    "JOURNAL_DB": str(tmp / "journal.sqlite")},
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(60):
                try:
                    urllib.request.urlopen(base + "/healthz", timeout=1)
                    break
                except Exception:
                    time.sleep(0.5)
            ix = json.loads(urllib.request.urlopen(base + "/api/divergence/index").read())
            check("HTTP /api/divergence/index", set(ix["tickers"]) == set(TICKERS))
            dt = json.loads(urllib.request.urlopen(base + "/api/divergence/detail/NVDA").read())
            check("HTTP detalle NVDA con referencia de mercado", dt.get("market_ref") == "SPY" and "D" in dt["timeframes"])
            try:
                urllib.request.urlopen(base + "/api/divergence/detail/NOEXISTE")
                check("HTTP 404 sin datos", False)
            except urllib.error.HTTPError as e:
                check("HTTP 404 sin datos", e.code == 404)
            try:
                urllib.request.urlopen(base + "/api/divergence/detail/..%2Fx")
                check("HTTP rechaza tickers no válidos", False)
            except urllib.error.HTTPError as e:
                check("HTTP rechaza tickers no válidos", e.code in (400, 404))
            try:
                urllib.request.urlopen(base + "/private/divergence/index.json")
                check("private/ no se sirve", False)
            except urllib.error.HTTPError as e:
                check("private/ no se sirve", e.code == 404)
            # Las rutas privadas no responden por otra interfaz de red (IP de la red local).
            import hashlib
            lan = None
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect(("10.255.255.255", 1))
                    lan = s.getsockname()[0]
            except Exception:
                pass
            if lan and not lan.startswith("127."):
                codes = []
                for u in ("/api/journal/items", "/api/divergence/index", "/api/journal/export"):
                    try:
                        urllib.request.urlopen(f"http://{lan}:{port}{u}", timeout=5)
                        codes.append(200)
                    except urllib.error.HTTPError as e:
                        codes.append(e.code)
                    except Exception:
                        codes.append("sin_conexión")
                check(f"rutas privadas cerradas desde la red ({lan})", all(c in (403, "sin_conexión") for c in codes), codes)
            reg_hash = lambda: hashlib.sha256((tmp / "registry.jsonl").read_bytes() + (tmp / "registry_events.jsonl").read_bytes()).hexdigest()
            h0 = reg_hash()
            # Journal: alta, revisión, hipótesis congelada y persistencia tras reiniciar.
            def post(url, body):
                req = urllib.request.Request(base + url, data=json.dumps(body).encode(), method="POST",
                                             headers={"Content-Type": "application/json"})
                try:
                    return 200, json.loads(urllib.request.urlopen(req).read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read() or b"{}")
            c, note = post("/api/journal/items", {"kind": "note", "asset": "NVDA", "payload": {"text": "tesis", "category": "fundamental"}})
            c2, _ = post(f"/api/journal/items/{note['id']}/revise", {"payload": {"text": "tesis revisada"}, "reason": "test"})
            hist = json.loads(urllib.request.urlopen(base + f"/api/journal/items/{note['id']}/history").read())
            check("journal: nota y revisión con historial", c == 200 and c2 == 200
                  and [r["payload"]["text"] for r in hist["revisions"]] == ["tesis", "tesis revisada"])
            c, hyp = post("/api/journal/items", {"kind": "hypothesis", "asset": "NVDA", "payload": {
                "description": "x", "type": "quantitative", "initial_price": 100, "initial_price_date": "2026-11-27",
                "deadline": "2099-01-29", "condition": {"type": "touch_above", "level": 120}}})
            c3, err = post(f"/api/journal/items/{hyp['id']}/revise", {"payload": {"deadline": "2027-12-31"}})
            check("journal: la hipótesis registrada no se puede modificar (409)", c == 200 and c3 == 409, err)
            c4, md = post("/api/journal/items", {"kind": "manual_div", "asset": "NVDA", "payload": {
                "tf": "D", "indicator": "rsi", "origin": "manual", "family": "regular_bullish",
                "price_a": {"t": "2026-10-01", "v": 100}, "price_b": {"t": "2026-11-01", "v": 95},
                "osc_a": {"t": "2026-10-01", "v": 30}, "osc_b": {"t": "2026-11-02", "v": 35},
                "metrics": {"bars_between": 22, "price_change_pct": -5, "osc_change": 5, "osc_change_z": 0.8}}})
            check("journal: divergencia manual", c4 == 200 and md["payload"]["osc_b"]["t"] == "2026-11-02")
            ev0 = idx["tickers"]["NVDA"]["ev"][0]["id"]
            c5, hide = post("/api/journal/items", {"kind": "hide_auto", "asset": "NVDA", "payload": {"event_id": ev0, "hidden": True}})
            post(f"/api/journal/items/{md['id']}/revise", {"payload": {"note": "editada"}, "reason": "test"})
            post(f"/api/journal/items/{md['id']}/revise", {"payload": {"_deleted": True}, "reason": "test"})
            idx2 = json.loads(urllib.request.urlopen(base + "/api/divergence/index").read())
            check("editar, retirar u ocultar no altera el registro ni el índice del motor",
                  c5 == 200 and reg_hash() == h0 and idx2["tickers"]["NVDA"]["ev"] == idx["tickers"]["NVDA"]["ev"])
            srv.terminate(); srv.wait(timeout=10)
            srv = subprocess.Popen(["node", str(ROOT / "server.js")], cwd=str(ROOT),
                                   env={**os.environ, "PORT": str(port), "DIVERGENCE_DIR": str(tmp), "NO_STARTUP_SYNC": "1",
                                        "JOURNAL_DB": str(tmp / "journal.sqlite")},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(60):
                try:
                    urllib.request.urlopen(base + "/healthz", timeout=1)
                    break
                except Exception:
                    time.sleep(0.5)
            items = json.loads(urllib.request.urlopen(base + "/api/journal/items?asset=NVDA").read())["items"]
            check("journal: persiste tras reiniciar el servidor", {i["kind"] for i in items} == {"note", "hypothesis", "hide_auto"})
        finally:
            srv.terminate()
    print(f"{'todo OK' if not fails else f'{fails} fallos'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
