# Incidencia: RSI14_PCS_LEGACY frente a RSI14_WILDER (abierta 2026-11-29)

Estado: **abierta, sin corregir** (resolución del usuario del 2026-11-29). No se modifica el PCS ni se estudia el
rendimiento de las dos versiones. Sustituirla requiere una decisión aparte.

## Las dos fórmulas

| Nombre | Fórmula | Dónde |
|---|---|---|
| **RSI14_PCS_LEGACY** | Medias **simples** de las ganancias y pérdidas de las 14 últimas sesiones (`rolling(14).mean()`), RSI = 100 − 100/(1+G/P). Sin pérdidas y con ganancias: 100; sin ninguna de las dos: 50 en la reconstrucción y nulo en vivo. Es el RSI de Cutler | `scripts/pcs_calculator.py → fetch_daily_metrics()` y `scripts/reconstruct_extension_risk_historical.py → _rsi14()` |
| **RSI14_WILDER** | Semilla = media simple de los 14 primeros cambios y después suavizado recursivo (prev·13 + actual)/14 | `shared/quote-lib.js calcRSI` (/api/quote, Screener), `relative_flow_lib`, `backtest/src`, Trullás (ewm α=1/14), Koncorde, Divergence Engine |

El comentario de `pcs_calculator.py` decía «standard Wilder». Ya está corregido; el código no se ha tocado.

## Diferencia medida

Medida en `research/indicator_parity_v1/` sobre 117 tickers y 656 sesiones cada uno, contra el Wilder de JS:

- diferencia mediana de 5,6 puntos, p99 de 22,8 y máxima de 57,6;
- se sitúa en un lado distinto del umbral el 4,5 % de los días con 78, el 1,9 % con 85 y el 8,9 % con 70;
- está dentro o fuera de la banda 45-65 de forma distinta el 26 % de los días.

## Qué usa la versión LEGACY

**Módulos y umbrales:**
- **`extension_risk`** (pcs_calculator): RSI > 85 suma 2 puntos y RSI > 78 suma 1. Llega a `ai_candidates.json`,
  al payload de los modelos (`extension_risk`, `extension_points`, `extension_flags`), a `shadow_picks.jsonl` y a
  las vistas del dashboard. Es un campo de observación: **no entra en el valor del PCS.**
- **`daily_signals.rsi_14`** en `ai_candidates.json`, que lee `force_analyze.py` para el prompt.
- **Ranking Score, bucket Entry Quality** (`ranking_score_calculator.score_rsi_zone`, banda 45-65): influye en
  `candidate_ranking_score_shadow`, y por tanto en la selección de `RANKING_SHADOW_EXPERIMENTAL` y en la baseline
  `entry_quality_score`.

**Estudios:**
- **Ranking Score Fase 1** (`ranking_score_fase1_analysis.py`): lee `rsi_14` de
  `extension_risk_reconstructed.jsonl`, generado con la misma fórmula LEGACY. Por tanto, es coherente con lo que se
  calculó en vivo.
- **`extension_risk_reconstructed.jsonl`**: validado contra 4 picks en vivo con coincidencia exacta, porque ambos
  usan LEGACY.

**Lo que NO lo usa:**
- el valor del PCS (los componentes A-F no leen `rsi_14`);
- el `rot_score` y el backtest (`backtest/src/rotation`, Wilder);
- el Screener y `/api/quote` (Wilder de JS);
- Trullás, Koncorde y Cruce Rojo D (`konc_d_rsi14`, Wilder);
- el Divergence Engine.

## Qué se conserva

- Los resultados y configuraciones de los estudios anteriores siguen válidos tal como se hicieron: en ellos «RSI
  14» significa RSI14_PCS_LEGACY.
- El preregistro del Ranking Score V0 se congeló con esta definición.
- Cualquier estudio nuevo que mezcle ambos RSI debe nombrar cuál usa.

## Si algún día se sustituye

Habría que decidir, como cambio aparte:
- si `extension_risk` y el Ranking Score cambian de versión;
- cómo se trata el corte histórico, porque `shadow_picks.jsonl` y los reconstruidos quedarían con dos definiciones;
- si los umbrales 78/85 y 45-65 se mantienen.
