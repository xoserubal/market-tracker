"""Pruebas sin red del archivo de opciones.  py -3 scripts/options_archive/test_archive.py"""
import json
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive as A  # noqa: E402

ET = A.ET
ok = fail = 0


def check(name, cond):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FALLA:", name)


def day(d, close="16:00"):
    dd = date.fromisoformat(d)
    h, m = map(int, close.split(":"))
    return {"open": datetime(dd.year, dd.month, dd.day, 9, 30, tzinfo=ET),
            "close": datetime(dd.year, dd.month, dd.day, h, m, tzinfo=ET)}


# 1. Ruta del archivo: nunca dentro de un repositorio git
with tempfile.TemporaryDirectory() as t:
    (Path(t) / ".git").mkdir()
    try:
        A.archive_root({"OPTIONS_ARCHIVE_DIR": str(Path(t) / "datos")})
        check("rechaza ruta dentro de git", False)
    except SystemExit:
        check("rechaza ruta dentro de git", True)
with tempfile.TemporaryDirectory() as t:
    check("acepta ruta fuera de git", A.archive_root({"OPTIONS_ARCHIVE_DIR": str(Path(t) / "x")}).exists())
try:
    A.archive_root({})
    check("exige OPTIONS_ARCHIVE_DIR", False)
except SystemExit:
    check("exige OPTIONS_ARCHIVE_DIR", True)

# 2. Unión contratos + fotos
contracts = [{"symbol": "SPY261218C00700000", "id": "a", "root_symbol": "SPY", "type": "call", "strike_price": "700",
              "multiplier": "100", "open_interest": "12", "open_interest_date": "2026-11-25", "expiration_date": "2026-12-18"},
             {"symbol": "SPY261218P00700000", "id": "b", "root_symbol": "SPY", "type": "put", "strike_price": "700",
              "multiplier": "100", "open_interest": None, "open_interest_date": None, "expiration_date": "2026-12-18"}]
snaps = {"SPY261218C00700000": {"_fetched_utc": "x", "impliedVolatility": 0.2, "greeks": {"gamma": 0.01},
                                "latestQuote": {"bp": 1.0, "ap": 1.2, "t": "q"}, "dailyBar": {"c": 1.1, "v": 5, "t": "d"}},
         "SPY261127C00700000": {"_fetched_utc": "x", "latestQuote": {"bp": 0.0, "ap": 0.01}}}
rows = A.build_rows(contracts, snaps, {"underlying": "SPY"})
by = {r["symbol"]: r for r in rows}
check("unión completa", len(rows) == 3)
check("contrato con foto", by["SPY261218C00700000"]["has_contract"] and by["SPY261218C00700000"]["has_snapshot"])
check("contrato sin foto", not by["SPY261218P00700000"]["has_snapshot"])
check("foto sin contrato", not by["SPY261127C00700000"]["has_contract"])
check("conversión numérica", by["SPY261218C00700000"]["strike"] == 700.0 and by["SPY261218C00700000"]["day_v"] == 5.0)
check("OI ausente queda None", by["SPY261218P00700000"]["open_interest"] is None)
q = A.quality(rows, {"pages": 1}, {"pages": 1, "duplicates": 0}, "2026-11-25")
check("calidad cuenta huecos", q["contracts_without_snapshot"] == 1 and q["snapshots_without_contract"] == 1 and q["oi_null"] == 1)
check("OI fresco", q["oi_fresh"] is True)
check("OI viejo", A.quality(rows, {}, {}, "2026-11-26")["oi_fresh"] is False)

# 3. Escritura atómica y huella
with tempfile.TemporaryDirectory() as t:
    p = Path(t) / "a" / "SPY.parquet"
    sha, size = A.write_parquet_atomic(rows, p)
    import hashlib
    import pandas as pd
    check("parquet escrito", p.exists() and not p.with_suffix(".parquet.tmp").exists())
    check("huella coincide", hashlib.sha256(p.read_bytes()).hexdigest() == sha and size == p.stat().st_size)
    check("lectura de vuelta", len(pd.read_parquet(p)) == 3)

# 4. Ventanas, incluida media sesión
w = A.windows(day("2026-12-01"), "2026-12-01")
check("pm normal 15:30-15:50", (w["pm"][0].hour, w["pm"][0].minute, w["pm"][1].hour, w["pm"][1].minute) == (15, 30, 15, 50))
w = A.windows(day("2026-11-27", "13:00"), "2026-11-27")
check("pm media sesión 12:30-12:50", (w["pm"][0].hour, w["pm"][0].minute, w["pm"][1].minute) == (12, 30, 50))
check("mañana hasta 09:25", (w["morning"][1].hour, w["morning"][1].minute) == (9, 25))

# 5. Decisión de la mañana
n = datetime(2026, 12, 1, 7, 15, tzinfo=ET)
check("captura con OI fresco", A.morning_should_capture("2026-11-30", "2026-11-30", n))
check("espera OI viejo", not A.morning_should_capture("2026-11-27", "2026-11-30", n))
check("fuerza a las 09:00", A.morning_should_capture("2026-11-27", "2026-11-30", n.replace(hour=9, minute=0)))
check("sin sondeo espera", not A.morning_should_capture(None, "2026-11-30", n))

# 6. Sesiones perdidas: una vez, solo vencidas, nunca si hay captura válida
with tempfile.TemporaryDirectory() as t:
    root = Path(t)
    A.append_jsonl(root / "manifest" / "runs.jsonl",
                   {"kind": "capture", "status": "ok", "trading_date": "2026-12-01", "session": "morning", "underlying": "SPY"})
    cal = {"2026-12-01": day("2026-12-01"), "2026-12-02": day("2026-12-02")}
    now = datetime(2026, 12, 2, 12, 0, tzinfo=ET)
    new = A.mark_missed(root, cal, now, ["SPY"])
    keys = {(r["trading_date"], r["session"]) for r in new}
    check("pierde pm del día 1 y mañana del 2", keys == {("2026-12-01", "pm"), ("2026-12-02", "morning")})
    check("no repite", A.mark_missed(root, cal, now, ["SPY"]) == [])
    check("día previo a la primera captura no cuenta", all(r["trading_date"] >= "2026-12-01" for r in new))

# 7. El archivo no sale del equipo: nada de datos en git y nadie fuera de este módulo lo lee
repo = A.REPO
tracked = subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True).stdout.splitlines()
check("git no guarda parquet de opciones", not [f for f in tracked if "options_archive" in f and not f.endswith(".py")])
users = subprocess.run(["git", "grep", "-l", "OPTIONS_ARCHIVE_DIR"], cwd=repo, capture_output=True, text=True).stdout.split()
allowed = {"scripts/options_archive/archive.py", "scripts/options_archive/gex_check.py",
           "scripts/options_archive/test_archive.py", "CLAUDE.md", ".gitignore"}
check("solo este módulo usa el archivo (nada de payloads LLM)", set(users) <= allowed)

print(f"{ok} ok, {fail} fallos")
sys.exit(1 if fail else 0)
