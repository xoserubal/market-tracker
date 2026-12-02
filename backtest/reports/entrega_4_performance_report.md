# Entrega 4 — Performance Report: RotationScore Signal Backtest

## Resumen ejecutivo

**Veredicto:** NO CONFIRMADO: alpha positivo pero t-stat < 1.5 (muestra pequena)

- Señales COMPRA — alpha medio 13w (Modo A): +2.3%  | hit rate: +49.2%  | t-stat: 0.43
- ROT. TEMPRANA: 41% convergen a COMPRA/ACUMULAR  | lead time mediano: 21w
- Recession basket: alpha medio 13w en transiciones = -0.3%

---

## Sección 1 — Alpha por tipo de señal

### Modo A

| Señal | Hz | N obs | N ind. | Mean α | Median α | Std | t-stat | Hit% |
|-------|-----|-------|--------|--------|----------|-----|--------|------|
| COMPRA | 4w | 1182 | 18 | +1.0% | -0.2% | +10.4% | 0.40 | +47.5% |
| COMPRA | 13w | 1147 | 18 | +2.3% | -0.1% | +23.0% | 0.43 | +49.2% |
| COMPRA | 26w | 1125 | 18 | +5.1% | -0.6% | +43.0% | 0.50 | +47.4% |
| ACUMULAR | 4w | 1984 | 18 | -0.1% | -0.2% | +5.3% | -0.06 | +47.7% |
| ACUMULAR | 13w | 1971 | 18 | -0.0% | -0.6% | +11.2% | -0.01 | +45.0% |
| ACUMULAR | 26w | 1952 | 18 | +0.2% | -1.0% | +15.7% | 0.05 | +46.7% |
| ROT. TEMPRANA | 4w | 52 | 15 | -1.3% | -0.8% | +5.4% | -0.94 | +42.3% |
| ROT. TEMPRANA | 13w | 46 | 15 | +2.4% | +2.2% | +7.1% | 1.32 | +63.0% |
| ROT. TEMPRANA | 26w | 45 | 14 | +3.8% | +3.5% | +8.8% | 1.64 | +68.9% |
| VIGILAR | 4w | 9548 | 19 | +0.1% | -0.1% | +5.5% | 0.09 | +48.6% |
| VIGILAR | 13w | 9464 | 19 | +0.4% | -0.3% | +12.7% | 0.14 | +47.6% |
| VIGILAR | 26w | 9309 | 19 | +1.1% | -0.5% | +24.1% | 0.19 | +47.7% |
| IGNORAR | 4w | 6245 | 19 | +0.0% | +0.0% | +6.1% | 0.03 | +50.0% |
| IGNORAR | 13w | 6212 | 19 | +0.4% | +0.1% | +11.6% | 0.16 | +50.3% |
| IGNORAR | 26w | 6162 | 19 | +0.8% | -0.4% | +18.3% | 0.19 | +48.4% |
| ACUMULAR* | 4w | 117 | 11 | -1.9% | -1.9% | +8.0% | -0.78 | +35.9% |
| ACUMULAR* | 13w | 117 | 11 | -4.8% | -5.3% | +13.7% | -1.17 | +29.1% |
| ACUMULAR* | 26w | 117 | 11 | -13.4% | -13.6% | +15.0% | -2.95 | +12.8% |

### Modo B

| Señal | Hz | N obs | N ind. | Mean α | Median α | Std | t-stat | Hit% |
|-------|-----|-------|--------|--------|----------|-----|--------|------|
| COMPRA | 4w | 1134 | 18 | +0.8% | -0.3% | +10.3% | 0.31 | +46.6% |
| COMPRA | 13w | 1105 | 18 | +2.0% | -0.2% | +23.1% | 0.37 | +48.2% |
| COMPRA | 26w | 1099 | 18 | +4.7% | -0.6% | +43.0% | 0.46 | +47.3% |
| ACUMULAR | 4w | 1974 | 18 | -0.1% | -0.1% | +5.2% | -0.06 | +47.9% |
| ACUMULAR | 13w | 1959 | 18 | -0.1% | -0.6% | +11.1% | -0.04 | +44.9% |
| ACUMULAR | 26w | 1945 | 18 | -0.1% | -1.0% | +14.7% | -0.04 | +46.5% |
| ROT. TEMPRANA | 4w | 53 | 15 | -0.7% | -0.6% | +6.9% | -0.41 | +43.4% |
| ROT. TEMPRANA | 13w | 47 | 15 | +2.6% | +2.2% | +7.1% | 1.39 | +63.8% |
| ROT. TEMPRANA | 26w | 45 | 14 | +3.8% | +3.5% | +8.8% | 1.64 | +68.9% |
| VIGILAR | 4w | 9605 | 19 | +0.1% | -0.1% | +5.5% | 0.11 | +48.6% |
| VIGILAR | 13w | 9517 | 19 | +0.5% | -0.3% | +12.8% | 0.16 | +47.7% |
| VIGILAR | 26w | 9342 | 19 | +1.2% | -0.5% | +24.4% | 0.21 | +47.7% |
| IGNORAR | 4w | 6245 | 19 | +0.0% | +0.0% | +6.1% | 0.03 | +50.0% |
| IGNORAR | 13w | 6212 | 19 | +0.4% | +0.1% | +11.6% | 0.16 | +50.3% |
| IGNORAR | 26w | 6162 | 19 | +0.8% | -0.4% | +18.3% | 0.19 | +48.4% |
| ACUMULAR* | 4w | 117 | 11 | -1.9% | -1.9% | +8.0% | -0.78 | +35.9% |
| ACUMULAR* | 13w | 117 | 11 | -4.8% | -5.3% | +13.7% | -1.17 | +29.1% |
| ACUMULAR* | 26w | 117 | 11 | -13.4% | -13.6% | +15.0% | -2.95 | +12.8% |

---

## Sección 2 — COMPRA por régimen (alpha 13w, Modo A)

| Regimen | N obs | Mean α 13w | Hit% | t-stat |
|---------|-------|------------|------|--------|
| Bull Pleno | 233 | +10.1% | +61.4% | 0.58 |
| Bull Maduro | 706 | +1.2% | +48.4% | 0.30 |
| Transición | 201 | -2.3% | +39.3% | -0.87 |
| Risk-OFF | 7 | -8.5% | +0.0% | -4.38 |

### Modo B

| Regimen | N obs | Mean α 13w | Hit% | t-stat |
|---------|-------|------------|------|--------|
| Bull Pleno | 233 | +10.1% | +61.4% | 0.58 |
| Bull Maduro | 666 | +0.5% | +46.8% | 0.14 |
| Transición | 184 | -2.0% | +40.2% | -0.74 |
| Risk-OFF | 22 | -5.3% | +18.2% | -1.93 |

---

## Sección 3 — COMPRA por clúster (alpha 13w, Modo A)

| Cluster | N obs | Mean α 13w | Hit% | t-stat |
|---------|-------|------------|------|--------|
| Growth | 162 | +14.5% | +64.8% | 0.59 |
| Commodities | 312 | +1.4% | +44.2% | 0.17 |
| Value/Cyclical | 434 | +0.8% | +50.2% | 0.26 |
| Small/EM | 70 | +0.0% | +52.9% | 0.00 |
| Defensive | 141 | -2.3% | +39.7% | -0.70 |
| Duration | 28 | -3.9% | +35.7% | -0.40 |

### Modo B

| Cluster | N obs | Mean α 13w | Hit% | t-stat |
|---------|-------|------------|------|--------|
| Growth | 162 | +14.5% | +64.8% | 0.59 |
| Value/Cyclical | 414 | +0.7% | +49.3% | 0.22 |
| Commodities | 295 | +0.1% | +42.4% | 0.01 |
| Small/EM | 70 | +0.0% | +52.9% | 0.00 |
| Defensive | 136 | -2.4% | +38.2% | -0.72 |
| Duration | 28 | -3.9% | +35.7% | -0.40 |

---

## Sección 4 — ROT. TEMPRANA

Total ROT. TEMPRANA emitidas: **149** (ambos modos)

- Convergieron a COMPRA/ACUMULAR: **61** (41%)
- Lead time (semanas): media=19.0  mediana=21  IQR=[7, 39]
- Convergencia por señal:
  - ACUMULAR: 34
  - COMPRA: 27

**Alpha 13w desde ROT. TEMPRANA:** +2.5%  | n=93
**Alpha 13w desde señal convencional (convergencia):** +1.4%  | n=42

---

## Sección 5 — Recession basket

Transiciones a Risk-OFF/Capitulacion detectadas: **14**

| Fecha | Anterior → Nuevo | INFL | α4w | α13w | α26w |
|-------|-----------------|------|-----|------|------|
| 2008-09-26 | Transición → Risk-OFF | no | +10.1% | +20.2% | +18.7% |
| 2022-05-06 | Transición → Risk-OFF | SI | -2.3% | +1.0% | +9.1% |
| 2022-11-11 | Transición → Risk-OFF | no | +2.0% | -7.8% | -5.4% |
| 2023-02-10 | Transición → Risk-OFF | no | +1.1% | +2.6% | -9.1% |
| 2023-10-20 | Transición → Risk-OFF | no | -4.3% | -9.7% | -13.5% |
| 2008-09-26 | Transición → Risk-OFF | no | +10.1% | +20.2% | +18.7% |
| 2022-05-06 | Transición → Risk-OFF | SI | -2.3% | +1.0% | +9.1% |
| 2022-11-11 | Transición → Risk-OFF | no | +2.0% | -7.8% | -5.4% |
| 2023-02-10 | Transición → Risk-OFF | no | +1.1% | +2.6% | -9.1% |
| 2023-10-20 | Transición → Risk-OFF | no | -4.3% | -9.7% | -13.5% |
| 2024-04-19 | Transición → Risk-OFF | no | -3.3% | -6.9% | -11.8% |
| 2024-07-26 | Transición → Risk-OFF | no | +1.3% | -7.4% | -16.8% |
| 2024-10-11 | Transición → Risk-OFF | no | -4.7% | -9.8% | +8.4% |
| 2025-10-31 | Transición → Risk-OFF | no | +4.5% | +7.3% | — |

**Alpha 13w basket completo:** -0.3%  n=14
**Alpha 13w regimen deflacionario:** -0.5%  n=12
**Alpha 13w regimen inflacionario:** +1.0%  n=2
**Falsos positivos (basket underperforma SPY en 4w):** 6/14 (43%)

---

## Sección 6 — Modo A vs Modo B (2023-04-18 en adelante)

- COMPRA: Modo A α13w=+1.2%  Modo B α13w=-3.7%  nA=231  nB=172
- ACUMULAR: Modo A α13w=-1.2%  Modo B α13w=-2.0%  nA=362  nB=348
- VIGILAR: Modo A α13w=+0.3%  Modo B α13w=+0.6%  nA=2493  nB=2565

---

## Sección 7 — Limitaciones y caveats

1. **Autocorrelacion:** una señal COMPRA persistente genera observaciones correlacionadas. Se reporta `n_independent` (primer punto de cada bloque) para el t-stat.
2. **Muestra pequena en ROT. TEMPRANA:** 32-36 señales en total (ambos modos) limita la significancia estadistica.
3. **Un unico ciclo secular:** el periodo 2005-2026 es mayoritariamente alcista; los alphas en regimenes de estres pueden estar infraestimados.
4. **HY ausente pre-2023:** el Modo B infravalora el estres en crisis pre-2023. Afecta regimenes de capitulacion/risk-off historicos.
5. **Sin costes de transaccion ni slippage:** los alphas son brutos.
6. **No es portfolio real:** se analiza el alpha de cada señal individualmente, no una estrategia de portfolio con sizing y rebalance.

---

## Conclusiones

**¿Las señales COMPRA dan alpha?**  Alpha medio 13w = +2.3%, hit rate = +49.2%, t-stat = 0.43. NO CONFIRMADO: alpha positivo pero t-stat < 1.5 (muestra pequena).

**¿ROT. TEMPRANA adelanta?**  DEBIL — solo 41% convergen.

**¿El framework detecta crisis?**  NO — alpha medio negativo (-0.3% a 13w en transiciones).

