"""Configuración del Divergence Engine y su huella.

La huella (`config_hash`) entra en el identificador de cada evento: cambiar un parámetro crea eventos nuevos,
nunca reescribe los ya registrados.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

ALGO_VERSION = "div-v1.1"

FAMILIES = ("regular_bullish", "hidden_bullish", "regular_bearish", "hidden_bearish")
BULLISH = ("regular_bullish", "hidden_bullish")
BEARISH = ("regular_bearish", "hidden_bearish")


@dataclass(frozen=True)
class EngineConfig:
    # Pivotes
    left: int = 5                 # barras a la izquierda (estrictamente más altas/bajas)
    right: int = 5                # barras a la derecha hasta confirmar
    tie_policy: str = "first"     # "first": el primer extremo de una meseta; "unique": sin empates (como Trullás)
    price_source: str = "close"   # "close" o "hl" (low para mínimos, high para máximos)
    # Emparejamiento
    max_lookback_pivots: int = 3  # con cuántos pivotes anteriores del mismo tipo se compara
    min_bars: int = 5             # distancia mínima entre pivotes (en barras de la temporalidad)
    max_bars: int = 120           # distancia máxima
    require_clean_price_line: bool = True   # el precio no cruza la recta entre los dos pivotes
    min_price_change_pct: float = 0.0       # cambio mínimo de precio entre pivotes (Trullás: 3 %)
    allow_equal: bool = False     # ¿cuenta un empate exacto como mínimo más bajo / máximo más alto?
    families: tuple = FAMILIES
    # Indicadores
    warmup: int = 0               # barras iniciales extra sin pivotes; el calentamiento propio de cada indicador
                                  # está en oscillators.MIN_HISTORY (el oscilador vale NaN hasta entonces)
    intensity_window: int = 252   # ventana (causal) para normalizar el cambio del oscilador
    # Invalidación tras confirmar: alcista si un cierre rompe el mínimo del pivote b; bajista, el máximo
    invalidate_on_break: bool = True
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["families"] = list(self.families)
        return d

    def config_hash(self) -> str:
        blob = json.dumps({"algo": ALGO_VERSION, **self.to_dict()}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]
