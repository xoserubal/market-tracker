# Journal: análisis manual en el Technical Explorer (2026-11-29)

Petición «Ampliación del Technical Explorer — Human-in-the-loop». Es la base del futuro Decision Journal: un único
almacén para divergencias manuales, cuaderno por activo e hipótesis.

## Almacén

- **Ubicación y formato:**
  - SQLite (`node:sqlite`, Node 24) en `private/journal/journal.sqlite`, o en `JOURNAL_DB`;
  - fuera del repositorio y no se sirve como fichero; solo lo usa el servidor local. En la nube las rutas no existen.
- **Tablas:**
  - `items`: identidad inmutable (id, tipo, activo, autor, fecha y modo prospectivo/retrospectivo);
  - `revisions`: cada cambio es una revisión nueva, con fecha, autor y motivo; el estado vigente es la última, y
    borrar es una revisión con `_deleted`;
  - `evaluations`: evaluaciones de hipótesis, automáticas o manuales.
- **Inmutabilidad:** triggers de SQLite impiden `UPDATE` y `DELETE` en las tres tablas. El historial no se puede
  reescribir ni por error del código.
- **Tipos:**
  - `note`: observación del cuaderno;
  - `hypothesis`;
  - `manual_div`: divergencia manual o variante de un evento automático;
  - `hide_auto`: evento automático ocultado en la vista personal.
- **Exportación y copia:**
  - `GET /api/journal/export` devuelve todo en JSON;
  - `backup(dest)` (`VACUUM INTO`) hace una copia consistente;
  - para llevarlo al VPS basta con copiar el fichero.

## Divergencias manuales

- **Edición:**
  - nueva manual o variante del evento automático seleccionado;
  - los cuatro pivotes (precio A/B e indicador A/B) se eligen por separado con un clic sobre la vela;
  - el arrastre no viene en lightweight-charts y se dejó para después.
- **Puntos:** se guardan como {fecha de la vela, valor de la serie}, nunca en píxeles.
  - El precio puede ser el cierre o el mínimo/máximo de la vela.
  - El índice de la vela sale del `logical` que da la librería en cada clic.
- **Magnitudes:** al guardar se recalculan con las definiciones del motor (velas entre pivotes, Δ precio, Δ indicador,
  |z| sobre 252 velas) y se clasifica la familia. Si los puntos no forman una divergencia, se indica así.
- **Distinción visual:**
  - automáticas: continua = confirmada, discontinua = provisional, punteada = invalidada;
  - manuales: raya larga morada;
  - variantes: raya larga ámbar.
- **Gestión:** editar o retirar conserva el historial. Los eventos automáticos se pueden ocultar en la vista personal
  y volver a mostrar.
- **Separación del motor:** ni su registro ni su índice se tocan. En el Screener, el filtro «Procedencia» es solo
  automáticas por defecto; las manuales se activan aparte.

## Cuaderno por activo

- **Contenido de cada observación:**
  - fecha y hora, autor y texto;
  - categoría: técnica, fundamental, catalizador o general;
  - temporalidad e indicador, si se vincula al gráfico;
  - referencias al evento automático o a la divergencia manual seleccionados.
- **Revisiones:** al revisar se crea una versión nueva y la anterior queda en el historial.

## Hipótesis

- **Campos:**
  - descripción y evidencia de ese momento;
  - tipo: cuantitativa o cualitativa;
  - condición, invalidación opcional y fecha límite;
  - precio inicial: el último cierre, con su fecha;
  - regla de evaluación;
  - referencias.
- **Referencia al gráfico** (`chart_ref`): temporalidad, indicador, versión y configuración del motor, fuente, fecha
  de los datos y una foto de las últimas 120 velas y del indicador.
- **Una vez guardada, la formulación queda congelada:**
  - revisar el objetivo, la fecha límite, la regla o el precio inicial da error 409;
  - solo se pueden añadir notas o retirarla.
  - La fecha de formulación la pone el servidor.
- **Prospectiva o retrospectiva:** las retrospectivas se marcan y no se evalúan automáticamente.
- **Condiciones automáticas** (`shared/journal-eval.js`, determinista, sin LLM ni probabilidades): alcanzar un precio
  (al alza o a la baja), cerrar por encima o por debajo, subir o bajar un %, y objetivo antes que invalidación. Todas
  con fecha límite.
- **Reglas de evaluación:**
  - empieza en la sesión siguiente a la formulación;
  - si objetivo e invalidación coinciden en la misma vela, «no evaluable (ambigua)»; si el objetivo es de cierre y
    la invalidación intradía, gana la invalidación;
  - si el cierre del día inicial difiere más de un 25 % del precio guardado (split), «no evaluable»;
  - calcula MFE y MAE desde el precio inicial, y el tiempo hasta la resolución en sesiones y días.
- **Estados:** pendiente, cumplida, incumplida, invalidada y no evaluable. Las cualitativas se evalúan a mano.
- **Consulta:** la vista «📓 Hipótesis» del Screener las muestra por estado, con un resumen por activo, días hasta la
  resolución y MFE/MAE. No hay puntuaciones ni estudios.

## API (para la página y para futuros agentes)

| Ruta | Uso |
|---|---|
| `GET /api/journal/items?asset=&kind=&deleted=1` | listar (con la última revisión y la última evaluación) |
| `POST /api/journal/items` `{kind, asset, payload, mode?, reason?, author?}` | alta |
| `POST /api/journal/items/:id/revise` `{payload, reason, author?}` | nueva revisión (`{_deleted: true}` retira) |
| `GET /api/journal/items/:id/history` | revisiones y evaluaciones |
| `POST /api/journal/evaluate` `{asset?}` | evaluar las hipótesis cuantitativas prospectivas (solo añade si cambia algo) |
| `POST /api/journal/items/:id/evaluate-manual` `{status, comment}` | evaluación manual (solo cualitativas) |
| `GET /api/journal/hypotheses` | todas, con recuento por estado |
| `GET /api/journal/export` | exportación completa |

Autor por defecto: `JOURNAL_AUTHOR`, o «usuario». Un agente debería identificarse (p. ej. `agent:sol`).

## Qué entra ahora y qué se deja

- **Hecho, con poco coste:**
  - selección por clic y persistencia de pivotes;
  - variantes y ocultación de eventos automáticos;
  - cuaderno con revisiones;
  - hipótesis congeladas con evaluación automática básica;
  - vista agregada sencilla.
- **Para después:**
  - arrastrar pivotes;
  - evaluación programada en el pipeline o en una tarea (hoy, botón «Evaluar ahora» o llamada a la API);
  - estadísticas comparadas entre análisis automático y manual (los datos ya quedan preparados);
  - copia de seguridad programada;
  - dibujos libres (líneas de tendencia, zonas).

## Pruebas

- `node scripts/test_journal.js` (24): triggers de inmutabilidad, revisiones, hipótesis congelada, exportación,
  copia y todos los casos del evaluador, incluidos ambigüedad, cierre frente a invalidación, fecha límite, MFE/MAE,
  reajuste por split y cualitativa.
- `py -3 scripts/test_divergence_integration.py --http`: rutas HTTP y persistencia tras reiniciar el servidor.
