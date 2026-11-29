"""Registro técnico de eventos: un fichero JSONL al que solo se añaden líneas.

- Cada línea es una transición (provisional, confirmado, invalidado) de un evento.
- Volver a ejecutar con los mismos datos no añade nada: la clave es (event_id, status, transition_bar).
- Si una revisión de los datos hace desaparecer una transición ya registrada, no se borra: se añade
  una línea `retracted` con el motivo `data_revision`. Las transiciones que aparecen nuevas en el pasado se añaden
  con `late=True`. La primera carga de un ámbito va con `backfill=True`.
- Cada línea lleva `effective_date` (la vela a la que se refiere la transición; en una retirada, la de la transición
  retirada) y `recorded_at`/`data_as_of` (cuándo se supo). Una corrección nunca cambia fechas ya escritas.
- `since`: solo se registran (y se pueden retirar) transiciones con vela desde esa fecha. El motor calcula siempre
  sobre la historia completa; el límite solo acota el tamaño del registro.
- El estado actual de cada evento se obtiene reproduciendo el fichero (`replay`).
- Los atributos fijos de cada evento (familia, pivotes, precios, oscilador, intensidad, esquema de velas, fuente…)
  se escriben una vez en `<registro>_events.jsonl`; cada transición solo lleva la clave del evento.

Este registro es la fuente técnica completa. El Screener no lo lee: consume un índice compacto del estado reciente
(`scripts/divergence_scan.py`).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

SCOPE_KEYS = ("ticker", "timeframe", "indicator", "config_hash")
# Campos que van en cada línea de transición; el resto (familia, pivotes, intensidad…) es fijo por evento y se
# escribe una sola vez en `<registro>_events.jsonl`.
TRANSITION_KEYS = SCOPE_KEYS + ("event_id", "status", "reason", "transition_bar", "first_operable_session",
                                 "first_operable_source")


def events_path(path: Path) -> Path:
    return path.with_name(path.stem + "_events.jsonl")


def _key(r: dict) -> tuple:
    return (r["event_id"], r["status"], r["transition_bar"])


def _scope(r: dict) -> tuple:
    return tuple(r.get(k) for k in SCOPE_KEYS)


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def sync(path: Path, computed: list[dict], scopes, data_as_of: str, since: str | None = None) -> dict:
    """Añade al registro las transiciones nuevas de `computed` para los ámbitos evaluados en esta pasada.

    `scopes`: un dict o una lista de dicts con las claves de SCOPE_KEYS. Solo se retiran transiciones de esos
    ámbitos: un ticker que hoy no se pudo descargar no pierde nada."""
    scopes = [scopes] if isinstance(scopes, dict) else list(scopes)
    wanted_scopes = {tuple(s.get(k) for k in SCOPE_KEYS) for s in scopes}
    rows = load(path)
    in_scope = [r for r in rows if _scope(r) in wanted_scopes]
    retracted = {(r["event_id"], r["retracts"][0], r["retracts"][1])
                 for r in in_scope if r["status"] == "retracted"}
    live_rows = [r for r in in_scope if r["status"] != "retracted" and _key(r) not in retracted]
    have = {_key(r) for r in live_rows}
    want = {_key(r): r for r in computed if since is None or r["transition_bar"] >= since}
    last_bar: dict[tuple, str] = {}
    for r in live_rows:
        s = _scope(r)
        last_bar[s] = max(last_bar.get(s, ""), r["transition_bar"])
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new = []
    for k, r in want.items():
        if k in have:
            continue
        s = _scope(r)
        lb = last_bar.get(s)
        new.append({**{c: r.get(c) for c in TRANSITION_KEYS}, "effective_date": r["transition_bar"],
                    "recorded_at": now, "data_as_of": data_as_of,
                    "late": lb is not None and r["transition_bar"] < lb, "backfill": lb is None})
    gone = sorted(have - set(want))
    by_key = {_key(r): r for r in live_rows}
    for k in gone:
        src = by_key[k]
        new.append({**{c: src.get(c) for c in SCOPE_KEYS}, "event_id": k[0], "status": "retracted",
                    "retracts": [k[1], k[2]], "reason": "data_revision", "transition_bar": data_as_of,
                    "effective_date": k[2], "recorded_at": now, "data_as_of": data_as_of})
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        ep = events_path(path)
        known = {json.loads(line)["event_id"] for line in ep.open(encoding="utf-8")} if ep.exists() else set()
        static = {}
        for r in computed:
            if r["event_id"] not in known and r["event_id"] not in static:
                static[r["event_id"]] = {k: v for k, v in r.items() if k not in TRANSITION_KEYS or k in SCOPE_KEYS
                                         or k == "event_id"}
        need = {r["event_id"] for r in new if r["status"] != "retracted"}
        with ep.open("a", encoding="utf-8", newline="\n") as f:
            for eid in sorted(need & set(static)):
                f.write(json.dumps({**static[eid], "recorded_at": now}, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":")) + "\n")
        with path.open("a", encoding="utf-8", newline="\n") as f:
            for r in new:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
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
