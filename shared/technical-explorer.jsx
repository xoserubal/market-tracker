// ── Technical Explorer: gráfico de un activo con las divergencias del motor ──────────────────────────────
// Se carga con <script type="text/babel" src="/shared/technical-explorer.jsx"> después de lightweight-charts.
// Expone window.TechnicalExplorer({ ticker, initial: {tf, ind, eventId}, onClose }).
//
// La página NO calcula divergencias: dibuja los eventos y las series que genera scripts/divergence_scan.py
// (/api/divergence/detail/:ticker). Lo único que se calcula aquí es presentación: medias semanales trasladadas a la
// vela, el AVWAP desde un anclaje manual y la fuerza relativa sectorial (cociente con el ETF del sector).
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
const EX_IND = { macd_line: 'MACD (línea)', rsi: 'RSI 14', obv: 'OBV', mfi: 'MFI 14', koncorde_blue: 'Koncorde azul',
                 rs: 'RS vs SPY (log)', rs_sector: 'RS vs sector (log)' };
const EX_STATUS = { provisional: 'Provisional', confirmed: 'Confirmada', invalidated: 'Invalidada' };
const EX_TF_LABEL = { D: 'D', '3D': '3D (bloques fijos)', W: 'W', M: 'M' };
const REASON = { pivot_superseded: 'nuevo extremo antes de confirmar', pivot_broken: 'precio rompió el pivote' };

function asofMap(times, srcTimes, srcVals) {
  // Para cada vela, el último valor de la serie fuente con fecha <= vela (medias semanales sobre otras velas).
  const out = []; let j = -1;
  for (const t of times) {
    while (j + 1 < srcTimes.length && srcTimes[j + 1] <= t) j++;
    out.push(j >= 0 ? srcVals[j] : null);
  }
  return out;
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

function TechnicalExplorer({ ticker, initial, onClose }) {
  const init = initial || {};
  const [detail, setDetail] = React.useState(null);
  const [err, setErr] = React.useState(null);
  const [tf, setTf] = React.useState(init.tf || 'D');
  const [ind, setInd] = React.useState(init.ind || 'rsi');
  const [showProv, setShowProv] = React.useState(!!init.showProv);
  const [showInval, setShowInval] = React.useState(false);
  const [selected, setSelected] = React.useState(init.eventId || null);
  const [avwapMode, setAvwapMode] = React.useState(false);
  const [avwapAnchor, setAvwapAnchor] = React.useState(null);
  const [sector, setSector] = React.useState(null);   // {etf, byDate}
  const priceRef = React.useRef(null);
  const oscRef = React.useRef(null);

  React.useEffect(() => {
    const h = e => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);

  React.useEffect(() => {
    let off = false;
    fetch(`/api/divergence/detail/${encodeURIComponent(ticker)}`)
      .then(r => r.ok ? r.json() : r.json().then(j => Promise.reject(j.error || r.status)))
      .then(d => { if (!off) setDetail(d); })
      .catch(e => { if (!off) setErr(String(e)); });
    return () => { off = true; };
  }, [ticker]);

  // Si el evento inicial existe, ajustar temporalidad, indicador y provisionales para que se vea.
  React.useEffect(() => {
    if (!detail || !init.eventId) return;
    for (const [t, d] of Object.entries(detail.timeframes)) {
      const e = d.events.find(x => x.event_id === init.eventId);
      if (e) { setTf(t); setInd(e.indicator); if (e.status === 'provisional') setShowProv(true);
               if (e.status === 'invalidated') setShowInval(true); return; }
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
  const events = React.useMemo(() => {
    if (!tfd) return [];
    return tfd.events.filter(e => e.indicator === ind)
      .filter(e => (e.status === 'confirmed') || (showProv && e.status === 'provisional') ||
                   (showInval && e.status === 'invalidated'));
  }, [tfd, ind, showProv, showInval]);
  const rows = React.useMemo(() => groupRows(events), [events]);
  const sel = rows.find(r => r.event_id === selected || r.others.some(o => o.event_id === selected)) || null;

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
    const T = tfd.t;
    const candles = pc.addCandlestickSeries({ upColor: '#16a34a', downColor: '#dc2626', borderVisible: false,
                                              wickUpColor: '#16a34a', wickDownColor: '#dc2626' });
    candles.setData(T.map((t, i) => ({ time: t, open: tfd.o[i], high: tfd.h[i], low: tfd.l[i], close: tfd.c[i] })));
    const vol = pc.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' }, color: '#cbd5e1' });
    pc.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    vol.setData(T.map((t, i) => ({ time: t, value: tfd.v[i] || 0,
                                   color: tfd.c[i] >= tfd.o[i] ? '#bbf7d0' : '#fecaca' })));
    const W = detail.timeframes.W;
    if (W && W.sma10) {
      [['sma10', '#2563eb', 'MA 10 sem.'], ['sma30', '#7c3aed', 'MA 30 sem.']].forEach(([k, c, title]) => {
        const vals = asofMap(T, W.t, W[k]);
        const s = pc.addLineSeries({ color: c, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, title });
        s.setData(T.map((t, i) => vals[i] == null ? { time: t } : { time: t, value: vals[i] }));
      });
    }
    if (avwapAnchor) {
      const i0 = T.findIndex(t => t >= avwapAnchor);
      if (i0 >= 0) {
        let pv = 0, vv = 0; const pts = [];
        for (let i = 0; i < T.length; i++) {
          if (i < i0) { pts.push({ time: T[i] }); continue; }
          const tp = (tfd.h[i] + tfd.l[i] + tfd.c[i]) / 3, v = tfd.v[i] || 0;
          pv += tp * v; vv += v; pts.push(vv > 0 ? { time: T[i], value: pv / vv } : { time: T[i] });
        }
        const s = pc.addLineSeries({ color: '#f59e0b', lineWidth: 2, priceLineVisible: false, title: 'AVWAP' });
        s.setData(pts);
      }
    }
    // Panel del indicador
    let oscVals = tfd.osc[ind];
    if (ind === 'rs_sector') {
      oscVals = sector ? T.map((t, i) => {
        const b = sector.byDate[t]; return b ? Math.log(tfd.c[i] / b) : null;
      }) : null;
    }
    if (oscVals) {
      const os = oc.addLineSeries({ color: '#334155', lineWidth: 2, priceLineVisible: false });
      os.setData(T.map((t, i) => oscVals[i] == null ? { time: t } : { time: t, value: oscVals[i] }));
      if (ind === 'rsi' || ind === 'mfi') {
        [30, 70].forEach(v => os.createPriceLine({ price: v, color: '#d0d5dd', lineWidth: 1, lineStyle: 2, axisLabelVisible: false }));
      }
      if (ind === 'macd_line' || ind === 'koncorde_blue') {
        os.createPriceLine({ price: 0, color: '#d0d5dd', lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
      }
    }
    // Segmentos de divergencia: en el precio y en el indicador (solo si el panel muestra ese indicador).
    const tset = new Set(T);
    rows.forEach(r => {
      if (!tset.has(r.a_date) || !tset.has(r.b_date)) return;
      const fam = EX_FAMILY[r.family];
      const isSel = sel && sel.event_id === r.event_id;
      const style = r.status === 'confirmed' ? 0 : r.status === 'provisional' ? 2 : 1;
      const opt = { color: r.status === 'invalidated' ? '#98a2b3' : fam.color, lineWidth: isSel ? 3 : 1,
                    lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
      pc.addLineSeries(opt).setData([{ time: r.a_date, value: r.a_price }, { time: r.b_date, value: r.b_price }]);
      if (ind === r.indicator) {
        oc.addLineSeries(opt).setData([{ time: r.a_date, value: r.a_osc }, { time: r.b_date, value: r.b_osc }]);
      }
    });
    if (sel) {
      const low = sel.pivot_kind === 'low';
      const mk = [
        { time: sel.a_date, position: low ? 'belowBar' : 'aboveBar', color: '#1f2937', shape: 'circle', text: 'a' },
        { time: sel.b_date, position: low ? 'belowBar' : 'aboveBar', color: '#1f2937', shape: 'circle', text: 'b' },
      ];
      if (sel.confirmed_date && tset.has(sel.confirmed_date)) {
        mk.push({ time: sel.confirmed_date, position: low ? 'belowBar' : 'aboveBar', color: EX_FAMILY[sel.family].color,
                  shape: low ? 'arrowUp' : 'arrowDown', text: 'confirmada' });
      }
      if (sel.status === 'invalidated' && tset.has(sel.status_date)) {
        mk.push({ time: sel.status_date, position: 'inBar', color: '#98a2b3', shape: 'square', text: 'invalidada' });
      }
      mk.sort((x, y) => (x.time < y.time ? -1 : x.time > y.time ? 1 : 0));
      candles.setMarkers(mk);
      const i = T.indexOf(sel.b_date);
      if (i >= 0) pc.timeScale().setVisibleLogicalRange({ from: Math.max(0, i - 120), to: Math.min(T.length + 5, i + 40) });
    } else {
      pc.timeScale().setVisibleLogicalRange({ from: Math.max(0, T.length - 200), to: T.length + 3 });
    }
    // Sincronizar los dos paneles (mismas velas, mismos índices lógicos).
    let lock = false;
    const sync = (from, to) => r => { if (lock || !r) return; lock = true; to.timeScale().setVisibleLogicalRange(r); lock = false; };
    pc.timeScale().subscribeVisibleLogicalRangeChange(sync(pc, oc));
    oc.timeScale().subscribeVisibleLogicalRangeChange(sync(oc, pc));
    oc.timeScale().setVisibleLogicalRange(pc.timeScale().getVisibleLogicalRange());
    pc.subscribeClick(p => {
      if (!avwapMode || !p || !p.time) return;
      const t = typeof p.time === 'string' ? p.time
        : `${p.time.year}-${String(p.time.month).padStart(2, '0')}-${String(p.time.day).padStart(2, '0')}`;
      setAvwapAnchor(t); setAvwapMode(false);
    });
    const ro = new ResizeObserver(() => {
      pc.applyOptions({ width: priceRef.current.clientWidth }); oc.applyOptions({ width: oscRef.current.clientWidth });
    });
    ro.observe(priceRef.current);
    return () => { ro.disconnect(); pc.remove(); oc.remove(); };
  }, [tfd, ind, rows, sel && sel.event_id, avwapAnchor, avwapMode, sector, detail]);

  // ── render ────────────────────────────────────────────────────────────
  const S = detail?.summary;
  const nd = tfd?.nd || [];
  const indOptions = Object.keys(EX_IND).filter(k => k === 'rs_sector' ? !!detail?.sector_ref : true);
  const btn = (on) => ({ fontSize: 10, padding: '3px 8px', borderRadius: 5, border: '1px solid ' + (on ? '#1a6baa' : '#d0d5dd'),
                         background: on ? '#1a6baa' : '#fff', color: on ? '#fff' : '#344054', cursor: 'pointer' });
  const th = { fontSize: 9, textTransform: 'uppercase', color: '#98a2b3', fontWeight: 600, padding: '3px 6px',
               borderBottom: '1px solid #eef0f2', textAlign: 'left', position: 'static', background: 'transparent' };
  const td = { padding: '3px 6px', fontSize: 10.5, borderBottom: '1px solid #f2f4f7', fontFamily: 'Consolas, monospace' };
  return (
    <div className="overlay" onClick={onClose}>
      <div className="modal" style={{ maxWidth: 1180 }} onClick={e => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 }}>
          <div>
            <span style={{ fontSize: 20, fontWeight: 800, color: '#1a6baa' }}>{ticker}</span>
            <span style={{ fontSize: 11, color: '#667085', marginLeft: 8 }}>Gráfico técnico · divergencias del motor</span>
            {S && <div style={{ fontSize: 11, color: '#475467', marginTop: 2 }}>
              Última vela {S.last} · cierre <b>{S.close}</b>
              {' · '}a {S.d52h != null ? `${S.d52h.toFixed(1)} %` : 'N/D'} del máximo de 52 sem.
              {' · '}{S.d13l != null ? `+${S.d13l.toFixed(1)} %` : 'N/D'} sobre el mínimo de 13 sem.
            </div>}
          </div>
          <button onClick={onClose} style={{ background: '#98a2b3' }}>✕</button>
        </div>
        {err && <div className="gap-note" style={{ marginTop: 12 }}>
          {err === 'no_data' ? 'Sin datos del motor para este ticker. Se generan en local con scripts/divergence_scan.py y no están disponibles en la versión en la nube.' : `Error: ${err}`}
        </div>}
        {!err && !detail && <div className="loading">Cargando…</div>}
        {detail && (<>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', margin: '10px 0 6px' }}>
            {['D', '3D', 'W', 'M'].filter(t => detail.timeframes[t]).map(t =>
              <button key={t} style={btn(tf === t)} onClick={() => { setTf(t); setSelected(null); }}>{EX_TF_LABEL[t]}</button>)}
            <span style={{ width: 10 }} />
            <select value={ind} onChange={e => { setInd(e.target.value); setSelected(null); }} style={{ fontSize: 11 }}>
              {indOptions.map(k => <option key={k} value={k} disabled={k !== 'rs_sector' && nd.includes(k)}>
                {EX_IND[k]}{k === 'rs_sector' ? ` (${detail.sector_ref.etf})` : ''}{nd.includes(k) ? ' — N/D' : ''}</option>)}
            </select>
            <label style={{ fontSize: 11 }}><input type="checkbox" checked={showProv} onChange={e => setShowProv(e.target.checked)} /> provisionales</label>
            <label style={{ fontSize: 11 }}><input type="checkbox" checked={showInval} onChange={e => setShowInval(e.target.checked)} /> invalidadas</label>
            <button style={btn(avwapMode)} onClick={() => setAvwapMode(!avwapMode)}
                    title="Pulsa y después haz clic en una vela del gráfico de precio para anclar el AVWAP">
              {avwapMode ? 'Elige la vela…' : 'AVWAP: anclar'}</button>
            {avwapAnchor && <button style={btn(false)} onClick={() => setAvwapAnchor(null)}>quitar AVWAP ({avwapAnchor})</button>}
          </div>
          {tf === '3D' && <div style={{ fontSize: 10, color: '#667085', marginBottom: 4 }}>
            3D de bloques fijos de 3 días hábiles anclados al 3-ene-2000 (no es el 3D de Koncorde, que se recalcula cada día).</div>}
          {nd.length > 0 && <div style={{ fontSize: 10, color: '#98a2b3', marginBottom: 4 }}>
            N/D en {tf} por historia insuficiente o sin referencia: {nd.map(k => EX_IND[k] || k).join(', ')}.</div>}
          {ind === 'rs_sector' && <div style={{ fontSize: 10, color: '#667085', marginBottom: 4 }}>
            Fuerza relativa frente a {detail.sector_ref.etf} ({detail.sector_ref.sector}). Solo como referencia: el motor no busca divergencias con ella.</div>}
          <div ref={priceRef} style={{ width: '100%' }} />
          <div style={{ fontSize: 10, color: '#667085', margin: '2px 0' }}>{EX_IND[ind]}</div>
          <div ref={oscRef} style={{ width: '100%' }} />
          <div style={{ fontSize: 10, color: '#667085', margin: '6px 0' }}>
            Línea continua = confirmada · discontinua = provisional · punteada gris = invalidada. Color = familia.
            La intensidad (|z|) y la confluencia son descriptivas: no son una probabilidad de éxito.
          </div>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr>
              {['Familia', 'Estado', 'Pivote a', 'Pivote b', 'Confirmación', '1ª sesión', 'Duración', 'Antig.', '|z|', 'Δ precio', 'Confluencia'].map(h =>
                <th key={h} style={th}>{h}</th>)}
            </tr></thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={11} style={{ ...td, color: '#98a2b3' }}>Sin divergencias con estos filtros en las velas mostradas.</td></tr>}
              {rows.slice(0, 80).map(r => {
                const on = sel && sel.event_id === r.event_id;
                return (
                  <tr key={r.event_id} onClick={() => setSelected(on ? null : r.event_id)}
                      style={{ cursor: 'pointer', background: on ? '#eff6ff' : 'transparent' }}>
                    <td style={{ ...td, color: EX_FAMILY[r.family].color, fontWeight: 700 }}>{EX_FAMILY[r.family].label}</td>
                    <td style={td}>{EX_STATUS[r.status]}{r.status === 'confirmed' && !r.vigente ? ' (antigua)' : ''}
                      {r.reason ? <span style={{ color: '#98a2b3' }}> · {REASON[r.reason] || r.reason} {r.status_date}</span> : ''}</td>
                    <td style={td}>{r.a_date}</td>
                    <td style={td}>{r.b_date}{r.refs > 1 ? <span style={{ color: '#98a2b3' }} title="Otros pivotes anteriores dan la misma divergencia"> (+{r.refs - 1})</span> : ''}</td>
                    <td style={td}>{r.confirmed_date || '—'}</td>
                    <td style={td}>{r.first_operable_session || '—'}</td>
                    <td style={td}>{r.bars_between} v</td>
                    <td style={td}>{r.age_bars} v</td>
                    <td style={td}>{r.osc_change_z != null ? Math.abs(r.osc_change_z).toFixed(2) : '—'}</td>
                    <td style={td}>{r.price_change_pct != null ? `${r.price_change_pct.toFixed(1)} %` : '—'}</td>
                    <td style={td}>{r.cn != null ? `${r.cn} ind · ${r.cg} fam` : '—'}</td>
                  </tr>);
              })}
            </tbody>
          </table>
          <div style={{ fontSize: 9, color: '#98a2b3', marginTop: 8 }}>
            Motor {detail.algo_version} · configuración {detail.config_hash} · fuente {detail.source}
            {tfd && tfd.superseded ? ` · ${tfd.superseded} provisionales invalidadas por un nuevo extremo no se dibujan (siguen en el registro técnico)` : ''}.
            {' '}Gráficos: <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts™</a> (Apache-2.0), Copyright (c) TradingView, Inc.
          </div>
        </>)}
      </div>
    </div>
  );
}

window.TechnicalExplorer = TechnicalExplorer;
})();
