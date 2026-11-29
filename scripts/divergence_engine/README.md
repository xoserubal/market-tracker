# Divergence Engine V1 (2026-11-29, `div-v1.2`)

Fases 2 y 3 de `wiki/RESOLUCION_AUDITORIA_EXTERNO_V1.md`: núcleo, generador, gráfico (Technical Explorer) y filtros
del Screener. Es solo descriptivo: no genera recomendaciones ni alimenta ninguna cartera, y no está en el pipeline
de GitHub (ver «Dónde viven los datos»).

## Piezas

| Módulo | Qué hace |
|---|---|
| `bars.py` | Velas D/3D/W/M cerradas a partir de diarias cerradas y ajustadas |
| `pivots.py` | Pivotes fractales causales: candidato, confirmado o invalidado. Se pueden reutilizar para soportes, resistencias y estructuras |
| `oscillators.py` | Adaptadores de MACD (línea e histograma), RSI, OBV, MFI, azul de Koncorde y RS frente a un índice |
| `detector.py` | Emparejamiento, cuatro familias, estados, intensidad, coordenadas y confluencia |
| `registry.py` | JSONL al que solo se añaden líneas: deduplicación, retiradas por revisión de datos y reproducción del estado |
| `config.py` | Parámetros y huella; `ALGO_VERSION = div-v1.2` |
| `sessions.py` | Primera sesión operable con el calendario real de cada bolsa (`exchange_calendars`) |
| `../divergence_scan.py` | Pasada sobre el universo del Portfolio Tracker: registro técnico, índice compacto y detalle por ticker |
| `../../shared/technical-explorer.jsx` | Gráfico (lightweight-charts) que dibuja los eventos del motor; no recalcula nada |
| `../../shared/screener-lib.js` | Screener «Divergencias (motor)» y `divMatch` (criterios del panel) |

Uso: `analyze(daily_df, "NVDA", timeframes=("D","3D","W"), indicators=("macd_line","rsi","obv"))` devuelve las
transiciones; `registry.sync(path, transiciones, ámbito, data_as_of)` las registra.
Pruebas: `py -3 scripts/test_divergence_engine.py` (17; unos 45 s, con la regresión contra Trullás),
`py -3 scripts/test_divergence_integration.py --http` (22: generador → índice/detalle → filtros JS → rutas HTTP,
Journal y acceso solo local) y `node scripts/test_journal.js` (35).
Generador: `py -3 scripts/divergence_scan.py` (todo el universo) o `--tickers NVDA,JD`; `--no-fetch` reutiliza la
caché de precios.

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
- **Intensidad (descriptiva):**
  - barras entre pivotes, cambio de precio en % y cambio del oscilador;
  - |z| = ese cambio dividido entre la desviación típica del oscilador en las velas hasta b (como mucho 252, b
    incluida, y solo las que tienen valor);
  - con menos de 252 se usa la historia disponible; con menos de 20 valores, |z| queda vacío (N/D).
- **Confluencia:** cuántos indicadores muestran una divergencia de la misma familia, en la misma temporalidad y con
  el **mismo pivote B**.
  - El pivote A puede ser distinto en cada indicador, así que no es coincidencia del mismo segmento A-B.
  - El estado (provisional, confirmada, invalidada, vigente) depende solo del pivote B del precio, igual para todos
    los indicadores, así que el índice y el gráfico dan la misma cifra.
  - Es un recuento, no una probabilidad.
- **Registro:**
  - campos: identificador estable del evento (algoritmo, huella de la configuración, ticker, temporalidad,
    indicador, familia y fechas de los pivotes), fechas, precios y valores del oscilador de los dos pivotes
    (las coordenadas del gráfico), barra de la transición, primera sesión operable (calendario real de la bolsa;
    ver `sessions.py`) y su fuente, fuente de datos, versión y configuración;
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

- **Volumen y coste** (primera pasada real, 2026-11-29: 134 tickers, D/3D/W/M, 6 indicadores, Yahoo desde 2000):
  - 2,1 millones de transiciones calculadas; 123 730 desde 2026-01-01 entran en el registro técnico. El 45 % son
    provisionales que un extremo nuevo invalida antes de confirmarse (en una caída larga, cada mínimo es candidato hasta
    el día siguiente);
  - tiempos: unos 6 min de cálculo y unos 10 s de descarga; ~2,7 s por ticker. Memoria: unos 2 GB si se acumulan
    todas las transiciones; ahora solo se acumulan las que se registran;
  - tamaños:
    - índice: 1,3 MB;
    - detalle: 65 MB en total, unos 490 KB por ticker, que se cargan de uno en uno;
    - registro de la carga inicial (11 meses): 43 MB de transiciones y 36 MB de atributos;
    - a partir de ahí, del orden de 100 MB al año, según el mercado.
  - Repetir la pasada con los mismos datos añade 0 líneas (comprobado con los 134 tickers).
- **Casi todo activo tiene alguna divergencia:** con 6 indicadores, 4 familias y comparación con los 3 pivotes
  anteriores, 128 de 134 tickers tienen alguna confirmada y vigente si se juntan todas las temporalidades.
  Lo que discrimina es combinar criterios. Por ejemplo, el 2026-11-29:
  - solo D: 64;
  - regulares en D: 33;
  - regular alcista en D con 2 o más familias informativas: 10;
  - regular alcista en D/W con 3 familias: 1.
- **Historia mínima por indicador** (`oscillators.MIN_HISTORY`, medida el 2026-11-29): RSI 85 velas, MFI 15,
  MACD 120 (histograma 110), azul de Koncorde 130, OBV 2, RS 1. Es la barra a partir de la cual mover el inicio de la
  serie 300 velas (60 en semanal) cambia el valor menos de 0,5 puntos (o del 1 % de la mediana de |MACD|), percentil
  99 de los 117 tickers. Antes de esa vela el oscilador es NaN: ese indicador queda N/D en esa temporalidad, sin
  excluir el activo ni rellenar nada. Con 7 años de datos, el mensual tiene RSI, MFI y OBV pero no MACD ni Koncorde.
- **Dependencia del inicio de la serie:** MACD y RSI dependen muy poco de dónde empieza la serie; tras 100 barras, la
  diferencia es inferior a 0,15. OBV no depende, porque solo se comparan diferencias. Para un registro continuo
  conviene descargar siempre desde una fecha fija. Si cambia, el registro lo trata como una revisión.
- **Dos 3D distintos, con nombre propio** (campo `bar_scheme` de cada evento):
  - `3D-fixed@2000-01-03` (este motor): bloques de 3 días laborables (lunes a viernes) contados desde el lunes
    3-ene-2000 (`numpy.busday_count`), sin calendario de festivos. No siempre contienen tres sesiones bursátiles: un
    festivo deja un bloque de 2 (o 1). El bloque se cierra cuando el siguiente día laborable cae en otro bloque. Si la última sesión es la de un bloque
    incompleto, ese bloque no se usa. Una sesión nueva solo puede completar el bloque en curso: nunca mueve los
    anteriores (prueba `test_resample_closed_bars_and_anchor`).
  - `3D-trailing` (`koncorde_calculator._resample_3d`, sin cambios): el último bloque son las 3 últimas sesiones, así
    que todos los bloques se desplazan una sesión cada día y su pasado se redibuja.
  - Las lecturas no son comparables vela a vela. En la interfaz figura como «3D (bloques fijos)».
- **W** = semana lunes-viernes (`W-mon-fri`); **M** = mes natural (`M-calendar`). Se cierran con la misma regla que
  el 3D.
- **RSI:** se usa el de Wilder sin redondear, el mismo algoritmo que `calcRSI`. Ni el de `/api/quote` (entero) ni el
  del PCS (medias simples).
- **Las 195 señales de la paridad y las 629 de la regresión** son el mismo criterio de Trullás sobre ventanas
  distintas. La paridad (`research/indicator_parity_v1`) usa las últimas 756 sesiones (lo que descarga
  `/api/quote`) menos 100 de calentamiento, es decir, unas 656 por ticker. La regresión usa todo el caché, unas 1 937
  sesiones por ticker, de 2019 a 2026. Son unas tres veces más sesiones y por eso salen unas tres veces más señales.
  En ambos casos coinciden todas.
- **Licencias:** no se ha copiado código externo. El gráfico usa TradingView Lightweight Charts™ 4.2.3 (Apache-2.0),
  fijada en la URL de unpkg, con el logotipo de atribución en el propio gráfico y el aviso con enlace a
  https://www.tradingview.com/ al pie. Cribado de `rsi-divergence-detector` 0.1.0 (PyPI, BSD-3-Clause; los
  metadatos dicen también MIT):
  - busca los picos con `scipy.find_peaks` sobre la serie entera y fija el umbral con la volatilidad y el precio de
    la última barra, así que todo el pasado cambia con cada dato nuevo, y no tiene fecha de confirmación;
  - solo se toma la idea de emparejar pivotes de precio y RSI por cercanía en el tiempo y de forma monótona, para la
    segunda modalidad futura.

## Registro técnico, estado reciente y vigencia

- **Registro técnico** (`registry.jsonl` + `registry_events.jsonl`):
  - todas las transiciones desde `REGISTRY_SINCE` (2026-01-01), sin borrar nunca;
  - las de la primera carga van con `backfill=True`, las que aparecen después en el pasado con `late=True`, y cada
    corrección de datos añade una `retracted` con su `effective_date` (la vela de la transición retirada);
  - el motor calcula siempre desde 2000; el límite solo acota el tamaño. Las provisionales que un extremo nuevo
    invalida antes de confirmarse también se guardan.
- **Estado reciente** (`index.json`, lo único que carga el Screener):
  - provisionales vivas, confirmadas **vigentes** e invalidadas por ruptura del pivote en los últimos 60 días;
  - vigente = confirmada hace 10 velas o menos de su temporalidad (`ACTIVE_BARS`) y sin invalidar. Es una regla de
    presentación: en el registro técnico no hay ningún estado «caducada»;
  - las divergencias con el mismo indicador, familia y pivote b se agrupan en una sola, con el pivote anterior más
    cercano; `refs` dice cuántos pivotes anteriores dan la misma.
- **Detalle** (`detail/<TICKER>.json`, se pide al abrir el gráfico):
  - velas (D 750, 3D 600, W 520, M 400) y series de cada indicador;
  - eventos con su historia de estados, salvo las provisionales superadas por un extremo nuevo, que solo se cuentan.
- **Confluencia:** cuántos indicadores muestran la misma familia con el mismo pivote B (el A puede variar), y de cuántas familias
  informativas distintas (`oscillators.GROUP`):
  - momentum: MACD y RSI;
  - volumen: OBV, MFI y Koncorde;
  - relativa: RS.

  Tres indicadores de momentum son una sola familia. Es un recuento, no una probabilidad.

## Dónde viven los datos

- Por defecto en `private/divergence/` (variable `DIVERGENCE_DIR`), fuera de git. Lo sirve solo el servidor local, y
  solo a peticiones del propio equipo (loopback; `PRIVATE_API_REMOTE=1` lo abriría a la red bajo tu responsabilidad)
  (`/api/divergence/index`, `/api/divergence/detail/:ticker`); en la nube esas rutas devuelven `no_data`.
- **Motivo:**
  - el detalle contiene velas y series derivadas de Yahoo Finance, cuyas condiciones son de uso personal;
  - el índice, fechas de pivote, estados y cambios porcentuales, también es dato derivado;
  - otros ficheros del proyecto con precios de Yahoo ya se publican en el repositorio, pero no se ha querido ampliar
    eso sin una decisión explícita.
- **Referencia sectorial de la fuerza relativa:** la resuelve el servidor al servir el detalle, con
  los metadatos de Yahoo de la capa de etiquetas (ver `server.js`, `sectorRef`). El motor no puede leer esa capa
  (regla de aislamiento).
  - Solo para empresas de EE.UU. con sector de Yahoo; el resto queda en N/D.
  - La RS sectorial es solo presentación: el motor no busca divergencias con ella.

## Revisión de integridad y usabilidad (`div-v1.2`, 2026-11-29)

- **Primera sesión operable con calendario real** (`sessions.py`):
  - origen del fallo: el motor usaba el siguiente día laborable sin festivos. La divergencia semanal de TSLA
    confirmada el viernes 4-sep-2026 daba el lunes 7, Labor Day; ahora da el martes 8;
  - fuente:
    - `calendar`: `exchange_calendars` según el sufijo del ticker (NYSE, TSX, TSX-V, ASX, LSE, Xetra, Euronext…);
    - `calendar_approx`: bolsas aproximadas, como Fráncfort/Hamburgo con Xetra;
    - `data`: la siguiente vela real, si no hay calendario;
    - `approx`: marcada con «*» en la interfaz;
  - pruebas de regresión: Labor Day, Acción de Gracias, Labour Day canadiense, Australia Day, festivo bancario
    británico y cripto;
  - dependencia: `exchange_calendars` (pip, solo local); sin ella cae en `data` o `approx`;
  - el registro `div-v1.1`, creado ese mismo día con las fechas sin festivos, se conserva intacto en
    `private/divergence/superseded/`. El registro vigente empieza en `div-v1.2`.
- **Medias semanales sin mirar al futuro:** en otras temporalidades se pinta, para cada vela, el valor de la última
  semana ya cerrada en esa fecha (prueba `test_weekly_mas_no_lookahead_js`). Las semanas en curso no existen en los
  datos (`bars.resample` las descarta).
- **Alineación precio/indicador:** los dos paneles usan exactamente las mismas velas (huecos explícitos donde el
  indicador no tiene valor) y se sincronizan por índice lógico. Comprobado en el navegador con zoom, desplazamiento y
  posiciones al inicio, en medio y al final: mismo rango y misma coordenada x por vela.
- **Cuarentena:** `QUARANTINE` en `divergence_scan.py`, hoy solo FXPO.L. Se calcula, pero no cuenta en el Screener y
  el gráfico lo avisa.
- **Splits y saltos de escala:**
  - fuente `yfinance auto_adjust=False`: cierres y volúmenes ajustados por splits por Yahoo (comprobado con NVDA
    10:1, jun-2024) y sin ajuste por dividendos;
  - cuando Yahoo reajusta el histórico tras un split nuevo, el registro lo trata como revisión de datos;
  - saltos de x2,5 o más en una sesión: se listan por ticker (`jumps`) y las divergencias que los incluyen llevan ⚠
    (`dq`);
  - los precios no se modifican, y en el Screener se pueden excluir.
- **Fuerza relativa:** cada ticker lleva `rs_ref` con el índice y la política aplicada:
  - EE.UU. (sin sufijo): SPY. Si es una empresa de otro país cotizada en EE.UU. (ADR u otra), el gráfico la
    marca como aproximada (`rs_note`, que añade el servidor);
  - fuera de EE.UU.: N/D, explícito, hasta que exista el registro de índices por mercado acordado;
  - la RS sectorial (SPDR) solo para empresas de EE.UU. con sector de Yahoo.
- **Usabilidad:**
  - **Etiquetas por dirección** en el Screener: alcista (verde), bajista (rojo) o mixta.
  - **Perfiles rápidos (aprobados 2026-11-29, descriptivos, no estrategias validadas):**

    | Perfil | Familia | Temporalidad | Antigüedad máx. | Familias inform. mín. |
    |---|---|---|---|---|
    | Suelos y acumulación | regular alcista | W, M | 6 velas | 2 |
    | Tendencia naciente | regular u oculta alcista | D, W | 5 velas | 1 |
    | Deterioro y techos | regular bajista | D, W | 5 velas | 2 |
    | Exploración libre | todas | todas | 10 velas (editable) | 1 |

    Todos parten de: confirmadas vigentes, procedencia automática, sin |z| ni duración mínimas, cualquier
    indicador y sin cuarentena.
  - **Antigüedad en el Screener:** el índice solo guarda confirmadas de 10 velas o menos (`ACTIVE_BARS`),
    provisionales vivas e invalidadas de los últimos 60 días. Por eso el filtro de antigüedad se recorta a 10: un
    valor mayor parecería recuperar eventos que no están. Las más antiguas se consultan en el gráfico de cada activo
    (casilla «antiguas»).
  - **«Exigir divergencia» en otros screeners:** columna con el evento concreto que cumple (tipo, indicador,
    temporalidad, antigüedad, confluencia) y recuento antes → después.
  - **Gráfico:**
    - la selección conserva el zoom y solo mueve la ventana si el evento queda fuera;
    - divergencias antiguas ocultas por defecto (casilla «antiguas»);
    - leyenda con cierre, MA 10/30 semanas, AVWAP e indicador de la vela bajo el cursor;
    - navegación ◀ ▶ entre candidatos.
- **Análisis manual (Journal):** ver `wiki/JOURNAL_ANALISIS_MANUAL.md`.
