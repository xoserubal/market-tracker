"""Sondeo de opciones de Alpaca con nuestras claves (solo lectura de datos, sin coste). No imprime claves.

Lo que imprime son datos de Alpaca (uso personal): no se guarda ni se publica. Las conclusiones están en
wiki/AUDITORIA_APROVECHAMIENTO_EXTERNO_V1.md, sección 4."""
import json, os, urllib.request, urllib.error, urllib.parse
from pathlib import Path

env = {}
for l in (Path(__file__).resolve().parents[2] / ".env").read_text(encoding="utf-8").splitlines():
    if "=" in l and not l.strip().startswith("#"):
        k, v = l.split("=", 1); env[k.strip()] = v.strip().strip('"')
H = {"APCA-API-KEY-ID": env["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": env["ALPACA_API_SECRET"] if "ALPACA_API_SECRET" in env else env.get("ALPACA_SECRET_KEY", ""), "User-Agent": "audit"}

def get(url, **q):
    u = url + ("?" + urllib.parse.urlencode(q) if q else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:300].decode("utf-8", "replace")

def show(tag, res, n=700):
    st, body = res
    print(f"\n## {tag} -> {st}")
    print((json.dumps(body)[:n] if not isinstance(body, str) else body))

D = "https://data.alpaca.markets"
show("snapshot SPY indicative (greeks/IV)", get(f"{D}/v1beta1/options/snapshots/SPY", feed="indicative", limit=2))
show("snapshot SPY opra (¿suscripción?)", get(f"{D}/v1beta1/options/snapshots/SPY", feed="opra", limit=1), 300)
for base in ("https://paper-api.alpaca.markets", "https://api.alpaca.markets"):
    show(f"contracts activos {base}", get(f"{base}/v2/options/contracts", underlying_symbols="SPY", limit=2), 900)
    show(f"contracts vencidos {base}", get(f"{base}/v2/options/contracts", underlying_symbols="SPY", status="inactive",
                                           expiration_date_lte="2024-03-15", expiration_date_gte="2024-03-15", limit=2), 900)
sym = "SPY240315C00510000"
show("bars contrato vencido 2024-03", get(f"{D}/v1beta1/options/bars", symbols=sym, timeframe="1Day", start="2024-02-01", end="2024-03-16", limit=5), 500)
show("bars antes de feb-2024", get(f"{D}/v1beta1/options/bars", symbols="SPY240119C00480000", timeframe="1Day", start="2023-12-01", end="2024-01-20", limit=5), 400)
show("trades contrato vencido", get(f"{D}/v1beta1/options/trades", symbols=sym, start="2024-03-14", end="2024-03-15", limit=3), 500)
show("quotes históricos (¿existe?)", get(f"{D}/v1beta1/options/quotes", symbols=sym, start="2024-03-14", end="2024-03-15", limit=2), 300)
show("chain SPY indicative", get(f"{D}/v1beta1/options/snapshots/SPY", feed="indicative", limit=1, type="call"), 300)
