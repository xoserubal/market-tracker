# Resoluciones de la auditoría de aprovechamiento externo V1

Dos resoluciones del usuario (2026-11-28) sobre `wiki/AUDITORIA_APROVECHAMIENTO_EXTERNO_V1.md`. Aquí se recogen
condensadas, para poder retomar el trabajo sin el chat. Ante una duda de alcance, mandan estas decisiones.

## Orden definitivo

1. Archivo privado de opciones Alpaca + comprobación técnica mínima de reconstrucción del GEX. **Hecho 2026-11-28**
   (ver CLAUDE.md, «Archivo privado de opciones Alpaca — fase 1»). Falta verificar las primeras capturas reales.
2. Divergence Engine: núcleo y pruebas. **Núcleo hecho 2026-11-29** (`scripts/divergence_engine/README.md`;
   contraste previo de indicadores en `research/indicator_parity_v1/README.md`).
3. Technical Explorer e integración en el Screener. **Siguiente.**
4. GEX con Alpaca en paralelo al cálculo actual (la migración se aprueba después de comparar).
5. Investment Behavior Analytics: diagnóstico privado de las operaciones reales de IBKR.
6. Edgartools (proveedor reutilizable, con los límites de la SEC) y Cotdata (Legacy desde 1986; TFF y Disaggregated
   desde 2006; distinguir fecha de posición y de publicación).
7. Decision Journal mínimo.
8. Soportes, resistencias y estructuras gráficas sobre los pivotes.
9. Preregistro del estudio de tendencias nacientes (solo planificación; ejecutarlo exige autorización aparte).

En paralelo y con poco coste: fuentes autorizadas de históricos de opciones (OptionsDX, con
https://github.com/anthonymakarewicz/volatility-trading/blob/main/docs/reference/optionsdx_setup.md como referencia:
cobertura de SPX/SPY/QQQ, archivos gratuitos reales, OI, bid/ask, licencia, granularidad) y flujos de ETF directamente
de las gestoras (State Street y BlackRock primero; N-PORT solo como complemento).

## Decisiones

- Dataset Dubach: en cuarentena. DoltHub: pendiente de procedencia y derechos. OPRA de pago: no.
- No repetir la auditoría de los 29 repos (usar `research/external_audit_v1/repos_screen_2026-11-28.json`).
- Sin backtests de estrategias, sin servicios de pago, sin publicar datos restringidos y sin cambiar reglas operativas.
- Los resultados negativos previos no demuestran que buscar suelos no sirva: solo que las hipótesis concretas
  estudiadas no acreditaron la ventaja exigida. Se quiere ampliar la detección de tendencias nacientes, no eliminar
  la de suelos.

## 2. Divergence Engine (alcance V1)

- **Arquitectura:**
  - piezas separadas: motor de pivotes, detector de divergencias, adaptadores de series, registro de eventos y
    presentación;
  - interfaces pequeñas, sin un framework;
  - los pivotes, reutilizables para soportes, resistencias, líneas de tendencia y patrones.
- **Método:**
  - V1 compara el oscilador en los pivotes de precio;
  - queda prevista una segunda modalidad, con pivotes independientes de precio y oscilador emparejados dentro de una
    tolerancia temporal;
  - la divergencia por pendientes, en una fase futura.
- **Antes de empezar,** un cribado breve de https://pypi.org/project/rsi-divergence-detector/ para el emparejamiento
  independiente.
- **Licencias:** no copiar código sin licencia o con licencia no comercial.
- **Funcionalidades:**
  - las cuatro familias (regular y oculta, alcista y bajista);
  - pivotes máximos y mínimos;
  - comparación con varios pivotes anteriores;
  - distancias mínimas y máximas configurables;
  - intensidad descriptiva;
  - estados provisional, confirmado e invalidado;
  - transiciones registradas sin reescribir el pasado;
  - temporalidades D, 3D, W, y M si cuesta poco;
  - confluencia de indicadores;
  - coordenadas para el gráfico.
- **Registro:**
  - fecha del pivote, fecha y hora de confirmación, disponibilidad de los datos y primera sesión operable;
  - versión del algoritmo, configuración, fuente e identificador estable del evento.
- **Indicadores:**
  - reutilizar los existentes: MACD, RSI, Koncorde, OBV, MFI y RS;
  - FlowScore y EarlyFlow, en una segunda fase (adaptador desde JS; antes hay que resolver la reproducibilidad de la
    serie).
- **Pruebas:**
  - invariancia de prefijo, batch ≡ incremental, determinismo, casos sintéticos y regresión contra Trullás;
  - casos de empate, extremos consecutivos, series incompletas, splits, velas no cerradas, deduplicación y
    revisiones de datos.
- **Uso:** solo descriptivo; no genera recomendaciones.
- **Unificación de indicadores (condicional):**
  - antes de unificar, documentar fórmulas, parámetros, inicialización y datos ausentes;
  - contrastar Python y JS sobre las mismas series;
  - fijar tolerancias por indicador y comprobar si cambian cruces, pivotes, rankings o el Screener;
  - mantener fixtures de referencia;
  - si difieren, conservar las dos implementaciones;
  - reutilizar el OBV de `backtest/src` si es compatible;
  - sin una refactorización global previa.

## 3. Technical Explorer + Screener

- **Herramienta:** lightweight-charts, con la versión fijada y revisando la licencia y la atribución.
- **Gráfico:**
  - velas D, 3D, W (y M si cuesta poco);
  - medias de 10 y 30 semanas;
  - volumen;
  - RS frente al mercado y frente al sector, solo si hay un índice de referencia válido;
  - AVWAP con anclaje manual (más adelante, a eventos o pivotes confirmados);
  - divergencias y paneles de indicadores;
  - distancia al máximo de 52 semanas y al mínimo de 13 semanas.
- **Divergencias en pantalla:**
  - segmentos, pivotes y fecha de confirmación;
  - provisional frente a confirmada;
  - temporalidad, antigüedad, intensidad y confluencia.
- **Filtros del Screener:** tipo, indicador, temporalidad, estado, antigüedad, duración, intensidad y nº de
  indicadores.
- **Reglas:**
  - la confluencia no se presenta como probabilidad;
  - reutilizar el registro de filtros y el modal;
  - no cargar todo el histórico al abrir;
  - sin una arquitectura frontend nueva.
- **RS por fases:**
  - EE.UU.: frente a SPY y al ETF de su sector;
  - fuera de EE.UU.: un registro configurable de índices por mercado (TSX, TSX-V, Europa…), verificado antes de
    asignarlo;
  - series ajustadas y una base monetaria coherente, distinguiendo moneda local de la visión en euros;
  - sin un índice válido, se muestra N/D.

## 4. GEX con Alpaca

- **Comparación con el cálculo actual:**
  - cobertura de contratos y OI, frescura, IV y griegas;
  - gamma neta, flip, concentraciones por strike y vencimiento, y walls.
- **Interpretación:**
  - distinguir OI observado de niveles derivados;
  - el signo no es el posicionamiento real de los dealers;
  - documentar la convención, las unidades y la sensibilidad.
- **Casos a cuidar:** vencimientos, multiplicadores, 0DTE, raíces SPX/SPXW y contratos ajustados.

## 5. Investment Behavior Analytics (privado y local, solo descriptivo)

- **Preguntas:**
  - ¿amplía más tras caídas que tras subidas?;
  - rendimiento posterior de cada tipo de ampliación;
  - evolución tras las primeras entradas;
  - capital en posiciones ganadoras frente a perdedoras;
  - venta prematura de ganadoras;
  - aportación de la selección, el momento y el tamaño.
- **Clasificación:** separar primeras entradas, ampliaciones, reducciones y cierres.
- **Medidas:**
  - rendimiento desde la última compra, desde la primera entrada y frente al coste medio;
  - 20/60/120/252 sesiones, en absoluto y frente a un índice de referencia.
- **A tener en cuenta:** tamaños, divisas, splits, comisiones, operaciones parciales y la censura de las
  observaciones recientes.
- **Reglas:**
  - sin causalidad y sin optimizar reglas;
  - reutilizar IBKR Flex;
  - primero un informe reproducible; la interfaz, solo si resulta útil.

## 7. Decision Journal mínimo (privado, reutilizable por agentes)

- **Campos:**
  - ticker, fecha, precio, tesis y motivo;
  - zona de entrada, tres escenarios de precio y horizonte;
  - invalidación técnica o fundamental, recorrido y recorrido/riesgo (si la invalidación es cuantificable);
  - decisión (entrar, esperar, descartar u observar) y su justificación.
- **Qué registra:** también las oportunidades descartadas o aplazadas, no solo las ejecutadas.
- **Reglas:**
  - sin probabilidades automáticas;
  - el recorrido/riesgo no es un valor esperado;
  - la tesis original se conserva y las revisiones llevan fecha;
  - sin un gestor de carteras paralelo.

## 9. Estudio de tendencias nacientes (solo preregistro)

- **Alternativas a comparar:** entrar ya, esperar a la primera consolidación o no entrar, a 3, 6 y 12 meses.
- **Lo que debe definir el preregistro:**
  - tendencia naciente y referencia del avance;
  - consolidación con datos disponibles en ese momento, y qué pasa si nunca llega;
  - mismo punto de partida y horizonte para todas las alternativas;
  - coste de oportunidad;
  - índice de referencia, costes, muestra, periodos consumidos y desarrollo/validación.
- **Reglas:** sin sesgo de supervivencia y sin optimizar el 10-25 %.

## Archivo de opciones (requisitos ya aplicados en la fase 1)

- **Almacenamiento:**
  - en el equipo local, con una ruta configurable fuera del repo, en Parquet;
  - registro de ejecuciones correctas, fallidas y omitidas, y de los días perdidos (sin reconstruirlos);
  - reintentos, escritura segura y deduplicación;
  - copia privada si los términos lo permiten;
  - fuera de cualquier publicación;
  - portable al VPS cambiando solo la configuración.
- **Capturas:**
  - dos al día: por la mañana, tras el OI (hora a medir en las primeras sesiones), y hacia las 15:30 ET, por los 0DTE;
  - calendario de EE.UU. en America/New_York.
- **Campos por captura:** hora de captura, fecha del OI, horas de las cotizaciones, subyacente y su hora, fuente,
  feed y calidad.
- **Lectura:** dos capturas del mismo OI no son dos observaciones.
- **Universo:** se amplía tras medir el coste.
- **Guardar** todo lo necesario para recalcular el GEX en cada instante capturado.
