"""Registro de eventos: un fichero JSONL al que solo se añaden líneas.

- Cada línea es una transición (provisional, confirmado, invalidado) de un evento.
- Volver a ejecutar con los mismos datos no añade nada: la clave es (event_id, status, transition_bar).
- Si una revisión de los datos hace desaparecer una transición ya registrada, no se borra: se añade
  una línea `retracted` con el motivo `data_revision`. Lo mismo para las que aparecen nuevas en el pasado:
  se añaden con `late=True`.
- El estado actual de cada evento se obtiene reproduciendo el fichero (`replay`).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


def _key(r: dict) -> tuple:
    return (r["event_id"], r["status"], r["transition_bar"])


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def sync(path: Path, computed: list[dict], scope: dict, data_as_of: str) -> dict:
    """Añade al registro las transiciones nuevas de `computed` para el ámbito `scope`
    (p. ej. {"ticker": "NVDA", "timeframe": "D", "indicator": "rsi", "config_hash": "..."}).
    Devuelve un resumen de lo añadido."""
    rows = load(path)
    in_scope = [r for r in rows if all(r.get(k) == v for k, v in scope.items())]
    retracted = {(r["event_id"], r["retracts"][0], r["retracts"][1])
                 for r in in_scope if r["status"] == "retracted"}
    have = {_key(r) for r in in_scope if r["status"] != "retracted"} - retracted
    want = {_key(r): r for r in computed}
    last_bar = max((r["transition_bar"] for r in in_scope if r["status"] != "retracted"), default=None)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new = []
    for k, r in want.items():
        if k in have:
            continue
        late = last_bar is not None and r["transition_bar"] < last_bar
        new.append({**r, "recorded_at": now, "data_as_of": data_as_of, "late": late})
    for k in sorted(have - set(want)):
        new.append({**scope, "event_id": k[0], "status": "retracted", "retracts": [k[1], k[2]],
                    "reason": "data_revision", "transition_bar": data_as_of,
                    "recorded_at": now, "data_as_of": data_as_of})
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            for r in new:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
    return {"added": sum(r["status"] != "retracted" for r in new),
            "retracted": sum(r["status"] == "retracted" for r in new),
            "late": sum(bool(r.get("late")) for r in new)}


def replay(rows: list[dict]) -> dict[str, dict]:
    """Último estado vigente de cada evento (las transiciones retiradas no cuentan)."""
    retracted = {(r["event_id"], r["retracts"][0], r["retracts"][1]) for r in rows if r["status"] == "retracted"}
    state: dict[str, dict] = {}
    for r in rows:
        if r["status"] == "retracted" or _key(r) in retracted:
            continue
        cur = state.get(r["event_id"])
        if cur is None or (r["transition_bar"], _rank(r["status"])) >= (cur["transition_bar"], _rank(cur["status"])):
            state[r["event_id"]] = r
    return state


def _rank(status: str) -> int:
    return {"provisional": 0, "confirmed": 1, "invalidated": 2}.get(status, -1)
