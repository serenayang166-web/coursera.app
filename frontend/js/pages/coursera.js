import { h, clear, icon, fmt, kpi, card, btn, badge, table, spinner, empty, segmented, formModal, confirmDialog, toast, download, ago, tabs } from '../ui.js';
import { api, qs, session } from '../api.js';
import { lineChart, barChart, MANY, COLORS } from '../charts.js';
import { METRICS, rowAt, totalsAt, realDates, lastReal, rate } from '../metrics.js';

const MLABEL = { visitors: 'Unique visitors', enrollments: 'Enrolments', starters: 'Started', completions: 'Completed' };
// Specialisation figures come from the PDF dashboard tiles, so their labels differ (same storage columns).
const SLABEL = { visitors: 'Unique visitors', enrollments: 'Enrolled in specialisation', starters: 'Completed 1+ courses', completions: 'Completed specialisation' };
const LBL = {
  courses: { M: MLABEL, enrolled: 'Total enrolled', started: 'Started', completed: 'Completed', sp: 'Started %', cp: 'Completed %', spLong: 'started ÷ enrolled', cpLong: 'completed ÷ enrolled' },
  specs: { M: SLABEL, enrolled: 'Enrolled', started: 'Completed 1+ courses', completed: 'Completed spec.', sp: '1+ course %', cp: 'Completion %', spLong: 'completed 1+ courses ÷ enrolled', cpLong: 'completed specialisation ÷ enrolled' } };
const KIND = { courses: { title: 'All Courses', one: 'course', many: 'courses' }, specs: { title: 'All Specialisations', one: 'specialisation', many: 'specialisations' } };
const state = { courses: {}, specs: {} };
const DAY = 86400000;
const t = (s) => new Date(s + 'T00:00:00').getTime();

export async function courseraPage(ctx) {
  const rest = ctx.hash.replace(/^#\/coursera\/?/, '');
  const [section = 'courses', arg] = rest.split('/');
  const admin = ctx.can('coursera', 'edit');
  const link = (key, label, ic) => h('a', { href: `#/coursera/${key}`, class: key === section ? 'active' : '' }, icon(ic, 18), label);
  const side = h('aside', { class: 'side' }, h('h4', null, 'Coursera Monitoring'),
    link('courses', 'All Courses', 'chart'), link('specs', 'All Specialisations', 'layers'),
    admin ? [h('div', { class: 'sep' }), link('report', 'Executive report', 'file'), link('upload', 'Upload your data', 'upload'), link('pdf', 'Upload your PDF', 'db'), h('div', { class: 'sep' }), link('manage', 'Manage & settings', 'gear')] : null,
    h('div', { class: 'side-foot' }, 'Cyber Skills Academy · Coursera'));
  let body;
  if (section === 'specs') body = await entityView(ctx, 'specs', arg);
  else if (section === 'report' && admin) body = await reportView(ctx);
  else if (section === 'upload' && admin) body = await uploadView();
  else if (section === 'pdf' && admin) body = await pdfView();
  else if (section === 'manage' && admin) body = await manageView();
  else body = await entityView(ctx, 'courses', section === 'courses' ? arg : null);
  return ctx.shell('coursera', null, h('div', { class: 'mod' }, side, h('div', { class: 'content' }, body)), { bare: true });
}

// ================================================================== All Courses / All Specialisations
async function entityView(ctx, kind, focusArg) {
  const K = KIND[kind];
  const m = await api.get('/api/coursera/data' + qs({ kind }));
  const st = state[kind];
  const admin = ctx.can('coursera', 'edit');
  const canDl = ctx.canDownload('coursera');
  const real = realDates(m);
  const head = h('div', { class: 'page-head' }, h('div', null, h('h1', null, K.title),
    h('p', null, real.length ? `${m.entities.length} ${K.many} · data from ${fmt.date(m.dates[real[0]])} to ${fmt.date(m.dates[real[real.length - 1]])} · cumulative totals` : `No ${K.one} data yet`)),
    h('div', { class: 'row' }, kind === 'courses' && canDl ? btn('Export weekly data', async () => download('csa_weekly_data.csv', await api.blob('/api/coursera/export.csv')), 'secondary', 'download') : null,
      admin ? h('a', { class: 'btn btn-primary', href: kind === 'courses' ? '#/coursera/upload' : '#/coursera/pdf' }, icon('upload', 16), kind === 'courses' ? 'Upload your data' : 'Upload PDF') : null));
  if (!real.length) {
    return h('div', null, head, card(null, empty(`No ${K.one} data yet`, kind === 'courses' ? 'Upload the weekly Coursera CSV/Excel export to begin.' : 'Upload the Specialization Overview Dashboard PDFs, choose the specialisation for each, and import the figures.',
      admin ? h('a', { class: 'btn btn-primary', href: kind === 'courses' ? '#/coursera/upload' : '#/coursera/pdf' }, icon('upload', 16), kind === 'courses' ? 'Upload your data' : 'Upload PDF') : null)));
  }
  const last = real[real.length - 1];
  if (st.asOf == null || st.asOf > last || !m.entities.some((e) => e.has[st.asOf])) st.asOf = last;
  st.metric ||= 'enrollments'; st.range ||= 'all'; st.focus ||= 'all';
  st.focus = focusArg && m.entities.some((e) => String(e.id) === focusArg) ? focusArg : 'all';
  const base = `#/coursera/${kind}`;
  const setFocus = (id) => { st.focus = String(id); history.replaceState(null, '', id === 'all' ? base : `${base}/${id}`); drawChart(); }; st.show ||= 10; st.egMetric ||= 'enrollments'; st.year ||= 'all';
  const color = new Map(m.entities.map((e, i) => [e.id, MANY[i % MANY.length]]));
  const L = LBL[kind], ML = L.M;

  const kpiHost = h('div'), chartHost = h('div'), focusHost = h('div'), t1Host = h('div'), t2Host = h('div');
  const insHost = h('div', null, spinner('Preparing insights…'));
  const setAsOf = (i) => { st.asOf = i; drawKpis(); drawChart(); drawT1(); drawT2(); };

  function drawKpis() {
    const T = totalsAt(m.entities, st.asOf);
    const d = (v) => (v == null ? null : h('div', { class: `kpi-delta ${v > 0 ? 'up' : v < 0 ? 'down' : ''}` }, `${v >= 0 ? '+' : ''}${fmt.n(v)} vs previous update`));
    const pd = (v) => (v == null ? null : h('div', { class: `kpi-delta ${v > 0.05 ? 'up' : v < -0.05 ? 'down' : ''}` }, `${v > 0 ? '▲' : v < 0 ? '▼' : ''} ${Math.abs(v).toFixed(1)} pp vs previous`));
    const k = (label, val, kind2, extra, sub) => { const el = kpi(label, val, sub, kind2); if (extra) el.append(extra); return el; };
    clear(kpiHost).append(h('div', { class: 'g4', style: { marginBottom: '16px' } },
      k(kind === 'courses' ? 'Total enrolled' : 'Enrolled in specialisations', fmt.n(T.cur.enrollments), 'blue', d(T.delta.enrollments), `As of ${fmt.date(m.dates[st.asOf])}`),
      k(kind === 'courses' ? 'Completed' : 'Completed specialisation', fmt.n(T.cur.completions), 'navy', d(T.delta.completions), kind === 'courses' ? `${fmt.n(T.cur.starters)} started` : `${fmt.n(T.cur.starters)} completed 1+ courses`),
      k('Completion rate', fmt.pct(T.rates.completed), 'orange', pd(T.rateDelta.completed), `${kind === 'courses' ? 'Started' : '1+ course'} ${fmt.pct(T.rates.started)}`),
      k('Conversion rate', fmt.pct(T.rates.conversion), 'red', pd(T.rateDelta.conversion), `${fmt.n(T.cur.visitors)} ${kind === 'courses' ? 'visitors (sum of weekly)' : 'visitors'}`)));
  }

  function drawChart() {
    const endT = t(m.dates[st.asOf]);
    const spanDays = { all: Infinity, '12m': 365, '6m': 182, '3m': 91, '1m': 31 }[st.range];
    const idx = m.dates.map((d, i) => i).filter((i) => i <= st.asOf && endT - t(m.dates[i]) <= spanDays * DAY);
    const labels = idx.map((i) => m.dates[i]);
    const ents = st.focus === 'all' ? m.entities : m.entities.filter((e) => String(e.id) === String(st.focus));
    const series = ents.map((e) => ({ name: e.name, color: color.get(e.id), format: fmt.n, data: idx.map((i) => (lastReal(e, i) >= 0 ? e.cum[st.metric][i] : null)) }));
    const metricSel = h('select', { onchange: (e) => { st.metric = e.target.value; drawChart(); } }, METRICS.map((k) => h('option', { value: k, selected: k === st.metric }, ML[k])));
    const focusSel = h('select', { onchange: (e) => setFocus(e.target.value) }, h('option', { value: 'all' }, `All ${K.many}`),
      m.entities.map((e) => h('option', { value: e.id, selected: String(e.id) === String(st.focus) }, e.name)));
    const dateSel = h('select', { onchange: (e) => setAsOf(Number(e.target.value)) }, real.slice().reverse().map((i) => h('option', { value: i, selected: i === st.asOf }, fmt.dmy(m.dates[i]))));
    const ranges = segmented([['all', 'All'], ['12m', '12M'], ['6m', '6M'], ['3m', '3M'], ['1m', '1M']], st.range, (v) => { st.range = v; drawChart(); });
    clear(chartHost).append(card(`Running Total of ${ML[st.metric]}`, h('div', null,
      h('div', { class: 'controls', style: { marginBottom: '12px' } }, h('label', null, 'Metric', metricSel), h('label', null, kind === 'courses' ? 'Course' : 'Specialisation', focusSel), h('label', null, 'Up to date', dateSel)),
      labels.length ? lineChart({ labels, series, height: 340, legendRight: series.length > 1, xFormat: fmt.dmy, onPick: (d) => setAsOf(m.dates.indexOf(d)) })
        : empty('No data in this range'),
      h('p', { class: 'muted small', style: { margin: '8px 0 0' } }, 'Tip: click a point on the chart to set the "as of" date for the tables below. Click legend entries to hide or show lines.')), ranges));
    drawFocus(ents);
  }

  function drawFocus(ents) {
    clear(focusHost);
    if (ents.length !== 1) return;
    const e = ents[0];
    const pts = m.dates.map((d, i) => i).filter((i) => e.has[i] && i <= st.asOf);
    const labels = pts.map((i) => m.dates[i]);
    const step = (mm) => pts.map((i, n) => (n === 0 ? e.cum[mm][i] : e.cum[mm][i] - (e.cum[mm][pts[n - 1]] || 0)));
    const bars = barChart({ labels, height: 230, xFormat: fmt.short, series: [{ name: kind === 'courses' ? 'Enrolments' : 'Enrolled', color: COLORS.blue, data: step('enrollments'), format: fmt.n }, { name: L.completed, color: COLORS.orange, data: step('completions'), format: fmt.n }] });
    let right;
    if (e.domain) {
      const w = (mm) => pts.map((i, n) => (n === 0 ? null : e.cum[mm][i] - e.cum[mm][pts[n - 1]]));
      const roll = (num, den) => labels.map((_, n) => { const a = Math.max(1, n - 3); let s1 = 0, s2 = 0; for (let k = a; k <= n; k++) { s1 += num[k] || 0; s2 += den[k] || 0; } return n === 0 ? null : rate(s1, s2); });
      const conv = roll(w('enrollments'), w('visitors'));
      const pc = (v) => fmt.pct(v);
      right = card('Conversion vs Coursera domain benchmark (4-week rolling)', lineChart({ labels, height: 230, yMin: 0, xFormat: fmt.short, yFormat: (v) => `${v}%`, series: [
        { name: 'Course conversion', color: COLORS.blue, data: conv, format: pc }, { name: 'Domain conversion', color: COLORS.orange, data: pts.map((i) => e.domain.conversion[i]), format: pc, dashed: true }] }));
    } else {
      right = card('Rates over time', lineChart({ labels, height: 230, yMin: 0, xFormat: fmt.short, yFormat: (v) => `${v}%`, series: [
        { name: L.sp, color: COLORS.blue, data: pts.map((i) => rate(e.cum.starters[i], e.cum.enrollments[i])), format: (v) => fmt.pct(v) },
        { name: L.cp, color: COLORS.orange, data: pts.map((i) => rate(e.cum.completions[i], e.cum.enrollments[i])), format: (v) => fmt.pct(v) }] }));
    }
    focusHost.append(h('div', { class: 'g2', style: { marginTop: '16px' } }, card(kind === 'courses' ? 'Weekly enrolments & completions' : 'New enrolments & completions per snapshot', bars), right));
  }

  // ------------------------------------------------ Table 1: Weekly Stats
  let t1Sort = { key: 'enrolled', dir: 'desc' };
  function drawT1() {
    const years = [...new Set(real.map((i) => m.dates[i].slice(0, 4)))];
    if (st.year !== 'all' && m.dates[st.asOf].slice(0, 4) !== st.year) st.year = 'all';
    const yearSel = h('select', { onchange: (e) => { st.year = e.target.value; const pool = real.filter((i) => st.year === 'all' || m.dates[i].startsWith(st.year)); setAsOf(pool[pool.length - 1]); } },
      h('option', { value: 'all' }, 'All years'), years.map((y) => h('option', { value: y, selected: st.year === y }, y)));
    const pool = real.filter((i) => st.year === 'all' || m.dates[i].startsWith(st.year));
    const weekSel = h('select', { onchange: (e) => setAsOf(Number(e.target.value)) }, pool.slice().reverse().map((i) => h('option', { value: i, selected: i === st.asOf }, `${fmt.dmy(m.dates[i])}${i === last ? ' (latest)' : ''}`)));
    const rows = m.entities.map((e) => rowAt(e, st.asOf)).filter(Boolean);
    const T = totalsAt(m.entities, st.asOf);
    const cols = [
      ['name', 'Course', (r) => r.e.short], ['updated', 'Last updated', (r) => m.dates[r.j]], ['visitors', 'Unique visitors', (r) => r.cur.visitors],
      ['week', kind === 'courses' ? 'This week' : 'Since last', (r) => r.delta.enrollments], ['enrolled', L.enrolled, (r) => r.cur.enrollments],
      ['started', L.started, (r) => r.cur.starters], ['completed', L.completed, (r) => r.cur.completions],
      ['sp', L.sp, (r) => r.rates.started], ['cp', L.cp, (r) => r.rates.completed], ['cv', 'Conversion %', (r) => r.rates.conversion]];
    cols[0][1] = kind === 'courses' ? 'Course' : 'Specialisation';
    const col = cols.find((c) => c[0] === t1Sort.key);
    rows.sort((a, b) => { const va = col[2](a), vb = col[2](b); if (va == null) return 1; if (vb == null) return -1; return (typeof va === 'string' ? va.localeCompare(vb) : va - vb) * (t1Sort.dir === 'asc' ? 1 : -1); });
    const plus = (v) => (v == null ? h('span', { class: 'flat' }, '–') : h('span', { class: v > 0 ? 'up' : v < 0 ? 'dn' : 'flat' }, `${v > 0 ? '+' : ''}${fmt.n(v)}`));
    const pdelta = (v) => (v == null ? null : h('span', { class: `delta ${v > 0.05 ? 'up' : v < -0.05 ? 'dn' : 'flat'}` }, Math.abs(v) < 0.05 ? '• no change' : `${v > 0 ? '▲' : '▼'} ${Math.abs(v).toFixed(1)} pp`));
    const bar = (v, c, dv) => h('div', null, h('div', { class: 'rbar' }, h('span', { class: 'v' }, v == null ? '–' : `${Math.round(v)}%`), h('div', { class: 't' }, h('div', { class: 'f', style: { width: `${Math.min(100, v || 0)}%`, background: c } }))), pdelta(dv));
    const cnt = (v, dv) => h('div', null, fmt.n(v), dv ? h('span', { class: 'delta up' }, `+${fmt.n(dv)}`) : null);
    const cells = (r, total) => [
      total ? h('td', null, h('div', { class: 'nm' }, `All ${K.many} (${T.n})`)) : h('td', null, h('div', { class: 'grp' }, r.e.group || (kind === 'courses' ? 'Course' : '')), h('a', { class: 'nm row-link', href: `${base}/${r.e.id}`, onclick: (ev) => { if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button) return; ev.preventDefault(); setFocus(r.e.id); chartHost.scrollIntoView({ behavior: 'smooth' }); } }, r.e.short)),
      h('td', null, total ? '' : h('span', { class: `pill ${r.j < st.asOf ? 'old' : ''}`, title: r.j < st.asOf ? 'No data at the selected date; showing the latest earlier update' : '' }, fmt.dmy(m.dates[r.j]))),
      h('td', { class: 'right' }, cnt(r.cur.visitors, r.delta.visitors)), h('td', { class: 'right' }, plus(r.delta.enrollments)),
      h('td', { class: 'right' }, h('b', null, fmt.n(r.cur.enrollments))), h('td', { class: 'right' }, cnt(r.cur.starters, r.delta.starters)),
      h('td', { class: 'right' }, cnt(r.cur.completions, r.delta.completions)),
      h('td', null, bar(r.rates.started, COLORS.blue, r.rateDelta?.started)), h('td', null, bar(r.rates.completed, COLORS.orange, r.rateDelta?.completed)),
      h('td', null, bar(r.rates.conversion, COLORS.navy, r.rateDelta?.conversion))];
    const thead = h('tr', null, cols.map(([key, label]) => h('th', { class: `sortable ${['visitors', 'week', 'enrolled', 'started', 'completed'].includes(key) ? 'right' : ''} ${key === t1Sort.key ? 'sorted' : ''}`,
      onclick: () => { t1Sort = { key, dir: t1Sort.key === key && t1Sort.dir === 'desc' ? 'asc' : 'desc' }; drawT1(); } }, label, key === t1Sort.key ? (t1Sort.dir === 'asc' ? ' ▲' : ' ▼') : '')));
    const exportT1 = () => {
      const lines = [['Name', 'Last updated', 'Unique visitors', kind === 'courses' ? 'This week (enrolled)' : 'Since last snapshot (enrolled)', L.enrolled, L.started, L.completed, L.sp, L.cp, 'Conversion %',
        `${L.sp} change (pp)`, `${L.cp} change (pp)`, 'Conversion % change (pp)']];
      rows.forEach((r) => lines.push([r.e.name, m.dates[r.j], r.cur.visitors, r.delta.enrollments, r.cur.enrollments, r.cur.starters, r.cur.completions,
        ...['started', 'completed', 'conversion'].map((k) => r.rates[k]?.toFixed(2)), ...['started', 'completed', 'conversion'].map((k) => r.rateDelta?.[k]?.toFixed(2))]));
      csvDownload(`weekly_stats_${kind}_${m.dates[st.asOf]}.csv`, lines);
    };
    clear(t1Host).append(card('Weekly Stats', h('div', null,
      h('div', { class: 'controls', style: { padding: '0 18px 12px' } }, h('label', null, 'Year', yearSel), h('label', null, 'As of', weekSel),
        h('span', { class: 'muted small' }, `Compared with each ${K.one}'s previous update. Rates: ${L.spLong}, ${L.cpLong}, conversion = enrolled ÷ unique visitors.`)),
      h('div', { class: 'table-wrap' }, h('table', { class: 'tbl ws' }, h('thead', null, thead), h('tbody', null, rows.map((r) => h('tr', { class: 'clickable', onclick: (ev) => { if (ev.target.closest('a')) return; setFocus(r.e.id); chartHost.scrollIntoView({ behavior: 'smooth' }); } }, cells(r))),
        h('tr', { class: 'tot' }, cells(T, true)))))), canDl ? btn('Export CSV', exportT1, 'secondary', 'download') : null, 'flush'));
  }

  // ------------------------------------------------ Table 2: End-of-Week Growth
  function drawT2() {
    const pool = real.filter((i) => i <= st.asOf);
    const cols = st.show === 'all' ? pool : pool.slice(-Number(st.show));
    const mm = st.egMetric;
    const val = (e, i) => (lastReal(e, i) >= 0 ? e.cum[mm][i] : null);
    const ents = m.entities.slice().sort((a, b) => (val(b, st.asOf) || 0) - (val(a, st.asOf) || 0));
    const g = (cur, prev) => (cur == null || prev == null || prev === 0 ? null : (100 * (cur - prev)) / prev);
    const gcell = (v) => (v == null ? null : h('span', { class: `g ${v > 0.05 ? 'up' : v < -0.05 ? 'dn' : 'flat'}` }, `${v > 0 ? '+' : ''}${v.toFixed(Math.abs(v) < 10 ? 1 : 0)}%`));
    const totals = cols.map((i) => m.entities.reduce((a, e) => a + (val(e, i) || 0), 0));
    const table = h('table', null, h('thead', null, h('tr', null, h('th', null, kind === 'courses' ? 'Course' : 'Specialisation'), cols.map((i) => h('th', null, fmt.dmy(m.dates[i]))))),
      h('tbody', null, ents.map((e) => h('tr', null, h('td', null, h('span', { class: 'sw', style: { background: color.get(e.id) } }), h('a', { class: 'row-link', style: { display: 'inline' }, href: `${base}/${e.id}` }, e.short)),
        cols.map((i, n) => { const v = val(e, i); const pv = n > 0 ? val(e, cols[n - 1]) : null; return h('td', null, v == null ? h('span', { class: 'flat' }, '–') : [h('span', { class: 'val' }, fmt.n(v)), n > 0 ? gcell(g(v, pv)) : null]); }))),
      h('tr', { class: 'tot' }, h('td', null, h('b', null, 'Total')), cols.map((i, n) => h('td', null, h('span', { class: 'val' }, fmt.n(totals[n])), n > 0 ? gcell(g(totals[n], totals[n - 1])) : null)))));
    const exportT2 = () => {
      const lines = [['Name', ...cols.map((i) => m.dates[i])]];
      ents.forEach((e) => lines.push([e.name, ...cols.map((i) => val(e, i) ?? '')]));
      lines.push(['Total', ...totals]);
      csvDownload(`end_of_week_growth_${mm}_${kind}.csv`, lines);
    };
    clear(t2Host).append(card('End-of-Week Growth', h('div', null,
      h('div', { class: 'controls', style: { marginBottom: '12px' } }, h('span', { class: 'muted small' }, 'Show last:'),
        segmented([['5', '5'], ['10', '10'], ['15', '15'], ['all', 'All']].map(([v, l]) => [v, v === 'all' ? 'All' : `${l} ${kind === 'courses' ? 'weeks' : 'updates'}`]), String(st.show), (v) => { st.show = v; drawT2(); }),
        h('label', null, 'Metric', h('select', { onchange: (e) => { st.egMetric = e.target.value; drawT2(); } }, METRICS.map((k) => h('option', { value: k, selected: k === mm }, ML[k])))),
        canDl ? btn('Export CSV', exportT2, 'secondary', 'download') : null),
      h('div', { class: 'egrid' }, table),
      h('p', { class: 'muted small', style: { margin: '8px 0 0' } }, kind === 'courses' ? `Cumulative ${ML[mm].toLowerCase()} at the end of each week, with growth versus the previous column.`
        : `${ML[mm]} at each PDF upload date, with growth versus the previous column. Specialisations without a PDF on a date carry their latest figure forward.`))));
  }

  // ------------------------------------------------ Insights
  async function loadInsights(generate) {
    clear(insHost).append(spinner(generate ? 'Asking AI for insights…' : 'Preparing insights…'));
    try {
      const r = generate ? await api.post('/api/coursera/insights/generate' + qs({ kind })) : await api.get('/api/coursera/insights' + qs({ kind }));
      const IC = { positive: 'up', negative: 'down', watch: 'alert', action: 'flag' };
      const canGen = r.ai_available && ctx.can('coursera', 'edit');
      clear(insHost).append(card('Insights', h('div', null,
        r.summary ? h('p', { class: 'summary' }, r.summary) : null,
        r.insights.length ? h('div', { class: 'ins' }, r.insights.map((i) => h('div', { class: `ins-item ${i.type}` }, h('div', { class: 'ic' }, icon(IC[i.type] || 'flag', 17)), h('div', null, h('b', null, i.title), h('p', null, i.detail))))) : empty('No insights yet'),
        h('p', { class: 'muted small', style: { margin: '12px 0 0' } }, r.method === 'ai' ? `Generated by AI (${r.model}) ${ago(r.generated_at)} from the figures above. Check important numbers before sharing.`
          : r.ai_available ? 'Rule-based insights. Use "Generate AI insights" for a written analysis.' : 'Rule-based insights. Ask an administrator to set ANTHROPIC_API_KEY on the server to enable AI-written insights.')),
      canGen ? btn(r.method === 'ai' ? 'Regenerate' : 'Generate AI insights', () => loadInsights(true), 'orange', 'refresh') : badge(r.method === 'ai' ? 'AI' : 'Rule-based', r.method === 'ai' ? 'orange' : 'grey')));
    } catch (e) { clear(insHost).append(card('Insights', h('div', { class: 'err-box' }, e.message), btn('Retry', () => loadInsights(false)))); }
  }

  drawKpis(); drawChart(); drawT1(); drawT2(); loadInsights(false);
  return h('div', null, head,
    kpiHost, chartHost, focusHost, h('div', { style: { height: '16px' } }), t1Host, h('div', { style: { height: '16px' } }), t2Host, h('div', { style: { height: '16px' } }), insHost);
}

function csvDownload(name, lines) {
  const esc = (v) => { const s = v == null ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  download(name, new Blob([lines.map((l) => l.map(esc).join(',')).join('\n')], { type: 'text/csv' }));
}

// ================================================================== Upload your data (CSV / Excel)
async function uploadView() {
  const s = await api.get('/api/coursera/settings');
  const out = h('div'), file = h('input', { type: 'file', accept: '.csv,.xlsx,.xlsm' });
  const drop = h('div', { class: 'drop' }, h('div', { style: { marginBottom: '8px' } }, icon('upload', 30)), h('h3', null, 'Upload the Coursera export (.csv or .xlsx)'),
    h('p', { class: 'small' }, 'Weekly or ad-hoc. Rows are matched by Course ID; weeks already in the database are updated, new weeks are added. Nothing is saved until you confirm.'), file);
  drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); }); drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); if (e.dataTransfer.files[0]) { file.files = e.dataTransfer.files; preview(); } });
  file.addEventListener('change', preview);
  async function preview() {
    if (!file.files[0]) return;
    clear(out).append(spinner('Reading file…'));
    const fd = new FormData(); fd.append('file', file.files[0]); fd.append('dry_run', '1');
    try { drawPreview(await api.upload('/api/coursera/import', fd)); } catch (e) { clear(out).append(h('div', { class: 'err-box' }, e.message)); }
  }
  function drawPreview(p) {
    const picks = new Map();
    const count = h('b');
    const recount = () => { const sel = [...picks.values()].filter((x) => x.cb.checked); count.textContent = `${sel.length} course(s) · ${fmt.n(sel.reduce((a, x) => a + x.rows, 0))} weekly rows`; };
    const group = (title, list, note) => (list.length ? card(`${title} (${list.length})`, h('div', null, note ? h('p', { class: 'muted small', style: { margin: '0 0 6px' } }, note) : null,
      list.map((c) => { const cb = h('input', { type: 'checkbox', checked: c.selected, onchange: recount }); picks.set(c.course_id, { cb, rows: c.rows });
        return h('label', { class: 'list-item', style: { cursor: 'pointer' } }, cb, h('div', { class: 'grow' }, h('div', { class: 'name' }, c.name), h('div', { class: 'sub muted small' }, `${c.course_id} · ${c.subdomain || '—'} · ${c.rows} weeks · ${fmt.dmy(c.first)} → ${fmt.dmy(c.last)}`))); }))) : null);
    recount();
    clear(out).append(h('div', { class: 'stack' },
      h('div', { class: 'g4' }, kpi('Rows in file', fmt.n(p.rows_in_file), p.filename, 'navy'), kpi('Already tracked', p.plan.tracked.length, 'courses found in file', 'blue'),
        kpi('New Cyber Security', p.plan.suggested.length, 'matched by keyword', 'orange'), kpi('Weeks in file', `${fmt.dmy(p.weeks_min)} → ${fmt.dmy(p.weeks_max)}`, 'for selected courses', 'blue')),
      p.error_count ? h('div', { class: 'err-box' }, h('b', null, `${p.error_count} row(s) skipped: `), p.errors.join(' · ')) : null,
      group('Tracked courses (will be updated)', p.plan.tracked),
      group('New Cyber Security courses found', p.plan.suggested, 'Not tracked yet. Their names or subdomains match your keywords. Untick any you do not want.'),
      group('Courses you previously stopped tracking', p.plan.untracked, 'Tick to track again.'),
      group('Other courses in the file (ignored)', p.plan.other, 'Not part of the Cyber Skills Academy. Tick only if you want to track one.'),
      h('div', { class: 'row wrap' }, btn('Import selected', async (e) => {
        const b = e.currentTarget; b.disabled = true;
        const fd = new FormData(); fd.append('file', file.files[0]); fd.append('dry_run', '0');
        fd.append('include_courses', JSON.stringify([...picks.entries()].filter(([, x]) => x.cb.checked).map(([id]) => id)));
        try { const r = await api.upload('/api/coursera/import', fd); toast(`Imported ${fmt.n(r.rows_imported)} weekly rows · ${r.courses_added} new course(s)`); location.hash = '#/coursera/courses'; } catch (er) { toast(er.message, 'err'); b.disabled = false; }
      }, 'primary', 'check'), btn('Cancel', () => { clear(out); file.value = ''; }), h('span', { class: 'muted' }, 'Selected: ', count))));
  }
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Upload your data'), h('p', null, 'Update All Courses with the latest Coursera export. Cumulative totals are recalculated automatically.'))),
    drop, out,
    card('Upload history', s.import_log.length ? table({ dense: true, rows: s.import_log, columns: [{ key: 'created_at', label: 'When', render: (r) => ago(r.created_at) }, { key: 'filename', label: 'File' },
      { key: 'rows_imported', label: 'Rows imported', align: 'right', render: (r) => fmt.n(r.rows_imported) }, { key: 'rows_skipped', label: 'Rows ignored', align: 'right', render: (r) => fmt.n(r.rows_skipped) },
      { key: 'courses_added', label: 'New courses', align: 'right' }, { key: 'weeks_max', label: 'Data through', render: (r) => fmt.dmy(r.weeks_max) }, { key: 'created_by', label: 'By' }] }) : h('p', { class: 'muted', style: { padding: '0 18px' } }, 'No uploads yet.'), null, 'flush'));
}

// ================================================================== Upload your PDF (specialisations)
// Flow: 1 add PDFs → 2 choose the specialisation for each (the PDF does not name it) → 3 confirm & analyse → 4 review & import.
async function pdfView() {
  const [uploads, settings, specs] = await Promise.all([api.get('/api/coursera/pdf/uploads'), api.get('/api/coursera/settings'), api.get('/api/coursera/specs')]);
  const specName = new Map(specs.map((s) => [s.id, s.name]));
  let picked = []; // { file, spec }
  const out = h('div'), listHost = h('div'), stepHost = h('div');
  const file = h('input', { type: 'file', accept: 'application/pdf,.pdf', multiple: true });
  const steps = (n) => clear(stepHost).append(h('div', { class: 'steps' }, ['Add PDFs', 'Choose specialisation', 'Analyse', 'Review & import'].map((l, i) => h('div', { class: `step ${i + 1 < n ? 'done' : i + 1 === n ? 'on' : ''}` }, h('b', null, i + 1), l))));
  const addFiles = (fl) => {
    const pdfs = [...fl].filter((f) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf');
    if (pdfs.length < fl.length) toast('Only PDF files can be added here.', 'err');
    picked = picked.concat(pdfs.map((f) => ({ file: f, spec: '' })));
    file.value = ''; clear(out); drawList();
  };
  const drop = h('div', { class: 'drop' }, h('div', { style: { marginBottom: '8px' } }, icon('db', 30)), h('h3', null, 'Add Specialization Overview Dashboard PDFs'),
    h('p', { class: 'small' }, 'Drop one or several PDFs here, or choose files. The PDF does not contain the specialisation name, so you choose it for each file next.'), file);
  drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); }); drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); addFiles(e.dataTransfer.files); });
  file.addEventListener('change', () => addFiles(file.files));

  function drawList() {
    clear(listHost);
    if (!picked.length) { steps(1); return; }
    const ready = picked.every((p) => p.spec);
    const dupes = new Set(picked.map((p) => p.spec).filter((v, i, a) => v && a.indexOf(v) !== i));
    steps(ready ? 3 : 2);
    const go = btn(`Confirm & analyse ${picked.length} PDF${picked.length > 1 ? 's' : ''}`, analyse, 'primary', 'check');
    go.disabled = !ready || dupes.size > 0;
    listHost.append(card('Choose the specialisation for each PDF', h('div', null,
      table({ dense: true, rows: picked, columns: [
        { key: 'file', label: 'PDF', sortable: false, render: (p) => h('span', null, icon('file', 15), ' ', p.file.name, h('span', { class: 'muted small' }, `  ${fmt.bytes(p.file.size)}`)) },
        { key: 'spec', label: 'Specialisation', sortable: false, render: (p) => h('select', { class: !p.spec ? 'need' : '', onchange: (e) => { p.spec = e.target.value; drawList(); } },
          h('option', { value: '' }, '— Choose a specialisation —'), specs.map((s) => h('option', { value: s.id, selected: String(s.id) === String(p.spec) }, s.name))) },
        { key: 'x', label: '', sortable: false, render: (p) => h('button', { class: 'icon-btn danger', title: 'Remove', onclick: () => { picked = picked.filter((q) => q !== p); drawList(); } }, icon('trash', 15)) }] }),
      dupes.size ? h('div', { class: 'err-box', style: { marginTop: '10px' } }, 'Each specialisation can only be chosen once per upload.') : null,
      !specs.length ? h('div', { class: 'notice', style: { marginTop: '10px' } }, 'No specialisations exist yet. Add them in ', h('a', { href: '#/coursera/manage' }, 'Manage & settings'), '.') : null,
      h('p', { class: 'muted small', style: { margin: '10px 0 0' } }, settings.ai_enabled ? `AI (${settings.ai_model}) reads the four headline figures. You can check and correct them before importing.`
        : 'AI is not configured on the server, so the figures are read from the PDF text. You can check and correct them before importing.')),
      h('div', { class: 'row' }, btn('Clear', () => { picked = []; clear(out); drawList(); }, 'secondary'), go)));
  }

  async function analyse() {
    steps(3);
    clear(out).append(spinner(settings.ai_enabled ? `AI is reading ${picked.length} PDF(s)… this can take a minute` : 'Reading the PDFs…'));
    const fd = new FormData();
    picked.forEach((p) => fd.append('files', p.file));
    fd.append('assign', JSON.stringify(picked.map((p) => Number(p.spec))));
    try { review(await api.upload('/api/coursera/pdf/analyze', fd)); } catch (e) { clear(out).append(h('div', { class: 'err-box' }, e.message)); }
  }

  function review(r) {
    steps(4);
    const pc = (n, d) => (n != null && d ? `${((100 * n) / d).toFixed(1)}%` : '–');
    const rows = r.rows.map((x) => ({ ...x }));
    const tbody = h('tbody');
    const num = (x, k, redraw) => h('input', { type: 'number', min: 0, value: x[k] ?? '', style: { width: '104px' }, oninput: (e) => { x[k] = e.target.value === '' ? null : Number(e.target.value); redraw(); } });
    rows.forEach((x) => {
      const rates = h('td', { class: 'small' });
      const redraw = () => clear(rates).append(h('div', null, 'Conversion ', h('b', null, pc(x.enrollments, x.visitors))), h('div', null, 'Completion ', h('b', null, pc(x.completions, x.enrollments))));
      redraw();
      tbody.append(h('tr', null,
        h('td', null, h('div', null, h('b', null, x.spec_name)), h('div', { class: 'muted small' }, x.filename), x.method === 'ai' ? badge('AI', 'orange') : badge('Text match', 'sky'),
          x.warning ? h('div', { class: 'small', style: { color: 'var(--red-d)', maxWidth: '260px' } }, x.warning) : null),
        h('td', null, h('input', { type: 'date', value: x.snapshot_date, onchange: (e) => { x.snapshot_date = e.target.value; } }),
          x.pdf_last_updated ? h('div', { class: 'muted small' }, 'PDF last updated ', h('a', { href: 'javascript:void 0', onclick: (e) => { const i = e.target.closest('td').querySelector('input'); i.value = x.pdf_last_updated; x.snapshot_date = x.pdf_last_updated; } }, fmt.dmy(x.pdf_last_updated))) : null),
        ...['visitors', 'enrollments', 'starters', 'completions'].map((k) => h('td', null, num(x, k, redraw))), rates));
    });
    clear(out).append(h('div', { class: 'stack' },
      h('div', { class: 'notice blue' }, h('b', null, `Analysed ${rows.length} PDF${rows.length > 1 ? 's' : ''}. `), 'Check the figures against each PDF, then import. The snapshot date defaults to today (the upload date) and decides where the figures appear on the All Specialisations timeline. Importing the same specialisation and date again overwrites it.'),
      card('Review & import', h('div', { class: 'table-wrap' }, h('table', { class: 'tbl editgrid' }, h('thead', null, h('tr', null,
        ['Specialisation', 'Snapshot date', 'Unique visitors', 'Enrolled in specialisation', 'Completed 1+ courses', 'Completed specialisation', 'Rates'].map((x) => h('th', null, x)))), tbody)),
      h('div', { class: 'row' }, btn('Back', () => { clear(out); drawList(); }, 'secondary'), btn('Import', async (e) => {
        const b = e.currentTarget;
        if (rows.some((x) => !x.snapshot_date || x.enrollments == null)) { toast('Every row needs a snapshot date and the enrolled figure.', 'err'); return; }
        b.disabled = true;
        try { const res = await api.post('/api/coursera/pdf/import', { rows }); toast(`Imported ${res.saved} specialisation snapshot(s)`); location.hash = '#/coursera/specs'; }
        catch (er) { toast(er.message, 'err'); b.disabled = false; }
      }, 'primary', 'check')), 'flush')));
  }

  const hist = uploads.map((u) => { let x = {}; try { x = JSON.parse(u.extracted || '{}'); } catch { /* old format */ } return { ...u, spec: specName.get(x.spec_pk) || '–', enrolled: x.enrollments }; });
  drawList();
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Upload your PDF'), h('p', null, 'Import the Coursera Specialization Overview Dashboard: Unique Visitors, Enrolled In Specialization, Completed 1+ Courses and Completed Specialization.'))),
    stepHost, drop, listHost, out,
    card('PDF history', hist.length ? table({ dense: true, rows: hist, columns: [{ key: 'created_at', label: 'When', render: (r) => ago(r.created_at) }, { key: 'filename', label: 'File' }, { key: 'spec', label: 'Specialisation' },
      { key: 'method', label: 'Read by', render: (r) => (r.method === 'ai' ? badge('AI', 'orange') : badge('Text match', 'sky')) }, { key: 'status', label: 'Status', render: (r) => (r.status === 'imported' || r.status === 'saved' ? badge('Imported', 'blue') : badge('Not imported', 'grey')) },
      { key: 'created_by', label: 'By' }] }) : h('p', { class: 'muted', style: { padding: '0 18px' } }, 'No PDFs uploaded yet.'), null, 'flush'));
}

// ================================================================== Manage & settings
const mstate = { tab: 'courses' };
async function manageView() {
  const host = h('div');
  const draw = async () => {
    clear(host).append(tabs([['courses', 'Courses'], ['specs', 'Specialisations'], ['settings', 'Settings']], mstate.tab, (k) => { mstate.tab = k; draw(); }), spinner());
    const body = mstate.tab === 'courses' ? await manageCourses(draw) : mstate.tab === 'specs' ? await manageSpecs(draw) : await manageSettings();
    host.lastChild.replaceWith(body);
  };
  await draw();
  host.firstChild.classList.add('blue');
  return h('div', null, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Manage & settings'), h('p', null, 'Which courses and specialisations are monitored, and how uploads are matched.'))), host);
}
async function manageCourses(reload) {
  const rows = await api.get('/api/coursera/courses');
  const form = (c) => formModal({ title: c ? 'Edit course' : 'Add course', values: c ? { ...c, is_tracked: !!c.is_tracked } : { is_tracked: true }, fields: [
    { name: 'name', label: 'Course name', required: true, wide: true }, { name: 'course_id', label: 'Coursera Course ID', required: true, help: 'Must match the "Course ID" column in uploads.' },
    { name: 'launch_date', label: 'Launch date', type: 'date' }, { name: 'subdomain', label: 'Subdomain', wide: true }, { name: 'is_tracked', label: 'Monitor this course', type: 'checkbox', wide: true },
    { name: 'notes', label: 'Notes', type: 'textarea', wide: true }],
  onSubmit: async (v) => { c ? await api.put(`/api/coursera/courses/${c.id}`, v) : await api.post('/api/coursera/courses', v); toast('Saved'); reload(); } });
  return card(`Courses (${rows.filter((r) => r.is_tracked).length} monitored)`, table({ sort: { key: 'name', dir: 'asc' }, rows, columns: [
    { key: 'name', label: 'Course', render: (r) => h('div', null, h('div', { class: 'name' }, r.name), h('div', { class: 'sub' }, r.course_id)) },
    { key: 'is_tracked', label: 'Status', render: (r) => (r.is_tracked ? badge('Monitored', 'blue') : badge('Not monitored', 'grey')) },
    { key: 'launch_date', label: 'Launched', render: (r) => fmt.dmy(r.launch_date) }, { key: 'weeks', label: 'Weeks', align: 'right' },
    { key: 'last_week', label: 'Latest week', render: (r) => fmt.dmy(r.last_week) }, { key: 'enrolled', label: 'Enrolled', align: 'right', render: (r) => fmt.n(r.enrolled) },
    { key: 'x', label: '', sortable: false, render: (r) => h('div', { class: 'row' }, h('button', { class: 'icon-btn', title: 'Edit', onclick: () => form(r) }, icon('edit', 16)),
      h('button', { class: 'icon-btn danger', title: 'Delete', onclick: () => confirmDialog('Delete course', `Delete "${r.name}" and all ${r.weeks} weeks of its data?`, async () => { await api.del(`/api/coursera/courses/${r.id}`); toast('Deleted'); reload(); }) }, icon('trash', 16))) }] }),
  btn('Add course', () => form(null), 'primary', 'plus'), 'flush');
}
async function manageSpecs(reload) {
  const specs = await api.get('/api/coursera/specs');
  const form = (s) => formModal({ title: s ? 'Edit specialisation' : 'Add specialisation', values: s || {}, fields: [
    { name: 'name', label: 'Name', required: true, wide: true }, { name: 'spec_id', label: 'Coursera specialisation ID / slug', wide: true }, { name: 'notes', label: 'Notes', type: 'textarea', wide: true }],
  onSubmit: async (v) => { s ? await api.put(`/api/coursera/specs/${s.id}`, v) : await api.post('/api/coursera/specs', v); toast('Saved'); reload(); } });
  const snap = (s) => formModal({ title: `Add snapshot · ${s.name}`, values: { snapshot_date: new Date().toISOString().slice(0, 10) }, fields: [
    { name: 'snapshot_date', label: 'Snapshot date', type: 'date', required: true, wide: true }, { name: 'visitors', label: 'Unique visitors', type: 'number', min: 0 },
    { name: 'enrollments', label: 'Enrolled in specialisation', type: 'number', min: 0, required: true }, { name: 'starters', label: 'Completed 1+ courses', type: 'number', min: 0 }, { name: 'completions', label: 'Completed specialisation', type: 'number', min: 0 }],
  onSubmit: async (v) => { await api.post(`/api/coursera/specs/${s.id}/snapshots`, v); toast('Snapshot saved'); reload(); } });
  return h('div', { class: 'stack' },
    h('div', { class: 'row spread' }, h('span', { class: 'muted' }, `${specs.length} specialisation(s)`), btn('Add specialisation', () => form(null), 'primary', 'plus')),
    specs.length ? specs.map((s) => card(s.name, h('div', null, s.spec_id ? h('div', { class: 'muted small', style: { margin: '-6px 0 8px' } }, s.spec_id) : null,
      s.snapshots.length ? table({ dense: true, rows: s.snapshots, columns: [{ key: 'snapshot_date', label: 'Date', render: (r) => fmt.dmy(r.snapshot_date) }, { key: 'visitors', label: 'Visitors', align: 'right', render: (r) => fmt.n(r.visitors) },
        { key: 'enrollments', label: 'Enrolled', align: 'right', render: (r) => fmt.n(r.enrollments) }, { key: 'starters', label: 'Completed 1+ courses', align: 'right', render: (r) => fmt.n(r.starters) },
        { key: 'completions', label: 'Completed spec.', align: 'right', render: (r) => fmt.n(r.completions) }, { key: 'source', label: 'Source' },
        { key: 'x', label: '', sortable: false, render: (r) => h('button', { class: 'icon-btn danger', onclick: () => confirmDialog('Delete snapshot', `Delete the ${fmt.dmy(r.snapshot_date)} snapshot?`, async () => { await api.del(`/api/coursera/snapshots/${r.id}`); reload(); }) }, icon('trash', 15)) }] }) : h('p', { class: 'muted' }, 'No snapshots yet.')),
      h('div', { class: 'row' }, btn('Add snapshot', () => snap(s), 'secondary', 'plus'), h('button', { class: 'icon-btn', title: 'Edit', onclick: () => form(s) }, icon('edit', 16)),
        h('button', { class: 'icon-btn danger', title: 'Delete', onclick: () => confirmDialog('Delete specialisation', `Delete "${s.name}" and all its snapshots?`, async () => { await api.del(`/api/coursera/specs/${s.id}`); reload(); }) }, icon('trash', 16))))) : card(null, empty('No specialisations yet', 'Add the specialisations, then upload their dashboard PDFs.')));
}
async function manageSettings() {
  const s = await api.get('/api/coursera/settings');
  const kw = h('input', { value: s.csa_keywords || '' });
  return h('div', { class: 'stack' },
    card('Recognising Cyber Security courses in uploads', h('div', { class: 'stack' }, h('p', { class: 'muted', style: { margin: 0 } }, 'A course that is not monitored yet is suggested during upload when its name or subdomain contains any of these keywords (comma separated). You always confirm the list before anything is saved.'),
      h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Keywords'), kw), h('div', null, btn('Save', async () => { await api.put('/api/coursera/settings', { csa_keywords: kw.value }); toast('Saved'); }, 'primary')))),
    card('AI features', h('p', { style: { margin: 0 } }, s.ai_enabled ? h('span', null, badge('Enabled', 'blue'), ` Model: ${s.ai_model}. Used for PDF extraction and written insights.`)
      : h('span', null, badge('Not configured', 'grey'), ' Set the ANTHROPIC_API_KEY environment variable on the server (Railway → Variables) to enable PDF extraction and AI insights. Optional: ANTHROPIC_MODEL.'))),
    card('How the numbers are calculated', h('dl', { class: 'dl' },
      h('dt', null, 'Courses'), h('dd', null, 'The Coursera export holds weekly counts. Totals are the running sum of all weeks since each course\'s first week of data. When two uploads contain the same week, the later upload wins.'),
      h('dt', null, 'Unique visitors'), h('dd', null, 'Sum of weekly unique visitors. People who visit in several weeks are counted once per week, so this is higher than Coursera\'s all-time unique visitor figure.'),
      h('dt', null, 'Specialisations'), h('dd', null, 'Cumulative snapshots from PDF reports. Changes are measured between consecutive snapshots.'),
      h('dt', null, 'Rates'), h('dd', null, 'Courses: Started % = started ÷ enrolled · Completed % = completed ÷ enrolled · Conversion % = enrolled ÷ unique visitors.'),
      h('dt', null, 'Specialisation rates'), h('dd', null, '1+ course % = completed 1+ courses ÷ enrolled · Completion % = completed specialisation ÷ enrolled · Conversion % = enrolled ÷ unique visitors. Figures come from the Specialization Overview Dashboard PDF and are dated by the upload date.'),
      h('dt', null, 'Domain benchmark'), h('dd', null, 'Coursera\'s domain conversion/completion percentages from the export, shown as provided.'))));
}

// ================================================================== Executive report (Word + PDF, stored with the report)
async function reportView(ctx) {
  const o = await api.get('/api/coursera/report/options');
  if (!o.course_dates.length) return card(null, empty('No course data yet', 'Upload Coursera data before generating a report.'));
  const sel = { ...o.defaults };
  const preview = h('div');
  const result = h('div');
  const dateSelect = (key, list, filter, allowNone) => {
    const opts = list.filter(filter).slice().reverse();
    if (!allowNone && !opts.includes(sel[key])) sel[key] = opts[0];
    return h('select', { onchange: (e) => { sel[key] = e.target.value || null; draw(); } },
      allowNone ? h('option', { value: '', selected: !sel[key] }, allowNone) : null,
      opts.map((d) => h('option', { value: d, selected: d === sel[key] }, `${fmt.dmy(d)}${d === list[list.length - 1] ? ' (latest)' : ''}`)));
  };
  const controls = h('div');
  const go = btn('Confirm and generate Word + PDF', async (e) => {
    const b = e.currentTarget; b.disabled = true; clear(result).append(spinner('Generating the report…'));
    try {
      const r = await api.post('/api/coursera/report/generate', sel);
      clear(result).append(h('div', { class: 'notice blue' }, h('b', null, 'Report generated. '), 'Saved under Generated reports below. Generating the same report date again replaces these files.',
        h('div', { class: 'row wrap', style: { marginTop: '10px' } }, fileBtn(r.docx_file_id, r.docx_name, 'primary'), fileBtn(r.pdf_file_id, r.pdf_name, 'primary'))));
      toast('Report generated');
      loadHistory();
    } catch (er) { clear(result).append(h('div', { class: 'err-box' }, er.message)); } finally { b.disabled = false; }
  }, 'red', 'check');
  const historyHost = h('div');
  const canDl = ctx.canDownload('coursera');
  function fileBtn(id, name, kind = 'secondary', label = name) {
    if (!canDl) return h('span', { class: 'muted small', title: 'Your account cannot download from Coursera Monitoring' }, label);
    return btn(label, async () => download(name, await api.blob(`/api/coursera/report/files/${id}`)), kind, 'download');
  }
  async function loadHistory() {
    const x = await api.get('/api/coursera/report/options');
    clear(historyHost).append(card('Generated reports', x.history.length ? table({ dense: true, rows: x.history, columns: [
      { key: 'course_date', label: 'Report date', render: (r) => fmt.dmy(r.course_date) }, { key: 'prev_date', label: 'Compared with', render: (r) => fmt.dmy(r.prev_date) },
      { key: 'spec_date', label: 'Specialisations', render: (r) => (r.spec_date ? `${fmt.dmy(r.spec_date)}${r.spec_prev_date ? ` vs ${fmt.dmy(r.spec_prev_date)}` : ''}` : '—') },
      { key: 'files', label: 'Download', sortable: false, render: (r) => h('div', { class: 'row wrap' }, r.docx_name ? fileBtn(r.docx_file_id, r.docx_name, 'secondary', 'Word') : null,
        r.pdf_name ? fileBtn(r.pdf_file_id, r.pdf_name, 'secondary', 'PDF') : null) },
      { key: 'created_by', label: 'Generated by' }, { key: 'created_at', label: 'When', render: (r) => ago(r.created_at) },
      { key: 'x', label: '', sortable: false, render: (r) => h('button', { class: 'icon-btn danger', title: 'Delete report', onclick: () => confirmDialog('Delete report', `Delete the ${fmt.dmy(r.course_date)} report and its Word and PDF files?`, async () => { await api.del(`/api/coursera/report/${r.id}`); toast('Report deleted'); loadHistory(); }) }, icon('trash', 15)) }] }) : h('p', { class: 'muted', style: { padding: '0 18px' } }, 'No reports generated yet.'), null, 'flush'));
  }
  let seq = 0;
  async function draw() {
    clear(controls).append(h('div', { class: 'g2' },
      h('div', { class: 'rp-box' }, h('h3', null, 'All Courses'),
        h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Report date (current data)'), dateSelect('course_date', o.course_dates, () => true)),
        h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Compare with (previous report)'), dateSelect('prev_date', o.course_dates, (d) => d < sel.course_date))),
      h('div', { class: 'rp-box' }, h('h3', null, 'All Specialisations'),
        o.spec_dates.length ? [h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Snapshot date'), dateSelect('spec_date', o.spec_dates, () => true, 'Leave specialisations out')),
          sel.spec_date ? h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Compare with (optional)'), dateSelect('spec_prev_date', o.spec_dates, (d) => d < sel.spec_date, 'No comparison')) : null]
          : h('p', { class: 'muted' }, 'No specialisation snapshots yet. Upload a PDF to include them.'))));
    const my = ++seq;
    clear(preview).append(spinner('Building preview…'));
    try { const r = await api.post('/api/coursera/report/preview', sel); if (my === seq) clear(preview).append(reportDoc(r)); } catch (e) { if (my === seq) clear(preview).append(h('div', { class: 'err-box' }, e.message)); }
  }
  draw(); loadHistory();
  return h('div', { class: 'stack' },
    h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Executive report'), h('p', null, 'Choose the dates, check the preview, then generate. The Word and PDF files are kept under Generated reports for download.'))),
    card('1. Reporting period', controls), card('2. Preview', h('div', null, preview), null, 'rp-preview'),
    card('3. Generate', h('div', { class: 'stack' }, h('p', { class: 'muted', style: { margin: 0 } }, 'Creates a Word document and a PDF with the figures shown in the preview, named after the report date.'), h('div', null, go), result)),
    historyHost);
}

function reportDoc(r) {
  const tbl = (head, rows) => h('table', { class: 'rp-table' }, h('thead', null, h('tr', null, head.map((x) => h('th', null, x)))), h('tbody', null, rows.map((row) => h('tr', null, row.map((v) => h('td', null, v ?? '—'))))));
  return h('div', { class: 'rp-doc' },
    h('img', { src: '/img/logo.png', alt: 'Macquarie University Cyber Skills Academy', class: 'rp-logo' }),
    h('h1', null, r.title), h('p', { class: 'muted' }, r.subtitle),
    h('h2', null, 'Executive Summary'), r.summary.map((p) => h('p', null, p)),
    h('h2', null, 'Key Performance Indicators'), tbl(r.kpi_head, r.kpis),
    h('h2', null, 'Portfolio Highlights'), h('h3', null, 'Overall Performance'), h('ul', null, r.highlights.map((x) => h('li', null, x))),
    h('h3', null, 'Top 5 Fastest Growing Courses'), tbl(['Rank', 'Course', 'New Enrolments'], r.top_growth),
    h('h3', null, 'Top 5 Highest Completion Rates'), tbl(['Rank', 'Course', 'Completion Rate'], r.top_completion),
    r.new_courses.length ? [h('h2', null, 'New Course Launch'), tbl(['Course', 'Enrolments', 'Started', 'Completed'], r.new_courses), r.new_text ? h('p', null, r.new_text) : null] : null,
    r.specs.map((s) => [h('h2', null, s.title || s.name), s.rows.some((x) => x[1]) ? tbl(['Metric', 'Previous', 'Current', 'Change'], s.rows) : tbl(['Metric', 'Current'], s.rows.map((x) => [x[0], x[2]])), h('p', null, s.text)]));
}
