"""Archivo privado de cadenas de opciones (Alpaca, feed indicativo).

Uso (desde la raíz del repo o desde cualquier sitio):
    py -3 scripts/options_archive/archive.py tick              # lo lanza la tarea programada cada 15 min
    py -3 scripts/options_archive/archive.py capture --session adhoc [--underlyings SPY,QQQ] [--force]
    py -3 scripts/options_archive/archive.py status [--days 15]
    py -3 scripts/options_archive/archive.py verify --date 2026-12-01 --session pm

Qué guarda: por subyacente y captura, un Parquet (zstd) con una fila por contrato que une la
ficha del contrato (endpoint /v2/options/contracts: OI, fecha del OI, cierre, multiplicador,
estilo, raíz) y la foto del feed indicativo (/v1beta1/options/snapshots: bid/ask, último
trade, barras, IV y griegas), con el precio del subyacente (Alpaca IEX en ETFs, Yahoo en todos)
y los timestamps de cada parte. Campos originales, sin indicadores derivados.

Dónde: OPTIONS_ARCHIVE_DIR (variable de entorno o .env). Se niega a escribir dentro de un
repositorio git. No hay ninguna ruta absoluta en el código.

Condiciones de uso (comprobadas 2026-11-28, ver CLAUDE.md): datos de Alpaca para uso personal y
no comercial; prohibido publicarlos o redistribuirlos, también derivados que permitan
reconstruirlos; el contrato de datos de mercado (19-oct-2026) prohíbe además pasarlos a
herramientas de IA que puedan retenerlos. Este archivo NO debe alimentar payloads de LLM
(Sol, exports a LLM) ni salir del equipo salvo copia privada propia.

Sesiones (hora de Nueva York, calendario de Alpaca, incluye medias sesiones):
  morning : se captura en cuanto el OI publicado es el de la sesión anterior (se sondea cada
            tick desde las 00:00); si a las 09:00 no se ha actualizado, se captura igual con
            la marca oi_not_updated. Ventana hasta las 09:25.
  pm      : de 30 a 10 minutos antes del cierre (15:30-15:50 normal; 12:30-12:50 en media sesión).
Si una ventana pasa sin captura válida se registra como perdida; nunca se rellena con datos de
otra fecha.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
REPO = Path(__file__).resolve().parents[2]
TRADING = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"
SCHEMA_VERSION = 1

# Fase inicial aprobada; el resto se activa por OPTIONS_ARCHIVE_UNDERLYINGS tras medir coste.
INITIAL_UNDERLYINGS = ["SPX", "XSP", "SPY", "QQQ", "IWM"]
LATER_TIERS = [["NDX", "VIX", "UVXY"], ["TLT", "HYG", "LQD"], ["GLD", "SLV", "USO"],
               ["XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLRE", "XLC", "XLU"], ["SMH"]]
INDEX_YAHOO = {"SPX": "^GSPC", "XSP": "^XSP", "NDX": "^NDX", "VIX": "^VIX", "RUT": "^RUT"}
AM_SETTLED_ROOTS = {"SPX", "NDX", "RUT", "VIX"}   # raíz estándar AM; SPXW/NDXP/XSP son PM

MAX_REQ_PER_MIN = 150          # el plan gratuito permite 200
MAX_ATTEMPTS_PER_SESSION = 3
EXPIRY_HORIZON_DAYS = 365 * 5
OI_PROBE_FROM = (0, 0)
MORNING_FORCE_AT = (9, 0)
MORNING_END = (9, 25)
PM_START_BEFORE_CLOSE = 30
PM_END_BEFORE_CLOSE = 10


# ───────────────────────────── configuración y rutas ─────────────────────────────
def _load_env() -> dict:
    env = {}
    p = REPO / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("ALPACA_", "OPTIONS_ARCHIVE_"))})
    return env


def inside_git_worktree(path: Path) -> Path | None:
    p = path.resolve()
    for d in [p, *p.parents]:
        if (d / ".git").exists():
            return d
    return None


def archive_root(env: dict) -> Path:
    raw = env.get("OPTIONS_ARCHIVE_DIR")
    if not raw:
        sys.exit("OPTIONS_ARCHIVE_DIR no está definido (variable de entorno o .env).")
    root = Path(raw).expanduser()
    repo = inside_git_worktree(root)
    if repo is not None:
        sys.exit(f"OPTIONS_ARCHIVE_DIR está dentro de un repositorio git ({repo}): se niega a escribir.")
    root.mkdir(parents=True, exist_ok=True)
    return root


def underlyings(env: dict) -> list[str]:
    raw = env.get("OPTIONS_ARCHIVE_UNDERLYINGS")
    return [s.strip().upper() for s in raw.split(",") if s.strip()] if raw else list(INITIAL_UNDERLYINGS)


def chain_path(root: Path, d: str, session: str, und: str) -> Path:
    y, m, dd = d.split("-")
    return root / "chains" / y / m / dd / session / f"{und}.parquet"


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass   # línea truncada por un corte: se ignora
    return out


def latest_ok(runs: list[dict]) -> list[dict]:
    """Último registro ok por (fecha, sesión, subyacente): una recaptura con --force sustituye el fichero."""
    last = {}
    for r in runs:
        if r.get("kind") == "capture" and r.get("status") == "ok":
            last[(r["trading_date"], r["session"], r["underlying"])] = r
    return list(last.values())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ───────────────────────────── cliente HTTP ─────────────────────────────
class Client:
    def __init__(self, env: dict):
        key = env.get("ALPACA_API_KEY")
        sec = env.get("ALPACA_API_SECRET") or env.get("ALPACA_SECRET_KEY")
        if not key or not sec:
            sys.exit("Faltan ALPACA_API_KEY / ALPACA_API_SECRET.")
        self.h = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec, "User-Agent": "market-tracker-options-archive"}
        self.calls: collections.deque = collections.deque()
        self.n_requests = 0
        self.http_errors: collections.Counter = collections.Counter()   # códigos de error, también los reintentados

    def _throttle(self):
        now = time.monotonic()
        while self.calls and now - self.calls[0] > 60:
            self.calls.popleft()
        if len(self.calls) >= MAX_REQ_PER_MIN:
            time.sleep(60 - (now - self.calls[0]) + 0.05)
        self.calls.append(time.monotonic())

    def get(self, url: str, headers: dict | None = None, **q):
        u = url + ("?" + urllib.parse.urlencode(q) if q else "")
        last = None
        for attempt in range(4):
            self._throttle()
            self.n_requests += 1
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers=headers or self.h), timeout=60) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}"
                self.http_errors[str(e.code)] += 1
                if e.code not in (429, 500, 502, 503, 504):
                    raise RuntimeError(last) from None
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last = f"{type(e).__name__}: {e}"
                self.http_errors[type(e).__name__] += 1
            time.sleep(2 * (attempt + 1) ** 2)
        raise RuntimeError(last)


# ───────────────────────────── calendario ─────────────────────────────
def calendar(client: Client, root: Path, start: date, end: date) -> dict[str, dict]:
    """{fecha: {'open': datetime ET, 'close': datetime ET}} con caché mensual en disco."""
    cache_p = root / "cache" / "calendar.json"
    cache = json.loads(cache_p.read_text(encoding="utf-8")) if cache_p.exists() else {}
    need = [d for d in _months(start, end) if d not in cache.get("months", [])]
    if need:
        rows = client.get(f"{TRADING}/v2/calendar", start=start.replace(day=1).isoformat(),
                          end=(end.replace(day=28) + timedelta(days=8)).isoformat())
        days = cache.get("days", {})
        for r in rows:
            days[r["date"]] = {"open": r["open"], "close": r["close"]}
        cache = {"months": sorted(set(cache.get("months", [])) | set(_months(start, end))), "days": days,
                 "fetched_utc": utcnow().isoformat()}
        cache_p.parent.mkdir(parents=True, exist_ok=True)
        cache_p.write_text(json.dumps(cache), encoding="utf-8")
    out = {}
    for d, v in cache.get("days", {}).items():
        dd = date.fromisoformat(d)
        if start <= dd <= end:
            out[d] = {"open": datetime.combine(dd, _hm(v["open"]), ET), "close": datetime.combine(dd, _hm(v["close"]), ET)}
    return out


def _months(a: date, b: date) -> list[str]:
    out, d = [], a.replace(day=1)
    while d <= b:
        out.append(d.strftime("%Y-%m"))
        d = (d.replace(day=28) + timedelta(days=8)).replace(day=1)
    return out


def _hm(s: str):
    h, m = s.split(":")
    return datetime.min.replace(hour=int(h), minute=int(m)).time()


def previous_trading_day(cal: dict[str, dict], d: str) -> str | None:
    prev = [x for x in cal if x < d]
    return max(prev) if prev else None


# ───────────────────────────── descarga de una cadena ─────────────────────────────
def fetch_contracts(client: Client, und: str, today: date) -> tuple[list[dict], dict]:
    rows, tok, pages = [], None, 0
    t0 = utcnow()
    while True:
        q = dict(underlying_symbols=und, status="active", limit=10000, expiration_date_gte=today.isoformat(),
                 expiration_date_lte=(today + timedelta(days=EXPIRY_HORIZON_DAYS)).isoformat())
        if tok:
            q["page_token"] = tok
        b = client.get(f"{TRADING}/v2/options/contracts", **q)
        pages += 1
        rows += b.get("option_contracts") or []
        tok = b.get("next_page_token")
        if not tok:
            break
    return rows, {"pages": pages, "fetched_from_utc": t0.isoformat(), "fetched_to_utc": utcnow().isoformat()}


def fetch_snapshots(client: Client, und: str) -> tuple[dict[str, dict], dict]:
    snaps, tok, pages, dup = {}, None, 0, 0
    t0 = utcnow()
    while True:
        q = dict(feed="indicative", limit=1000)
        if tok:
            q["page_token"] = tok
        b = client.get(f"{DATA}/v1beta1/options/snapshots/{urllib.parse.quote(und)}", **q)
        pages += 1
        fetched = utcnow().isoformat()
        for sym, s in (b.get("snapshots") or {}).items():
            if sym in snaps:
                dup += 1
                continue
            s["_fetched_utc"] = fetched
            snaps[sym] = s
        tok = b.get("next_page_token")
        if not tok:
            break
    return snaps, {"pages": pages, "duplicates": dup, "fetched_from_utc": t0.isoformat(), "fetched_to_utc": utcnow().isoformat()}


# Contexto que el motor GEX actual necesita para reconstruir el cálculo en el mismo instante:
# el feed indicativo NO trae IV ni griegas en opciones sobre índices (SPX, XSP), y el motor usa
# IV plana de la curva ^VIX9D/^VIX/^VIX3M (QQQ escalado por ^VXN/^VIX).
CONTEXT_YAHOO = ["^VIX9D", "^VIX", "^VIX3M", "^VXN", "^RVX"]


def yahoo_quote(client: Client, sym: str) -> tuple[float | None, str | None]:
    b = client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}",
                   headers={"User-Agent": "Mozilla/5.0"}, range="1d", interval="1m")
    m = b["chart"]["result"][0]["meta"]
    ts = m.get("regularMarketTime")
    return m.get("regularMarketPrice"), (datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None)


def fetch_context(client: Client) -> dict:
    out = {}
    for sym in CONTEXT_YAHOO:
        k = "ctx_" + sym.strip("^").lower()
        try:
            out[k], out[k + "_ts"] = yahoo_quote(client, sym)
        except (RuntimeError, KeyError, IndexError, TypeError):
            out[k], out[k + "_ts"] = None, None
    return out


def fetch_underlying_prices(client: Client, unds: list[str]) -> dict[str, dict]:
    out = {u: {} for u in unds}
    etfs = [u for u in unds if u not in INDEX_YAHOO]
    if etfs:
        try:
            b = client.get(f"{DATA}/v2/stocks/snapshots", symbols=",".join(etfs), feed="iex")
            for u in etfs:
                s = b.get(u) or {}
                lt, db = s.get("latestTrade") or {}, s.get("dailyBar") or {}
                out[u].update({"und_alpaca_last": lt.get("p"), "und_alpaca_last_ts": lt.get("t"),
                               "und_alpaca_day_close": db.get("c"), "und_alpaca_day_ts": db.get("t"),
                               "und_alpaca_feed": "iex"})
        except RuntimeError as e:
            for u in etfs:
                out[u]["und_alpaca_error"] = str(e)[:200]
    for u in unds:
        y = INDEX_YAHOO.get(u, u)
        try:
            price, ts = yahoo_quote(client, y)
            out[u].update({"und_yahoo_symbol": y, "und_yahoo_price": price, "und_yahoo_ts": ts})
        except (RuntimeError, KeyError, IndexError, TypeError) as e:
            out[u]["und_yahoo_error"] = str(e)[:200]
    return out


def _f(x):
    try:
        return None if x in (None, "") else float(x)
    except (TypeError, ValueError):
        return None


BAR_KEYS = {"o": "o", "h": "h", "l": "l", "c": "c", "v": "v", "n": "n", "vw": "vw", "t": "ts"}


def build_rows(contracts: list[dict], snaps: dict[str, dict], meta: dict) -> list[dict]:
    by_sym = {c["symbol"]: c for c in contracts}
    rows = []
    for sym in sorted(set(by_sym) | set(snaps)):
        c, s = by_sym.get(sym), snaps.get(sym)
        r = dict(meta)
        r.update({"symbol": sym, "has_contract": c is not None, "has_snapshot": s is not None})
        if c:
            r.update({"contract_id": c.get("id"), "name": c.get("name"), "status": c.get("status"),
                      "tradable": c.get("tradable"), "expiration_date": c.get("expiration_date"),
                      "root_symbol": c.get("root_symbol"), "underlying_symbol": c.get("underlying_symbol"),
                      "type": c.get("type"), "style": c.get("style"), "strike": _f(c.get("strike_price")),
                      "multiplier": _f(c.get("multiplier")), "size": _f(c.get("size")),
                      "open_interest": _f(c.get("open_interest")), "open_interest_date": c.get("open_interest_date"),
                      "close_price": _f(c.get("close_price")), "close_price_date": c.get("close_price_date"),
                      "ppind": c.get("ppind")})
        if s:
            q, t, g = s.get("latestQuote") or {}, s.get("latestTrade") or {}, s.get("greeks") or {}
            r.update({"snap_fetched_utc": s.get("_fetched_utc"), "iv": _f(s.get("impliedVolatility")),
                      "delta": _f(g.get("delta")), "gamma": _f(g.get("gamma")), "theta": _f(g.get("theta")),
                      "vega": _f(g.get("vega")), "rho": _f(g.get("rho")),
                      "bid": _f(q.get("bp")), "bid_size": _f(q.get("bs")), "bid_exch": q.get("bx"),
                      "ask": _f(q.get("ap")), "ask_size": _f(q.get("as")), "ask_exch": q.get("ax"),
                      "quote_cond": q.get("c"), "quote_ts": q.get("t"),
                      "last_price": _f(t.get("p")), "last_size": _f(t.get("s")), "last_exch": t.get("x"),
                      "last_cond": t.get("c"), "last_ts": t.get("t")})
            for pre, key in (("day", "dailyBar"), ("prev", "prevDailyBar"), ("min", "minuteBar")):
                b = s.get(key) or {}
                for k, name in BAR_KEYS.items():
                    v = b.get(k)
                    r[f"{pre}_{name}"] = v if k == "t" else _f(v)
        rows.append(r)
    return rows


def quality(rows: list[dict], c_info: dict, s_info: dict, expected_oi_date: str | None) -> dict:
    n = len(rows)
    oi_dates = collections.Counter(r.get("open_interest_date") for r in rows if r.get("has_contract"))
    main_oi = max(((d, k) for d, k in oi_dates.items() if d), key=lambda x: x[1], default=(None, 0))[0]
    mults = collections.Counter(r.get("multiplier") for r in rows if r.get("has_contract"))
    return {
        "n_rows": n,
        "n_contracts": sum(r["has_contract"] for r in rows),
        "n_snapshots": sum(r["has_snapshot"] for r in rows),
        "contracts_without_snapshot": sum(r["has_contract"] and not r["has_snapshot"] for r in rows),
        "snapshots_without_contract": sum(r["has_snapshot"] and not r["has_contract"] for r in rows),
        "snapshot_page_duplicates": s_info.get("duplicates", 0),
        "oi_null": sum(r.get("has_contract") and r.get("open_interest") is None for r in rows),
        "oi_date_main": main_oi, "oi_dates": {str(k): v for k, v in oi_dates.most_common(4)},
        "oi_expected_date": expected_oi_date, "oi_fresh": (main_oi == expected_oi_date) if expected_oi_date else None,
        "iv_null": sum(r.get("has_snapshot") and r.get("iv") is None for r in rows),
        "gamma_null": sum(r.get("has_snapshot") and r.get("gamma") is None for r in rows),
        "quote_null": sum(r.get("has_snapshot") and r.get("bid") is None and r.get("ask") is None for r in rows),
        "expirations": len({r.get("expiration_date") for r in rows if r.get("expiration_date")}),
        "roots": dict(collections.Counter(r.get("root_symbol") for r in rows if r.get("has_contract"))),
        "multipliers": {str(k): v for k, v in mults.items()},
        "contract_pages": c_info.get("pages"), "snapshot_pages": s_info.get("pages"),
        "snapshots_by_root": s_info.get("roots"),
    }


def write_parquet_atomic(rows: list[dict], path: Path) -> tuple[str, int]:
    import pandas as pd
    path.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    tmp = path.with_suffix(".parquet.tmp")
    df.to_parquet(tmp, engine="pyarrow", compression="zstd", index=False)
    with open(tmp, "r+b") as f:
        os.fsync(f.fileno())
        data = f.read()
    os.replace(tmp, path)
    return hashlib.sha256(data).hexdigest(), len(data)


def capture(env: dict, root: Path, session: str, unds: list[str], force: bool = False,
            trading_date: str | None = None, client: Client | None = None) -> list[dict]:
    client = client or Client(env)
    now_et = datetime.now(ET)
    d = trading_date or now_et.date().isoformat()
    cal = calendar(client, root, now_et.date() - timedelta(days=20), now_et.date() + timedelta(days=5))
    expected_oi = previous_trading_day(cal, d) if session == "morning" else None
    results = []
    todo = [u for u in unds if force or not _ok_exists(root, d, session, u)]
    prices = fetch_underlying_prices(client, todo) if todo else {}
    context = fetch_context(client) if todo else {}
    for und in unds:
        out = chain_path(root, d, session, und)
        if und not in todo:
            results.append({"underlying": und, "status": "skipped_exists"})
            continue
        started = utcnow()
        req0 = client.n_requests
        err0 = dict(client.http_errors)
        rec = {"kind": "capture", "schema": SCHEMA_VERSION, "trading_date": d, "session": session,
               "underlying": und, "started_utc": started.isoformat(), "source": "alpaca",
               "feed": "indicative", "host": os.environ.get("COMPUTERNAME", "")}
        try:
            contracts, c_info = fetch_contracts(client, und, now_et.date())
            # Las fotos se piden por raíz: /snapshots/SPX no devuelve los SPXW (hay que pedir /snapshots/SPXW).
            roots = sorted({c.get("root_symbol") for c in contracts if c.get("root_symbol")} | {und})
            snaps, s_info = {}, {"pages": 0, "duplicates": 0, "roots": {}}
            for root_sym in roots:
                part, info = fetch_snapshots(client, root_sym)
                s_info["pages"] += info["pages"]
                s_info["duplicates"] += info["duplicates"] + sum(1 for k in part if k in snaps)
                s_info["roots"][root_sym] = len(part)
                for k, v in part.items():
                    snaps.setdefault(k, v)
            meta = {"schema_version": SCHEMA_VERSION, "trading_date": d, "session": session,
                    "captured_utc": started.isoformat(), "underlying": und, "source": "alpaca",
                    "snapshot_feed": "indicative", "contracts_fetched_utc": c_info["fetched_from_utc"]}
            meta.update(prices.get(und, {}))
            meta.update(context)
            rows = build_rows(contracts, snaps, meta)
            q = quality(rows, c_info, s_info, expected_oi)
            if q["n_contracts"] == 0:
                raise RuntimeError("cadena vacía")
            sha, size = write_parquet_atomic(rows, out)
            rec.update({"status": "ok", "file": str(out.relative_to(root)), "sha256": sha, "bytes": size,
                        "quality": q, "underlying_price": prices.get(und, {}), "context": context})
        except Exception as e:  # noqa: BLE001 — se registra y se reintenta en el siguiente tick
            rec.update({"status": "failed", "error": f"{type(e).__name__}: {e}"[:400]})
        rec.update({"finished_utc": utcnow().isoformat(), "seconds": round((utcnow() - started).total_seconds(), 1),
                    "requests": client.n_requests - req0,
                    "http_errors": {k: v - err0.get(k, 0) for k, v in client.http_errors.items() if v - err0.get(k, 0)}})
        append_jsonl(root / "manifest" / "runs.jsonl", rec)
        results.append(rec)
    return results


def _ok_exists(root: Path, d: str, session: str, und: str) -> bool:
    if not chain_path(root, d, session, und).exists():
        return False
    return any(r.get("status") == "ok" and r.get("trading_date") == d and r.get("session") == session
               and r.get("underlying") == und for r in read_jsonl(root / "manifest" / "runs.jsonl"))


# ───────────────────────────── planificador (tick) ─────────────────────────────
def _attempts(root: Path, d: str, session: str, und: str) -> int:
    return sum(1 for r in read_jsonl(root / "manifest" / "runs.jsonl")
               if r.get("kind") == "capture" and r.get("trading_date") == d and r.get("session") == session
               and r.get("underlying") == und)


def windows(day: dict, d: str) -> dict[str, tuple[datetime, datetime]]:
    dd = date.fromisoformat(d)
    close = day["close"]
    return {
        "morning": (datetime.combine(dd, datetime.min.time().replace(hour=OI_PROBE_FROM[0], minute=OI_PROBE_FROM[1]), ET),
                    datetime.combine(dd, datetime.min.time().replace(hour=MORNING_END[0], minute=MORNING_END[1]), ET)),
        "pm": (close - timedelta(minutes=PM_START_BEFORE_CLOSE), close - timedelta(minutes=PM_END_BEFORE_CLOSE)),
    }


def probe_oi_date(client: Client) -> str | None:
    """Fecha de OI publicada ahora mismo (moda en una página corta de SPY)."""
    today = datetime.now(ET).date()
    b = client.get(f"{TRADING}/v2/options/contracts", underlying_symbols="SPY", status="active", limit=1000,
                   expiration_date_gte=today.isoformat(), expiration_date_lte=(today + timedelta(days=10)).isoformat())
    c = collections.Counter(x.get("open_interest_date") for x in b.get("option_contracts") or [] if x.get("open_interest_date"))
    return c.most_common(1)[0][0] if c else None


def morning_should_capture(published: str | None, expected: str | None, now_et: datetime) -> bool:
    """Captura matinal: en cuanto el OI publicado es el de la sesión anterior; si no, desde las 09:00."""
    if published is not None and published == expected:
        return True
    return (now_et.hour, now_et.minute) >= MORNING_FORCE_AT


def mark_missed(root: Path, cal: dict[str, dict], now_et: datetime, unds: list[str]) -> list[dict]:
    """Registra como perdidas las sesiones cuyo plazo ya pasó sin captura válida (una vez)."""
    runs = read_jsonl(root / "manifest" / "runs.jsonl")
    ok = {(r["trading_date"], r["session"], r["underlying"]) for r in runs if r.get("status") == "ok"}
    missed = {(r["trading_date"], r["session"], r["underlying"]) for r in runs if r.get("status") == "missed"}
    start = min((r["trading_date"] for r in runs if r.get("trading_date")), default=now_et.date().isoformat())
    new = []
    for d, day in sorted(cal.items()):
        if d < start:
            continue
        for session, (_, end) in windows(day, d).items():
            if now_et <= end:
                continue
            for und in unds:
                key = (d, session, und)
                if key not in ok and key not in missed:
                    rec = {"kind": "capture", "status": "missed", "trading_date": d, "session": session,
                           "underlying": und, "logged_utc": utcnow().isoformat(),
                           "reason": "ventana vencida sin captura válida (equipo apagado, fallo o tarea no ejecutada)"}
                    append_jsonl(root / "manifest" / "runs.jsonl", rec)
                    new.append(rec)
    return new


def tick(env: dict, root: Path) -> dict:
    lock = root / "manifest" / "tick.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    if lock.exists() and time.time() - lock.stat().st_mtime < 30 * 60:
        rec = {"kind": "tick", "utc": utcnow().isoformat(), "action": "skipped_locked"}
        append_jsonl(root / "manifest" / "ticks.jsonl", rec)
        return rec
    lock.write_text(str(os.getpid()), encoding="utf-8")
    try:
        return _tick(env, root)
    except Exception as e:  # noqa: BLE001 — con pyw no hay consola: el fallo tiene que quedar escrito
        rec = {"kind": "tick", "utc": utcnow().isoformat(), "action": "failed", "error": f"{type(e).__name__}: {e}"[:400]}
        append_jsonl(root / "manifest" / "ticks.jsonl", rec)
        return rec
    finally:
        lock.unlink(missing_ok=True)


def _tick(env: dict, root: Path) -> dict:
    client = Client(env)
    now_et = datetime.now(ET)
    d = now_et.date().isoformat()
    unds = underlyings(env)
    cal = calendar(client, root, now_et.date() - timedelta(days=20), now_et.date() + timedelta(days=5))
    rec = {"kind": "tick", "utc": utcnow().isoformat(), "et": now_et.isoformat(timespec="minutes")}
    rec["missed_logged"] = len(mark_missed(root, cal, now_et, unds))
    if d not in cal:
        rec["action"] = "market_closed"
        append_jsonl(root / "manifest" / "ticks.jsonl", rec)
        return rec
    actions = []
    for session, (start, end) in windows(cal[d], d).items():
        if not (start <= now_et <= end):
            continue
        pending = [u for u in unds if not _ok_exists(root, d, session, u)
                   and _attempts(root, d, session, u) < MAX_ATTEMPTS_PER_SESSION]
        if session == "morning":
            expected = previous_trading_day(cal, d)
            try:
                published = probe_oi_date(client)
            except RuntimeError as e:
                published = None
                rec["oi_probe_error"] = str(e)[:200]
            append_jsonl(root / "manifest" / "oi_probe.jsonl",
                         {"utc": utcnow().isoformat(), "et": now_et.isoformat(timespec="minutes"),
                          "trading_date": d, "expected_oi_date": expected, "published_oi_date": published})
            if not pending or not morning_should_capture(published, expected, now_et):
                actions.append(f"morning:{'done' if not pending else 'waiting_oi'}")
                continue
        elif not pending:
            actions.append(f"{session}:done")
            continue
        res = capture(env, root, session, pending, client=client)
        actions.append(f"{session}:" + ",".join(f"{r['underlying']}={r['status']}" for r in res))
    rec["action"] = "; ".join(actions) or "outside_windows"
    append_jsonl(root / "manifest" / "ticks.jsonl", rec)
    return rec


# ───────────────────────────── estado y verificación ─────────────────────────────
def status(root: Path, days: int) -> None:
    runs = read_jsonl(root / "manifest" / "runs.jsonl")
    since = (datetime.now(ET).date() - timedelta(days=days)).isoformat()
    by = collections.defaultdict(dict)
    for r in runs:
        if r.get("kind") == "capture" and r.get("trading_date", "") >= since:
            k = (r["trading_date"], r["session"])
            prev = by[k].get(r["underlying"])
            if prev != "ok":
                by[k][r["underlying"]] = r["status"]
    for (d, s), v in sorted(by.items()):
        print(d, f"{s:8}", " ".join(f"{u}:{st}" for u, st in sorted(v.items())))
    oks = [r for r in latest_ok(runs) if r.get("trading_date", "") >= since]
    if oks:
        tot = sum(r.get("bytes", 0) for r in oks)
        print(f"\ncapturas ok: {len(oks)} · {tot/1e6:.1f} MB · media {tot/len(oks)/1e6:.2f} MB/fichero · "
              f"media {sum(r.get('seconds',0) for r in oks)/len(oks):.0f} s")


def verify(root: Path, d: str, session: str) -> int:
    import pandas as pd
    bad = 0
    for r in latest_ok(read_jsonl(root / "manifest" / "runs.jsonl")):
        if r.get("trading_date") != d or r.get("session") != session:
            continue
        p = root / r["file"]
        data = p.read_bytes() if p.exists() else b""
        sha_ok = hashlib.sha256(data).hexdigest() == r["sha256"]
        df = pd.read_parquet(p) if p.exists() else pd.DataFrame()
        dup = int(df["symbol"].duplicated().sum()) if len(df) else -1
        print(f"{r['underlying']:4} sha={'ok' if sha_ok else 'MAL'} filas={len(df)} duplicados={dup} "
              f"oi_fresh={r['quality'].get('oi_fresh')} sin_foto={r['quality']['contracts_without_snapshot']}")
        bad += (not sha_ok) or dup != 0
    return 1 if bad else 0


def backup(env: dict, root: Path) -> int:
    """Copia privada incremental (ficheros ok del manifiesto, verificados por huella)."""
    import shutil
    raw = env.get("OPTIONS_ARCHIVE_BACKUP_DIR")
    if not raw:
        sys.exit("OPTIONS_ARCHIVE_BACKUP_DIR no está definido.")
    dest = Path(raw).expanduser()
    if inside_git_worktree(dest) is not None:
        sys.exit("El destino está dentro de un repositorio git: se niega a copiar.")
    n = bad = 0
    for r in latest_ok(read_jsonl(root / "manifest" / "runs.jsonl")):
        src, dst = root / r["file"], dest / r["file"]
        if dst.exists() and hashlib.sha256(dst.read_bytes()).hexdigest() == r["sha256"]:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if hashlib.sha256(dst.read_bytes()).hexdigest() != r["sha256"]:
            bad += 1
            dst.unlink()
        else:
            n += 1
    (dest / "manifest").mkdir(parents=True, exist_ok=True)
    for name in ("runs.jsonl", "ticks.jsonl", "oi_probe.jsonl"):
        if (root / "manifest" / name).exists():
            shutil.copy2(root / "manifest" / name, dest / "manifest" / name)
    print(f"copiados {n}, huella incorrecta {bad}")
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tick")
    c = sub.add_parser("capture")
    c.add_argument("--session", default="adhoc", choices=["morning", "pm", "adhoc"])
    c.add_argument("--underlyings")
    c.add_argument("--force", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("--days", type=int, default=15)
    v = sub.add_parser("verify")
    v.add_argument("--date", required=True)
    v.add_argument("--session", required=True)
    sub.add_parser("backup")
    a = ap.parse_args(argv)
    env = _load_env()
    root = archive_root(env)
    if a.cmd == "tick":
        print(json.dumps(tick(env, root), ensure_ascii=False))
    elif a.cmd == "capture":
        unds = [x.strip().upper() for x in a.underlyings.split(",")] if a.underlyings else underlyings(env)
        for r in capture(env, root, a.session, unds, force=a.force):
            q = r.get("quality") or {}
            print(f"{r['underlying']:4} {r['status']:15} {r.get('seconds','')}s req={r.get('requests','')} "
                  f"{(r.get('bytes') or 0)/1e6:.2f}MB contratos={q.get('n_contracts')} fotos={q.get('n_snapshots')} "
                  f"sin_foto={q.get('contracts_without_snapshot')} oi_null={q.get('oi_null')} oi={q.get('oi_date_main')} "
                  f"{r.get('error','')}")
    elif a.cmd == "status":
        status(root, a.days)
    elif a.cmd == "verify":
        return verify(root, a.date, a.session)
    elif a.cmd == "backup":
        return backup(env, root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
