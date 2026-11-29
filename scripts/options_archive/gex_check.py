"""Comprobación técnica mínima: ¿se puede ejecutar el motor GEX actual sobre el archivo?

No es un estudio ni sustituye al cálculo en producción (scripts/gex_diy_snapshot.py). Reconstruye
las filas que ese motor espera (strike, lado, OI, IV, plazo) a partir de un Parquet del archivo,
con la misma IV plana de la curva VIX guardada en la captura, y llama a las mismas funciones
(gex_pilot.find_gamma_flip, gex_diy_snapshot.iv_for_days). Informa de los campos que faltan.

    py -3 scripts/options_archive/gex_check.py --date 2026-11-28 --session adhoc [--underlyings SPX,QQQ]

Salida: por pantalla y en <OPTIONS_ARCHIVE_DIR>/checks/gex_check_<fecha>_<sesión>.json (privado).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive as A  # noqa: E402

REPO = A.REPO
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "research" / "gex_monitor_pilot"))
import gex_diy_snapshot as G  # noqa: E402  (solo constantes y funciones puras)
from gex_pilot import find_gamma_flip  # noqa: E402

REQUIRED = ["symbol", "type", "strike", "expiration_date", "open_interest", "open_interest_date",
            "multiplier", "root_symbol", "captured_utc", "und_yahoo_price", "und_yahoo_ts",
            "ctx_vix9d", "ctx_vix", "ctx_vix3m", "ctx_vxn"]
CTX = {9: "ctx_vix9d", 30: "ctx_vix", 93: "ctx_vix3m"}


def check_one(path: Path, und: str) -> dict:
    import pandas as pd
    df = pd.read_parquet(path)
    out = {"underlying": und, "rows": len(df)}
    missing = [c for c in REQUIRED if c not in df.columns]
    out["missing_columns"] = missing
    if missing:
        out["status"] = "missing_fields"
        return out
    first = df.iloc[0]
    curve = {d: float(first[c]) / 100 for d, c in CTX.items() if pd.notna(first[c])}
    scale = 1.0
    if und in G.IV_SCALE_INDEX and pd.notna(first["ctx_vxn"]) and 30 in curve:
        scale = (float(first["ctx_vxn"]) / 100) / curve[30]
    spot = float(first["und_yahoo_price"]) if pd.notna(first["und_yahoo_price"]) else None
    cap = datetime.fromisoformat(str(first["captured_utc"])).astimezone(A.ET)
    c = df[df["has_contract"]]
    am = c["root_symbol"].isin(A.AM_SETTLED_ROOTS) & (c["root_symbol"] == und)
    rows, skipped_oi = [], 0
    for r in c.itertuples(index=False):
        if pd.isna(r.open_interest) or r.open_interest <= 0:
            skipped_oi += 1
            continue
        # Igual que el motor actual: vencimiento a las 16:00 ET para todos los contratos.
        expiry = datetime.fromisoformat(r.expiration_date).replace(hour=16, tzinfo=A.ET)
        days = (expiry - cap).total_seconds() / 86400
        if days <= 0 or days > G.HORIZON_DAYS:
            continue
        rows.append({"expiry": r.expiration_date, "side": r.type, "strike": float(r.strike), "oi": float(r.open_interest),
                     "iv": G.iv_for_days(curve, max(days, 1.0)) * scale, "t_years": days / 365})
    out.update({
        "spot": spot, "spot_ts": str(first["und_yahoo_ts"]), "captured_et": cap.isoformat(timespec="minutes"),
        "vix_curve": curve, "iv_scale": round(scale, 4),
        "multipliers": sorted({float(x) for x in c["multiplier"].dropna()}),
        "multiplier_not_100": int((c["multiplier"] != 100).sum()),
        "oi_dates": {str(k): int(v) for k, v in c["open_interest_date"].value_counts(dropna=False).head(3).items()},
        "contracts_oi_missing_or_zero": skipped_oi,
        "am_settled_contracts_treated_as_pm": int(am.sum()),
        "per_contract_iv_available_pct": round(100 * df["iv"].notna().sum() / max(int(df["has_snapshot"].sum()), 1), 1),
        "rows_for_engine": len(rows),
    })
    if spot is None or 30 not in curve:
        out["status"] = "missing_spot_or_vix"
        return out
    flip = find_gamma_flip(rows, spot, G.GRID_PCT, G.GRID_STEP_PCT) if rows else None
    out["gamma_flip"] = round(flip, 2) if flip else None
    out["distance_to_flip_pct"] = round((spot - flip) / spot * 100, 3) if flip else None
    out["min_contracts_rule"] = G.MIN_CONTRACTS.get(und)
    out["status"] = "ok" if flip else "no_crossing"
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--underlyings")
    a = ap.parse_args(argv)
    env = A._load_env()
    root = A.archive_root(env)
    unds = [x.strip().upper() for x in a.underlyings.split(",")] if a.underlyings else A.underlyings(env)
    res = []
    for u in unds:
        p = A.chain_path(root, a.date, a.session, u)
        res.append(check_one(p, u) if p.exists() else {"underlying": u, "status": "no_file"})
    for r in res:
        print(json.dumps(r, ensure_ascii=False, default=str))
    outp = root / "checks" / f"gex_check_{a.date}_{a.session}.json"
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0 if all(r.get("status") == "ok" for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
