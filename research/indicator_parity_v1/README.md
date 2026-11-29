# Contraste de indicadores Python frente a JS (2026-11-29)

Paso previo al Divergence Engine (`wiki/RESOLUCION_AUDITORIA_EXTERNO_V1.md`, §2). Solo documenta y mide: **no se ha
unificado ni cambiado ninguna implementación.**

- **Datos:** `research/trullas_divergence_backtest_v1/ohlcv_cache.json`. Son los 117 tickers del Portfolio Tracker,
  recortados a las últimas 756 sesiones, igual que lo que descargan `/api/quote` y los scripts.
- **Calentamiento:** se descartan las 100 primeras barras de la ventana.
- **Series JS:** el código de producción (`shared/quote-lib.js`) llamado sobre cada prefijo (`js_series.js`). Es lo
  que habría devuelto `/api/quote` ese día.
- **Ejecución:** `py -3 research/indicator_parity_v1/audit.py`. Resultados en `results.json`.

## Inventario

| Indicador | Implementación | Fórmula e inicio |
|---|---|---|
| RSI | `shared/quote-lib.js calcRSI` (/api/quote, Screener) | Wilder; semilla = media simple de los 14 primeros cambios; **redondeado a entero** |
| RSI | `shared/relative-lib.js calcRSI`, `relative_flow_lib.wilder_rsi_expanding` | El mismo, sin redondear |
| RSI | `backtest/src/rotation/indicators.rsi_wilder_explicit` | Réplica del de JS |
| RSI | `trullas_lib.rsi`, `indicators.rsi` | ewm α=1/14 desde el primer cambio (otra semilla) |
| RSI | `koncorde_calculator._rsi` | Wilder con la semilla desplazada una barra (incluye un cambio 0); dentro de Koncorde se aplica a ohlc4, no al cierre |
| RSI | `pcs_calculator.fetch_daily_metrics`, `reconstruct_extension_risk_historical._rsi14` | **Medias simples de 14 barras** (RSI de Cutler), pese a que el comentario dice «Wilder estándar» |
| MACD | `quote-lib.js calcMACD` | EMA 12/26/9 con semilla SMA; redondeo a 4-5 cifras |
| MACD | `indicators.macd_sma_seeded` | Réplica del de JS |
| MACD | `trullas_lib.macd_full`, `indicators.macd` | ewm sin semilla (`adjust=False`) |
| OBV | `quote-lib.js calcOBV`, `indicators.obv` | Acumulado desde 0, con signo del cambio de cierre |
| MFI | `koncorde_calculator._mfi` | Solo Python (hlc3, 14). Sin homólogo JS |

## Resultados (medias por ticker; «máx» es el máximo de todos)

| Variante frente a JS (RSI sin redondear / MACD) | Dif. mediana | Dif. máx. | Umbral 70 distinto | Banda 45-65 distinta | Pivotes iguales (Jaccard) |
|---|---|---|---|---|---|
| RSI réplicas (backtest, Relative Flow) | 0 | 0 | 0 % | 0 % | 1,00 |
| RSI Trullás / ewm | 0 | 0,14 | 0 % | 0 % | 0,99 |
| RSI Koncorde (sobre cierre) | 0 | 0,015 | 0 % | 0 % | 0,99 |
| RSI de /api/quote (entero) | 0,25 | 0,5 | 0,5 % | 2,4 % | **0,81** |
| **RSI del PCS** | **5,6** | **57,6** | **8,9 %** | **26 %** | **0,22** |
| MACD histograma / línea (semilla SMA o ewm) | ≈0 | 1,5 % de la escala | signo distinto 0 % | — | cruces 0,999-1,00 |
| OBV | 0 | 0 | — | — | — |

**Regresión de Trullás.** De 4 296 pares de pivotes consecutivos, al calcular con el MACD y el RSI de JS cambian 2
(en 2 tickers). Las 195 señales que pasan la puerta MACD son las mismas.

## Conclusiones

1. **Variantes de Wilder (RSI) y semilla del MACD:** pasadas 100 barras dan los mismos umbrales, cruces y señales. Se
   pueden mantener las dos sin riesgo. Tolerancia de referencia: RSI 0,5 puntos; MACD 1 % de la mediana de |línea|.
   La diferencia se concentra en el calentamiento: cualquier serie nueva debe descartar las primeras ~100 barras.
2. **El RSI de `/api/quote` está redondeado a entero.** Para los umbrales vale, pero para buscar pivotes no: los
   empates por el redondeo cambian el 19 % de los pivotes. El Divergence Engine no debe usar ese campo.
3. **El RSI del PCS es otro indicador:** medias simples, no Wilder. Afecta a:
   - `extension_risk` (puntos por RSI > 78 y > 85): discrepa el 4,5 % y el 1,9 % de los días;
   - el bucket Entry Quality del Ranking Score (banda 45-65): discrepa el 26 %.
   No se cambia: alteraría el PCS, el Ranking Score preregistrado y la reconstrucción histórica. Queda como incidencia
   para decidir aparte.
4. **El OBV de `backtest/src` es compatible** con el de JS (idéntico): el motor puede reutilizarlo.
5. **MFI y Koncorde** solo existen en Python; el dashboard lee el resultado ya calculado. No hay nada que contrastar.

Nota: en `scripts/` sigue la copia en conflicto de Dropbox de `trullas_lib.py` (24-sep-2026). Comparada el
2026-11-29, es un subconjunto estricto del fichero actual: ninguna línea suya falta en `trullas_lib.py` (al
actual le sobran 108, de `RETR_ENTRY_LOW_FLEX`, `FIRST_ACTIONABLE_OFFSET` y el fallo de MACD). No contiene
trabajo por recuperar. Se conserva hasta que se decida otra cosa.
