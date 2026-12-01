# Preregistro — Pánico en la bolsa con el crédito sano (v1, BORRADOR sin firmar)

**Estado:** borrador del 2026-12-01. No se ha calculado ningún retorno ni caída posterior con estas definiciones.
Alcance: investigación en `research/panic_credit_v1/`. No toca ninguna cartera, señal, alerta ni el pipeline.

## 0. Pregunta y origen
En la caída de noviembre de 2026 (S&P 500 en 6.910 el 20-nov, −12 % desde máximos) el VIX llegó a 35,9, pero el crédito
siguió lejos de una crisis (HY 376 pb, IG < 100 pb) y la liquidez estable. Después rebotó.

**Pregunta:** cuando hay pánico en la bolsa, ¿la caída posterior es menor (y el rebote mayor) si el crédito está sano que
si está tensionado?

La idea nace de un solo caso visto a posteriori. Por eso ese caso no cuenta como evidencia (además, no tiene 63 sesiones
de futuro).

## 1. Exposición previa declarada
- **2005-2026:** `research/cava_vs_vix_v1` ya midió el VIX alto sin dividir por crédito (de media, +5,9 % a 63 sesiones).
  Esa parte de la historia no es fresca.
- **Ningún estudio del proyecto ha usado datos anteriores a 1990.** Por eso la confirmación se hace en 1934-1985.
- **Para este borrador** se descargaron los cierres del S&P 500 y los diferenciales de crédito. Se usaron solo para
  definir y contar episodios con información pasada (`counts.py`). No se ha calculado ningún resultado posterior.
- El cruce BAA10Y-HY (abajo) usa solo el nivel del crédito, no resultados de bolsa.

## 2. Datos
- **Bolsa:** `^GSPC`, cierres diarios desde 1927 (yfinance). Índice de precios, sin dividendos.
- **Crédito, misma definición en todas las épocas:** S = Baa − Aaa de Moody's (FRED).
  - **Bloque B (1934-1985):** mensual (`BAA`, `AAA`). El dato del mes m se usa desde la 5.ª sesión del mes m+1.
  - **Bloque A (1986-2026):** diario (`DBAA`, `DAAA`), con el valor de la sesión anterior (t−1).
- **Por qué no el HY:** FRED solo sirve 3 años de `BAMLH0A0HYM2` (licencia ICE).
  - El HY de 2023-2026 se informa solo como descriptivo.
  - Comprobado: con 745 días comunes, BAA10Y y HY correlacionan 0,39 en nivel y 0,67 en cambios a 21 sesiones.
  - Baa−Aaa es una medida de tensión de crédito más amplia y algo más lenta que el HY. Las conclusiones valen para esa
    medida, no automáticamente para el HY.
- **El VIX solo existe desde 1990** (VXO desde 1986). Por eso el pánico primario se mide con la volatilidad realizada,
  disponible en todas las épocas. El VIX va en el bloque A como sensibilidad.

## 3. Definiciones (fijadas antes de ver resultados)
- **Día de pánico t:** RV10 (desviación típica de 10 retornos logarítmicos diarios × √252) en o por encima del
  percentil 90 de las 1 259 sesiones anteriores (5 años, sin incluir t).
- **Episodio:** empieza el primer día de pánico tras ≥ 21 sesiones sin pánico. Incluye todos los días de pánico hasta
  que pasan 21 sesiones sin pánico.
- **Nivel de crédito L(t):** percentil de S frente a sus 1 259 sesiones anteriores.
- **Crédito sano:** L < 0,80. **No sano:** L ≥ 0,80. Cada día de pánico se clasifica con su propio L, así que un episodio
  puede tener días de los dos grupos.
- **Movimiento del crédito M21** (solo bloque A, diario): S(t−1) − S(t−22), comparado con su percentil 90 de 5 años.
- **Resultados, desde el cierre de t:**
  - **MDD21 (primario):** caída máxima del cierre de t+1 a t+21 frente al cierre de t, en %. Responde a «¿sigue
    cayendo?».
  - **R63:** retorno a 63 sesiones. Responde a «¿rebota?».
  - **D5:** si MDD21 ≤ −5 % (sí/no).

El caso de noviembre de 2026 cae en «pánico con crédito sano» con las dos versiones de crédito (RV10 percentil 92-98;
L = 0,05 mensual y 0,20 diario).

## 4. Hipótesis
- **H1 (primaria):** en los días de pánico, el MDD21 medio con crédito sano es menos negativo que con crédito no sano.
  - Estadístico: diferencia (sano − no sano) de las medias por episodio. Primero se promedian los días de cada episodio
    dentro de su grupo y luego se promedian los episodios, para que un episodio largo no pese más.
- **H2 (primaria):** el mismo contraste con R63 (sano − no sano > 0).
- **H3 (gradiente, una sola prueba):** con tres tramos de crédito (L < 0,5; 0,5-0,8; ≥ 0,8), el MDD21 empeora de forma
  monótona. Se exige el orden correcto de las tres medias, no se elige la mejor casilla.
- **Descriptivo:**
  - severidad del pánico p90 / p95 / p98 cruzada con crédito sano/no sano;
  - D5 por grupo;
  - el coste: R63 de los días de pánico con crédito sano frente a los días sin pánico.

## 5. Bloques e inferencia
- **Bloque B (1934-1985), confirmatorio:** decide el veredicto. 67 episodios: 53 con días de crédito sano y 23 con días
  no sanos (`counts.json`).
- **Bloque A (1986-2026), réplica:** misma regla, se informa por separado en 1986-2009 (33 episodios, 13 con días no
  sanos) y 2010-2026-08 (17 episodios, solo 4 con días no sanos). Este último tramo apenas tiene crédito tensionado.
- **Intervalos:** bootstrap por episodios (se remuestrean episodios enteros), 5 000 repeticiones, semilla 20261201.
- **Potencia aproximada:** con una dispersión entre episodios de unos 5 puntos de MDD21 (supuesto, no medido), el
  bloque B distingue diferencias de unos 2,5-3 puntos. Efectos más pequeños saldrán inconcluyentes.

## 6. Clasificación
**Efecto mínimo de interés (EMI): 2 puntos de MDD21.** [DECIDIR]

- **SOPORTADO,** si se cumple todo:
  1. bloque B: H1 ≥ +2 puntos y el límite inferior del IC 95 % > 0;
  2. bloque B: H2 > 0;
  3. bloque A (1986-2026 junto): H1 con el mismo signo;
  4. H1 > 0 con el pánico por VIX en el bloque A (sensibilidad).
- **NO SOPORTADO:** en el bloque B, el límite superior del IC 95 % de H1 es < +2 puntos. El crédito sano no reduce
  la caída posterior de forma útil.
- **INCONCLUYENTE:** el resto.

**Sensibilidades (se informan todas, ninguna decide):**
- solo el primer día de cada episodio;
- pánico al percentil 95;
- corte de crédito en 0,70 y en 0,90;
- crédito con 2 meses de retraso en el bloque B;
- en el bloque A, pánico por VIX/VXO en vez de RV10, y crédito con nivel y movimiento (sano = L < 0,80 y M21 por
  debajo de su percentil 90);
- HY 2023-2026, descriptivo.

No se probarán otros umbrales, ventanas ni medidas.

## 7. Qué significa «multinivel» aquí
Sí multinivel, pero solo en tres sentidos fijados de antemano:
1. **Severidad del pánico:** p90, p95 y p98, como gradiente descriptivo.
2. **Crédito en dos ejes, nivel y movimiento:** en noviembre el nivel estaba sano, pero el crédito se ampliaba. El
   movimiento solo puede medirse a diario desde 1986, así que va como sensibilidad.
3. **Épocas:** se confirma en un periodo que no ha usado ningún estudio del proyecto.

No es una rejilla de umbrales en la que se elija la casilla que mejor salga: con 117 episodios en total, cada casilla
tendría 5-15 episodios y la mejor saldría bien por azar.

## 8. Pendiente antes de firmar
1. **[DECIDIR]** EMI de 2 puntos.
2. **[DECIDIR]** Aceptar 1934-1985 como bloque confirmatorio. Es la única historia fresca, pero sin VIX, con otro
   régimen de la Fed y con el crédito mensual. Si sale en 1934-1985 y no en 1986-2026, no se considera soportado.
3. Firmar. La huella SHA-256 se guarda en `research/panic_credit_v1/PREREGISTRO.sha256` antes de calcular nada.

## 9. Firma
(sin firmar)
