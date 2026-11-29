# Journal: análisis manual en el Technical Explorer (2026-11-29)

Petición «Ampliación del Technical Explorer — Human-in-the-loop». Es la base del futuro Decision Journal: un único
almacén para divergencias manuales, cuaderno por activo e hipótesis.

## Almacén

- **Ubicación y formato:**
  - SQLite (`node:sqlite`, Node 24) en `private/journal/journal.sqlite`, o en `JOURNAL_DB`;
  - fuera del repositorio y no se sirve como fichero;
  - las rutas `/api/journal/*` solo responden a peticiones del propio equipo (403 desde otras interfaces de red,
    comprobado) y en la nube no existen.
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
  - `GET /api/journal/export` devuelve todo en JSON; `restoreFromExport(json, ruta)` lo restaura en una base nueva
    con los mismos ids, fechas y autores;
  - `backup(dest)` (`VACUUM INTO`) hace una copia consistente; `verifyDatabase` comprueba la integridad y los
    recuentos;
  - para llevarlo al VPS basta con copiar el fichero.
- **Tarea diaria «MicroJournalDaily»** (Windows, 23:45, `scripts/journal_daily.js --scan`; sin LLM ni tokens):
  - actualiza el Divergence Engine, evalúa las hipótesis abiertas y copia el SQLite;
  - si el PC estaba apagado a esa hora, corre al encenderlo;
  - las copias van a `JOURNAL_BACKUP_DIR` (por defecto `D:/backup market tracker/journal_backups`), nunca dentro del
    repositorio ni en GitHub;
  - cada copia se verifica (integridad y recuentos iguales al origen) y se conservan las 14 más recientes y la última
    de cada mes durante 12 meses;
  - registro en `backup_log.jsonl` (en las copias) y `private/journal/daily_log.jsonl`; cualquier fallo deja código
    de salida 1.
  - Restauración probada: desde la exportación y desde una copia real, con ítems, revisiones y evaluaciones idénticos.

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
- **Reglas de evaluación (`journal-eval-v2`):**
  - solo velas cerradas: la de hoy entra únicamente si la sesión regular de esa bolsa ya terminó;
  - la ventana empieza en la sesión siguiente a la fecha de formulación en la zona horaria de la bolsa; nunca
    entra la sesión del día de formulación ni nada anterior;
  - si objetivo e invalidación coinciden en la misma vela, «no evaluable (ambigua)»; si el objetivo es de cierre y
    la invalidación intradía, gana la invalidación;
  - «incumplida» solo si los datos llegan hasta la fecha límite y no hay huecos de más de 7 días en la ventana; si
    faltan datos, sigue «pendiente» con el motivo;
  - si el cierre del día inicial difiere más de un 25 % del precio guardado, «no evaluable» como posible revisión de
    escala (split, contra-split o corrección de la fuente; sin confirmar);
  - MFE y MAE desde el precio inicial, hasta la vela de resolución incluida, o hasta la última vela cerrada si sigue
    abierta (`excursion_until`). No siguen calculándose después de resolverse;
  - tiempo hasta la resolución en sesiones y días.
- **Evaluación automática** en la tarea diaria y con el botón «Evaluar ahora». Solo añade una evaluación cuando
  cambia algo.
- **Estados:** pendiente, cumplida, incumplida, invalidada y no evaluable. Las cualitativas se evalúan a mano.
- **Consulta:** la vista «📓 Hipótesis» del Screener las muestra por estado, con un resumen por activo, días hasta la
  resolución y MFE/MAE. No hay puntuaciones ni estudios.
  - Filtro «cambiaron de estado desde tu última revisión», con la marca «● nuevo».
  - «Marcar como revisadas» guarda la fecha en el navegador; es una preferencia, no un dato del Journal.
- **Datos de prueba:** las capturas de la entrega (NVDA, objetivo 1000, invalidación 1) se hicieron con una base
  temporal, fuera del Journal real, que estaba vacío. No hay nada que retirar.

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
  - segunda copia del Journal, cifrada y en una ubicación independiente (la copia en otro disco local es la primera
    protección, aprobada el 2026-11-29);
  - acceso desde el móvil, Tailscale o un VPS: solución común para todos los módulos privados, con autenticación y
    control de acceso. Mientras tanto, las rutas privadas solo responden al propio equipo y `PRIVATE_API_REMOTE` no
    se activa;
  - arrastrar pivotes;
  - estadísticas comparadas entre análisis automático y manual (los datos ya quedan preparados);
  - dibujos libres (líneas de tendencia, zonas).

## Pruebas

- `node scripts/test_journal.js` (35):
  - triggers de inmutabilidad, revisiones, hipótesis congelada y fecha límite futura;
  - exportación, copia, restauración y rotación;
  - todos los casos del evaluador: ambigüedad, cierre frente a invalidación, vencimiento con y sin datos, huecos,
    zona horaria de la formulación, MFE/MAE hasta la resolución, revisión de escala y cualitativa.
- `py -3 scripts/test_divergence_integration.py --http`:
  - rutas HTTP y persistencia tras reiniciar;
  - 403 desde la IP de la red local;
  - editar, retirar u ocultar no cambia ni un byte del registro ni del índice del motor.
