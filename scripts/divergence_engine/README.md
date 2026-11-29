# Divergence Engine V1 (2026-11-29)

Fase 2 de `wiki/RESOLUCION_AUDITORIA_EXTERNO_V1.md`. Contiene el núcleo y las pruebas. Es solo descriptivo: no
genera recomendaciones, no alimenta ninguna cartera ni el pipeline, y no tiene interfaz (eso es la fase 3).

## Piezas

| Módulo | Qué hace |
|---|---|
| `bars.py` | Velas D/3D/W/M cerradas a partir de diarias cerradas y ajustadas |
| `pivots.py` | Pivotes fractales causales: candidato, confirmado o invalidado. Se pueden reutilizar para soportes, resistencias y estructuras |
| `oscillators.py` | Adaptadores de MACD (línea e histograma), RSI, OBV, MFI, azul de Koncorde y RS frente a un índice |
| `detector.py` | Emparejamiento, cuatro familias, estados, intensidad, coordenadas y confluencia |
| `registry.py` | JSONL al que solo se añaden líneas: deduplicación, retiradas por revisión de datos y reproducción del estado |
| `config.py` | Parámetros y huella; `ALGO_VERSION = div-v1.0` |

Uso: `analyze(daily_df, "NVDA", timeframes=("D","3D","W"), indicators=("macd_line","rsi","obv"))` devuelve las
transiciones; `registry.sync(path, transiciones, ámbito, data_as_of)` las registra.
Pruebas: `py -3 scripts/test_divergence_engine.py` (13; unos 45 s, con la regresión contra Trullás).

## Método (V1)

- **Pivotes:**
  - mínimo candidato = estrictamente menor que las `left` barras anteriores;
  - se confirma a las `right` barras si nada lo rompe;
  - empates: con `first` cuenta el primer punto de una meseta; con `unique`, una meseta no es pivote (lo que hace
    Trullás);
  - máximos: lo mismo con el signo cambiado;
  - precio: cierre por defecto, o `hl` (mínimo/máximo de la vela).
- **Emparejamiento:**
  - se compara el oscilador en las barras de los pivotes de precio;
  - cada pivote b se compara con los `max_lookback_pivots` pivotes anteriores del mismo tipo que ya estaban
    confirmados al cierre de b;
  - distancia entre max(min_bars, right) y max_bars;
  - por defecto, el precio no puede cruzar la recta entre los dos pivotes (`require_clean_price_line`);
  - como todo se decide con datos hasta b, los pares no cambian después.
- **Familias:** regular alcista (mínimo más bajo en precio, más alto en el oscilador), oculta alcista, regular
  bajista y oculta bajista.
- **Estados:**
  - provisional desde la barra b;
  - confirmado a las `right` barras;
  - invalidado: `pivot_superseded` si b se rompe antes de confirmarse, o `pivot_broken` si después un cierre
    rompe su precio.
  - Cada transición se registra con la barra en que ocurre.
- **Intensidad (descriptiva):** barras entre pivotes, cambio de precio en %, cambio del oscilador y ese cambio
  dividido entre la desviación del oscilador en las 252 barras previas a b.
- **Confluencia:** cuántos indicadores muestran la misma familia en el mismo par de pivotes. Es un recuento, no una
  probabilidad.
- **Registro:**
  - campos: identificador estable del evento (algoritmo, huella de la configuración, ticker, temporalidad,
    indicador, familia y fechas de los pivotes), fechas, precios y valores del oscilador de los dos pivotes
    (las coordenadas del gráfico), barra de la transición, primera sesión operable (siguiente día hábil, sin
    descontar festivos), fuente, versión y configuración;
  - al registrar se añaden `recorded_at` y `data_as_of`.
  - Una revisión de los datos no reescribe nada: añade `retracted`, y los eventos nuevos en el pasado van con
    `late`.

**Previsto, no hecho:**
- emparejar pivotes independientes de precio y oscilador dentro de una tolerancia;
- divergencias por pendientes;
- FlowScore/EarlyFlow (falta resolver la reproducibilidad de su serie);
- registro de índices de referencia para RS fuera de EE.UU.

## Lo que garantizan las pruebas

- Las cuatro familias, coordenadas y estados, incluidos `pivot_superseded` y `pivot_broken`.
- Empates, extremos consecutivos y pivote abierto al final de la serie.
- Velas no cerradas fuera (semana a medias, mes en curso) y 3D anclado: añadir sesiones no cambia los bloques.
- Serie incompleta (huecos NaN) sin errores.
- Pasada completa ≡ reconstrucción barra a barra, recalculando el oscilador solo con datos hasta t: RSI, MACD y OBV,
  dos series cada uno.
  - Comprobado que la prueba falla con un oscilador que mira al futuro (media centrada).
- Invariancia de prefijo (cuatro cortes) y estado en t igual al último registro hasta t.
- Determinismo; split ajustado (precio ×1/3, volumen ×3) sin cambios en los eventos; cambiar un parámetro cambia
  los identificadores.
- Registro: volver a ejecutar no duplica; una revisión retira sin reescribir; la reproducción da el estado
  recalculado.
- **Regresión contra Trullás:** 117 tickers, 2019-2026. Las 629 parejas que pasan la puerta MACD de Trullás son
  exactamente los eventos confirmados del motor (configuración `unique`, pivote anterior inmediato, swing ≥ 3 %).

## Lo que conviene saber

- **Volumen de eventos** (NVDA, 7,5 años en diario, MACD + RSI + OBV):
  - 213 divergencias confirmadas, de las que 187 se rompen después;
  - 703 provisionales invalidadas por un mínimo nuevo: en una caída larga cada mínimo es candidato hasta el día
    siguiente;
  - en total, unas 1,6 líneas de registro por ticker y día en D+3D+W.
- **Calentamiento de 100 barras** por temporalidad (`research/indicator_parity_v1`): el mensual necesita unos 9 años
  de historia (`period="max"`).
- **Dependencia del inicio de la serie:** MACD y RSI dependen muy poco de dónde empieza la serie; tras 100 barras, la
  diferencia es inferior a 0,15. OBV no depende, porque solo se comparan diferencias. Para un registro continuo
  conviene descargar siempre desde una fecha fija. Si cambia, el registro lo trata como una revisión.
- **El 3D no es el de `koncorde_data.json`:** ese ancla el último bloque en la última sesión y redibuja su 3D cada
  día.
- **RSI:** se usa el de Wilder sin redondear, el mismo algoritmo que `calcRSI`. Ni el de `/api/quote` (entero) ni el
  del PCS (medias simples).
- **Licencias:** no se ha copiado código externo. Cribado de `rsi-divergence-detector` 0.1.0 (PyPI, BSD-3-Clause; los
  metadatos dicen también MIT):
  - busca los picos con `scipy.find_peaks` sobre la serie entera y fija el umbral con la volatilidad y el precio de
    la última barra, así que todo el pasado cambia con cada dato nuevo, y no tiene fecha de confirmación;
  - solo se toma la idea de emparejar pivotes de precio y RSI por cercanía en el tiempo y de forma monótona, para la
    segunda modalidad futura.
