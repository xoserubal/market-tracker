// ── Technical Explorer: gráfico de un activo con las divergencias del motor y el análisis propio ──────────────
// Se carga con <script type="text/babel" src="/shared/technical-explorer.jsx"> después de lightweight-charts.
// Expone window.TechnicalExplorer({ ticker, initial: {tf, ind, eventId}, onClose, nav }) y
// window.HypothesesOverview({ onClose, onOpen }).
//
// - Las divergencias automáticas las genera scripts/divergence_scan.py (/api/divergence/detail/:ticker): aquí no se
//   recalculan. Solo hay cálculos de presentación: medias semanales trasladadas a la vela, AVWAP con anclaje manual,
//   fuerza relativa sectorial y las magnitudes de las divergencias manuales que dibuja el usuario.
// - El análisis propio (divergencias manuales, eventos ocultados, cuaderno e hipótesis) se guarda en el Journal
//   privado (/api/journal/*, SQLite local). Nunca toca el registro del motor.
// - Los puntos manuales se guardan como {fecha de la vela, valor de la serie}, nunca como coordenadas de pantalla.
//
// Gráficos: TradingView Lightweight Charts™ 4.2.3 (Apache-2.0). Copyright (c) TradingView, Inc.
// https://www.tradingview.com/ — el logotipo de atribución del propio gráfico enlaza a esa web.

(function () {
const EX_FAMILY = {
  regular_bullish: { label: 'Regular alcista', color: '#16a34a' },
  hidden_bullish:  { label: 'Oculta alcista',  color: '#0d9488' },
  regular_bearish: { label: 'Regular bajista', color: '#dc2626' },
  hidden_bearish:  { label: 'Oculta bajista',  color: '#ea580c' },
};
const MANUAL_COLOR = '#7c3aed', VARIANT_COLOR = '#b45309';
const EX_IND = { macd_line: 'MACD (línea)', rsi: 'RSI 14', obv: 'OBV', mfi: 'MFI 14', koncorde_blue: 'Koncorde azul',
                 rs: 'RS vs SPY (log)', rs_sector: 'RS vs sector (log)' };
const EX_STATUS = { provisional: 'Provisional', confirmed: 'Confirmada', invalidated: 'Invalidada' };
const EX_TF_LABEL = { D: 'D', '3D': '3D (bloques fijos)', W: 'W', M: 'M' };
const REASON = { pivot_superseded: 'nuevo extremo antes de confirmar', pivot_broken: 'precio rompió el pivote' };
const OP_SOURCE = { calendar: 'calendario de la bolsa', calendar_approx: 'calendario aproximado', data: 'siguiente vela',
                    approx: 'aproximada (sin festivos)' };
const HYP_STATUS = { pendiente: ['Pendiente', '#475467', '#f2f4f7'], cumplida: ['Cumplida', '#1b5e20', '#c8e6c9'],
                     incumplida: ['Incumplida', '#b71c1c', '#ffcdd2'], invalidada: ['Invalidada', '#bf360c', '#ffe0b2'],
                     no_evaluable: ['No evaluable', '#555', '#eceff1'] };
const COND = {
  touch_above: 'Alcanzar un precio (al alza)', touch_below: 'Alcanzar un precio (a la baja)',
  close_above: 'Cerrar por encima de', close_below: 'Cerrar por debajo de',
  pct_up: 'Subir un % desde el precio inicial', pct_down: 'Bajar un % desde el precio inicial',
  target_before_invalidation: 'Objetivo antes que invalidación',
};
const CATS = { tecnico: 'Técnica', fundamental: 'Fundamental', catalizador: 'Catalizador', general: 'General' };

function asofMap(times, srcTimes, srcVals) {
  // Para cada vela, el último valor de la serie fuente con fecha <= vela (medias semanales sobre otras velas).
  const out = []; let j = -1;
  for (const t of times) {
    while (j + 1 < srcTimes.length && srcTimes[j + 1] <= t) j++;
    out.push(j >= 0 ? srcVals[j] : null);
  }
  return out;
}

async function api(url, body) {
  const r = await fetch(url, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : undefined);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

function groupRows(events) {
  // Mismo indicador, familia, pivote b y estado: una fila con el pivote anterior más cercano y cuántos hay.
  const g = {};
  events.forEach(e => {
    const k = [e.indicator, e.family, e.b_date, e.status].join('|');
    (g[k] = g[k] || []).push(e);
  });
  return Object.values(g).map(lst => {
    lst.sort((x, y) => (x.a_date < y.a_date ? 1 : -1));
    return { ...lst[0], refs: lst.length, others: lst.slice(1) };
  }).sort((x, y) => (x.b_date < y.b_date ? 1 : -1));
}

// Magnitudes de una divergencia manual: mismas definiciones que el motor (descriptivas).
function manualMetrics(p, T, osc) {
  const ia = T.indexOf(p.price_a.t), ib = T.indexOf(p.price_b.t), ob = T.indexOf(p.osc_b.t);
  const oc = p.osc_b.v - p.osc_a.v;
  let z = null;
  if (osc && ob >= 0) {
    const w = osc.slice(Math.max(0, ob - 251), ob + 1).filter(v => v != null);
    if (w.length >= 20) {
      const m = w.reduce((a, b) => a + b, 0) / w.length;
      const sd = Math.sqrt(w.reduce((a, b) => a + (b - m) ** 2, 0) / w.length);
      z = sd > 0 ? oc / sd : null;
    }
  }
  const low = p.pivot_kind !== 'high';
  const lower = p.price_b.v < p.price_a.v, oscLower = p.osc_b.v < p.osc_a.v;
  let family = null;
  if (low) family = lower && !oscLower ? 'regular_bullish' : !lower && oscLower ? 'hidden_bullish' : null;
  else family = !lower && oscLower ? 'regular_bearish' : lower && !oscLower ? 'hidden_bearish' : null;
  return { family, bars_between: ia >= 0 && ib >= 0 ? ib - ia : null,
           price_change_pct: (p.price_b.v / p.price_a.v - 1) * 100, osc_change: oc, osc_change_z: z };
}

function TechnicalExplorer({ ticker, initial, onClose, nav }) {
  const init = initial || {};
  const [detail, setDetail] = React.useState(null);
  const [err, setErr] = React.useState(null);
  const [tf, setTf] = React.useState(init.tf || 'D');
  const [ind, setInd] = React.useState(init.ind || 'rsi');
  const [showProv, setShowProv] = React.useState(!!init.showProv);
  const [showInval, setShowInval] = React.useState(false);
  const [showOld, setShowOld] = React.useState(false);
  const [showHidden, setShowHidden] = React.useState(false);
  const [selected, setSelected] = React.useState(init.eventId || null);
  const [avwapMode, setAvwapMode] = React.useState(false);
  const [avwapAnchor, setAvwapAnchor] = React.useState(null);
  const [sector, setSector] = React.useState(null);
  const [tab, setTab] = React.useState('eventos');
  const [journal, setJournal] = React.useState(null);       // items del Journal de este activo; false = no disponible
  const [draft, setDraft] = React.useState(null);           // divergencia manual en edición
  const [pick, setPick] = React.useState(null);             // qué punto se está eligiendo
  const [msg, setMsg] = React.useState(null);
  const priceRef = React.useRef(null), oscRef = React.useRef(null), legendRef = React.useRef(null);
  const rangeRef = React.useRef({ tf: null, range: null });

  React.useEffect(() => {
    const h = e => { if (e.key === 'Escape') { if (pick) setPick(null); else onClose(); } };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose, pick]);

  const loadJournal = React.useCallback(() => {
    api(`/api/journal/items?asset=${encodeURIComponent(ticker)}`).then(j => setJournal(j.items)).catch(() => setJournal(false));
  }, [ticker]);

  React.useEffect(() => {
    let off = false;
    setDetail(null); setErr(null); setSector(null); setDraft(null); setPick(null);
    fetch(`/api/divergence/detail/${encodeURIComponent(ticker)}`)
      .then(r => r.ok ? r.json() : r.json().then(j => Promise.reject(j.error || r.status)))
      .then(d => { if (!off) setDetail(d); })
      .catch(e => { if (!off) setErr(String(e)); });
    loadJournal();
    return () => { off = true; };
  }, [ticker, loadJournal]);

  React.useEffect(() => {
    if (!detail || !init.eventId) return;
    for (const [t, d] of Object.entries(detail.timeframes)) {
      const e = d.events.find(x => x.event_id === init.eventId);
      if (e) { setTf(t); setInd(e.indicator); if (e.status === 'provisional') setShowProv(true);
               if (e.status === 'invalidated') setShowInval(true); if (e.status === 'confirmed' && !e.vigente) setShowOld(true); return; }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail]);

  React.useEffect(() => {
    if (ind !== 'rs_sector' || !detail?.sector_ref || sector) return;
    const etf = detail.sector_ref.etf;
    fetch(`/api/history/${etf}?range=max`).then(r => r.json()).then(j => {
      const byDate = {}; (j.series || []).forEach(p => { byDate[p.date] = p.close; });
      setSector({ etf, byDate });
    }).catch(() => setSector({ etf, byDate: {} }));
  }, [ind, detail, sector]);

  const tfd = detail?.timeframes?.[tf];
  const T = tfd ? tfd.t : [];
  const oscVals = React.useMemo(() => {
    if (!tfd) return null;
    if (ind === 'rs_sector') return sector ? T.map((t, i) => { const b = sector.byDate[t]; return b ? Math.log(tfd.c[i] / b) : null; }) : null;
    return tfd.osc[ind] || null;
  }, [tfd, ind, sector]);

  const items = journal || [];
  const hiddenIds = React.useMemo(() => new Set(items.filter(i => i.kind === 'hide_auto' && i.payload.hidden !== false).map(i => i.payload.event_id)), [journal]);
  const manualDivs = items.filter(i => i.kind === 'manual_div' && i.payload.tf === tf && i.payload.indicator === ind);
  const events = React.useMemo(() => {
    if (!tfd) return [];
    return tfd.events.filter(e => e.indicator === ind)
      .filter(e => (e.status === 'confirmed' && (e.vigente || showOld)) || (showProv && e.status === 'provisional') ||
                   (showInval && e.status === 'invalidated'))
      .filter(e => showHidden || !hiddenIds.has(e.event_id));
  }, [tfd, ind, showProv, showInval, showOld, showHidden, hiddenIds]);
  const rows = React.useMemo(() => groupRows(events), [events]);
  const sel = rows.find(r => r.event_id === selected || r.others.some(o => o.event_id === selected)) || null;
  const selManual = manualDivs.find(m => m.id === selected) || null;

  // ── dibujo ────────────────────────────────────────────────────────────
  React.useEffect(() => {
    if (!tfd || !priceRef.current || !oscRef.current || !window.LightweightCharts) return;
    const LC = window.LightweightCharts;
    const base = { layout: { background: { color: '#fff' }, textColor: '#344054', fontSize: 10, attributionLogo: true },
                   grid: { vertLines: { color: '#f2f4f7' }, horzLines: { color: '#f2f4f7' } },
                   rightPriceScale: { borderColor: '#e4e7ec', minimumWidth: 70 }, timeScale: { borderColor: '#e4e7ec' },
                   crosshair: { mode: 0 } };
    const pc = LC.createChart(priceRef.current, { ...base, height: 330, width: priceRef.current.clientWidth });
    const oc = LC.createChart(oscRef.current, { ...base, height: 170, width: oscRef.current.clientWidth });
    window.__te = { pc, oc, T };   // para las pruebas de alineación
    const candles = pc.addCandlestickSeries({ upColor: '#16a34a', downColor: '#dc2626', borderVisible: false,
                                              wickUpColor: '#16a34a', wickDownColor: '#dc2626' });
    candles.setData(T.map((t, i) => ({ time: t, open: tfd.o[i], high: tfd.h[i], low: tfd.l[i], close: tfd.c[i] })));
    const vol = pc.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' }, color: '#cbd5e1' });
    pc.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    vol.setData(T.map((t, i) => ({ time: t, value: tfd.v[i] || 0, color: tfd.c[i] >= tfd.o[i] ? '#bbf7d0' : '#fecaca' })));
    const W = detail.timeframes.W;
    const ma = {};
    if (W && W.sma10) {
      [['sma10', '#2563eb', 'MA 10 sem.'], ['sma30', '#7c3aed', 'MA 30 sem.']].forEach(([k, c, title]) => {
        ma[k] = asofMap(T, W.t, W[k]);
        const s = pc.addLineSeries({ color: c, lineWidth: 1, priceLineVisible: false, lastValueVisible: true, title });
        s.setData(T.map((t, i) => ma[k][i] == null ? { time: t } : { time: t, value: ma[k][i] }));
      });
    }
    let avwap = null;
    if (avwapAnchor) {
      const i0 = T.findIndex(t => t >= avwapAnchor);
      if (i0 >= 0) {
        let pv = 0, vv = 0; avwap = [];
        for (let i = 0; i < T.length; i++) {
          if (i < i0) { avwap.push(null); continue; }
          const tp = (tfd.h[i] + tfd.l[i] + tfd.c[i]) / 3, v = tfd.v[i] || 0;
          pv += tp * v; vv += v; avwap.push(vv > 0 ? pv / vv : null);
        }
        const s = pc.addLineSeries({ color: '#f59e0b', lineWidth: 2, priceLineVisible: false, title: 'AVWAP' });
        s.setData(T.map((t, i) => avwap[i] == null ? { time: t } : { time: t, value: avwap[i] }));
      }
    }
    if (oscVals) {
      const os = oc.addLineSeries({ color: '#334155', lineWidth: 2, priceLineVisible: false });
      os.setData(T.map((t, i) => oscVals[i] == null ? { time: t } : { time: t, value: oscVals[i] }));
      if (ind === 'rsi' || ind === 'mfi') [30, 70].forEach(v => os.createPriceLine({ price: v, color: '#d0d5dd', lineWidth: 1, lineStyle: 2, axisLabelVisible: false }));
      if (ind === 'macd_line' || ind === 'koncorde_blue' || ind.startsWith('rs')) os.createPriceLine({ price: 0, color: '#d0d5dd', lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
    } else {
      // Mantener el mismo eje temporal aunque el indicador no tenga datos (alineación con el panel de precio).
      oc.addLineSeries({ color: '#334155' }).setData(T.map(t => ({ time: t })));
    }
    const tset = new Set(T);
    const seg = (chart, pts, opt) => {
      if (!pts.every(p => tset.has(p.t) && p.v != null)) return;
      chart.addLineSeries({ priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, ...opt })
        .setData(pts.map(p => ({ time: p.t, value: p.v })));
    };
    // Automáticas: continua = confirmada, discontinua = provisional, punteada gris = invalidada.
    rows.forEach(r => {
      const isSel = sel && sel.event_id === r.event_id;
      const opt = { color: r.status === 'invalidated' ? '#98a2b3' : EX_FAMILY[r.family].color, lineWidth: isSel ? 3 : 1,
                    lineStyle: r.status === 'confirmed' ? 0 : r.status === 'provisional' ? 2 : 1 };
      seg(pc, [{ t: r.a_date, v: r.a_price }, { t: r.b_date, v: r.b_price }], opt);
      seg(oc, [{ t: r.a_date, v: r.a_osc }, { t: r.b_date, v: r.b_osc }], opt);
    });
    // Manuales (morado) y variantes de un evento automático (ámbar), con raya larga.
    const drawManual = (p, isSel, color) => {
      const opt = { color, lineWidth: isSel ? 3 : 2, lineStyle: 3 };
      seg(pc, [p.price_a, p.price_b], opt); seg(oc, [p.osc_a, p.osc_b], opt);
    };
    manualDivs.forEach(m => drawManual(m.payload, selManual && selManual.id === m.id, m.payload.origin === 'variant' ? VARIANT_COLOR : MANUAL_COLOR));
    if (draft) {
      const p = draft;
      const pts = ['price_a', 'price_b'].map(k => p[k]).filter(Boolean);
      if (pts.length === 2) seg(pc, pts, { color: '#111827', lineWidth: 2, lineStyle: 3 });
      const ops = ['osc_a', 'osc_b'].map(k => p[k]).filter(Boolean);
      if (ops.length === 2) seg(oc, ops, { color: '#111827', lineWidth: 2, lineStyle: 3 });
    }
    // Marcadores: pivotes y confirmación del evento seleccionado, y puntos del borrador.
    const mk = [];
    const focus = sel ? { kind: sel.pivot_kind, a: sel.a_date, b: sel.b_date, conf: sel.confirmed_date, color: EX_FAMILY[sel.family].color,
                          inval: sel.status === 'invalidated' ? sel.status_date : null }
                : selManual ? { kind: selManual.payload.pivot_kind || 'low', a: selManual.payload.price_a.t, b: selManual.payload.price_b.t, color: MANUAL_COLOR }
                : null;
    if (focus) {
      const low = focus.kind !== 'high', pos = low ? 'belowBar' : 'aboveBar';
      mk.push({ time: focus.a, position: pos, color: '#1f2937', shape: 'circle', text: 'a' });
      mk.push({ time: focus.b, position: pos, color: '#1f2937', shape: 'circle', text: 'b' });
      if (focus.conf && tset.has(focus.conf)) mk.push({ time: focus.conf, position: pos, color: focus.color, shape: low ? 'arrowUp' : 'arrowDown', text: 'confirmada' });
      if (focus.inval && tset.has(focus.inval)) mk.push({ time: focus.inval, position: 'inBar', color: '#98a2b3', shape: 'square', text: 'invalidada' });
    }
    if (draft) ['price_a', 'price_b'].forEach(k => draft[k] && mk.push({ time: draft[k].t, position: 'inBar', color: '#111827', shape: 'circle', text: k === 'price_a' ? 'A' : 'B' }));
    const seen = new Set();
    candles.setMarkers(mk.filter(m => tset.has(m.time)).sort((x, y) => (x.time < y.time ? -1 : x.time > y.time ? 1 : 0))
      .filter(m => { const k = m.time + m.text; if (seen.has(k)) return false; seen.add(k); return true; }));
    // Ventana visible: se conserva el zoom al cambiar de evento; solo se mueve si el evento queda fuera.
    const prev = rangeRef.current.tf === tf ? rangeRef.current.range : null;
    const ia = focus ? T.indexOf(focus.a) : -1, ib = focus ? T.indexOf(focus.b) : -1;
    let range = prev || { from: Math.max(0, T.length - 200), to: T.length + 3 };
    if (focus && ib >= 0 && (ia < range.from || ib > range.to)) {
      const span = Math.max(range.to - range.from, ib - ia + 40);
      range = { from: Math.max(0, ia - Math.round(span * 0.3)), to: Math.min(T.length + 5, ia - Math.round(span * 0.3) + span) };
    }
    pc.timeScale().setVisibleLogicalRange(range);
    oc.timeScale().setVisibleLogicalRange(range);
    let lock = false;
    const sync = to => r => { if (lock || !r) return; lock = true; to.timeScale().setVisibleLogicalRange(r); lock = false;
                              rangeRef.current = { tf, range: r }; };
    pc.timeScale().subscribeVisibleLogicalRangeChange(sync(oc));
    oc.timeScale().subscribeVisibleLogicalRangeChange(sync(pc));
    // Leyenda: valores de la vela bajo el cursor (o de la última).
    const fmt = v => v == null ? '—' : Math.abs(v) >= 1000 ? v.toFixed(0) : v.toFixed(2);
    const legend = i => {
      if (!legendRef.current || i == null || i < 0 || i >= T.length) return;
      legendRef.current.innerHTML =
        `<b>${T[i]}</b> · cierre ${fmt(tfd.c[i])}` +
        ` · <span style="color:#2563eb">MA 10 sem. ${fmt(ma.sma10 ? ma.sma10[i] : null)}</span>` +
        ` · <span style="color:#7c3aed">MA 30 sem. ${fmt(ma.sma30 ? ma.sma30[i] : null)}</span>` +
        (avwap ? ` · <span style="color:#f59e0b">AVWAP ${fmt(avwap[i])}</span>` : '') +
        ` · ${EX_IND[ind]} ${fmt(oscVals ? oscVals[i] : null)}`;
    };
    legend(T.length - 1);
    const onMove = p => legend(p && p.logical != null ? Math.round(p.logical) : T.length - 1);
    pc.subscribeCrosshairMove(onMove); oc.subscribeCrosshairMove(onMove);
    // Clics: anclaje del AVWAP y puntos de las divergencias manuales (por índice de vela, nunca por píxel).
    const clickAt = (which) => p => {
      if (!p || p.logical == null) return;
      const i = Math.round(p.logical);
      if (i < 0 || i >= T.length) return;
      if (which === 'price' && avwapMode) { setAvwapAnchor(T[i]); setAvwapMode(false); return; }
      if (!pick) return;
      if (pick.startsWith('price') !== (which === 'price')) { setMsg(pick.startsWith('price') ? 'Haz clic en el gráfico de precio.' : 'Haz clic en el panel del indicador.'); return; }
      setDraft(d => {
        const kind = d.pivot_kind || 'low';
        let v;
        if (which === 'price') v = d.price_field === 'extreme' ? (kind === 'high' ? tfd.h[i] : tfd.l[i]) : tfd.c[i];
        else v = oscVals ? oscVals[i] : null;
        if (v == null) { setMsg('Sin valor en esa vela.'); return d; }
        return { ...d, [pick]: { t: T[i], v } };
      });
      const order = ['price_a', 'price_b', 'osc_a', 'osc_b'];
      const nextPick = order[order.indexOf(pick) + 1];
      setPick(draft && draft._auto && nextPick ? nextPick : null);
      setMsg(null);
    };
    pc.subscribeClick(clickAt('price')); oc.subscribeClick(clickAt('osc'));
    const ro = new ResizeObserver(() => { pc.applyOptions({ width: priceRef.current.clientWidth }); oc.applyOptions({ width: oscRef.current.clientWidth }); });
    ro.observe(priceRef.current);
    return () => { ro.disconnect(); pc.remove(); oc.remove(); };
  }, [tfd, ind, rows, sel && sel.event_id, selManual && selManual.id, avwapAnchor, avwapMode, oscVals, journal, draft, pick]);

  // ── divergencias manuales ─────────────────────────────────────────────
  const startManual = () => { setSelected(null); setDraft({ _auto: true, origin: 'manual', pivot_kind: 'low', price_field: 'close' }); setPick('price_a'); setTab('mias'); };
  const startVariant = () => {
    if (!sel) return;
    setDraft({ origin: 'variant', base_event_id: sel.event_id, pivot_kind: sel.pivot_kind, price_field: 'close',
               price_a: { t: sel.a_date, v: sel.a_price }, price_b: { t: sel.b_date, v: sel.b_price },
               osc_a: { t: sel.a_date, v: sel.a_osc }, osc_b: { t: sel.b_date, v: sel.b_osc } });
    setPick(null); setTab('mias');
  };
  const editManual = m => { setSelected(m.id); setDraft({ ...m.payload, _id: m.id }); setPick(null); setTab('mias'); };
  const saveDraft = async () => {
    const d = draft;
    if (!['price_a', 'price_b', 'osc_a', 'osc_b'].every(k => d[k])) { setMsg('Faltan puntos.'); return; }
    const [pa, pb] = d.price_a.t <= d.price_b.t ? [d.price_a, d.price_b] : [d.price_b, d.price_a];
    const payload = { tf, indicator: ind, origin: d.origin, base_event_id: d.base_event_id || null, pivot_kind: d.pivot_kind,
                      price_field: d.price_field, price_a: pa, price_b: pb, osc_a: d.osc_a, osc_b: d.osc_b, note: d.note || '' };
    payload.metrics = manualMetrics(payload, T, oscVals);
    payload.family = payload.metrics.family;
    try {
      if (d._id) await api(`/api/journal/items/${d._id}/revise`, { payload, reason: 'edición de pivotes' });
      else await api('/api/journal/items', { kind: 'manual_div', asset: ticker, payload });
      setDraft(null); setPick(null); loadJournal(); setMsg('Guardada.');
    } catch (e) { setMsg('Error: ' + e.message); }
  };
  const removeItem = async (id, what) => {
    const reason = window.prompt(`Motivo para retirar ${what} (queda en el historial):`, '');
    if (reason == null) return;
    await api(`/api/journal/items/${id}/revise`, { payload: { _deleted: true }, reason: reason || 'retirada' }).catch(e => setMsg(e.message));
    loadJournal();
  };
  const toggleHide = async eventId => {
    const it = items.find(i => i.kind === 'hide_auto' && i.payload.event_id === eventId);
    try {
      if (!it) await api('/api/journal/items', { kind: 'hide_auto', asset: ticker, payload: { event_id: eventId, hidden: true } });
      else await api(`/api/journal/items/${it.id}/revise`, { payload: { hidden: it.payload.hidden === false }, reason: 'cambio de visibilidad' });
      loadJournal();
    } catch (e) { setMsg(e.message); }
  };

  // ── render ────────────────────────────────────────────────────────────
  const S = detail?.summary;
  const nd = tfd?.nd || [];
  const indOptions = Object.keys(EX_IND).filter(k => k === 'rs_sector' ? !!detail?.sector_ref : true);
  const btn = (on, color) => ({ fontSize: 10, padding: '3px 8px', borderRadius: 5, border: '1px solid ' + (on ? (color || '#1a6baa') : '#d0d5dd'),
                                background: on ? (color || '#1a6baa') : '#fff', color: on ? '#fff' : '#344054', cursor: 'pointer' });
  const th = { fontSize: 9, textTransform: 'uppercase', color: '#98a2b3', fontWeight: 600, padding: '3px 6px',
               borderBottom: '1px solid #eef0f2', textAlign: 'left', position: 'static', background: 'transparent' };
  const td = { padding: '3px 6px', fontSize: 10.5, borderBottom: '1px solid #f2f4f7', fontFamily: 'Consolas, monospace' };
  const pickLabel = { price_a: 'pivote A del precio', price_b: 'pivote B del precio', osc_a: 'pivote A del indicador', osc_b: 'pivote B del indicador' };
  return (
    <div className="overlay" onClick={onClose}>
      <div className="modal" style={{ maxWidth: 1200 }} onClick={e => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 }}>
          <div>
            <span style={{ fontSize: 20, fontWeight: 800, color: '#1a6baa' }}>{ticker}</span>
            <span style={{ fontSize: 11, color: '#667085', marginLeft: 8 }}>Gráfico técnico</span>
            {S && <div style={{ fontSize: 11, color: '#475467', marginTop: 2 }}>
              Última vela {S.last} · cierre <b>{S.close}</b>
              {' · '}a {S.d52h != null ? `${S.d52h.toFixed(1)} %` : 'N/D'} del máximo de 52 sem.
              {' · '}{S.d13l != null ? `+${S.d13l.toFixed(1)} %` : 'N/D'} sobre el mínimo de 13 sem.
              {S.rs_ref && <span title={S.rs_ref.policy + (detail.rs_note ? ' · ' + detail.rs_note : '')}> · RS: {S.rs_ref.benchmark || 'N/D'}{detail.rs_note ? ' (aprox.)' : ''}{!detail.sector_ref ? ' · RS sectorial N/D' : ''}</span>}
            </div>}
          </div>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            {nav && <>
              <button style={btn(false)} disabled={!nav.prev} onClick={() => nav.go(-1)} title="Candidato anterior">◀</button>
              <span style={{ fontSize: 10, color: '#667085' }}>{nav.pos}/{nav.total}</span>
              <button style={btn(false)} disabled={!nav.next} onClick={() => nav.go(1)} title="Candidato siguiente">▶</button>
            </>}
            <button onClick={onClose} style={{ background: '#98a2b3' }}>✕</button>
          </div>
        </div>
        {S && S.q && <div style={{ margin: '8px 0', padding: '6px 10px', background: '#fff7ed', border: '1px solid #fdba74', borderRadius: 6, fontSize: 11, color: '#9a3412' }}>
          En cuarentena: {S.q}. Sus divergencias no cuentan en el Screener.</div>}
        {S && S.jumps && S.jumps.length > 0 && <div style={{ fontSize: 10, color: '#b45309', marginTop: 4 }}>
          ⚠ Saltos de escala de x2,5 o más en una sesión (posible error de datos o movimiento extremo): {S.jumps.map(j => `${j.date} (×${j.ratio})`).join(', ')}.
          Las divergencias que los incluyen llevan ⚠. Los precios no se han modificado.</div>}
        {err && <div className="gap-note" style={{ marginTop: 12 }}>
          {err === 'no_data' ? 'Sin datos del motor para este ticker. Se generan en local con scripts/divergence_scan.py y no están disponibles en la versión en la nube.' : `Error: ${err}`}
        </div>}
        {!err && !detail && <div className="loading">Cargando…</div>}
        {detail && (<>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', margin: '10px 0 6px' }}>
            {['D', '3D', 'W', 'M'].filter(t => detail.timeframes[t]).map(t =>
              <button key={t} style={btn(tf === t)} onClick={() => { setTf(t); setSelected(null); setDraft(null); setPick(null); }}>{EX_TF_LABEL[t]}</button>)}
            <span style={{ width: 6 }} />
            <select value={ind} onChange={e => { setInd(e.target.value); setSelected(null); setDraft(null); setPick(null); }} style={{ fontSize: 11 }}>
              {indOptions.map(k => <option key={k} value={k} disabled={k !== 'rs_sector' && nd.includes(k)}>
                {EX_IND[k]}{k === 'rs_sector' ? ` (${detail.sector_ref.etf})` : ''}{nd.includes(k) ? ' — N/D' : ''}</option>)}
            </select>
            <label style={{ fontSize: 11 }}><input type="checkbox" checked={showProv} onChange={e => setShowProv(e.target.checked)} /> provisionales</label>
            <label style={{ fontSize: 11 }}><input type="checkbox" checked={showOld} onChange={e => setShowOld(e.target.checked)} /> antiguas</label>
            <label style={{ fontSize: 11 }}><input type="checkbox" checked={showInval} onChange={e => setShowInval(e.target.checked)} /> invalidadas</label>
            {journal !== false && <label style={{ fontSize: 11 }}><input type="checkbox" checked={showHidden} onChange={e => setShowHidden(e.target.checked)} /> ocultadas</label>}
            <button style={btn(avwapMode, '#f59e0b')} onClick={() => setAvwapMode(!avwapMode)}
                    title="Pulsa y después haz clic en una vela del gráfico de precio para anclar el AVWAP">
              {avwapMode ? 'Elige la vela…' : 'AVWAP: anclar'}</button>
            {avwapAnchor && <button style={btn(false)} onClick={() => setAvwapAnchor(null)}>quitar AVWAP ({avwapAnchor})</button>}
            {journal !== false && <>
              <span style={{ width: 6 }} />
              <button style={btn(false, MANUAL_COLOR)} onClick={startManual} disabled={!oscVals}>✎ Nueva divergencia manual</button>
              <button style={btn(false, VARIANT_COLOR)} onClick={startVariant} disabled={!sel}>Variante del evento seleccionado</button>
            </>}
          </div>
          {pick && <div style={{ fontSize: 11, color: '#111827', background: '#eef2ff', padding: '4px 8px', borderRadius: 5, marginBottom: 4 }}>
            Haz clic en la vela del <b>{pickLabel[pick]}</b> ({pick.startsWith('price') ? 'gráfico de precio' : 'panel del indicador'}). Esc para cancelar.</div>}
          {msg && <div style={{ fontSize: 11, color: '#b45309', marginBottom: 4 }}>{msg}</div>}
          {tf === '3D' && <div style={{ fontSize: 10, color: '#667085', marginBottom: 4 }}>
            3D de bloques fijos de 3 días laborables (lunes-viernes) anclados al 3-ene-2000: con festivos, un bloque puede tener menos de 3 sesiones. No es el 3D de Koncorde, que se recalcula cada día.</div>}
          {nd.length > 0 && <div style={{ fontSize: 10, color: '#98a2b3', marginBottom: 4 }}>
            N/D en {tf} por historia insuficiente o sin referencia: {nd.map(k => EX_IND[k] || k).join(', ')}.</div>}
          {ind === 'rs_sector' && <div style={{ fontSize: 10, color: '#667085', marginBottom: 4 }}>
            Fuerza relativa frente a {detail.sector_ref.etf} ({detail.sector_ref.sector}). Solo como referencia: el motor no busca divergencias con ella.</div>}
          <div ref={legendRef} style={{ fontSize: 10.5, color: '#344054', fontFamily: 'Consolas, monospace', minHeight: 15 }} />
          <div ref={priceRef} style={{ width: '100%' }} />
          <div style={{ fontSize: 10, color: '#667085', margin: '2px 0' }}>{EX_IND[ind]}</div>
          <div ref={oscRef} style={{ width: '100%' }} />
          <div style={{ fontSize: 10, color: '#667085', margin: '6px 0' }}>
            Automáticas: continua = confirmada · discontinua = provisional · punteada gris = invalidada; color = familia.
            <span style={{ color: MANUAL_COLOR }}> Raya larga morada = manual</span> · <span style={{ color: VARIANT_COLOR }}>raya larga ámbar = variante de un evento automático</span>.
            Intensidad (|z|) y confluencia son descriptivas: no son una probabilidad de éxito.
          </div>
          <div style={{ display: 'flex', gap: 6, margin: '6px 0' }}>
            {[['eventos', `Divergencias del motor (${rows.length})`], ['mias', `Mis divergencias (${manualDivs.filter(m => !m.deleted).length})`],
              ['cuaderno', 'Cuaderno'], ['hipotesis', 'Hipótesis']].map(([k, l]) =>
              <button key={k} style={btn(tab === k)} onClick={() => setTab(k)} disabled={k !== 'eventos' && journal === false}>{l}</button>)}
            {journal === false && <span style={{ fontSize: 10, color: '#98a2b3' }}>Cuaderno no disponible (solo en el servidor local).</span>}
          </div>
          {tab === 'eventos' && <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr>
              {['Familia', 'Estado', 'Pivote a', 'Pivote b', 'Confirmación', '1ª sesión', 'Duración', 'Antig.', '|z|', 'Δ precio', 'Confluencia', ''].map(h =>
                <th key={h} style={th} title={h === 'Confluencia' ? 'Indicadores con una divergencia de la misma familia y el mismo pivote B (el pivote A puede variar)' : undefined}>{h}</th>)}
            </tr></thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={12} style={{ ...td, color: '#98a2b3' }}>Sin divergencias con estos filtros en las velas mostradas.</td></tr>}
              {rows.slice(0, 80).map(r => {
                const on = sel && sel.event_id === r.event_id;
                return (
                  <tr key={r.event_id} onClick={() => setSelected(on ? null : r.event_id)}
                      style={{ cursor: 'pointer', background: on ? '#eff6ff' : 'transparent', opacity: hiddenIds.has(r.event_id) ? 0.5 : 1 }}>
                    <td style={{ ...td, color: EX_FAMILY[r.family].color, fontWeight: 700 }}>{EX_FAMILY[r.family].label}{r.dq ? ' ⚠' : ''}</td>
                    <td style={td}>{EX_STATUS[r.status]}{r.status === 'confirmed' && !r.vigente ? ' (antigua)' : ''}
                      {r.reason ? <span style={{ color: '#98a2b3' }}> · {REASON[r.reason] || r.reason} {r.status_date}</span> : ''}</td>
                    <td style={td}>{r.a_date}</td>
                    <td style={td}>{r.b_date}{r.refs > 1 ? <span style={{ color: '#98a2b3' }} title="Otros pivotes anteriores dan la misma divergencia"> (+{r.refs - 1})</span> : ''}</td>
                    <td style={td}>{r.confirmed_date || '—'}</td>
                    <td style={td} title={r.first_operable_source ? 'Fuente: ' + (OP_SOURCE[r.first_operable_source] || r.first_operable_source) : ''}>
                      {r.first_operable_session || '—'}{r.first_operable_source && r.first_operable_source !== 'calendar' ? ' *' : ''}</td>
                    <td style={td}>{r.bars_between} v</td>
                    <td style={td}>{r.age_bars} v</td>
                    <td style={td}>{r.osc_change_z != null ? Math.abs(r.osc_change_z).toFixed(2) : '—'}</td>
                    <td style={td}>{r.price_change_pct != null ? `${r.price_change_pct.toFixed(1)} %` : '—'}</td>
                    <td style={td}>{r.cn != null ? `${r.cn} ind · ${r.cg} fam` : '—'}</td>
                    <td style={td}>{journal !== false && <button style={{ ...btn(false), fontSize: 9 }} onClick={e => { e.stopPropagation(); toggleHide(r.event_id); }}>
                      {hiddenIds.has(r.event_id) ? 'mostrar' : 'ocultar'}</button>}</td>
                  </tr>);
              })}
            </tbody>
          </table>}
          {tab === 'mias' && <ManualPanel draft={draft} setDraft={setDraft} pick={pick} setPick={setPick} save={saveDraft}
            cancel={() => { setDraft(null); setPick(null); }} list={manualDivs} selected={selected} setSelected={setSelected}
            edit={editManual} remove={m => removeItem(m.id, 'la divergencia manual')} T={T} oscVals={oscVals} btn={btn} th={th} td={td} />}
          {tab === 'cuaderno' && journal !== false && <NotebookPanel ticker={ticker} items={items} reload={loadJournal} tf={tf} ind={ind}
            sel={sel} selManual={selManual} btn={btn} remove={removeItem} />}
          {tab === 'hipotesis' && journal !== false && <HypothesisPanel ticker={ticker} items={items} reload={loadJournal} tf={tf} ind={ind}
            sel={sel} detail={detail} tfd={tfd} oscVals={oscVals} btn={btn} th={th} td={td} remove={removeItem} />}
          <div style={{ fontSize: 9, color: '#98a2b3', marginTop: 8 }}>
            Motor {detail.algo_version} · configuración {detail.config_hash} · fuente {detail.source}
            {tfd && tfd.superseded ? ` · ${tfd.superseded} provisionales invalidadas por un nuevo extremo no se dibujan (siguen en el registro técnico)` : ''}.
            {' '}* = primera sesión sin calendario exacto de la bolsa.
            {' '}Gráficos: <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts™</a> (Apache-2.0), Copyright (c) TradingView, Inc.
          </div>
        </>)}
      </div>
    </div>
  );
}

function ManualPanel({ draft, setDraft, pick, setPick, save, cancel, list, selected, setSelected, edit, remove, T, oscVals, btn, th, td }) {
  const fmtP = p => p ? `${p.t} · ${p.v.toFixed(Math.abs(p.v) >= 100 ? 2 : 4)}` : '—';
  const m = draft ? manualMetrics({ ...draft, price_a: draft.price_a || { t: '', v: 1 }, price_b: draft.price_b || { t: '', v: 1 },
                                    osc_a: draft.osc_a || { t: '', v: 0 }, osc_b: draft.osc_b || { t: '', v: 0 } }, T, oscVals) : null;
  const complete = draft && ['price_a', 'price_b', 'osc_a', 'osc_b'].every(k => draft[k]);
  return (
    <div style={{ fontSize: 11 }}>
      {draft && (
        <div style={{ border: '1px solid #c4b5fd', borderRadius: 6, padding: 8, marginBottom: 8, background: '#faf5ff' }}>
          <b>{draft._id ? 'Editar divergencia manual' : draft.origin === 'variant' ? 'Variante de un evento automático' : 'Nueva divergencia manual'}</b>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', margin: '6px 0' }}>
            <label>Pivotes de <select value={draft.pivot_kind} onChange={e => setDraft({ ...draft, pivot_kind: e.target.value })}>
              <option value="low">mínimos</option><option value="high">máximos</option></select></label>
            <label>Precio del punto <select value={draft.price_field} onChange={e => setDraft({ ...draft, price_field: e.target.value })}>
              <option value="close">cierre</option><option value="extreme">mínimo/máximo de la vela</option></select></label>
          </div>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {[['price_a', 'Precio A'], ['price_b', 'Precio B'], ['osc_a', 'Indicador A'], ['osc_b', 'Indicador B']].map(([k, l]) =>
              <button key={k} style={btn(pick === k, '#111827')} onClick={() => setPick(k)}>{l}: {fmtP(draft[k])}</button>)}
          </div>
          <div style={{ marginTop: 6 }}>
            <input placeholder="Nota (opcional)" value={draft.note || ''} onChange={e => setDraft({ ...draft, note: e.target.value })} style={{ width: '60%', fontSize: 11 }} />
          </div>
          {complete && m && <div style={{ marginTop: 6, color: '#475467' }}>
            {m.family ? <b style={{ color: EX_FAMILY[m.family].color }}>{EX_FAMILY[m.family].label}</b> : <b>Los puntos no forman una divergencia</b>}
            {' · '}{m.bars_between != null ? `${m.bars_between} velas` : ''} · Δ precio {m.price_change_pct.toFixed(1)} % · Δ indicador {m.osc_change.toFixed(2)}
            {m.osc_change_z != null ? ` · |z| ${Math.abs(m.osc_change_z).toFixed(2)}` : ''}
          </div>}
          <div style={{ marginTop: 6, display: 'flex', gap: 6 }}>
            <button style={btn(true, MANUAL_COLOR)} onClick={save} disabled={!complete}>Guardar</button>
            <button style={btn(false)} onClick={cancel}>Cancelar</button>
          </div>
        </div>
      )}
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>{['Origen', 'Familia', 'Precio A → B', 'Indicador A → B', 'Velas', '|z|', 'Revisiones', ''].map(h => <th key={h} style={th}>{h}</th>)}</tr></thead>
        <tbody>
          {list.length === 0 && <tr><td colSpan={8} style={{ ...td, color: '#98a2b3' }}>Ninguna en esta temporalidad e indicador.</td></tr>}
          {list.map(x => {
            const p = x.payload, mm = p.metrics || {};
            return (
              <tr key={x.id} onClick={() => setSelected(selected === x.id ? null : x.id)} style={{ cursor: 'pointer', background: selected === x.id ? '#f5f3ff' : 'transparent' }}>
                <td style={{ ...td, color: p.origin === 'variant' ? VARIANT_COLOR : MANUAL_COLOR, fontWeight: 700 }}>{p.origin === 'variant' ? 'Variante' : 'Manual'}</td>
                <td style={td}>{p.family ? EX_FAMILY[p.family].label : 'sin divergencia'}</td>
                <td style={td}>{fmtP(p.price_a)} → {fmtP(p.price_b)}</td>
                <td style={td}>{fmtP(p.osc_a)} → {fmtP(p.osc_b)}</td>
                <td style={td}>{mm.bars_between ?? '—'}</td>
                <td style={td}>{mm.osc_change_z != null ? Math.abs(mm.osc_change_z).toFixed(2) : '—'}</td>
                <td style={td} title={`creada ${x.created_at} por ${x.author}`}>{x.rev}</td>
                <td style={td}>
                  <button style={{ ...btn(false), fontSize: 9 }} onClick={e => { e.stopPropagation(); edit(x); }}>editar</button>{' '}
                  <button style={{ ...btn(false), fontSize: 9 }} onClick={e => { e.stopPropagation(); remove(x); }}>retirar</button>
                </td>
              </tr>);
          })}
        </tbody>
      </table>
    </div>
  );
}

function NotebookPanel({ ticker, items, reload, tf, ind, sel, selManual, btn, remove }) {
  const [text, setText] = React.useState('');
  const [cat, setCat] = React.useState('tecnico');
  const [withChart, setWithChart] = React.useState(true);
  const [busy, setBusy] = React.useState(false);
  const [openHist, setOpenHist] = React.useState(null);
  const notes = items.filter(i => i.kind === 'note').slice().reverse();
  const add = async () => {
    if (!text.trim()) return;
    setBusy(true);
    const refs = [];
    if (withChart && sel) refs.push({ type: 'auto_event', id: sel.event_id });
    if (withChart && selManual) refs.push({ type: 'manual_div', id: selManual.id });
    await api('/api/journal/items', { kind: 'note', asset: ticker, payload: { text, category: cat, tf: withChart ? tf : null,
      indicator: withChart && cat === 'tecnico' ? ind : null, refs } }).catch(() => {});
    setText(''); setBusy(false); reload();
  };
  const revise = async n => {
    const t = window.prompt('Nueva versión del texto (la anterior queda en el historial):', n.payload.text);
    if (t == null || t === n.payload.text) return;
    await api(`/api/journal/items/${n.id}/revise`, { payload: { text: t }, reason: 'revisión del texto' }).catch(() => {});
    reload();
  };
  const showHist = async n => setOpenHist(openHist && openHist.item.id === n.id ? null : await api(`/api/journal/items/${n.id}/history`));
  return (
    <div style={{ fontSize: 11 }}>
      <div style={{ display: 'flex', gap: 6, alignItems: 'flex-start', marginBottom: 8 }}>
        <textarea value={text} onChange={e => setText(e.target.value)} rows={3} style={{ flex: 1, fontSize: 11 }}
                  placeholder="Observación: técnica, tesis fundamental, catalizador…" />
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <select value={cat} onChange={e => setCat(e.target.value)}>{Object.entries(CATS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <label title="Guarda la temporalidad, el indicador y el evento seleccionado"><input type="checkbox" checked={withChart} onChange={e => setWithChart(e.target.checked)} /> vincular al gráfico</label>
          <button style={btn(true)} onClick={add} disabled={busy || !text.trim()}>Añadir</button>
        </div>
      </div>
      {notes.length === 0 && <div style={{ color: '#98a2b3' }}>Sin observaciones todavía.</div>}
      {notes.map(n => (
        <div key={n.id} style={{ borderTop: '1px solid #eef0f2', padding: '6px 0' }}>
          <div style={{ color: '#667085', fontSize: 10 }}>
            {n.created_at.slice(0, 16).replace('T', ' ')} · {n.author} · {CATS[n.payload.category] || '—'}
            {n.payload.tf ? ` · ${n.payload.tf}` : ''}{n.payload.indicator ? ` · ${EX_IND[n.payload.indicator] || n.payload.indicator}` : ''}
            {(n.payload.refs || []).length ? ` · ${n.payload.refs.length} referencia(s)` : ''}
            {n.rev > 1 ? ` · revisada ${n.updated_at.slice(0, 10)} (v${n.rev})` : ''}
          </div>
          <div style={{ whiteSpace: 'pre-wrap' }}>{n.payload.text}</div>
          <div style={{ display: 'flex', gap: 6, marginTop: 2 }}>
            <button style={{ ...btn(false), fontSize: 9 }} onClick={() => revise(n)}>revisar</button>
            <button style={{ ...btn(false), fontSize: 9 }} onClick={() => showHist(n)}>historial</button>
            <button style={{ ...btn(false), fontSize: 9 }} onClick={() => remove(n.id, 'la observación')}>retirar</button>
          </div>
          {openHist && openHist.item.id === n.id && <div style={{ background: '#fbfcfd', border: '1px solid #e6e8eb', borderRadius: 5, padding: 6, marginTop: 4 }}>
            {openHist.revisions.map(r => <div key={r.rev} style={{ fontSize: 10, color: '#475467' }}>
              v{r.rev} · {r.created_at.slice(0, 16).replace('T', ' ')} · {r.author} · {r.reason}: <i>{r.payload._deleted ? '(retirada)' : r.payload.text}</i></div>)}
          </div>}
        </div>
      ))}
    </div>
  );
}

function HypothesisPanel({ ticker, items, reload, tf, ind, sel, detail, tfd, oscVals, btn, th, td, remove }) {
  const S = detail.summary;
  const blank = { description: '', evidence: '', type: 'quantitative', condType: 'touch_above', level: '', pct: '', target: '',
                  invalidation: '', deadline: '', retro: false };
  const [f, setF] = React.useState(blank);
  const [busy, setBusy] = React.useState(false);
  const [msg, setMsg] = React.useState(null);
  const hyps = items.filter(i => i.kind === 'hypothesis').slice().reverse();
  const set = (k, v) => setF(x => ({ ...x, [k]: v }));
  const num = v => (v === '' || v == null ? null : Number(v));
  const submit = async () => {
    setMsg(null);
    const cond = { type: f.condType };
    if (f.condType.startsWith('pct_')) cond.pct = num(f.pct);
    else if (f.condType === 'target_before_invalidation') { cond.target = num(f.target); cond.invalidation = num(f.invalidation); }
    else cond.level = num(f.level);
    const k = Math.max(0, tfd.t.length - 120);
    const payload = {
      description: f.description, evidence: f.evidence, type: f.type, deadline: f.deadline,
      initial_price: S.close, initial_price_date: S.last,
      condition: f.type === 'quantitative' ? cond : null,
      invalidation_level: f.type === 'quantitative' && f.condType !== 'target_before_invalidation' ? num(f.invalidation) : null,
      evaluation_rule: f.type === 'quantitative' ? 'journal-eval-v2: velas cerradas desde la sesión siguiente a la formulación (zona de la bolsa) hasta la fecha límite; ambigua si objetivo e invalidación coinciden en la misma vela; incumplida solo con datos hasta la fecha límite' : 'evaluación manual',
      refs: sel ? [{ type: 'auto_event', id: sel.event_id }] : [],
      chart_ref: { tf, indicator: ind, algo_version: detail.algo_version, config_hash: detail.config_hash, source: detail.source,
                   data_as_of: S.last, snapshot: { t: tfd.t.slice(k), c: tfd.c.slice(k), osc: oscVals ? oscVals.slice(k) : null } },
    };
    setBusy(true);
    try {
      await api('/api/journal/items', { kind: 'hypothesis', asset: ticker, mode: f.retro ? 'retrospective' : 'prospective', payload });
      setF(blank); reload();
    } catch (e) { setMsg(e.message); }
    setBusy(false);
  };
  const evaluate = async () => { setBusy(true); try { await api('/api/journal/evaluate', { asset: ticker }); reload(); } catch (e) { setMsg(e.message); } setBusy(false); };
  const manualEval = async (h, status) => {
    const comment = window.prompt('Comentario de la evaluación:', '') || '';
    await api(`/api/journal/items/${h.id}/evaluate-manual`, { status, comment }).catch(e => setMsg(e.message)); reload();
  };
  const addNote = async h => {
    const t = window.prompt('Nota añadida (la formulación no cambia):', ''); if (!t) return;
    await api(`/api/journal/items/${h.id}/revise`, { payload: { notes: (h.payload.notes ? h.payload.notes + '\n' : '') + new Date().toISOString().slice(0, 10) + ': ' + t }, reason: 'nota' }).catch(e => setMsg(e.message));
    reload();
  };
  const inp = (k, ph, w = 80) => <input value={f[k]} placeholder={ph} onChange={e => set(k, e.target.value)} style={{ width: w, fontSize: 11 }} />;
  const condText = h => {
    const c = h.payload.condition; if (!c) return 'cualitativa';
    const lvl = c.type.startsWith('pct_') ? `${c.pct} %` : c.type === 'target_before_invalidation' ? `${c.target} antes que ${c.invalidation}` : c.level;
    return `${COND[c.type]} ${lvl}${h.payload.invalidation_level != null ? ` · invalida ${h.payload.invalidation_level}` : ''}`;
  };
  return (
    <div style={{ fontSize: 11 }}>
      <div style={{ border: '1px solid #e6e8eb', borderRadius: 6, padding: 8, marginBottom: 8, background: '#fbfcfd' }}>
        <b>Nueva hipótesis</b> <span style={{ color: '#98a2b3' }}>— queda congelada al guardarla: después solo se pueden añadir notas o retirarla.</span>
        <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
          <textarea rows={2} placeholder="Descripción" value={f.description} onChange={e => set('description', e.target.value)} style={{ flex: 1, fontSize: 11 }} />
          <textarea rows={2} placeholder="Evidencia disponible hoy" value={f.evidence} onChange={e => set('evidence', e.target.value)} style={{ flex: 1, fontSize: 11 }} />
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 6 }}>
          <select value={f.type} onChange={e => set('type', e.target.value)}><option value="quantitative">Cuantitativa</option><option value="qualitative">Cualitativa</option></select>
          {f.type === 'quantitative' && <>
            <select value={f.condType} onChange={e => set('condType', e.target.value)}>{Object.entries(COND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
            {f.condType.startsWith('pct_') ? inp('pct', '%', 50) : f.condType === 'target_before_invalidation' ? <>{inp('target', 'objetivo')}{inp('invalidation', 'invalidación')}</> : inp('level', 'nivel')}
            {f.condType !== 'target_before_invalidation' && inp('invalidation', 'invalidación (opc.)', 110)}
          </>}
          <label>Fecha límite <input type="date" value={f.deadline} onChange={e => set('deadline', e.target.value)} style={{ fontSize: 11 }} /></label>
          <label title="Observación sobre el pasado: se guarda marcada y no entra en las estadísticas prospectivas"><input type="checkbox" checked={f.retro} onChange={e => set('retro', e.target.checked)} /> retrospectiva</label>
        </div>
        <div style={{ color: '#667085', marginTop: 4 }}>Precio inicial: <b>{S.close}</b> (cierre del {S.last}). Se guarda también una foto de las últimas 120 velas y del indicador.
          {sel ? ` Referencia: ${EX_FAMILY[sel.family].label} ${sel.a_date}→${sel.b_date}.` : ''}</div>
        <div style={{ marginTop: 6, display: 'flex', gap: 6, alignItems: 'center' }}>
          <button style={btn(true)} onClick={submit} disabled={busy || !f.description || !f.deadline}>Registrar</button>
          <button style={btn(false)} onClick={evaluate} disabled={busy}>Evaluar ahora</button>
          {msg && <span style={{ color: '#b91c1c' }}>{msg}</span>}
        </div>
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>{['Formulada', 'Hipótesis', 'Condición', 'Límite', 'Estado', 'Resolución', 'MFE / MAE', ''].map(h => <th key={h} style={th}>{h}</th>)}</tr></thead>
        <tbody>
          {hyps.length === 0 && <tr><td colSpan={8} style={{ ...td, color: '#98a2b3' }}>Sin hipótesis.</td></tr>}
          {hyps.map(h => {
            const st = HYP_STATUS[h.status] || HYP_STATUS.pendiente, d = h.evaluation?.details || {};
            return (
              <tr key={h.id}>
                <td style={td}>{h.created_at.slice(0, 10)}{h.mode === 'retrospective' ? ' (retro.)' : ''}</td>
                <td style={{ ...td, fontFamily: 'inherit' }} title={(h.payload.evidence || '') + (h.payload.notes ? '\n' + h.payload.notes : '')}>{h.payload.description}</td>
                <td style={td}>{condText(h)}</td>
                <td style={td}>{h.payload.deadline}</td>
                <td style={td}><span style={{ background: st[2], color: st[1], padding: '1px 6px', borderRadius: 4, fontWeight: 700 }}>{st[0]}</span>
                  {d.reason ? <span style={{ color: '#98a2b3' }} title={d.reason}> ⓘ</span> : ''}</td>
                <td style={td}>{d.resolved_at ? `${d.resolved_at} (${d.sessions_to_resolution} ses.)` : h.evaluation ? `datos a ${h.evaluation.data_as_of || '—'}` : '—'}</td>
                <td style={td}>{d.mfe_pct != null ? `+${d.mfe_pct} / ${d.mae_pct} %` : '—'}</td>
                <td style={td}>
                  {h.payload.type === 'qualitative' && h.status === 'pendiente' && <select defaultValue="" onChange={e => e.target.value && manualEval(h, e.target.value)} style={{ fontSize: 9 }}>
                    <option value="">evaluar…</option>{['cumplida', 'incumplida', 'invalidada', 'no_evaluable'].map(s => <option key={s} value={s}>{HYP_STATUS[s][0]}</option>)}</select>}
                  <button style={{ ...btn(false), fontSize: 9 }} onClick={() => addNote(h)}>nota</button>{' '}
                  <button style={{ ...btn(false), fontSize: 9 }} onClick={() => remove(h.id, 'la hipótesis')}>retirar</button>
                </td>
              </tr>);
          })}
        </tbody>
      </table>
    </div>
  );
}

// Vista agregada de hipótesis (feedback v1): estados por activo, tiempos y excursiones. Sin puntuaciones.
function HypothesesOverview({ onClose, onOpen }) {
  const [data, setData] = React.useState(null);
  const [err, setErr] = React.useState(null);
  const [filter, setFilter] = React.useState('todas');
  // Última revisión de esta vista: preferencia de la interfaz, no un dato del Journal.
  const [lastReview, setLastReview] = React.useState(() => localStorage.getItem('hyp_last_review') || '');
  React.useEffect(() => { api('/api/journal/hypotheses').then(setData).catch(e => setErr(e.message)); }, []);
  const changed = h => h.status_changed_at && h.status_changed_at > lastReview;
  const markReviewed = () => { const now = new Date().toISOString(); localStorage.setItem('hyp_last_review', now); setLastReview(now); };
  const td = { padding: '3px 6px', fontSize: 10.5, borderBottom: '1px solid #f2f4f7' };
  const list = data ? data.hypotheses.filter(h => filter === 'todas' || (filter === 'cambiadas' ? changed(h) : h.status === filter)) : [];
  const byAsset = {};
  (data ? data.hypotheses : []).forEach(h => { (byAsset[h.asset] = byAsset[h.asset] || {})[h.status] = ((byAsset[h.asset] || {})[h.status] || 0) + 1; });
  return (
    <div className="overlay" onClick={onClose}>
      <div className="modal" style={{ maxWidth: 1000 }} onClick={e => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
          <b style={{ fontSize: 16 }}>Hipótesis registradas</b>
          <button onClick={onClose} style={{ background: '#98a2b3' }}>✕</button>
        </div>
        {err && <div className="gap-note">No disponible: {err}</div>}
        {data && <>
          <div style={{ display: 'flex', gap: 6, margin: '8px 0', flexWrap: 'wrap' }}>
            {['todas', 'cambiadas', ...Object.keys(HYP_STATUS)].map(s => <button key={s} onClick={() => setFilter(s)}
              style={{ fontSize: 10, padding: '2px 8px', borderRadius: 12, border: '1px solid #d0d5dd', background: filter === s ? '#1a6baa' : '#fff', color: filter === s ? '#fff' : '#344054', cursor: 'pointer' }}>
              {s === 'todas' ? `Todas (${data.hypotheses.length})` : s === 'cambiadas' ? `Cambiaron de estado desde tu última revisión (${data.hypotheses.filter(changed).length})`
                : `${HYP_STATUS[s][0]} (${data.counts[s] || 0})`}</button>)}
            <button onClick={markReviewed} style={{ fontSize: 10, padding: '2px 8px', borderRadius: 12, border: '1px solid #98a2b3', background: '#fff', cursor: 'pointer' }}
              title={lastReview ? 'Última revisión: ' + lastReview.slice(0, 16).replace('T', ' ') : 'Sin revisiones todavía'}>Marcar como revisadas</button>
          </div>
          <div style={{ fontSize: 10.5, color: '#475467', marginBottom: 6 }}>Por activo: {Object.entries(byAsset).map(([a, c]) =>
            `${a}: ${Object.entries(c).map(([s, n]) => `${n} ${HYP_STATUS[s] ? HYP_STATUS[s][0].toLowerCase() : s}`).join(', ')}`).join(' · ') || '—'}</div>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <tbody>
              {list.map(h => { const d = h.evaluation?.details || {}; const st = HYP_STATUS[h.status] || HYP_STATUS.pendiente; return (
                <tr key={h.id}>
                  <td style={td}><button className="tk-link" onClick={() => onOpen(h.asset)}>{h.asset}</button></td>
                  <td style={td}>{h.created_at.slice(0, 10)}{h.mode === 'retrospective' ? ' (retro.)' : ''}</td>
                  <td style={td}>{h.payload.description}</td>
                  <td style={td}><span style={{ background: st[2], color: st[1], padding: '1px 6px', borderRadius: 4, fontWeight: 700 }}>{st[0]}</span>
                    {changed(h) && <span style={{ color: '#b45309', marginLeft: 4 }} title={`Antes: ${h.prev_status} · cambió el ${h.status_changed_at.slice(0, 10)}`}>● nuevo</span>}</td>
                  <td style={td}>{d.resolved_at ? `${d.days_to_resolution} días` : `límite ${h.payload.deadline}`}</td>
                  <td style={td}>{d.mfe_pct != null ? `+${d.mfe_pct} / ${d.mae_pct} %` : '—'}</td>
                </tr>); })}
            </tbody>
          </table>
        </>}
      </div>
    </div>
  );
}

window.TechnicalExplorer = TechnicalExplorer;
window.HypothesesOverview = HypothesesOverview;
})();
