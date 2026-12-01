"""
Aviso por Telegram cuando la curva de tipos cruza el cero (2026-12-01).

Vigila el 10Y-2Y (T10Y2Y) y el 10Y-3M (T10Y3M) de FRED y avisa una sola vez por
cruce: cuando pasa de positiva a negativa (se invierte) y cuando vuelve de
negativa a positiva (sale de la inversión). La etiqueta de la pestaña principal
(shared/market-macro.js -> curveReading) ya muestra nivel y dirección; esto solo
añade el aviso del cruce.

- Estado en docs/data/curve_cross_state.json: último signo y fecha por serie.
- Primera ejecución (sin estado): guarda el signo actual y no avisa.
- Un valor exactamente 0,00 no cambia el signo guardado.
- Si el envío falla, el estado no se actualiza y se reintenta en el siguiente run.
- Si hay algo que avisar y faltan TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID, sale con
  código 1 (fallo visible en Actions, mismo criterio que check_koncorde_alerts).
- Sin filtro de ruido: si la curva oscila alrededor de 0 avisará en cada cruce.

Uso:
  py -3 scripts/curve_cross_alert.py            # comprueba y avisa
  py -3 scripts/curve_cross_alert.py --dry-run  # imprime, no envía ni guarda
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).parent.parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(Path(__file__).parent))
from notify_telegram import send_telegram  # noqa: E402

FRED_API_BASE = "https://api.stlouisfed.org/fred/series/observations"
STATE_PATH = ROOT / "docs" / "data" / "curve_cross_state.json"
SERIES = {"T10Y2Y": "10Y-2Y", "T10Y3M": "10Y-3M"}


def fetch_series(series_id: str) -> list[tuple[str, float]]:
    """Observaciones de los últimos ~45 días, de más antigua a más reciente."""
    key = os.environ.get("FRED_API_KEY", "").strip()
    if not key:
        raise EnvironmentError("FRED_API_KEY no configurada (.env local o GitHub Secrets)")
    start = (date.today() - timedelta(days=45)).isoformat()
    r = requests.get(FRED_API_BASE, params={
        "series_id": series_id, "api_key": key, "file_type": "json",
        "observation_start": start,
    }, timeout=20)
    r.raise_for_status()
    obs = r.json().get("observations", [])
    return [(o["date"], float(o["value"])) for o in obs if o["value"] != "."]


def sign_of(value: float, previous: str | None) -> str | None:
    if value > 0:
        return "+"
    if value < 0:
        return "-"
    return previous


def value_about_1m_ago(obs: list[tuple[str, float]]) -> tuple[str, float] | None:
    if not obs:
        return None
    target = (date.fromisoformat(obs[-1][0]) - timedelta(days=30)).isoformat()
    older = [o for o in obs if o[0] <= target]
    return older[-1] if older else None


def build_message(label: str, prev: dict, cur_date: str, cur_val: float,
                  month_ago: tuple[str, float] | None) -> str:
    bps = round(cur_val * 100)
    if cur_val < 0:
        head = f"📉 <b>Curva {label} invertida</b>: {bps:+d} pb ({cur_date})"
        note = "Pasa de positiva a negativa."
    else:
        head = f"📈 <b>Curva {label} sale de la inversión</b>: {bps:+d} pb ({cur_date})"
        note = ("Pasa de negativa a positiva. Re-empinarse desde la inversión es la señal "
                "que históricamente ha precedido a las recesiones (con retraso variable).")
    lines = [head, note]
    if prev.get("value") is not None:
        lines.append(f"Última lectura con el otro signo: {round(prev['value'] * 100):+d} pb ({prev.get('date')}).")
    if month_ago:
        lines.append(f"Hace un mes: {round(month_ago[1] * 100):+d} pb ({month_ago[0]}).")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    state = {}
    if STATE_PATH.exists():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    changed = False
    failed = False

    for series_id, label in SERIES.items():
        try:
            obs = fetch_series(series_id)
        except Exception as exc:
            print(f"{series_id}: fallo al leer FRED ({exc})", file=sys.stderr)
            failed = True
            continue
        if not obs:
            print(f"{series_id}: sin observaciones")
            continue
        cur_date, cur_val = obs[-1]
        prev = state.get(series_id) or {}
        new_sign = sign_of(cur_val, prev.get("sign"))
        entry = {"sign": new_sign, "value": cur_val, "date": cur_date}

        if not prev.get("sign"):
            print(f"{series_id}: estado inicial {cur_val:+.2f} ({cur_date}), sin aviso")
            state[series_id] = entry
            changed = True
            continue
        if new_sign == prev["sign"]:
            print(f"{series_id}: {cur_val:+.2f} ({cur_date}), sin cruce")
            if prev.get("date") != cur_date:
                state[series_id] = entry
                changed = True
            continue

        msg = build_message(label, prev, cur_date, cur_val, value_about_1m_ago(obs))
        if args.dry_run:
            print(msg)
            continue
        if not token or not chat_id:
            print("Hay un cruce que avisar pero faltan TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID", file=sys.stderr)
            failed = True
            continue
        if send_telegram(token, chat_id, msg):
            print(f"{series_id}: cruce avisado")
            state[series_id] = entry
            changed = True
        else:
            failed = True

    if changed and not args.dry_run:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
