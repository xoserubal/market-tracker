# Evaluación retroactiva de las señales de Sol (v1, 2026-10-27)

`py -3.12 eval.py` (el `py -3` no tiene pandas). Cruza `docs/data/market_analysis_llm.jsonl`
(31 informes, 2026-09-13 a 2026-10-27, 360 señales) con cierres de yfinance.

**Método (fijado antes de mirar retornos):** `subject` es texto libre → `resolve.py` lo traduce a
tickers (cesta de hasta 6, media simple; en «A vs B» solo la pata A; 354/360 resueltos). Entrada =
cierre de la sesión siguiente a la fecha del informe; horizontes 1/3/5/10 sesiones; resultado =
retorno de la cesta menos SPY. Evento independiente = mismo (ticker primario, convicción) sin
repetirse en 5 sesiones (207 independientes). No evalúa la narrativa, ni trigger/invalidation,
ni subjects sin ticker.

## Resultado (alfa medio vs SPY, eventos independientes)

| Convicción | h1 | h3 | h5 | h10 |
|---|---|---|---|---|
| EARLY | -0.22 (n35) | -0.47 | -0.62 | -0.67 (n26) |
| CONFIRMED | +0.32 | -0.17 | -0.88 | -2.32 (n17) |
| EARLY+CONFIRMED | -0.02 | -0.34 | -0.71 | -1.32 (n43) |
| MATURE | -0.31 | -1.80 | -3.25 | -3.39 (n7) |
| EXTENDED | -0.21 | -3.44 | n2 | -7.14 (n3) |
| bajistas (DIST/INVAL/EXT) | -0.35 | -1.93 (t-3.0) | -0.35 | -3.87 (n26, t-2.9) |

- Las etiquetas alcistas (EARLY/CONFIRMED) **no baten a SPY** en ningún horizonte (t entre -0.1 y -1.5).
- Las etiquetas **bajistas/de madurez sí apuntan en la dirección correcta** (MATURE, EXTENDED,
  INVALIDATED, DISTRIBUTION rinden por debajo de SPY a 3-10 sesiones). Es la parte con algo de señal,
  pero n pequeño (3-26), 7 etiquetas × 4 horizontes sin corrección por comparaciones múltiples,
  y los eventos del mismo día comparten régimen de mercado (el t real es menor).
- Confianza declarada (`confidence_pct`) **no discrimina**: ≥70 % no rinde mejor que 55-70 %
  (a 10 sesiones es peor: -2.91 vs +0.34).
- EARLY→CONFIRMED: de 54 tickers con EARLY, 12 llegaron a CONFIRMED. Alfa a 5 sesiones desde el
  EARLY: +0.52 (n=6, los que luego confirmaron) vs -1.91 (n=22, los que no); entrar tarde, en el
  CONFIRMED: -5.23 (n=3). **n demasiado pequeño para concluir nada.**

## Limitaciones que condicionan todo
- Solo ~6 semanas y un mercado en caída (mediana del universo -0.9 % a 7 días): el alfa vs SPY
  de una señal «alcista» en bajada es difícil. Una sola racha, un solo régimen.
- Horizontes de 10 sesiones solo existen para eventos hasta ~13-oct.
- Retorno absoluto de EARLY no mirado; costes no incluidos; 4 símbolos sin precio (YAL, WHC, WCP, R9U2).
- Descriptivo, no preregistrado.

---

# Segunda lectura (2026-12-09)

`py -3 eval.py` y después `py -3 eval_v2.py` (cortes por periodo, `change_vs_prev`,
EARLY→CONFIRMED, t agrupado por fecha del informe). 60 informes (2026-09-13 → 2026-12-08),
654 señales, 309 eventos independientes. Modelo: gpt-5.6-sol hasta el 1-dic, gpt-6.2-sol desde el
2-dic (sus eventos apenas tienen horizonte todavía).

**Fallo de medición corregido (afecta también a la primera lectura).** El calendario de precios era
la unión de todos los mercados: BTC-USD metía sábados y domingos. «h sesiones» eran h filas, y los
informes del viernes (entrada en sábado, SPY vacío) se descartaban enteros. Ahora el calendario es el
de las sesiones de EE.UU. y los demás valores se rellenan con su último cierre. Las cifras de arriba
(v1) están hechas con el fallo; las de P1 de abajo son las corregidas para el mismo periodo.
**También estaba mal la descripción del mercado de P1:** SPY subió +1,4 % y estuvo todo el periodo
sobre su SMA200 (lo que cayó fue la mediana del universo propio, no SPY).

**Periodos.** P1 = informes hasta 27-oct (SPY +1,4 %, caída máx. −2,5 %). P2 = desde 28-oct, ya con
el prompt nuevo (SPY −6,2 %, caída máx. −10,7 %, 69 % de días sobre la SMA200). Dos regímenes, cada
uno de 6 semanas. tD = t con la media por día de informe (las señales del mismo día comparten mercado).

| Alfa medio vs SPY (eventos indep.) | h1 | h3 | h5 | h10 |
|---|---|---|---|---|
| EARLY+CONFIRMED · P1 | −0,03 (n100) | −0,30 | −0,47 | +0,31 (tD +0,1) |
| EARLY+CONFIRMED · P2 | −0,21 (n25) | −1,23 | −1,54 | −1,46 (n17) |
| EARLY+CONFIRMED · todo | −0,07 | −0,48 | −0,66 (tD −1,6) | +0,06 (mediana −0,63) |
| bajistas DIST/INVAL/EXT · P1 | −0,48 | −1,31 | −1,96 | −4,04 (tD −4,0) |
| bajistas DIST/INVAL/EXT · P2 | −0,69 | −0,27 | −1,01 | −1,53 (tD −0,6) |
| bajistas + MATURE · todo | −0,41 | −1,01 | −1,53 | −2,97 (n123, tD −4,6) |

1. **EARLY/CONFIRMED siguen sin batir a SPY.** Con el triple de n y en los dos regímenes: ≈ 0 con el
   mercado subiendo (P1) y peor con el mercado cayendo (P2). Ningún tD por debajo de −2,1 ni por
   encima de +0,6. EARLY a 10 sesiones tiene media +0,27 pero mediana −1,19: la media la sostienen
   pocos casos. La confianza declarada sigue sin ordenar nada.
2. **Las etiquetas bajistas/de madurez siguen apuntando bien en conjunto** (bajistas + MATURE a
   10 sesiones −2,97, tD −4,6), **pero casi todo viene de P1.** En P2 se quedan en −1,5 a 10 sesiones
   sin significación, y DISTRIBUTION en P2 ≈ 0. EXTENDED es la más consistente (−12 % a 10 sesiones,
   0 de 8 por encima de SPY), con n=8.
3. **`change_vs_prev` (solo P2, cada señal cuenta):** NEW alcista ≈ 0 (−0,1 a −1,8, sin
   significación). **STRENGTHENED alcista es lo peor de toda la tabla:** −1,36 / −2,64 / −2,56 a
   1/3/5 sesiones (tD −2,0 / −2,6 / −2,0, n=20-24). Cuando Sol dice que una hipótesis alcista se
   refuerza, el valor rinde por debajo de SPY en los días siguientes. Las bajistas NEW/STRENGTHENED:
   ≈ 0 hasta 5 sesiones, −2,3 a 10. Ojo: STRENGTHENED se repite días seguidos sobre la misma
   hipótesis (ventanas solapadas) y 51 de 98 son DISTRIBUTION: hay que separar por dirección siempre.
4. **EARLY→CONFIRMED ya tiene n=16 (≥15).** Mediana de 8 sesiones entre ambos.
   - Entrar en todos los EARLY: −0,12 / −0,85 / −1,02 / −0,69 (n≈57).
   - Entrar en el CONFIRMED: −0,74 / −1,08 / −1,40 / −2,43 (n=16).
   - Mismos 15 tickers, pareado (CONFIRMED − EARLY): −1,15 / −0,57 / −1,43 / −4,13.
   Esperar a la confirmación empeora. Los EARLY que luego confirmaron sí rinden (+1,69 a 10 sesiones,
   frente a −1,55 los que no), pero eso se sabe después: no es operable.
5. **Sin evidencia a favor de las señales alcistas → no se construyen la memoria de hipótesis ni los
   detectores de divergencias.** Lo único con algo de señal son las etiquetas de aviso (EXTENDED,
   DISTRIBUTION, MATURE, INVALIDATED) como «no añadir / reducir», y en P2 se debilitan.

Limitaciones: 12 semanas, dos tramos de 6; sin corrección por comparaciones múltiples
(~10 etiquetas × 4 horizontes × 3 periodos); descriptivo, no preregistrado; sin costes; el cambio de
modelo del 2-dic aún no se puede medir.
