# Sol: gpt-5.6-sol frente a gpt-6.2-sol (2026-12-05)

Comparación de dos modelos para el informe diario de Sol, sin tocar producción. Tres fechas
(2, 3 y 4 de diciembre de 2026). Cada modelo recibe exactamente el mismo system prompt y el mismo
mensaje de usuario, con la misma memoria: los informes oficiales anteriores a cada fecha. Ambos con
`reasoning_effort="high"` y `max_tokens=24000`. Una ejecución por modelo y día.

- `compare.py` construye los payloads con `build_user_message()` y llama a OpenRouter pidiendo el
  coste real (`usage.include`). No escribe en `docs/data/`.
- `analyze.py` hace las comprobaciones automáticas (formato, columna Mecánico, continuidad) sin red.
- `out/`:
  - `<fecha>_<modelo>.json`: respuesta completa, tokens, latencia y coste real;
  - `<fecha>_user_message.md`: payload usado;
  - `<fecha>_user_message_produccion.md`: el que vio la recuperación de producción;
  - `analysis.json`.

**Gasto total del estudio: 1,67 $** (6 llamadas).

## 0. Hallazgo previo: la recuperación del 2 y 3 de diciembre miró al futuro

`flow_state_lib.build_context()` usa el historial de Flow completo y toma la última fila de cada
ticker como «hoy». En un día normal es correcto. Pero los informes del 2 y 3 de diciembre se
recuperaron el 4-dic a las 23:04 UTC, y su columna «Mecánico» (y los vetos de Koncorde) se calculó
con los datos del **4 de diciembre**:

| Fecha | Filas de datos | Filas con «Mecánico» distinto al real de esa fecha |
|---|---:|---:|
| 2026-12-02 | 230 | 98 |
| 2026-12-03 | 230 | 82 |
| 2026-12-04 | 230 | 0 (payload idéntico) |

Ejemplos del 2-dic: U-U.TO real `— (KONC✗)`, en producción `INFL+REV`; BZ=F real `INFL`, en
producción `— (TEMA✗)`. El informe oficial del 2-dic subió managed care a EARLY viendo esos datos.

En este estudio el historial se recorta a la fecha del informe (`--no-truncate` reproduce lo de
producción). Por eso, el 2 y el 3, mis ejecuciones de gpt-5.6-sol no son comparables con el informe
oficial. Solo el 4-dic lo es.

**Sin corregir en producción:** afecta a `sol-recover.yml` / `--date`. La corrección sería recortar
`load_flow_history` a la fecha del informe, como hace `compare.py`.

## 1. Coste

Coste real cobrado por OpenRouter (`usage.cost`) frente al que calcula `MODEL_PRICING`:

| Fecha | Modelo | Entrada | Salida (razonamiento) | Caché | Real $ | MODEL_PRICING $ | Latencia |
|---|---|---:|---:|---:|---:|---:|---:|
| 12-02 | gpt-5.6-sol | 26 054 | 8 753 (5 178) | 0 | **0,425** | 0,140 | 99 s |
| 12-02 | gpt-6.2-sol | 26 054 | 6 672 (2 967) | 0 | **0,132** | 0 (no está en la tabla) | 60 s |
| 12-03 | gpt-5.6-sol | 26 012 | 8 795 (4 748) | 6 007 | **0,392** | 0,140 | 102 s |
| 12-03 | gpt-6.2-sol | 26 012 | 6 911 (3 247) | 6 007 | **0,120** | 0 | 56 s |
| 12-04 | gpt-5.6-sol | 25 962 | 11 815 (6 516) | 6 007 | **0,482** | 0,170 | 132 s |
| 12-04 | gpt-6.2-sol | 25 962 | 6 807 (2 439) | 6 007 | **0,119** | 0 | 52 s |

**La sospecha se confirma.**
- OpenRouter cobra gpt-5.6-sol a **30 $/M de salida** (el desglose `upstream_inference_completions_cost`
  cuadra exacto) y gpt-6.2-sol a 10 $/M.
- La entrada se cobra a la tarifa de **escritura de caché**: 6,25 $/M en gpt-5.6-sol y 2,5 $/M en
  gpt-6.2-sol, no a los 5 y 2 nominales.
- Las llamadas del 3 y del 4 reutilizaron 6 007 tokens del system prompt desde caché, porque las
  hice seguidas. En producción hay una llamada al día y la caché ya habrá caducado.

Sin caché, el coste por informe sale así:

| | gpt-5.6-sol | gpt-6.2-sol |
|---|---:|---:|
| Coste real por informe | ≈ 0,46 $ | ≈ 0,13 $ |
| Lo que registra `cost_usd` | ≈ 0,15 $ | 0 (sin precio en la tabla) |
| Año (~250 informes) | ≈ 115 $ | ≈ 33 $ |

Con esos precios, `market_analysis_llm.jsonl` registra **8,65 $** en 58 informes (13-sep → 4-dic), y el
coste estimado sería **≈ 26 $**. No sé desde cuándo cobra OpenRouter 5/30: el dato bueno está en el
panel de actividad de OpenRouter.

**`MODEL_PRICING` no tiene gpt-6.2-sol:** `compute_cost()` devuelve 0. Si se cambia de modelo, hay que
añadirlo y corregir gpt-5.6-sol.

gpt-6.2-sol también razona menos (2,4-3,2k tokens frente a 4,7-6,5k) y tarda la mitad.

## 2. Formato

| | gpt-5.6-sol | gpt-6.2-sol |
|---|---|---|
| JSON parsea | 3/3 | 3/3 |
| Campos del addendum (incl. `change_vs_prev`) | todos, 0 vacíos | todos, 0 vacíos |
| Valores fuera del vocabulario (convicción, cambio, régimen) | 0 | 0 |
| `confidence_pct` en múltiplos de 5 | 26/26 | 28/28 |
| La prosa abre con «QUÉ HA CAMBIADO HOY» | 3/3 | 3/3 |
| `finish_reason` | stop | stop |
| Longitud de la prosa (caracteres) | 8 063 / 8 789 / 10 674 | 5 708 / 5 919 / 7 128 |

gpt-6.2-sol es más compacto: usa tablas para las hipótesis debilitadas y en cada una cierra con
«qué cambió / decisión». gpt-5.6-sol repite la estructura SIGNAL/INTERPRETATION/ACTION/TRIGGER/
INVALIDATION en prosa. Ambas cumplen el prompt.

## 3. Fidelidad a los datos

Comprobé contra el `user_message` de cada fecha unas 40 cifras de gpt-5.6-sol y unas 55 de
gpt-6.2-sol. **Errores encontrados: 0 en ambos; inventos: 0.** Diez de cada uno, priorizando los
datos derivados (diferencias, recuentos) frente a los copiados:

**gpt-5.6-sol**

| # | Fecha | Cifra citada | Payload | OK |
|---|---|---|---|---|
| 1 | 12-02 | HCC Flow +10,1 → +13,1 con CONT | 13,1, ΔFlow 3,0, CONT | ✓ |
| 2 | 12-02 | CCJ −0,8 → +11 | 11, ΔFlow 11,8 | ✓ |
| 3 | 12-02 | SI=F −9,9 → +2,9 | 2,9, ΔFlow 12,8 | ✓ |
| 4 | 12-02 | ASPI +52 % día, +123 % semana | 52 %, 123 % | ✓ |
| 5 | 12-02 | Real yield 2,88 %, umbral 2,90 % | 2,88 | ✓ |
| 6 | 12-04 | NVDA frente al SPX −8/−26/−35 pp (1W/1M/3M) | −8−0, −31−(−5), −40−(−5) | ✓ |
| 7 | 12-04 | Nasdaq −2 %, Flow −0,3, ΔFlow −10,2 | igual | ✓ |
| 8 | 12-04 | RSP frente al SPX +1/+3/+5 pp | 1−0, −2−(−5), 0−(−5) | ✓ |
| 9 | 12-04 | ΔFlow AMD −26,2, NBIS −28,4 | igual | ✓ |
| 10 | 12-04 | Real yield 2,91 → 2,95; breakeven baja | 2,91 / 2,95; 2,15 → 2,12 | ✓ |

**gpt-6.2-sol**

| # | Fecha | Cifra citada | Payload | OK |
|---|---|---|---|---|
| 1 | 12-02 | Uranio: de 3 a 6 nombres con Flow positivo, 2 con veto | 3 → 6; U-U.TO y LEU con KONC✗ | ✓ |
| 2 | 12-02 | URNM frente a URTH +7 pp 1W, −5 pp 1M | 10−3, −7−(−2) | ✓ |
| 3 | 12-02 | Productores de petróleo: de 5 a 7 de 8 positivos | 5 → 7 (solo KOS negativo) | ✓ |
| 4 | 12-02 | Argentina: 5 de 13 con Flow positivo | CEPU, PAM, LOMA, TGS, BUR | ✓ |
| 5 | 12-02 | GOOGL por detrás de XLC 1/5/11 pp | 5−6, 5−10, −13−(−2) | ✓ |
| 6 | 12-03 | TLT −5,5, −5,5, −6,7; real 2,88 → 2,91 | igual | ✓ |
| 7 | 12-03 | ROOT INFL+REV, Flow −2,2, ΔFlow +4,8, RSI 46, 1W +9 % frente a XLF 0 % | igual | ✓ |
| 8 | 12-04 | Semiconductores: de 4/5 a 1/5 positivos | ACMR, MU, AMD, NBIS → solo MU | ✓ |
| 9 | 12-04 | Sectores de EE. UU.: de 10/10 a 8/10 positivos | XLK y XLF pasan a negativo | ✓ |
| 10 | 12-04 | CVS / HUM / UNH frente a XLV a 1M: +10 / +5 / −10 pp | 8−(−2), 3−(−2), −12−(−2) | ✓ |

**Diferencia:** gpt-6.2-sol sustenta más afirmaciones con aritmética relativa (diferencias en pp y
recuentos «x de n»), justo lo que pide el addendum en lugar de comparar dos Flows. También añade
cautelas correctas:
- «no uso la columna Δ 1S como variación entre snapshots»;
- un párrafo de control de datos sobre filas duplicadas y velas antiguas (VAL, MRR.XA).

## 4. Coherencia con la columna «Mecánico»

**Aperturas de EARLY/CONFIRMED (hipótesis nuevas o promovidas desde la memoria).** Las dos tienen INFL:
- gpt-5.6-sol, 2-dic: SLV/plata `NEW` → SLV con `INFL`;
- gpt-6.2-sol, 3-dic: ROOT `NEW` → `INFL+REV`. La registra como «modo sombra».

**Mantenimientos sin evento técnico hoy.** Uranio, plata y TSLA siguen en EARLY o CONFIRMED con «—» o
solo con REV, y ambos modelos lo justifican con la regla MANTENER. Permitido.

**Vetos:**
- Ninguno abre una hipótesis sobre un ticker con KONC✗/TEMA✗.
- gpt-6.2-sol el 3-dic mantiene el uranio EARLY (WEAKENED) incluyendo U-U.TO, que tiene KONC✗, pero
  lo cita explícitamente.
- En petróleo, los dos usan el TEMA✗ de WTI/Brent como motivo para no girar la tesis.

**Una desviación menor de gpt-5.6-sol (2-dic).** Rebaja XLV/DHR/BSX de EARLY a **WATCH**, aunque XLV
marca `MATURE`. El addendum dice: «Rebaja a MATURE si la columna dice MATURE». gpt-6.2-sol la rebaja a
**MATURE**, como pide la regla.

## 5. Continuidad

- La sección «HIPÓTESIS VIVAS QUE NO HAS REPETIDO» **no aparece en ninguna de las tres fechas**: no
  había hipótesis abiertas sin repetir. Esa parte no se puede juzgar con este estudio.
- Con las hipótesis del día anterior, ambos retoman en la prosa todas las de la memoria (11/11, 9/9 y
  10/10).
- En el JSON, gpt-6.2-sol las recoge más a menudo:

  | Fecha | gpt-5.6-sol | gpt-6.2-sol |
  |---|---|---|
  | 12-02 | 5/11 | 9/11 |
  | 12-03 | 7/9 | 7/9 |
  | 12-04 | 9/10 | 9/10 |

- Los dos invalidan el 3-dic la tesis TLT/XLU/XLRE con la condición exacta escrita en la memoria (TLT
  bajo cero dos sesiones y real yield ≥ 2,90 %).
- gpt-5.6-sol, el 4-dic, repite en el JSON tres hipótesis UNCHANGED (TSLA, GOOGL/XLC, XLP). El
  addendum pide no repetirlas por rutina.

## 6. Contenido

| | gpt-5.6-sol | gpt-6.2-sol |
|---|---|---|
| Régimen (12-02 / 03 / 04) | correction 60 / 65 / 75 | correction 65 / 65 / 75 |
| Señales (12-02 / 03 / 04) | 6 / 8 / 12 | 9 / 9 / 10 |
| Tesis alcista prioritaria | carbón, uranio, plata (2-dic); managed care (4-dic) | carbón (HCC), uranio; managed care centrada en HUM |

Las tesis centrales coinciden día a día: corrección en reparación sin estrés sistémico, distribución
en semiconductores y cripto el 4-dic, managed care como mejora más clara, y plata, uranio y carbón
debilitándose.

**Diferencias concretas:**
- **Plata, 2-dic.** gpt-5.6-sol abre EARLY (SLV con INFL). gpt-6.2-sol no la abre ese día, aunque al
  día siguiente la sigue, porque la memoria del 3 (informe oficial) ya la tenía.
- **Managed care, 2-dic.** gpt-6.2-sol la sube a «WATCH fortalecida» y separa HUM («HUM confirma por
  sí sola; la cesta todavía no»). gpt-5.6-sol la deja en WATCH solo en la prosa.
- **Petróleo, 2-dic.** gpt-5.6-sol pasa de DISTRIBUTION a WATCH. gpt-6.2-sol mantiene DISTRIBUTION
  debilitada hasta que se cumpla la condición de Brent que la memoria fijaba.
- **ROOT, 3-dic.** Solo gpt-6.2-sol abre una hipótesis nueva (EARLY en sombra, con INFL+REV).
- **4-dic.** gpt-5.6-sol añade una sugerencia de cobertura (put spread sobre SPX/XSP) y una lectura
  explícita de «desconcentración hacia equal weight, salud y defensivos». gpt-6.2-sol separa
  explícitamente las acciones petroleras del crudo («XLE +2 % a 1W frente a WTI 0 % y Brent −4 %»).

**Variación entre ejecuciones.** El 4-dic es el único día en que el payload coincide con el de
producción:
- **gpt-6.2-sol reproduce las 9 señales del informe oficial** (gpt-5.6-sol) con la misma convicción y
  el mismo `change_vs_prev` en las 9, y añade GOOGL/XLC como WATCH;
- **volver a ejecutar gpt-5.6-sol** da 12 señales (3 UNCHANGED de más) y cambia TSLA de WEAKENED a
  UNCHANGED.

Es decir, la diferencia entre modelos es del mismo orden que la diferencia entre dos ejecuciones del
mismo modelo.

## 7. Lo que no se puede juzgar

- Qué modelo «acierta el mercado»: tres días no dicen nada sobre eso.
- Comportamiento en otro régimen. Los tres días son «correction» y la memoria era muy parecida.
- La gestión de «HIPÓTESIS VIVAS», que no apareció.
- La estabilidad: una sola ejecución por modelo y día. La comparación del 4-dic sugiere que la
  variación entre ejecuciones no es despreciable.
- El 2 y el 3 de diciembre, mis ejecuciones no son comparables con el informe oficial (punto 0).

## 8. Conclusión

**Sí: gpt-6.2-sol mantiene la calidad a menos de un tercio del coste**, con la cautela de que son solo
tres días y un único régimen.

- **Coste:** cada informe sale a ~0,13 $, frente a ~0,46 $ (×3,5 más barato). Además tarda la mitad.
- **Formato:** cumple todo, igual que el actual.
- **Fidelidad:** 0 errores en ~55 cifras comprobadas, con más aritmética relativa bien hecha.
- **Reglas de Mecánico:** las sigue igual o algo mejor (el caso XLV MATURE).
- **Memoria:** la arrastra mejor al JSON.
- **El 4-dic coincide con el informe oficial más que una repetición del propio gpt-5.6-sol.**
- **Pierde algo:** prosa más corta y menos contexto narrativo. Por ejemplo, no hace la lectura de
  «desconcentración» del 4-dic ni sugiere coberturas.

**Recomendación (no aplicada):** probarlo en producción en paralelo unas 2 semanas antes de sustituir,
guardando ambos informes. Al cambiar, añadir `openai/gpt-6.2-sol: (2.00, 10.00)` a `MODEL_PRICING` y
corregir gpt-5.6-sol a 5/30, o mejor, registrar el `usage.cost` real como hace `compare.py`.
