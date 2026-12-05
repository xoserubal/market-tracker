"""
Market Analysis LLM — captura automatizada del análisis diario que el
usuario venía pidiendo manualmente en ChatGPT ("Sol", GPT-5.6) sobre los
snapshots de Market Tracker + Portfolio Tracker.

Fase 2 de la idea "automatizar el análisis para poder evaluar su
fiabilidad con el tiempo" (2026-09-13/14) — la Fase 1 (captura server-side
de los datos) ya estaba resuelta por market_daily_snapshot.js/
portfolio_daily_snapshot.js. Este script cierra el círculo: construye el
payload exacto que el usuario pegaba a mano, llama al modelo, y persiste
tanto la prosa como un bloque JSON estructurado para poder comprobar más
adelante si los TRIGGER/INVALIDATION de cada señal se cumplieron.

Decisiones de diseño (confirmadas con el usuario 2026-09-14):
  - Modelo: openai/gpt-6.2-sol vía OpenRouter (gpt-5.6-sol hasta 2026-12-04) (reutiliza OPENROUTER_API_KEY
    ya existente — sin credencial nueva), reasoning_effort="high"
    ("alto" tal como lo usaba el usuario en ChatGPT).
  - Cadencia: 1x/día, en el run de la tarde (una vez que el snapshot del
    día ya está completo).
  - Salida: prosa libre (fiel al prompt original, wiki/PROMPT_MARKET_ANALYST_SOL.md)
    + un bloque JSON al final con las señales estructuradas (SIGNAL/
    INTERPRETATION/ACTION/TRIGGER/INVALIDATION + GRADOS DE CONVICCIÓN que
    el propio prompt ya pide) — sin esto, evaluar fiabilidad más adelante
    significaría releer prosa a mano.

El system prompt (wiki/PROMPT_MARKET_ANALYST_SOL.md) es EXACTAMENTE el que
pegó el usuario, sin modificar — el addendum de formato de salida vive
aquí, no en ese archivo, para que quede claro qué es "el prompt original"
y qué es "requisito operativo añadido para poder automatizarlo".

Revisión 2026-09-21 (recorte de una propuesta externa de 19 secciones —
"registro persistente de hipótesis con IDs/estados/MFE-MAE" completo — a un
primer paso barato, mismo criterio de observar-antes-de-construir del resto
del proyecto): en vez de un backend de hipótesis con máquina de estados,
`build_recent_analysis_digest()` simplemente le pasa a Sol sus propias
señales estructuradas de los últimos RECENT_ANALYSIS_DAYS días y le pide
explícitamente que las revise antes de escribir. Sin esto, cada llamada era
una API call sin estado con memoria cero de lo que ya había dicho. Si tras
unas semanas la continuidad narrativa sigue siendo mala aun con esto, se
justificará el registro persistente de la propuesta original — no antes.
También se excluye `KNOWN_BAD_TICKERS` (FXPO.L, anomalía de escala
GBX/GBp confirmada) y se aclaró en el addendum que Portfolio Tracker es
watchlist, no posiciones reales verificadas — dos riesgos concretos que la
propuesta señalaba con precedente real en este mismo repo.

Reutiliza call_model()/compute_cost()/MODEL_PRICING de paper_trading.py
(mismo criterio de reuso que mirror_portfolio.py/cava_portfolio.py) —
call_model() ganó un parámetro opcional `reasoning_effort` para esto, sin
cambiar el comportamiento de ningún llamador existente.

Uso — a diferencia de mirror_portfolio.py/cava_portfolio.py (donde el modo
por defecto es dry-run pero basta con omitir la flag para no gastar), AQUÍ
el modo por defecto SIN flags es dry-run — hace falta pasar --apply
explícitamente para gastar crédito real. Deliberado: es integración nueva
con un modelo/proveedor que el pipeline nunca ha llamado, con coste por
llamada no trivial (persona larga + reasoning_effort=high) — mejor pecar
de explícito aquí que en el resto de scripts de picks, que ya llevan meses
en producción.
    py -3 scripts/market_analysis_llm.py             # dry-run (construye el payload, no llama a la API)
    py -3 scripts/market_analysis_llm.py --apply     # llama de verdad (gasta credito de OpenRouter)
    py -3 scripts/market_analysis_llm.py --apply --force  # salta la comprobacion de mercado abierto (ver _is_market_open_day)
    py -3 scripts/market_analysis_llm.py --report    # resume el jsonl existente
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import snapshot_store  # archivo mensual + fichero vivo de los snapshots diarios

# Emojis/acentos rompen print() en consola Windows (cp1252) — mismo
# incidente ya documentado y arreglado en duration_monitor.py/
# check_koncorde_alerts.py. GitHub Actions ya es UTF-8, esto solo importa
# para pruebas locales.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).parent.parent
DATA = ROOT / "docs" / "data"
WIKI = ROOT / "wiki"

MARKET_EQUITIES = DATA / "market_equities_daily_snapshot.jsonl"
MARKET_MACRO    = DATA / "market_macro_daily_snapshot.jsonl"
PORTFOLIO_SNAP  = DATA / "portfolio_daily_snapshot.jsonl"
PORTFOLIO_JSON  = ROOT / "portfolio.json"
PROMPT_PATH     = WIKI / "PROMPT_MARKET_ANALYST_SOL.md"
OUT_PATH        = DATA / "market_analysis_llm.jsonl"

sys.path.insert(0, str(Path(__file__).parent))
from paper_trading import call_model, compute_cost  # reuso, ver docstring
import flow_state_lib as fsl  # disciplina de promoción Flow — ver docstring del módulo y sección CLAUDE.md "Sol — disciplina de promoción EARLY/CONFIRMED"

MODEL = "openai/gpt-6.2-sol"  # desde 2026-12-05 (antes openai/gpt-5.6-sol); ver research/sol_model_compare_v1
REASONING_EFFORT = "high"
MAX_TOKENS = 24000  # persona larga + reasoning_effort=high consumen mucho antes de
# llegar a la prosa visible -- verificado en vivo 2026-09-13: con 8000 se
# cortaba a mitad del bloque ```json final (13743 chars de prosa completa,
# JSON sin cerrar). Con margen amplio, peor caso ~$0.24/llamada ($10/M out).

# Tickers con anomalía de escala confirmada (bug GBX/GBp de Yahoo -- el
# mismo ya documentado en CLAUDE.md para el backtest de Cruce Rojo D:
# persistente desde 2026-05-18, nunca revertido, confirmado de nuevo aquí
# el 2026-09-21 -- m1/m3/fromLow de FXPO.L en portfolio_daily_snapshot.jsonl
# leen +9000% de forma sostenida). Se excluyen SOLO de lo que le llega a
# Sol, no de la captura server-side (market_daily_snapshot.js/
# portfolio_daily_snapshot.js) -- esos ficheros los consumen otros
# dashboards con su propio criterio de visualización, y tocar la captura
# habría sido un cambio de alcance mayor que el acordado.
KNOWN_BAD_TICKERS = {"FXPO.L"}

# Cuántos análisis previos (días naturales con captura, no sesiones NYSE)
# se le pasan a Sol como memoria explícita antes del snapshot de hoy.
RECENT_ANALYSIS_DAYS = 3

# Hipótesis más antiguas que esa ventana que siguen abiertas (fix 2026-11-06).
# El addendum le pide a Sol que NO repita en el JSON las hipótesis UNCHANGED,
# pero la memoria solo leía el JSON de los últimos 3 días: una hipótesis que
# pasaba a la línea "sin cambio" de la prosa desaparecía de su memoria en <=3
# días. Casos reales: oro DISTRIBUTION (JSON del 10-30, prosa del 11-03) ->
# EARLY "NEW" el 11-05 sin reconocer que daba la vuelta a su propia lectura;
# GOOGL/XLC DISTRIBUTION (10-29) -> desaparece sin cerrarse.
LIVE_HYPOTHESIS_LOOKBACK_DAYS = 14

# Normalización de `subject` (texto libre de Sol) para saber si una hipótesis
# antigua ya está cubierta por una mención reciente. Solo nombres que Sol usa
# en lugar del ticker; el resto se compara como token en mayúsculas.
_SUBJECT_ALIASES = {
    "gold": "GC=F", "oro": "GC=F", "silver": "SI=F", "plata": "SI=F",
    "wti": "CL=F", "brent": "BZ=F", "nasdaq": "^IXIC", "spx": "^GSPC",
    "cac": "^FCHI", "dax": "^GDAXI", "ftsemib": "FTSEMIB.MI",
    "bitcoin": "BTC-USD", "btc": "BTC-USD",
    "uranium": "URANIO", "uranio": "URANIO",
    "carbón": "CARBON", "carbon": "CARBON", "coal": "CARBON",
}
_SUBJECT_STOPWORDS = {
    "y", "e", "o", "a", "de", "del", "la", "el", "los", "las", "en", "vs",
    "frente", "dentro", "con", "sin", "contra", "complex", "complejo",
    "acciones", "sector", "sectores",
}

OUTPUT_FORMAT_ADDENDUM = """

---

# ADENDA OPERATIVA — FORMATO DE SALIDA (no forma parte del prompt original del usuario)

Esta llamada es automatizada (sin memoria de conversación) — el mensaje del
usuario incluye el snapshot de HOY, una tabla de deltas contra el día
anterior, y una sección "ANÁLISIS ANTERIORES" con tus propias señales
estructuradas de los últimos días (más, si las hay, las "HIPÓTESIS VIVAS
QUE NO HAS REPETIDO": señales más antiguas que nunca cerraste). Revisa
siempre esas secciones antes de escribir: para cada señal previa que siga
siendo relevante, di explícitamente si se ha fortalecido, debilitado,
confirmado o invalidado. No la sustituyas en silencio por una oportunidad
nueva sin comentar qué pasó con la anterior. Si das la vuelta a una
hipótesis previa sobre el mismo activo (p. ej. de DISTRIBUTION a EARLY),
incluye la previa en el JSON como INVALIDATED y la nueva como NEW, y dilo
en la prosa: un giro no es una hipótesis "nueva" sin historia.

IMPORTANTE sobre la columna "Mecánico" de las tablas: es un cálculo
determinista de disciplina de promoción (flow_state_lib.py), NO tu propia
convicción. Valores posibles: INFL (inflexión temprana genuina: Flow en
rango -5/+8, ΔFlow persistente ≥2 sesiones, RSI 40-58, sin veto), CONT
(continuación: Flow>0 ≥5 sesiones, RSI 55-68, Koncorde bullish_aligned,
MACD confirma), MATURE (Flow sigue alto pero decelerando o RSI extendido —
protección de beneficios, no entrada nueva), REV (reversión desde Flow muy
negativo con persistencia de 3 sesiones). KONC✗/TEMA✗ entre paréntesis son
VETOES DUROS (Koncorde en distribution_warning/bearish_aligned, o la cesta
de tema del ticker — su sección de Portfolio Tracker o grupo de mercado —
con breadth 0, ningún miembro confirma).

Reglas de reconciliación, NO OPCIONALES. Distinguen NACER una hipótesis de
MANTENERLA — INFL y CONT son eventos de promoción, no estados que deban
repetirse cada día:
- NACER: no abras una hipótesis EARLY sobre un ticker cuya columna Mecánico
  sea "—" sin INFL, ni sobre uno marcado (KONC✗) o (TEMA✗) — si lo haces,
  explica por qué contradices el cálculo mecánico (razón fundamental
  concreta, no "el momentum se ve bien"). No abras CONFIRMED sin CONT.
- Un ΔFlow positivo de un solo día, sin INFL ni CONT, NUNCA es motivo
  suficiente para abrir ni subir una hipótesis — regístralo como WATCH.
- MANTENER: si una hipótesis EARLY/CONFIRMED de ANÁLISIS ANTERIORES ya nació
  con su INFL/CONT, que hoy la columna Mecánico diga "—" NO es motivo para
  rebajarla por sí solo. Mantén la convicción (y di "sin evento técnico
  hoy") mientras el Flow no caiga de forma sostenida (ΔFlow negativo ≥2
  sesiones), no aparezca un veto duro y no se cumpla la invalidación que tú
  mismo escribiste. Rebaja a MATURE si la columna dice MATURE o el RSI está
  extendido; a WATCH o INVALIDATED solo con una razón de deterioro real.
  Perder el evento técnico sin deterioro (Flow aún subiendo, ΔFlow ≥0) es
  una consolidación, no un fallo — no la cuentes como invalidación.
- Si la columna dice MATURE, tu conclusión debe ser protección de
  beneficios o MATURE, nunca EARLY ni "expansión" de una señal nueva.

Rigor de evidencia, NO OPCIONAL:
- Flow, MACD, RSI, Early Flow y Koncorde se calculan de las mismas series de
  precio y volumen: NO son evidencias independientes. Cuatro de ellos
  alineados cuentan como UNA lectura técnica. Confirmación independiente
  es la transversal: fuerza relativa frente al sector/benchmark, breadth,
  la materia prima o el activo subyacente, crédito/liquidez/tipos.
- No afirmes que A gana fortaleza relativa frente a B comparando dos Flows
  por separado (escalas distintas). Usa la diferencia de rendimientos de
  las columnas 1W/1M/3M entre A y B; si no puedes sostenerlo con eso, dilo
  como "no verificable con estos datos".
- Cada fila lleva la columna "Vela" (fecha de la última vela de ese dato).
  Una diferencia entre Market Tracker y Portfolio Tracker en el mismo
  ticker casi siempre es DESFASE de vela, no un error de datos: compara
  "Vela" antes de declarar una discrepancia o de usar una cifra que cambie
  el signo de Flow/ΔFlow, y menciona el desfase si lo hay.
- `confidence_pct` es una estimación SUBJETIVA y NO calibrada (medida con
  las señales de las últimas semanas, no discriminaba aciertos de fallos).
  Úsala en múltiplos de 5, no la presentes como probabilidad real ni la
  uses para justificar tamaños de posición.

Prioriza novedad, no cobertura. Estructura la prosa abriendo con "QUÉ HA
CAMBIADO HOY": (1) las hipótesis NUEVAS o que han GANADO evidencia, máximo
tres, las más asimétricas primero; (2) las que se han DEBILITADO o
INVALIDADO de verdad (con la condición cumplida); (3) una sola línea con
las que siguen igual. Después, el análisis de contexto. No repitas con el
mismo detalle temas que no han cambiado desde ANÁLISIS ANTERIORES.

IMPORTANTE sobre "cartera": los tickers de la sección PORTFOLIO TRACKER son
una watchlist curada por el usuario, NO posiciones reales verificadas — hoy
por hoy `portfolio.json` no registra unidades ni coste real en ningún
ticker. No afirmes que el usuario tiene comprado un ticker concreto, no des
instrucciones de venta de una cantidad o peso específico, y no asumas que
está en liquidez total solo porque no haya datos de posición. Usa lenguaje
condicional ("si tienes posición en X...") para cualquier recomendación de
gestión de cartera real.

Después de tu análisis completo en prosa (sigue todas las instrucciones del
ROL/PRINCIPIO CENTRAL/etc. de arriba, en español, con la estructura
SIGNAL/INTERPRETATION/ACTION/TRIGGER/INVALIDATION donde corresponda),
termina tu respuesta con UN bloque ```json que contenga un resumen
estructurado de las señales que hayas identificado, con este esquema
exacto:

```json
{
  "market_regime": {
    "label": "risk-on expansion|late bull|late-cycle rotation|stagflationary squeeze|correction|risk-off|systemic stress",
    "confidence_pct": 45,
    "rationale": "una frase"
  },
  "signals": [
    {
      "subject": "ticker o par relativo o tema",
      "event_type": "libre, usa el vocabulario de ALPHA INFLECTION RADAR si aplica, o describe el tipo de evento",
      "conviction": "WATCH|EARLY|CONFIRMED|MATURE|EXTENDED|DISTRIBUTION|INVALIDATED",
      "signal": "qué se observa",
      "interpretation": "qué podría significar",
      "action": "qué harías",
      "trigger": "qué confirmaría/aumentaría convicción",
      "invalidation": "qué invalidaría la tesis (condición concreta y medible: nivel de Flow, de precio, ratio...)",
      "confidence_pct": 45,
      "change_vs_prev": "NEW|STRENGTHENED|UNCHANGED|WEAKENED|INVALIDATED"
    }
  ]
}
```

`change_vs_prev` compara con ANÁLISIS ANTERIORES: NEW = hipótesis que no
estaba; STRENGTHENED/WEAKENED = misma hipótesis con más/menos evidencia;
UNCHANGED = sigue igual; INVALIDATED = se cumplió la condición de
invalidación. Incluye en `signals` las hipótesis NEW, STRENGTHENED, WEAKENED
e INVALIDATED; las UNCHANGED solo si son relevantes para la decisión de hoy
o si figuran en "HIPÓTESIS VIVAS QUE NO HAS REPETIDO" y siguen vigentes
(así no se pierden de tu memoria; no repitas por rutina las que ya aparecen
en los análisis de los últimos días). No rellenes
con entradas vacías. Si no hay ninguna señal con convicción por encima de
WATCH, es válido devolver un array corto o vacío — no inventes señales para
rellenar el formato.
"""


def _load_jsonl(path: Path) -> list[dict]:
    # Archivo mensual + fichero vivo (snapshot_store.py); sin archivo, igual que leer el fichero.
    return snapshot_store.read_rows(path)


def _today() -> str:
    # UTC explicito, no date.today() local -- mismo calendario que usan
    # market_daily_snapshot.js/portfolio_daily_snapshot.js (toISOString(),
    # siempre UTC) y que usa el runner de GitHub Actions. Necesario para no
    # desincronizar "hoy" al probar en local en una zona horaria distinta
    # de UTC (verificado: este mismo dia, local=2026-09-14, UTC=2026-09-13).
    return datetime.now(timezone.utc).date().isoformat()


def _prev_date(dates: set[str], today: str) -> str | None:
    earlier = sorted(d for d in dates if d < today)
    return earlier[-1] if earlier else None


# Índice de referencia para detectar si hubo sesión de mercado nueva —
# no un ETF (evita ruido de dividendos/roll de contrato).
MARKET_OPEN_BENCHMARK = "^GSPC"


US_CLOSE_HOUR_ET = 16  # 16:00 America/New_York


def _us_session_closed() -> tuple[bool, str]:
    """¿Ha cerrado ya la sesión de EE.UU. de hoy? (2026-11-10) — el 2026-11-09
    el run de las 08:07 UTC llegó a las 18:41 UTC con Wall Street abierto, Sol
    analizó precios intradía y el dedup por fecha impidió repetir con el cierre.
    En fin de semana se devuelve True y ya lo filtra _is_market_open_day."""
    from zoneinfo import ZoneInfo
    now_et = datetime.now(ZoneInfo("America/New_York"))
    if now_et.weekday() >= 5:
        return True, "fin de semana"
    if now_et.hour < US_CLOSE_HOUR_ET:
        return False, f"son las {now_et:%H:%M} ET, cierre a las {US_CLOSE_HOUR_ET}:00 ET"
    return True, f"{now_et:%H:%M} ET, sesión cerrada"


def _is_market_open_day(today: str, existing: list[dict]) -> tuple[bool, str]:
    """Comprueba si hoy hubo mercado abierto, SIN calendario de festivos
    hardcodeado (evita mantenimiento y el sesgo de solo cubrir festivos de
    EE.UU.) — descubierto 2026-09-21: 3 de los 8 análisis ya generados
    corrieron en fin de semana (2026-09-13 domingo, 2026-09-19 sábado,
    2026-09-20 domingo), gastando ~$0.35 en analizar datos ya vistos el
    día anterior, porque el script nunca comprobaba el día de la semana.

    Dos filtros, en orden de coste creciente:
    1. Fin de semana (UTC) — barato, cubre la inmensa mayoría de los días
       sin mercado sin tocar ningún fichero.
    2. Si no es fin de semana: ¿avanzó el `asOf` (fecha de la última vela
       real, ya capturado por market_daily_snapshot.js en
       market_equities_daily_snapshot.jsonl) desde el último análisis ya
       registrado? Si sigue siendo la misma sesión que la última vez,
       no hay nada nuevo que analizar — probable festivo. Este segundo
       filtro es el que cubre festivos sin necesitar un calendario propio
       que mantener (ni asume solo festivos de EE.UU.)."""
    dow = datetime.now(timezone.utc).weekday()
    if dow >= 5:
        return False, f"fin de semana (UTC weekday={dow})"

    rows = _load_jsonl(MARKET_EQUITIES)
    today_row = next((r for r in rows if r.get("ticker") == MARKET_OPEN_BENCHMARK and r.get("date") == today), None)
    if today_row is None or not today_row.get("asOf"):
        # Sin dato de referencia todavía (p. ej. Step 9g2 no ha corrido hoy) —
        # no bloquea, se deja pasar en vez de fallar a ciegas.
        return True, "sin dato de referencia para comprobar sesión nueva, se permite"

    if not existing:
        return True, "primer análisis, sin historial previo contra el que comparar"
    last_analysis = max(existing, key=lambda r: r["date"])
    last_row = next((r for r in rows if r.get("ticker") == MARKET_OPEN_BENCHMARK and r.get("date") == last_analysis["date"]), None)
    if last_row is None or not last_row.get("asOf"):
        return True, "sin dato de referencia del último análisis, se permite"

    today_as_of, last_as_of = today_row["asOf"][:10], last_row["asOf"][:10]
    if today_as_of == last_as_of:
        return False, (f"sin sesión nueva desde el último análisis ({last_analysis['date']}): "
                        f"{MARKET_OPEN_BENCHMARK} sigue en la vela del {today_as_of} — probable festivo")
    return True, f"sesión nueva detectada: {MARKET_OPEN_BENCHMARK} avanzó de {last_as_of} a {today_as_of}"


def _fmt(v, suffix: str = "", none: str = "—") -> str:
    if v is None:
        return none
    if isinstance(v, float):
        return f"{v:+.1f}{suffix}" if suffix else f"{v:.2f}"
    return f"{v}{suffix}"


def _delta(cur, prev):
    if cur is None or prev is None:
        return None
    return round(cur - prev, 2)


def _vela(r: dict) -> str:
    """MM-DD de la última vela (asOf) de la fila. Se le muestra a Sol para que
    pueda distinguir un desfase de vela entre Market y Portfolio Tracker de un
    error de datos real (asesor externo, 2026-10-27: las discrepancias en AMR/
    HCC/TLT/NVDA alteraban el signo de Flow/ΔFlow sin que se supiera si era
    timing)."""
    a = r.get("asOf")
    return a[5:10] if isinstance(a, str) and len(a) >= 10 else "—"


def _flow_mechanical_tag(ticker: str, flow_ctx: dict) -> str:
    """Columna mecánica de disciplina de promoción (flow_state_lib.py).
    Origen (2026-10-01): una auditoría externa sobre market_analysis_llm.jsonl
    encontró que Sol etiqueta EARLY/CONFIRMED el mismo día que aparece un
    ΔFlow positivo de un solo día, sin exigir zero-cross real ni
    persistencia de 2-3 sesiones — la auditoría del día siguiente tiene que
    deshacerlo (caso verificado contra datos reales: BSX, flow=-2.9,
    etiquetado EARLY "antes de un zero-cross de Flow" — literal en la
    propia prosa de Sol). Esta columna le da a Sol el cálculo de verdad en
    la misma tabla que ya lee, en vez de dejar que lo invente desde los
    números crudos — ver OUTPUT_FORMAT_ADDENDUM para la instrucción de
    reconciliación explícita.

    INFL/CONT/MATURE/REV son los 3 filtros de flow_state_lib.py (Inflexión/
    Continuación/Reversión) — no sustituyen la convicción libre de Sol
    (EARLY/CONFIRMED/MATURE/...), son el check mecánico contra el que debe
    reconciliarla. KONC✗/TEMA✗ son vetoes duros (Koncorde en distribution_
    warning/bearish_aligned, o breadth de la cesta de tema en 0 — el
    "Uranium Regime Score" que Sol se inventaba en su narrativa sin que
    existiera como campo calculado en ningún sitio, ahora sí se calcula)."""
    r = fsl.evaluate_ticker(ticker, flow_ctx)
    if r.get("data_status") != "ok":
        return "—"
    tags = []
    if r["inflexion"]["pass"]:
        tags.append("INFL")
    if r["continuacion"]["pass"]:
        tags.append("CONT")
    elif r["continuacion"]["mature"]:
        tags.append("MATURE")
    if r["reversion"]["pass"]:
        tags.append("REV")
    vetoes = []
    if r["konc_alignment"] in fsl.KONC_BEARISH:
        vetoes.append("KONC✗")
    if r["theme"].get("blocked"):
        vetoes.append("TEMA✗")
    label = "+".join(tags) if tags else "—"
    if vetoes:
        label += " (" + ",".join(vetoes) + ")"
    return label


def build_macro_table(today: str, prev: str | None) -> str:
    rows = _load_jsonl(MARKET_MACRO)
    today_rows = {r["id"]: r for r in rows if r["date"] == today}
    prev_rows  = {r["id"]: r for r in rows if prev and r["date"] == prev} if prev else {}
    if not today_rows:
        return "_(sin datos macro capturados hoy)_\n"

    lines = ["| Indicador | Valor | Δ 1S | Δ 1M | Lectura | Lectura ayer |",
             "|---|---:|---:|---:|---|---|"]
    for item_id, r in today_rows.items():
        p = prev_rows.get(item_id)
        reading_prev = p.get("reading") if p else None
        changed = " ← CAMBIO" if (reading_prev and reading_prev != r.get("reading")) else ""
        lines.append(
            f"| {r['name']} | {_fmt(r.get('value'))} | {_fmt(r.get('delta_1w'))} | "
            f"{_fmt(r.get('delta_1m'))} | {r.get('reading') or '—'} | {(reading_prev or '—') + changed} |"
        )
    return "\n".join(lines) + "\n"


def build_equities_table(today: str, prev: str | None, flow_ctx: dict) -> str:
    rows = _load_jsonl(MARKET_EQUITIES)
    today_rows = [r for r in rows if r["date"] == today and r["ticker"] not in KNOWN_BAD_TICKERS]
    prev_by_ticker = {r["ticker"]: r for r in rows if prev and r["date"] == prev} if prev else {}
    if not today_rows:
        return "_(sin datos de mercado capturados hoy)_\n"

    by_section: dict[str, list[dict]] = {}
    for r in today_rows:
        for sec in (r.get("sections") or ["(sin sección)"]):
            by_section.setdefault(sec, []).append(r)

    out = []
    for sec, sec_rows in by_section.items():
        out.append(f"### {sec}")
        out.append("| Ticker | Precio | 1D | 1W | 1M | 3M | RSI | MACD | ATR% | Konc | Flow | ΔFlow1d | Early | ΔEarly1d | Mecánico | Vela |")
        out.append("|---|---:|---:|---:|---:|---:|---:|:---:|---:|---|---:|---:|---:|---:|---|---|")
        for r in sec_rows:
            p = prev_by_ticker.get(r["ticker"])
            dflow  = _delta(r.get("flowScore"), p.get("flowScore") if p else None)
            dearly = _delta(r.get("earlyFlow"), p.get("earlyFlow") if p else None)
            macd = "—" if r.get("macdBull") is None else ("▲" if r["macdBull"] else "▼")
            mech = _flow_mechanical_tag(r["ticker"], flow_ctx)
            out.append(
                f"| {r['ticker']} | {_fmt(r.get('price'))} | {_fmt(r.get('d1'),'%')} | {_fmt(r.get('w1'),'%')} | "
                f"{_fmt(r.get('m1'),'%')} | {_fmt(r.get('m3'),'%')} | {_fmt(r.get('rsi'))} | {macd} | "
                f"{_fmt(r.get('atrPct'),'%')} | {r.get('konc_alignment') or '—'} | {_fmt(r.get('flowScore'))} | "
                f"{_fmt(dflow)} | {_fmt(r.get('earlyFlow'))} | {_fmt(dearly)} | {mech} | {_vela(r)} |"
            )
        out.append("")
    return "\n".join(out)


def build_portfolio_table(today: str, prev: str | None, flow_ctx: dict) -> str:
    rows = _load_jsonl(PORTFOLIO_SNAP)
    today_rows = {r["ticker"]: r for r in rows if r["date"] == today and r["ticker"] not in KNOWN_BAD_TICKERS}
    prev_by_ticker = {r["ticker"]: r for r in rows if prev and r["date"] == prev} if prev else {}
    if not today_rows:
        return "_(sin datos de Portfolio Tracker capturados hoy)_\n"

    sections: dict[str, list[str]] = {}
    try:
        pf = json.loads(PORTFOLIO_JSON.read_text(encoding="utf-8"))
        for sec in pf.get("sections", []):
            for item in sec.get("items", []):
                tk = item.get("ticker")
                if tk:
                    sections.setdefault(sec.get("name", "?"), []).append(tk)
    except Exception:
        sections = {"Portfolio": list(today_rows.keys())}

    out = []
    for sec_name, tickers in sections.items():
        present = [t for t in tickers if t in today_rows]
        if not present:
            continue
        out.append(f"### {sec_name}")
        out.append("| Ticker | Precio | 1D | 1W | 1M | 3M | RSI | MACD | ATR% | Konc | Flow | ΔFlow1d | Early | ΔEarly1d | Mecánico | Vela |")
        out.append("|---|---:|---:|---:|---:|---:|---:|:---:|---:|---|---:|---:|---:|---:|---|---|")
        for tk in present:
            r = today_rows[tk]
            p = prev_by_ticker.get(tk)
            dflow  = _delta(r.get("flowScore"), p.get("flowScore") if p else None)
            dearly = _delta(r.get("earlyFlow"), p.get("earlyFlow") if p else None)
            macd = "—" if r.get("macdBull") is None else ("▲" if r["macdBull"] else "▼")
            mech = _flow_mechanical_tag(tk, flow_ctx)
            out.append(
                f"| {tk} | {_fmt(r.get('price'))} | {_fmt(r.get('d1'),'%')} | {_fmt(r.get('w1'),'%')} | "
                f"{_fmt(r.get('m1'),'%')} | {_fmt(r.get('m3'),'%')} | {_fmt(r.get('rsi'))} | {macd} | "
                f"{_fmt(r.get('atrPct'),'%')} | {r.get('konc_alignment') or '—'} | {_fmt(r.get('flowScore'))} | "
                f"{_fmt(dflow)} | {_fmt(r.get('earlyFlow'))} | {_fmt(dearly)} | {mech} | {_vela(r)} |"
            )
        out.append("")
    return "\n".join(out)


def build_recent_analysis_digest(today: str, n: int = RECENT_ANALYSIS_DAYS) -> str:
    """Memoria explícita de los últimos `n` análisis ya guardados (fecha <
    hoy), como pide el punto acordado con el usuario 2026-09-21: cada
    llamada a Sol es una API call sin estado, así que sin esto el modelo no
    tiene forma de saber qué dijo ayer o antier salvo lo que se le repita
    aquí. Deliberadamente NO es el registro persistente de hipótesis con
    IDs/estados de la propuesta original del usuario (§2/§16) -- eso se
    dejó para más adelante, cuando haya semanas de histórico que digan si
    hace falta. Esto es solo pasarle a Sol su propia salida estructurada de
    los últimos días y pedirle que la revise antes de escribir hoy.

    Solo se incluyen los campos estructurados (subject/conviction/signal/
    trigger/invalidation), no la prosa completa (~10-14k caracteres por
    día) -- inflaría el payload sin aportar nada que Sol no haya resumido
    ya él mismo en el JSON."""
    rows = [r for r in _load_jsonl(OUT_PATH) if r["date"] < today]
    if not rows:
        return ""
    rows.sort(key=lambda r: r["date"])
    recent = rows[-n:]
    older = rows[:-n]

    out = ["## ANÁLISIS ANTERIORES — revisa esto ANTES de escribir el de hoy\n",
           "Estas son tus propias señales de los últimos días. Para cada una que "
           "siga siendo relevante, di explícitamente si se ha fortalecido, "
           "debilitado o invalidado antes de introducir temas nuevos -- no la "
           "sustituyas en silencio por otra oportunidad distinta.\n"]
    for r in recent:
        structured = r.get("structured")
        out.append(f"### {r['date']}")
        if not structured:
            prose_excerpt = (r.get("prose") or "")[:400]
            out.append(f"_(sin JSON estructurado ese día -- extracto de la prosa)_\n{prose_excerpt}...\n")
            continue
        regime = structured.get("market_regime") or {}
        out.append(f"Régimen: **{regime.get('label', '—')}** — {regime.get('rationale', '')}\n")
        signals = structured.get("signals") or []
        if not signals:
            out.append("_(sin señales con contenido registradas ese día)_\n")
            continue
        out.append("| Subject | Convicción | Signal | Trigger | Invalidation |")
        out.append("|---|---|---|---|---|")
        for s in signals:
            out.append(
                f"| {s.get('subject', '—')} | {s.get('conviction', '—')} | "
                f"{(s.get('signal') or '—')[:120]} | {(s.get('trigger') or '—')[:120]} | "
                f"{(s.get('invalidation') or '—')[:120]} |"
            )
        out.append("")

    live = _live_unrepeated_hypotheses(older, recent, today)
    if live:
        out.append("## HIPÓTESIS VIVAS QUE NO HAS REPETIDO EN LOS ÚLTIMOS DÍAS\n")
        out.append(
            f"Señales tuyas de los últimos {LIVE_HYPOTHESIS_LOOKBACK_DAYS} días que no "
            "aparecen en los análisis de arriba y que nunca marcaste como INVALIDATED: "
            "siguen ABIERTAS. Para cada una decide hoy si sigue vigente (inclúyela en el "
            "JSON, UNCHANGED o con su cambio), si se ha invalidado o si la das la vuelta "
            "(en ambos casos inclúyela en el JSON como INVALIDATED con el motivo). No "
            "abras una hipótesis de sentido contrario sobre el mismo activo sin cerrar "
            "antes la que figura aquí.\n")
        out.append("| Fecha | Subject | Convicción | Signal | Invalidation |")
        out.append("|---|---|---|---|---|")
        for h in live:
            out.append(
                f"| {h['date']} | {h['subject']} | {h['conviction']} | "
                f"{(h['signal'] or '—')[:120]} | {(h['invalidation'] or '—')[:120]} |"
            )
        out.append("")
    return "\n".join(out)


def _subject_keys(subject: str) -> set[str]:
    """Claves comparables de un `subject` libre ("GC=F / oro" -> {GC=F};
    "Gold/Silver/GDXJ/AG/EXK" -> {GC=F, SI=F, GDXJ, AG, EXK})."""
    keys = set()
    for tok in re.split(r"[\s/,()+;:]+", subject or ""):
        t = tok.strip().strip(".").strip("—-")
        if len(t) < 2:
            continue
        low = t.lower()
        if low in _SUBJECT_STOPWORDS:
            continue
        keys.add(_SUBJECT_ALIASES.get(low, t.upper()))
    return keys


def _live_unrepeated_hypotheses(older: list[dict], recent: list[dict], today: str,
                                lookback_days: int = LIVE_HYPOTHESIS_LOOKBACK_DAYS) -> list[dict]:
    """Hipótesis de análisis anteriores a la ventana reciente (hasta
    `lookback_days` naturales atrás) que no se mencionan en el JSON de los
    días recientes y cuyo último estado no es INVALIDATED. Se recorre de la
    más nueva a la más antigua para quedarse con el último estado de cada
    activo: una mención posterior (incluida una INVALIDATED) tapa a las
    anteriores sobre los mismos activos."""
    try:
        cutoff = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    except ValueError:
        return []
    covered: set[str] = set()
    for r in recent:
        for s in (r.get("structured") or {}).get("signals") or []:
            covered |= _subject_keys(s.get("subject", ""))

    live = []
    for r in sorted(older, key=lambda r: r["date"], reverse=True):
        if r["date"] < cutoff:
            break
        for s in (r.get("structured") or {}).get("signals") or []:
            keys = _subject_keys(s.get("subject", ""))
            if not keys or keys & covered:
                continue
            covered |= keys
            if (s.get("conviction") or "").upper() == "INVALIDATED":
                continue
            live.append({
                "date": r["date"], "subject": s.get("subject", "—"),
                "conviction": s.get("conviction", "—"),
                "signal": s.get("signal"), "invalidation": s.get("invalidation"),
            })
    return live


def build_user_message(today: str) -> tuple[str, str | None]:
    macro_dates = {r["date"] for r in _load_jsonl(MARKET_MACRO)}
    prev = _prev_date(macro_dates, today)

    msg = f"# SNAPSHOT — {today}\n"
    if prev:
        msg += f"_(comparando contra el snapshot de {prev} — el más reciente disponible antes de hoy)_\n"
    else:
        msg += "_(no hay snapshot previo todavia — primera captura, sin deltas)_\n"
    digest = build_recent_analysis_digest(today)
    if digest:
        msg += "\n" + digest
    msg += "\n## MACRO / CICLO\n" + build_macro_table(today, prev)
    # Corte en la fecha del informe: en una recuperación (--date) el historial ya
    # tiene días posteriores, y la columna Mecánico los usaría (fallo de 2026-12-04).
    flow_ctx = fsl.build_context(ROOT, as_of=today)
    msg += "\n## MERCADOS (Market Tracker)\n" + build_equities_table(today, prev, flow_ctx)
    msg += "\n## PORTFOLIO TRACKER\n" + build_portfolio_table(today, prev, flow_ctx)
    return msg, prev


def extract_json_block(text: str) -> dict | None:
    m = re.search(r"```json\s*(\{[\s\S]*?\})\s*```", text)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def run(dry_run: bool, force: bool = False, date_override: str | None = None) -> int:
    # date_override: recuperación de un día perdido (2026-11-11). Solo con --force,
    # con el mercado cerrado y las capturas de esa fecha ya rehechas.
    today = date_override or _today()
    existing = _load_jsonl(OUT_PATH)
    if any(r["date"] == today for r in existing):
        print(f"Ya hay un análisis registrado para hoy ({today}) — nada que hacer (dedup).")
        return 0

    closed, close_reason = _us_session_closed()
    if not closed and not force:
        print(f"Sesión de EE.UU. todavía abierta — {close_reason}. No se llama al LLM "
              f"(un análisis con precios intradía bloquearía el día por el dedup; usa --force para saltarte esto).")
        return 0

    market_open, reason = _is_market_open_day(today, existing)
    if not market_open and not force:
        print(f"Mercado cerrado hoy ({today}) — {reason}. No se llama al LLM (usa --force para saltarte esto).")
        return 0
    print(f"Comprobación de mercado abierto: {reason}" + (" (ignorada por --force)" if not market_open and force else ""))

    if not PROMPT_PATH.exists():
        print(f"Falta {PROMPT_PATH}")
        return 1
    system_prompt = PROMPT_PATH.read_text(encoding="utf-8") + OUTPUT_FORMAT_ADDENDUM

    user_message, prev_date = build_user_message(today)
    print(f"Payload construido: {len(system_prompt)} chars system, {len(user_message)} chars user, prev_date={prev_date}")

    if dry_run:
        print("\n--- system prompt (primeras 500 chars) ---")
        print(system_prompt[:500])
        print("\n--- user message completo ---")
        print(user_message)
        print("\n--dry-run: no se ha llamado a la API.")
        return 0

    raw, in_tok, out_tok, latency_ms = call_model(
        MODEL, system_prompt, user_message, max_tokens=MAX_TOKENS, reasoning_effort=REASONING_EFFORT,
    )
    cost = compute_cost(MODEL, in_tok, out_tok)
    structured = extract_json_block(raw)
    prose = re.sub(r"```json\s*\{[\s\S]*?\}\s*```", "", raw).strip()

    row = {
        "date": today, "prev_date": prev_date, "model": MODEL, "reasoning_effort": REASONING_EFFORT,
        "input_tokens": in_tok, "output_tokens": out_tok, "cost_usd": round(cost, 4),
        "latency_ms": round(latency_ms), "prose": prose, "structured": structured,
        "structured_parse_ok": structured is not None,
    }
    if date_override:
        row["recovered_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"Análisis guardado — {in_tok} in / {out_tok} out tokens, ${cost:.4f}, "
          f"{latency_ms:.0f}ms, JSON estructurado: {'OK' if structured else 'FALLO'}")
    if not structured:
        print("  ADVERTENCIA: no se pudo extraer el bloque JSON — revisar prose manualmente.")
    return 0


def print_report():
    rows = _load_jsonl(OUT_PATH)
    if not rows:
        print("Sin análisis todavía en", OUT_PATH)
        return
    total_cost = sum(r.get("cost_usd", 0) for r in rows)
    ok_json = sum(1 for r in rows if r.get("structured_parse_ok"))
    print(f"market_analysis_llm.jsonl — {len(rows)} análisis, {rows[0]['date']} -> {rows[-1]['date']}")
    print(f"  coste total: ${total_cost:.2f}  |  JSON estructurado OK: {ok_json}/{len(rows)}")
    for r in rows[-5:]:
        n_signals = len(r.get("structured", {}).get("signals", [])) if r.get("structured") else "?"
        regime = r.get("structured", {}).get("market_regime", {}).get("label") if r.get("structured") else "?"
        print(f"  {r['date']}: régimen={regime}, {n_signals} señales, ${r.get('cost_usd', 0):.4f}")


def describe_failure(exc: BaseException) -> str:
    """Motivo legible de un fallo de Sol. El 402 de OpenRouter (sin crédito) dejó a
    Sol sin informe el 2 y el 3-dic-2026 sin que nadie lo viera: el paso del
    pipeline tiene continue-on-error y el run salía en verde."""
    text = f"{type(exc).__name__}: {exc}"
    status = getattr(exc, "status_code", None)
    if status == 402 or "Error code: 402" in text:
        return "OpenRouter sin crédito suficiente (402). Recarga en openrouter.ai → Credits."
    if status == 401 or "Error code: 401" in text:
        return "OpenRouter rechaza la clave (401). Revisa el secret OPENROUTER_API_KEY."
    if status == 429 or "Error code: 429" in text:
        return "OpenRouter limita las peticiones (429). Suele pasar solo; si se repite, revisa el plan."
    return text[:300]


def notify_failure(reason: str, day: str) -> bool:
    """Aviso por Telegram. Nunca lanza: si no hay secrets o falla el envío, solo lo dice."""
    token, chat_id = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("Aviso de fallo no enviado: faltan TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID.")
        return False
    try:
        from notify_telegram import send_telegram
        msg = (f"⚠️ <b>Sol no ha generado el informe de {html.escape(day)}</b>\n"
               f"{html.escape(reason)}\n"
               f"El resto del pipeline sigue. Para recuperar el día: workflow «Sol - recuperar "
               f"analisis de un dia» con esa fecha.")
        return send_telegram(token, chat_id, msg)
    except Exception as exc:  # el aviso no debe tapar el fallo original
        print(f"Aviso de fallo no enviado: {exc}")
        return False


if __name__ == "__main__":
    if "--report" in sys.argv:
        print_report()
    else:
        date_arg = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--date=")), None)
        if date_arg and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date_arg):
            sys.exit(f"--date inválida: {date_arg}")
        if date_arg and "--force" not in sys.argv:
            sys.exit("--date exige --force (es un modo de recuperación manual)")
        apply = "--apply" in sys.argv
        try:
            code = run(dry_run=not apply, force="--force" in sys.argv, date_override=date_arg)
        except Exception as exc:
            reason = describe_failure(exc)
            print(f"Sol ha fallado: {reason}", file=sys.stderr)
            if apply:
                notify_failure(reason, date_arg or _today())
            raise
        if code != 0 and apply:
            notify_failure(f"el script terminó con código {code} (ver el log del paso de Sol)",
                           date_arg or _today())
        sys.exit(code)
