"""Motor de pivotes causal (fractales), reutilizable para divergencias, soportes y estructuras.

Un mínimo en la barra i:
- **candidato** desde el cierre de la barra i si es estrictamente menor que las `left` barras anteriores;
- **confirmado** al cierre de la barra i + right si ninguna de las `right` barras siguientes es menor
  (política "first": un empate no lo anula, así que en una meseta vale el primer extremo) o menor o igual
  (política "unique": como `trullas_lib.find_pivots_low`, una meseta no da pivote);
- **invalidado** en la primera barra posterior, dentro de esas `right`, que lo rompe.

Los máximos son lo mismo sobre la serie cambiada de signo. Nada usa datos posteriores a la barra en que se
evalúa: el estado en la barra t solo depende de x[0..t].
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Pivot:
    index: int          # barra del extremo
    kind: str           # "low" | "high"
    value: float        # precio del extremo
    status: str         # "confirmed" | "invalidated" | "open" (aún sin las `right` barras)
    end_index: int      # barra en que se confirmó o invalidó; para "open", la última barra disponible


def _breaks(v: float, ref: float, tie_policy: str) -> bool:
    if np.isnan(v):
        return False
    return v <= ref if tie_policy == "unique" else v < ref


def find_pivots(values: np.ndarray, kind: str, left: int, right: int, tie_policy: str = "first",
                upto: int | None = None) -> list[Pivot]:
    """Pivotes de `kind` con los datos hasta la barra `upto` (incluida; por defecto, toda la serie)."""
    x = np.asarray(values, dtype=float)
    if kind == "high":
        x = -x
    n = len(x) if upto is None else upto + 1
    out: list[Pivot] = []
    for i in range(left, n):
        xi = x[i]
        if np.isnan(xi):
            continue
        lw = x[i - left:i]
        if np.isnan(lw).any() or not np.all(lw > xi):
            continue
        status, end = "open", n - 1
        for k in range(i + 1, min(i + right, n - 1) + 1):
            if _breaks(x[k], xi, tie_policy):
                status, end = "invalidated", k
                break
        else:
            if i + right <= n - 1:
                status, end = "confirmed", i + right
        out.append(Pivot(i, kind, float(values[i]), status, end))
    return out


def pivots_from_unique(values: np.ndarray, left: int, right: int) -> list[int]:
    """Índices de mínimos confirmados con la política "unique" (para la regresión con Trullás)."""
    return [p.index for p in find_pivots(values, "low", left, right, "unique") if p.status == "confirmed"]
