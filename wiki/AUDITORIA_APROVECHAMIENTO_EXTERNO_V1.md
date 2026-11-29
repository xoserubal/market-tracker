# Auditoría de aprovechamiento tecnológico externo — v1 (2026-11-28)

**Estado:** propuesta. No se ha cambiado nada de producción ni se ha iniciado ningún estudio.

**Método:**
- **Cribado:** de los 29 repositorios, vía API de GitHub (licencia, actividad, ficheros, tests, releases).
- **Lectura de código:** solo en los candidatos con posibilidades.
- **Comprobaciones reales y gratuitas:** Alpaca con nuestras claves, DoltHub con consultas pequeñas y una muestra de 2
  ficheros del histórico de opciones cruzada con Alpaca.
- **Referencias exactas:** commit fijado, ficheros y licencias en `research/external_audit_v1/repos_screen_2026-11-28.json`.
- **Sondeo de Alpaca:** `research/external_audit_v1/alpaca_options_probe.py`.

Clasificación: REUSE · ADAPT · EXTRACT · REFERENCE · BUILD · REJECT.
Esfuerzo: XS < ½ sesión · S ≈ 1 sesión · M ≈ 2-3 sesiones · L > 3 sesiones.

---

## 1. Mapa: lo que ya tenemos y lo que sería nuevo

### 1.1 Divergencias y pivotes

**Ya tenemos (parcial):**
- **Pivotes:**
  - `scripts/trullas_lib.py:78 find_pivots_low`.
  - Solo mínimos, sobre cierres, ventana simétrica de 5.
  - Se confirma en b+5 y se puede operar en b+6 (`FIRST_ACTIONABLE_OFFSET`).
  - **No hay máximos en ningún sitio.**
- **Divergencias de Trullás:**
  - `evaluate_pivot_pair` (:120): solo alcista regular, entre pivotes consecutivos; MACD obligatorio, RSI y volumen
    confirman.
  - Variantes: `classify_extended_divergence` (:323, ventana de 126 sesiones) y `evaluate_macd_failure_swing` (:397).

**Nuevo:**
- divergencias bajistas y ocultas;
- un motor genérico para cualquier serie;
- intensidad, estados y confluencia;
- gráficas.

### 1.2 Series sobre las que buscar divergencias

**Ya tenemos:**
- **RSI, MACD, ATR, CMF, OBV, ATLAS:** en `shared/quote-lib.js` (JS, en vivo) y en Python (`trullas_lib`).
- **Koncorde D/3D/W:** series completas en `scripts/koncorde_calculator.py` (`_calc_koncorde_plus`, `_cross_series`).
  - La MFI existe dentro del componente trend, pero no se expone.
- **FlowScore y EarlyFlow:**
  - solo se calculan en JS (`shared/flow-score.js`);
  - su historia diaria está únicamente en `portfolio_daily_snapshot.jsonl`, desde el 2026-08-20, con los problemas de
    reproducibilidad ya documentados.

**Nuevo:** un adaptador común «serie alineada por fecha».

### 1.3 Screener y gráficas

**Screener, ya tenemos:**
- `shared/screener-lib.js`, con un registro de filtros combinables (AND).
- Acepta datos calculados de antemano adjuntos a cada valor (patrón `q._flow` en `screeners.html`).

**Screener, nuevo:** un screener de divergencias.

**Gráficas, ya tenemos:**
- No hay ninguna biblioteca de velas.
- Solo dibujos SVG propios: `KoncMiniChart`, `Spark`.

**Gráficas, nuevo:**
- velas;
- panel del oscilador;
- segmentos de la divergencia.

### 1.4 Opciones

**Ya tenemos:**
- **GEX propio:**
  - cálculo en `research/gex_monitor_pilot/gex_pilot.py` (`black_scholes_gamma`, `net_gex_at_spot`, `find_gamma_flip`);
  - captura diaria en `scripts/gex_diy_snapshot.py`, con yfinance y una IV plana sacada del VIX.
- **Cadenas de UVXY, SQQQ, GLL y BOIL:** `scripts/inverse_etf_options_snapshot.py` (IV, skew, estructura temporal,
  spread).
- **Cadena en vivo desde TWS de IBKR:** `scripts/ibkr_option_chain.js`.

**Nuevo:**
- histórico de interés abierto (OI) por strike;
- call/put walls;
- vanna y charm;
- actividad inusual;
- cadenas de todo el universo.

### 1.5 Posicionamiento

**Ya tenemos:**
- **COT:** 4 contratos del informe «disaggregated», vía Socrata (`server.js`, ~:572-612; `positioning.html`).
- **Insiders:** Form4API (`scripts/update_insider_activity.py`), con un límite de 500 peticiones al día.
- **SEC EDGAR:** acceso manual en `research/flow_negative_v1/s7_xbrl_classes.py`.

**Nuevo:**
- posiciones cortas abiertas (short interest) y volumen en corto diario;
- ATS (dark pools);
- 13F;
- flujos de ETF;
- COT financiero y de índices.

### 1.6 Estructuras gráficas

**Ya tenemos:**
- **ATLAS Mini:** contracción de las bandas de Bollinger.
- **Early Flow:** compresión del ATR.
- **Fibonacci:** el de Trullás.
- **Perfil de volumen:** `research/microstructure_v1/micro/volume_profile.py`.

**Nuevo:**
- soportes y resistencias;
- líneas de tendencia;
- dobles y triples suelos;
- cuñas;
- zigzag por porcentaje o por ATR.

### 1.7 Investigación

**Ya tenemos:** preregistro, huellas congeladas y estudios con IC y bootstrap hechos a mano.

**Nuevo:** informes de factores estandarizados.

### 1.8 Limitaciones de arquitectura

- **Dos entornos distintos:**
  - el pipeline en Python (yfinance) y el servidor/navegador en JS;
  - FlowScore solo existe en JS: para buscar divergencias en él hace falta su serie diaria o pasarlo a Python.
- **Sin compilación del frontend:** las páginas usan Babel en el navegador, así que una biblioteca en TS hay que
  compilarla e incluirla a mano.
- **El repositorio es público:**
  - los datos con licencia (Alpaca, históricos de opciones) solo pueden ir a `private/` o al disco D:;
  - nunca a `docs/data`.
- **Una sola pasada al día** (23:10 de Madrid), sin nada intradía.

**Ojo:** las divergencias ya se probaron en este proyecto y no dieron ventaja:
- Trullás v1 y sus versiones ampliadas;
- el detector anticipado B0/B1;
- el «fallo de MACD».

Cualquier motor nuevo sería una herramienta **descriptiva**. Usarlo para operar exigiría un preregistro nuevo, declarando
que esos periodos ya están consumidos.

---

## 2. Evaluación de los repositorios (commit fijado en el JSON)

| Repositorio | Licencia | ★ | Último commit | Lenguaje | Tests | Lo que hay de verdad | Clase |
|---|---|---|---|---|---|---|---|
| **Línea A** | | | | | | | |
| kayasolomon/divergence-detector `697e91b1` | MIT | 0 | 2026-07 | TS | sí (prefijo, invariantes, instantáneas) | Detector incremental con `confirmedAtIndex`; batch ≡ incremental; oscilador enchufable; `strength` 0-1; adaptador a lightweight-charts. Depende de `market-structure-engine` (solo en GitHub, mismo autor, 0 ★). Empareja pivotes de precio con pivotes **propios** del oscilador (±3 barras); solo compara pares consecutivos. | **EXTRACT** (contrato, tests, fórmula) |
| allanninal/divergence-signal-alerts-pine `c17932c2` | PolyForm **No comercial** | 2 | 2026-10 | Pine + Py | comprobación barra a barra | `tests/reference.py` (170 líneas) es un buen reglamento: pivotes izquierda/derecha, valor del oscilador **en el pivote de precio**, últimos 4 pivotes con distancia mín./máx., filtro de «línea limpia», confluencia de varios osciladores (`mask/count`), regular y oculta. Pide expresamente no republicar: no se copia código. | **REFERENCE** |
| neurotrader888/TechnicalAnalysisAutomation `da99c20b` | MIT | 585 | 2023-04 | Py | 2 | `directional_change.py` (zigzag por % con índice de confirmación explícito `conf_i`), `rolling_window.py`, PIPs (`perceptually_important.py`: mira toda la ventana, solo vale ejecutado sobre ventanas truncadas), banderas, H&S, S/R por densidad. Pequeño, sin mantenimiento. | **EXTRACT** |
| weitseu/technical-indicators-toolkit `867abbae` | **ninguna** | 0 | 2026-07 | Py | 15 | `signals/divergence.py` bien planteado (evento en la barra de confirmación). Sin licencia, no se puede reutilizar. | **REFERENCE** |
| SpiralDevelopment/RSI-divergence-detector `7a0dfb81` | MIT | 116 | 2023-02 | Py | 0 | Atado a Binance y TA-Lib; solo RSI. | REJECT |
| ROOK-KNIGHT/Divergence_Scanner `064cf9da` | **ninguna** | 0 | 2025-08 | Py | 0 | Monolito de 76 KB, API de Schwab, Discord. | REJECT |
| **Línea B** | | | | | | | |
| LuxAlgo/whale-options `205f1897` | MIT | 40 | 2026-09 | TS | sí, con canarios por proveedor | Motor de flujo (sweeps, bloques, órdenes partidas, puntuación explicada) con adaptador de Alpaca (`packages/core/src/feeds/alpaca.ts`: mapa de condiciones OPRA). El flujo en vivo útil exige OPRA de pago. | **EXTRACT** (condiciones y reglas de clasificación) |
| gammagrid/gammagrid `1cadb823` | **AGPL-3.0** | 105 | 2026-11 | Py | 5 | Panel de GEX, max pain, OI, IV y archivo de instantáneas; datos de yfinance (`app/providers/yahoo.py`). AGPL y yfinance: mismo problema de IV que ya tenemos. | REFERENCE |
| ArturSepp/OptionChainAnalytics `adcfd4ce` | MIT | 6 | 2026-11 | Py (pip) | 15 | Contenedores de cadenas a fecha, normalización. Beta; más estructura de la que necesitamos. | REFERENCE |
| WSEVwevx/gex-pro `b9890f19` | ninguna | 1 | 2026-11 | Py | 15 | Usa «datos gratuitos de Cboe» (web de cotizaciones retrasadas). | **REJECT** (condiciones de uso de CBOE) |
| Alexduanran/spx-0dte-archive `dd20204a` | ninguna | 2 | 2026-11 | Py | 0 | Captura `cdn.cboe.com/api/global/delayed_quotes/options/_SPX.json` cada 15 min (`fetch_gex_poll.py`). | **REJECT** (CBOE) |
| cchummer/options_activity_scanner `225d7d1f` | ninguna | 0 | 2026-11 | Py | 0 | Escáner P/C de IBKR + EDGAR + NLP. | REFERENCE |
| DuiArte/free-options-data-pipeline `120ac87c` | MIT | 0 | 2026-06 | Py | 0 | Futuros VIX del CFE + DoltHub; avisa de que las cadenas gratuitas vienen filtradas. | REFERENCE |
| **Línea C** | | | | | | | |
| anahatsingh-ui/options-dataset-hist `37f6c456` | MIT (código) | 25 | 2026-07 | parquet | — | Ficheros parquet reales, 1,6 GB. Copia del dataset de P. Dubach (repositorio original caído en 2026). | ADAPT (privado, decisión 10.3) |
| waterscep/sks-options-dataset-hist `d8ff3c56` | MIT | 4 | 2025-12 | — | — | Los ficheros de datos son punteros LFS de 132 bytes: sin datos reales. | REJECT |
| lambdaclass/options_portfolio_backtester `2cda1e7c` | MIT | 287 | 2026-11 | Py | 15 | Release `data-v1`, con huellas SHA-256 fijadas: SPY 632 MB, QQQ 387 MB, IWM 309 MB. Mismo dataset de origen. `data/DATA_NOTICE.md`: «the upstream's own sourcing was not documented». | ADAPT (si 10.3) |
| DoltHub post-no-preference/options | sin declarar | — | 2026-11-27 | SQL | — | Ver §5. | ADAPT (solo IV) |
| **Línea D** | | | | | | | |
| dgunning/edgartools `a1aaa1df` | MIT | 2 890 | 2026-11 | Py (pip) | sí | Form 4, 13F, N-PORT, XBRL, búsqueda de textos completos; directo de la SEC. Maduro y activo. | **REUSE** |
| mspinola/cotdata `1adffcaf` | MIT | 1 | 2026-11 | Py (pip) | 15 | Almacén local de COT desde 1986, une contratos renombrados (el fallo de WTI que ya sufrimos) y reescala cambios de tick. | **ADAPT** |
| p-ray2/ats-volume `2d182f63` | ninguna | 0 | 2026-09 | Py | 1 | API de FINRA OTC Transparency (credenciales gratuitas), contraste de adelanto/retraso. | REFERENCE |
| daniel-debrun/us-public-data-apis `4cd1b9b2` | ninguna | 0 | 2026-10 | — | — | Solo un README: catálogo útil de APIs gratuitas y sus límites. | REFERENCE |
| tangentstorm/gme-data `0e151cfd` | CC0 | 39 | 2026-05 | Py | 0 | Scripts de volumen en corto (FINRA Reg SHO), FTD de la SEC y préstamo de IBKR (2021). | REFERENCE |
| leabergero/global-capital-flows-map `942dd35c` | ninguna | 0 | 2026-10 | HTML | 0 | RRG, COT, «flujo de ETF» mediante scraper y clave de FMP. Duplica lo que ya tenemos. | REJECT |
| **Línea E** | | | | | | | |
| GregoryMorse/trendln `82dcb119` | MIT | 739 | 2026-04 | Py (pip) | 1 | S/R y líneas de tendencia por varios métodos. Mira toda la ventana: solo es válido ejecutado sobre la ventana cortada en cada fecha. | **ADAPT** |
| ednunezg/pytrendline `d575f958` | MIT | 157 | 2024-11 | Py | 3 | Búsqueda O(N³). | REFERENCE |
| tan-yang/pt-lib `0e6b5902` | **GPL-3.0** | 4 | 2026-07 | Py | 6 | 28 patrones sobre stock-pattern. GPL en un repositorio público: no conviene enlazarlo. | REFERENCE |
| djoffrey/HarmonicPatterns `1e0cd81a` | MIT | 142 | 2026-06 | Py | 0 | Necesita TA-Lib en C; patrones armónicos. | REJECT (por ahora) |
| **Línea F** | | | | | | | |
| stefan-jansen/alphalens-reloaded `60755d1c` | Apache-2.0 | 699 | 2026-10 | Py (pip) | sí | IC, retornos por cuantil y rotación para un factor calculado a fecha. | **ADAPT** (solo descriptivo) |
| microsoft/qlib `54355232` | MIT | 50 662 | 2026-10 | Py | sí | Plataforma completa, con su propio formato de datos y orientada a China. | REJECT |
| microsoft/RD-Agent `484776c2` | MIT | 15 536 | 2026-09 | Py | sí | Agente LLM que genera hipótesis y código: choca con el preregistro y gasta tokens. | REJECT |

**Correcciones a la investigación externa:**
- **El histórico «SPY/QQQ/IWM desde 2008» no son tres datasets:** es uno solo, copiado tres veces.
  - Uno de los tres (waterscep) no contiene datos.
  - QQQ empieza el 2011-03-23, no en 2008.
- **gex-pro y spx-0dte-archive** dependen de la web de CBOE, que prohíbe la extracción automatizada.
- **Varios candidatos no tienen licencia:** weitseu, ROOK-KNIGHT, gex-pro, ats-volume. No se pueden reutilizar.

---

## 3. Línea A — Divergence Engine: recomendación concreta

**No hay ningún repositorio que podamos instalar tal cual:**
- el mejor, kayasolomon, está en TS, sin publicar en npm, depende de otro repositorio del mismo autor (0 estrellas,
  creado en julio de 2026) y no empareja como queremos;
- el mejor reglamento, allanninal, no se puede copiar por su licencia.

**Recomendación: BUILD mínimo en Python, tomando el diseño ya hecho.**
- **`scripts/divergence_lib.py`** (unas 300 líneas):
  - **Pivotes:**
    - fractal con izquierda/derecha asimétricas, sobre máximos y mínimos;
    - modo zigzag por % o por k·ATR, extraído de neurotrader `directional_change.py` (MIT, con atribución).
    - Cada pivote lleva su fecha, valor y `confirmed_at` (= pivote + derecha).
  - **Regla:**
    - el oscilador se lee en la barra del pivote de precio (como allanninal y como Trullás, para que sea comparable);
    - se compara contra los últimos N pivotes con distancia mín./máx.;
    - regular y oculta, alcista y bajista;
    - filtro opcional de «línea limpia».
  - **Fechas:** `pivot_dates`, `confirmed_at` y `available_at` (sesión siguiente, la convención b+6 de Trullás).
  - **Magnitudes:**
    - Δprecio en %;
    - Δoscilador en z de su propia dispersión móvil, para series sin rango como OBV, Flow o la fuerza relativa.
  - **Intensidad:** la fórmula de kayasolomon (MIT: 0,5·diferencia de pendientes + 0,5·extremidad), etiquetada como
    intensidad descriptiva, no probabilidad.
  - **Confluencia:** máscara y recuento de osciladores en el mismo par de pivotes, y entre D/3D/W (velas cerradas).
  - **Estados sin repintado:**
    - `provisional`: candidato antes de la confirmación;
    - `confirmed`;
    - `invalidated`: el precio rompe el pivote nuevo o el oscilador marca un extremo nuevo.
    - Cada cambio de estado es una fila nueva con su fecha: no se reescribe nunca un evento pasado.
- **Series de la primera fase:**
  - RSI, histograma y línea del MACD, OBV, MFI;
  - Koncorde blue, green y trend en D/3D/W;
  - fuerza relativa frente a SPY.
  - FlowScore y EarlyFlow quedan para una segunda fase, desde la serie del snapshot, cuando haya más de 120 filas por
    valor.
- **Pruebas** (patrón de `kayasolomon test/invariants.test.ts`):
  - de prefijo: los eventos con fecha ≤ t no cambian al añadir barras;
  - batch ≡ incremental;
  - determinismo;
  - casos sintéticos;
  - regresión contra `trullas_lib.evaluate_pivot_pair` en el subconjunto equivalente.
- **Salida y encaje:**
  - **Ficheros:** `docs/data/divergence_events.jsonl` (solo se añaden filas, con deduplicación) + último estado por
    valor.
  - **Universos:** Portfolio Tracker y los de mercado. Hay que compartir la descarga de yfinance de
    `koncorde_calculator.py` para no bajar los precios dos veces.
  - **Screener:** un registro nuevo en `shared/screener-lib.js` que lee `q._div`, con filtros de tipo, serie, marco
    temporal, confluencia y antigüedad.
  - **Gráficas:** lightweight-charts de TradingView (Apache-2.0, versión independiente por CDN) en el modal del valor:
    velas, panel del oscilador y segmentos con las coordenadas del evento. Referencia: el adaptador de kayasolomon
    `src/adapters/lightweight-charts.ts`, 2 KB.
  - **Agentes:** leen el mismo fichero de eventos, con campos estructurados.
- **Esfuerzo:**
  - núcleo y pruebas: M;
  - Screener: S;
  - gráfica: S-M.
- **Lo que nos ahorramos:** se elimina la mayor parte del trabajo de diseño (contrato sin repintado, batería de pruebas,
  regla con confluencia, zigzag, intensidad). El código propio que queda es pequeño.

---

## 4. Línea B — Inteligencia de opciones

**Comprobado en vivo con nuestras claves (2026-11-28, gratis):**
- **Contratos:** `GET paper-api…/v2/options/contracts`.
  - Da el OI y su fecha (`open_interest`, `open_interest_date`) y el último cierre (`close_price`).
  - Con `status=inactive` también devuelve los contratos vencidos, con su OI final.
  - Hay SPY, QQQ, UVXY, **SPX y XSP** (SPXW no aparece como subyacente propio).
  - Con `api.alpaca.markets` da 401: se usa el dominio `paper-api`.
- **Instantáneas (`/v1beta1/options/snapshots/{subyacente}?feed=indicative`):**
  - Traen griegas e IV en los contratos normales. En los muy dentro del dinero vienen vacías.
  - El bid/ask del feed «indicative» no es el NBBO: en una call ATM de diciembre, el diferencial era de varios
    dólares.
  - `feed=opra` devuelve 403 «OPRA agreement is not signed»: exige firmar el acuerdo y un plan de pago (precio no
    comprobado).
- **Histórico:**
  - barras y trades (`/v1beta1/options/bars`, `/trades`) desde el **2024-01-18**, también de contratos vencidos;
  - los trades traen bolsa y condición OPRA;
  - no hay quotes históricas (`/quotes` devuelve 404) ni OI o griegas históricas.
- **Licencia:** como en acciones, uso personal sin redistribución. Todo debe guardarse fuera del repositorio.

**IBKR (documentación de la API de TWS + nuestro `ibkr_option_chain.js`; no comprobado hoy con TWS):**
- cadena en vivo, OI (tick 101), IV (106) y griegas de su modelo (`tickOptionComputation`);
- sin la suscripción OPRA, los datos llegan con retraso;
- límite de unas 100 líneas simultáneas, y sin histórico de opciones vencidas;
- solo funciona con el PC encendido.
- Sirve para consultas puntuales, no para recorrer el universo.

**Dato observado y dato estimado:**
- **Observados:** OI diario por contrato, volumen, trades (precio, tamaño, bolsa, condición) y último cierre.
  - El bid/ask del feed indicative es solo indicativo.
- **Estimados, dependen de supuestos:**
  - IV y griegas (modelo del proveedor);
  - GEX, gamma flip y walls (signo asumido de los dealers);
  - vanna, charm y max pain;
  - el sweep, que es una inferencia a partir de prints simultáneos en varias bolsas.

**Recomendación:**
1. **GEX propio con Alpaca en vez de yfinance** (XS-S):
   - OI de los contratos + IV y griegas del feed indicative;
   - elimina la IV basura de yfinance tras el cierre, que nos obligó a usar la IV plana del VIX;
   - añade call/put walls y OI por strike y vencimiento.
   - Todo el código de cálculo ya existe (`gex_pilot.py`).
2. **Archivo privado diario de OI y cadena** (S):
   - para SPX, SPY, QQQ, IWM, los ETFs inversos y los valores con opciones del Portfolio;
   - es la única forma de tener ΔOI por strike en adelante. Una página de 10 000 contratos por subyacente y vencimiento;
     SPY dic-18 = 524 contratos.
3. **Actividad inusual histórica con los trades de Alpaca desde 2024** (S-M):
   - extrayendo el mapa de condiciones de whale-options;
   - sin flujo en vivo: exige OPRA de pago.
- Descartados: gammagrid, gex-pro y spx-0dte-archive.

---

## 5. Línea C — Históricos avanzados

### Dataset de P. Dubach: SPY 2008-2025, QQQ 2011-2025, IWM 2008-2025

- **Tamaño:** 53,4 M de filas contrato-día, cierre de las 16:00.
- **Copias:**
  - anahatsingh: parquet reales;
  - lambdaclass: release con SHA-256;
  - waterscep: vacío, solo punteros LFS.
- **Campos:** `contract_id, symbol, expiration, strike, type, last, mark, bid, bid_size, ask, ask_size, volume,
  open_interest, date, implied_volatility, delta…rho, in_the_money`.
- **Procedencia:** no documentada. Lo admite el propio `DATA_NOTICE.md` de lambdaclass.
  - Los campos coinciden uno a uno con el endpoint HISTORICAL_OPTIONS de Alpha Vantage. Es una **inferencia**: si es
    así, los derechos de redistribución son dudosos.
- **Integridad, con dos ficheros de muestra (IWM 2008, SPY 2024):**
  - sin nulos;
  - en SPY, unos 9 600 contratos al día en 2024;
  - **8 de 8 contratos SPY del 2024-06-14 coinciden con Alpaca** en último precio, y en volumen exacto o casi;
  - **la IV y las griegas no son fiables:** la misma IV en 6 strikes seguidos; en 2008, `mark` = 0,01 en calls dentro del
    dinero; `in_the_money` = 0 en contratos que sí lo están.
- **Uso posible:**
  - solo los campos observados (bid/ask, último, volumen, OI);
  - IV y griegas recalculadas por nosotros;
  - guardado en privado.

### DoltHub `post-no-preference/options`

- **Contenido:**
  - tablas `option_chain` (bid, ask, IV, griegas) y `volatility_history` (IV y HV actual, de hace una semana y un mes, y
    máximo/mínimo anual);
  - desde 2019, todo el universo de EE.UU.;
  - actualizado al 2026-11-27.
- **Limitaciones:**
  - **sin OI ni volumen**;
  - cadena filtrada: unos **27 strikes × 4 vencimientos**;
  - consultas grandes cortadas por tiempo;
  - licencia y origen sin declarar.
- **Utilidad:**
  - no sirve para GEX;
  - **sí sirve para el rango de IV del universo** (`volatility_history`), si se acepta su procedencia.

### Alternativa limpia

optionsdx.com: registro gratuito, cadenas de fin de día desde 2010 para los ETF principales. Mencionada por lambdaclass;
no comprobada aquí.

---

## 6. Línea D — Posicionamiento (datos independientes del precio)

**Prioridad por independencia y coste:**
1. **edgartools (REUSE):**
   - insiders directamente de la SEC: podría sustituir a Form4API y quitar su límite diario;
   - 13F trimestral;
   - N-PORT mensual: tenencias de los ETF;
   - acciones en circulación por XBRL.
   - Se usaría el User-Agent de la SEC ya autorizado.
   - Esfuerzo: S.
2. **cotdata (ADAPT):**
   - COT financiero (TFF) e índices, desde 1986, con los contratos renombrados unidos.
   - Amplía `positioning.html` más allá de los 4 contratos actuales.
   - Esfuerzo: S.
3. **FINRA (BUILD pequeño):**
   - volumen en corto diario (ficheros públicos de Reg SHO);
   - posiciones cortas abiertas quincenales;
   - ATS semanal/mensual (API OTC Transparency, credenciales gratuitas).
   - Referencias de código: ats-volume y gme-data.
   - Esfuerzo: S cada uno.
4. **Flujos de ETF (creación/reembolso):**
   - no hay una fuente gratuita limpia;
   - las opciones son las acciones en circulación diarias que publican las gestoras (descargas de iShares/SPDR, condiciones
     por revisar) o N-PORT mensual vía edgartools.
   - Requiere decisión (10.5).

---

## 7. Línea E — Estructuras gráficas

- **Compartir pivotes con el Divergence Engine:** sí, la misma capa `find_pivots`/zigzag con `confirmed_at`.
- **Extraer de neurotrader:**
  - zigzag por %, extremos con ventana móvil;
  - banderas y hombro-cabeza-hombro, que ya marcan la fecha de confirmación.
- **Adaptar trendln** para soportes, resistencias y tendencias, siempre ejecutado sobre la ventana cortada en cada
  fecha.
- **Dobles y triples suelos y cuñas:** reglas pequeñas sobre los mismos pivotes (BUILD).
- **Contracción de volatilidad:** ya cubierta por ATLAS Mini y por el ATR de Early Flow.
- **Armónicos:** fuera de alcance por ahora.
- **Esfuerzo:** S-M, después de la línea A.

## 8. Línea F — Infraestructura de investigación

- **alphalens-reloaded (ADAPT):**
  - IC por horizonte, retornos por cuantil y rotación, con un formato estándar;
  - ahorra código en las fases descriptivas;
  - **no sustituye** al preregistro ni a la separación desarrollo/prueba: se le darían factores calculados a fecha;
  - comprobar sus supuestos de retorno futuro.
- **qlib y RD-Agent:** REJECT.

---

## 9. Arquitectura mínima y orden

**Arquitectura:**
```
pipeline Python (una vez al día)
  ├─ precios (yfinance, compartidos con koncorde_calculator)
  ├─ scripts/divergence_lib.py + divergence_scan.py
  │    → docs/data/divergence_events.jsonl
  ├─ options_alpaca_snapshot.py
  │    → private/options/  (OI, cadena; nunca en docs/data)
  │    → docs/data/gex_diy_*  (solo los niveles derivados, como ahora)
  └─ edgartools / cotdata / FINRA
       → docs/data/* (datos públicos)

navegador
  ├─ screener-lib.js: registro «Divergencias» (lee q._div)
  └─ lightweight-charts en el modal del valor
```

**Orden recomendado:**
1. **Ganancias rápidas** (§10.1).
2. **Divergence Engine:** núcleo, pruebas y fichero de eventos.
3. **Screener y gráfica.**
4. **Archivo privado de OI** y actividad inusual histórica.
5. **Estructuras gráficas** sobre los mismos pivotes.
6. **FINRA y flujos de ETF.**
7. **alphalens**, en el próximo estudio descriptivo.

## 10. Ganancias rápidas y decisiones

### 10.1 Ganancias rápidas

| Ganancia | Esfuerzo |
|---|---|
| GEX con Alpaca (OI real + griegas) y call/put walls | XS-S |
| Empezar ya el archivo privado diario de OI (cada día que no se guarda se pierde) | XS |
| Insiders vía edgartools, en paralelo a Form4API para comparar | S |
| COT financiero con cotdata | S |
| Rango de IV del universo con DoltHub `volatility_history` (si se aprueba 10.4) | XS |

### 10.2 Decisiones que necesitan vuestra aprobación

1. **Divergence Engine:** BUILD en Python con el diseño descrito (frente a compilar el TS de kayasolomon); y si las
   divergencias bajistas y ocultas entran desde el principio.
2. **Alpaca:** guardar OI y cadenas en `private/`/D: (uso personal, sin publicar); y qué subyacentes.
3. **Histórico de Dubach:** si se acepta usarlo en privado pese a la procedencia no documentada, o si se busca la vía
   limpia (optionsdx).
4. **DoltHub:** si se acepta para el rango de IV, con licencia y origen sin declarar.
5. **Flujos de ETF:** si se investigan las descargas de las gestoras (revisar sus condiciones) o se usa solo N-PORT.
6. **lightweight-charts** como primera biblioteca de gráficos del frontend.
7. **Plan OPRA de Alpaca:** solo si se quiere flujo en vivo. No se recomienda ahora.
