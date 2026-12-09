"""Segunda lectura (2026-12-09). Requiere ejecutar antes eval.py (escribe events_measured.json).

Añade a eval.py, sin cambiar su medición (alfa de la cesta vs SPY desde el cierre siguiente):
- Corte por periodo: P1 = informes hasta 2026-10-27 (primera lectura), P2 = desde 2026-10-28
  (prompt con change_vs_prev, nacer vs mantener, etc.). Contexto de mercado de cada periodo.
- t agrupado por fecha del informe (media por día y t sobre días): las señales del mismo día
  comparten mercado, así que el t por evento exagera.
- change_vs_prev (solo P2): NEW/STRENGTHENED separados por dirección de la etiqueta.
- EARLY -> CONFIRMED: entrar en el EARLY frente a entrar en el CONFIRMED del mismo ticker.
"""
import json, pathlib, statistics as st, collections
import yfinance as yf

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parents[1]
H = [1, 3, 5, 10]
CUT = '2026-10-27'
BULL = {'EARLY', 'CONFIRMED'}
BEAR = {'DISTRIBUTION', 'INVALIDATED', 'EXTENDED'}

ev = json.load(open(HERE / 'events_measured.json', encoding='utf-8'))
rows = [json.loads(l) for l in open(ROOT / 'docs/data/market_analysis_llm.jsonl', encoding='utf-8')]
flat = [(r['date'], s) for r in rows for s in r['structured']['signals']]
assert len(flat) == len(ev), 'events_measured.json no corresponde al jsonl: vuelve a ejecutar eval.py'
for e, (d, s) in zip(ev, flat):
    assert e['date'] == d and e['subject'] == s['subject']
    e['chg'] = s.get('change_vs_prev')
meas = [e for e in ev if e['tk'] and e['i0'] is not None]


def stats(sel, h, indep=True):
    v = [(e['date'], e[f'r{h}']) for e in sel if (e['indep'] or not indep) and e[f'r{h}'] is not None]
    if len(v) < 3:
        return None
    x = [b for _, b in v]
    m = st.mean(x)
    byd = collections.defaultdict(list)
    for d, b in v:
        byd[d].append(b)
    dm = [st.mean(b) for b in byd.values()]
    tc = (st.mean(dm) / (st.stdev(dm) / len(dm) ** .5)) if len(dm) > 2 and st.stdev(dm) else 0
    return dict(n=len(x), days=len(dm), mean=m, med=st.median(x),
                win=sum(1 for b in x if b > 0) / len(x) * 100, t_day=tc)


def line(sel, label, indep=True):
    out = [label.ljust(34)]
    for h in H:
        s = stats(sel, h, indep)
        out.append((f'h{h}: n<3' if not s else
                    f"h{h}: n={s['n']}/{s['days']}d a={s['mean']:+.2f} med={s['med']:+.2f} w={s['win']:.0f}% tD={s['t_day']:+.1f}").ljust(52))
    print(' '.join(out))


# ---------- contexto de mercado ----------
spy = yf.download('SPY', start='2025-09-01', auto_adjust=True, progress=False)['Close'].squeeze()
sma200 = spy.rolling(200).mean()
for lab, a, b in [('P1', '2026-09-14', CUT), ('P2', '2026-10-28', rows[-1]['date'])]:
    s = spy.loc[a:b]
    above = (spy.loc[a:b] > sma200.loc[a:b]).mean() * 100
    print(f'{lab} {a}..{b}: SPY {s.iloc[0]:.1f} -> {s.iloc[-1]:.1f} ({(s.iloc[-1]/s.iloc[0]-1)*100:+.1f}%), '
          f'max dd {((s/s.cummax())-1).min()*100:.1f}%, dias SPY>SMA200 {above:.0f}%')

for per, f in [('P1 (<=10-27)', lambda e: e['date'] <= CUT), ('P2 (>=10-28)', lambda e: e['date'] > CUT),
               ('TODO', lambda e: True)]:
    print(f'\n=== {per} ===  independientes={sum(1 for e in meas if f(e) and e["indep"])}')
    sel = [e for e in meas if f(e)]
    for c in ['EARLY', 'CONFIRMED', 'MATURE', 'EXTENDED', 'DISTRIBUTION', 'INVALIDATED', 'WATCH']:
        line([e for e in sel if e['conv'] == c], c)
    line([e for e in sel if e['conv'] in BULL], 'EARLY+CONFIRMED')
    line([e for e in sel if e['conv'] in BEAR], 'bajistas DIST/INVAL/EXT')
    line([e for e in sel if e['conv'] in BEAR | {'MATURE'}], 'bajistas + MATURE')

# ---------- change_vs_prev (P2) ----------
print('\n=== change_vs_prev (solo P2), TODAS las señales (no deduplicadas: cada NEW/STRENGTHENED es un evento) ===')
p2 = [e for e in meas if e['date'] > CUT]
print('recuento:', collections.Counter((e['chg'], e['conv']) for e in p2 if e['chg'] in ('NEW', 'STRENGTHENED')))
for chg in ['NEW', 'STRENGTHENED', 'UNCHANGED', 'WEAKENED']:
    line([e for e in p2 if e['chg'] == chg and e['conv'] in BULL], f'{chg} alcista (EARLY/CONF)', indep=False)
    line([e for e in p2 if e['chg'] == chg and e['conv'] in BEAR | {'MATURE'}], f'{chg} bajista (+MATURE)', indep=False)
line([e for e in p2 if e['chg'] in ('NEW', 'STRENGTHENED') and e['conv'] in BULL], 'NEW+STRENGTH alcista', indep=False)
line([e for e in p2 if e['chg'] in ('NEW', 'STRENGTHENED') and e['conv'] in BEAR | {'MATURE'}], 'NEW+STRENGTH bajista', indep=False)
line([e for e in p2 if e['chg'] == 'INVALIDATED'], 'chg=INVALIDATED (cualquier etiq.)', indep=False)

# ---------- EARLY -> CONFIRMED ----------
print('\n=== EARLY -> CONFIRMED (por ticker primario) ===')
byk = collections.defaultdict(list)
for e in sorted(meas, key=lambda x: x['date']):
    byk[e['tk'][0]].append(e)
pairs, early_only = [], []
for k, lst in byk.items():
    firstE = next((e for e in lst if e['conv'] == 'EARLY'), None)
    if not firstE:
        continue
    conf = next((e for e in lst if e['conv'] == 'CONFIRMED' and e['date'] > firstE['date']), None)
    (pairs if conf else early_only).append((firstE, conf))
print(f'tickers con EARLY: {len(pairs) + len(early_only)}; llegaron a CONFIRMED: {len(pairs)}')
for h in H:
    a = [E[f'r{h}'] for E, C in pairs if E[f'r{h}'] is not None]
    b = [C[f'r{h}'] for E, C in pairs if C[f'r{h}'] is not None]
    pp = [(E[f'r{h}'], C[f'r{h}']) for E, C in pairs if E[f'r{h}'] is not None and C[f'r{h}'] is not None]
    c = [E[f'r{h}'] for E, _ in early_only if E[f'r{h}'] is not None]
    allE = a + c
    f = lambda v: f'{st.mean(v):+.2f} (n{len(v)})' if v else 'n0'
    dif = [y - x for x, y in pp]
    print(f'h{h}: entrar en EARLY (todos) {f(allE)} | EARLY de los que confirmaron {f(a)} | '
          f'EARLY de los que no {f(c)} | entrar en CONFIRMED {f(b)} | pareado CONF-EARLY {f(dif)}')
gap = [i for E, C in pairs for i in [C['i0'] - E['i0']] if C['i0'] is not None]
if gap:
    print('sesiones entre EARLY y CONFIRMED: mediana', st.median(gap), 'rango', min(gap), max(gap))
