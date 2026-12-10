import { h, clear, icon, fmt, ago, badge, btn, card, kpi, empty, table, segmented, toast, confirmDialog, download, spinner } from '../ui.js';
import { api, qs } from '../api.js';
import { lineChart, barChart, donut, CATEGORICAL } from '../charts.js';

// Virtual Cyber Range Monitoring: the free Foundation (Macronis) simulation and "Register Interest" on csa.mq.edu.au.
// Data arrives from the CSA Tracking API (scheduled pull), an optional webhook, or a CSV import.
// Themed teal: everything inside `.mod.vr` uses the teal brand variables (see app.css).
const TEAL = '#0F766E';
const state = {
  range: '3m', gran: 'week', role: '', from: '', to: '',
  users: { q: '', role: '', source: '', status: '', course: '', institution: '', sort: 'registered_at', dir: 'desc', offset: 0 },
  interest: { course: '', q: '' },
};
const refresh = () => window.dispatchEvent(new HashChangeEvent('hashchange'));
const DAY = 864e5;
const dkey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
function bucketStart(d, gran) {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  if (gran === 'week') x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); // Monday
  if (gran === 'month') x.setDate(1);
  return x;
}
function nextBucket(d, gran) { const x = new Date(d); if (gran === 'day') x.setDate(x.getDate() + 1); else if (gran === 'week') x.setDate(x.getDate() + 7); else x.setMonth(x.getMonth() + 1); return x; }
const bucketLabel = (k, gran) => (gran === 'month' ? new Date(k + 'T00:00:00').toLocaleDateString('en-AU', { month: 'short', year: 'numeric' })
  : gran === 'week' ? `Week of ${fmt.date(k)}` : fmt.date(k));
const bucketTick = (k, gran) => (gran === 'month' ? new Date(k + 'T00:00:00').toLocaleDateString('en-AU', { month: 'short', year: '2-digit' }) : fmt.short(k));
const pctChange = (a, b) => (b ? ((a - b) / b) * 100 : null);
const deltaBadge = (v, unit = '%') => (v == null ? h('span', { class: 'flat' }, 'no earlier data') : h('span', { class: v > 0 ? 'up' : v < 0 ? 'dn' : 'flat' }, `${v > 0 ? '▲ +' : v < 0 ? '▼ ' : ''}${unit === '%' ? `${v.toFixed(1)}%` : fmt.n(v)}`));
const when = (iso) => (iso ? new Date(iso).toLocaleString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' }) : '–');
const note = (text) => h('p', { class: 'muted small', style: { margin: '10px 0 0' } }, text);
// Audience as people read it: the standard choices get their label, anything else is shown as CSA sent it
const audLabel = (x, roles) => (x.role && x.role !== 'other' ? roles[x.role] : x.audience || roles[x.role] || null);
const fullName = (u) => [u.first_name, u.last_name].filter(Boolean).join(' ') || '–';

export async function vcrPage(ctx) {
  const [section = 'overview'] = ctx.hash.replace(/^#\/vcr\/?/, '').split('/');
  const edit = ctx.can('vcr', 'edit');
  const link = (key, label, ic) => h('a', { href: `#/vcr${key === 'overview' ? '' : '/' + key}`, class: key === section || (key === 'overview' && !section) ? 'active' : '' }, icon(ic, 18), label);
  const side = h('aside', { class: 'side' }, h('h4', null, 'Virtual Cyber Range'),
    link('overview', 'Free simulation', 'chart'), link('users', 'Users', 'users'), link('interest', 'Register interest', 'flag'),
    edit ? [h('div', { class: 'sep' }), link('import', 'Import CSV', 'upload'), link('connection', 'CSA connection', 'link')] : null,
    h('div', { class: 'side-foot' }, 'Data from csa.mq.edu.au'));
  let body;
  if (section === 'users') body = await usersView(ctx);
  else if (section === 'interest') body = await interestView(ctx);
  else if (section === 'import' && edit) body = importView();
  else if (section === 'connection' && edit) body = await connectionView();
  else body = await overviewView(ctx);
  return ctx.shell('vcr', null, h('div', { class: 'mod vr' }, side, h('div', { class: 'content' }, body)), { bare: true });
}

const goUsers = (filters) => { Object.assign(state.users, { q: '', role: '', source: '', status: '', course: '', institution: '', offset: 0 }, filters); location.hash = '#/vcr/users'; };

// ================================================================== Free simulation dashboard
async function overviewView(ctx) {
  const d = await api.get('/api/vcr/stats');
  const edit = ctx.can('vcr', 'edit');
  const C = Object.fromEntries(d.columns.map((c, i) => [c, i]));
  const all = d.rows.map((r) => ({ t: new Date(r[C.registered_at]), role: r[C.role], source: r[C.source], country: r[C.country], et: r[C.email_type],
    opt: r[C.opt_in], started: r[C.started], completed: r[C.completed], badge: r[C.badge], saved: r[C.saved], inst: r[C.institution],
    level: r[C.study_level], sector: r[C.industry_sector], org: r[C.organisation], courses: r[C.courses] || [] }));
  const courseName = (id) => d.courses[id] || id;
  const fresh = [d.last_pull ? `last synced ${ago(d.last_pull)}` : null, d.last_webhook ? `last pushed ${ago(d.last_webhook)}` : null].filter(Boolean).join(' · ');
  const head = h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Virtual Cyber Range – free simulation'),
    h('p', null, `${fmt.n(all.length)} people signed up for the free Foundation simulation on csa.mq.edu.au${fresh ? ' · ' + fresh : ''}`)),
    h('div', { class: 'row' }, h('a', { class: 'btn', href: '#/vcr/users' }, icon('users', 16), 'Users'), h('a', { class: 'btn', href: '#/vcr/interest' }, icon('flag', 16), 'Register interest'),
      edit ? h('a', { class: 'btn btn-primary', href: '#/vcr/connection' }, icon('link', 16), 'CSA connection') : null));
  if (!all.length) {
    return h('div', null, head, card(null, empty('No sign-ups yet', 'Sign-ups appear here after the first sync with the csa.mq.edu.au Tracking API (set CSA_API_URL and CSA_API_TOKEN in Railway). You can also import a CSV export from the CSA back end.',
      edit ? h('div', { class: 'row', style: { justifyContent: 'center' } }, h('a', { class: 'btn', href: '#/vcr/connection' }, 'CSA connection'), h('a', { class: 'btn btn-primary', href: '#/vcr/import' }, icon('upload', 16), 'Import CSV')) : null)));
  }
  // What csa.mq.edu.au actually sends decides which panels make sense
  const has = { completion: all.some((u) => u.completed || u.started || u.badge), source: all.some((u) => u.source && u.source !== 'Direct / unknown'),
    country: all.some((u) => u.country), saved: all.some((u) => u.saved), courses: all.some((u) => u.courses.length),
    inst: all.some((u) => u.inst), level: all.some((u) => u.level), sector: all.some((u) => u.sector), org: all.some((u) => u.org) };
  const host = h('div', { class: 'stack' });
  const filters = h('div', { class: 'filters' });
  const draw = () => {
    // ---- period
    const now = new Date(), today0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    let from, to = new Date(today0.getTime() + DAY);
    const back = { '30d': 30, '3m': 91, '6m': 182, '12m': 365 }[state.range];
    if (back) from = new Date(today0.getTime() - (back - 1) * DAY);
    else if (state.range === 'custom') { from = state.from ? new Date(state.from + 'T00:00:00') : null; to = state.to ? new Date(new Date(state.to + 'T00:00:00').getTime() + DAY) : to; }
    const first = all[0].t;
    if (!from || from < first) from = new Date(first.getFullYear(), first.getMonth(), first.getDate());
    const pool = all.filter((u) => !state.role || u.role === state.role);
    const inR = pool.filter((u) => u.t >= from && u.t < to);
    const span = to - from, prev = pool.filter((u) => u.t >= new Date(from - span) && u.t < from);
    const wk0 = bucketStart(now, 'week'), lastWk0 = new Date(wk0.getTime() - 7 * DAY), mo0 = bucketStart(now, 'month'), lastMo0 = new Date(mo0.getFullYear(), mo0.getMonth() - 1, 1);
    const cnt = (a, b) => pool.filter((u) => u.t >= a && u.t < b).length;
    const thisWk = cnt(wk0, to), lastWkSame = cnt(lastWk0, new Date(lastWk0.getTime() + (now - wk0))), thisMo = cnt(mo0, to);
    const lastMoSame = cnt(lastMo0, new Date(Math.min(mo0, lastMo0.getTime() + (now - mo0))));
    const done = inR.filter((u) => u.completed).length, saved = inR.filter((u) => u.saved).length;
    const opt = inR.filter((u) => u.opt === 1).length, optKnown = inR.filter((u) => u.opt != null).length;
    const optText = optKnown ? ` · ${fmt.pct((100 * opt) / optKnown, 0)} agreed to marketing` : '';
    const kpis = h('div', { class: 'g4' },
      kpi('Sign-ups in period', fmt.n(inR.length), h('span', null, deltaBadge(pctChange(inR.length, prev.length)), ' vs the previous period'), 'blue'),
      kpi('This week', fmt.n(thisWk), h('span', null, deltaBadge(pctChange(thisWk, lastWkSame)), ' vs same days last week'), 'navy'),
      kpi('This month', fmt.n(thisMo), h('span', null, deltaBadge(pctChange(thisMo, lastMoSame)), ' vs same days last month'), 'orange'),
      has.completion
        ? kpi('Completed the simulation', fmt.n(done), `${fmt.pct(inR.length ? (100 * done) / inR.length : null)} of sign-ups${optText}`, 'grey')
        : kpi('Saved their progress', fmt.n(saved), `${fmt.pct(inR.length ? (100 * saved) / inR.length : null)} of sign-ups${optText}`, 'grey'));

    // ---- growth buckets
    const keys = [];
    for (let b = bucketStart(from, state.gran); b < to; b = nextBucket(b, state.gran)) keys.push(dkey(b));
    const idx = new Map(keys.map((k, i) => [k, i]));
    const second = has.completion ? ['Completed the simulation', (u) => u.completed] : ['Saved progress', (u) => u.saved];
    const newC = keys.map(() => 0), doneC = keys.map(() => 0);
    for (const u of inR) { const i = idx.get(dkey(bucketStart(u.t, state.gran))); if (i != null) { newC[i] += 1; if (second[1](u)) doneC[i] += 1; } }
    const before = pool.filter((u) => u.t < from).length;
    let run = before; const cum = newC.map((v) => (run += v));
    const G = state.gran;
    const growth = card(`New sign-ups per ${G}`, barChart({ labels: keys, height: 240, yFormat: fmt.n, xFormat: (k) => bucketTick(k, state.gran), titleFormat: (k) => bucketLabel(k, state.gran),
      series: [{ name: 'New sign-ups', data: newC, color: TEAL, format: fmt.n }, { name: second[0], data: doneC, color: '#f2a600', format: fmt.n }] }));
    const running = card('Total sign-ups over time', lineChart({ labels: keys, height: 240, yMin: 0, yFormat: fmt.n, xFormat: (k) => bucketTick(k, state.gran),
      series: [{ name: 'Total sign-ups', data: cum, color: TEAL, format: fmt.n }], legend: false }));
    const curKey = dkey(bucketStart(now, state.gran));
    const rows = keys.map((k, i) => ({ k, n: newC[i], c: doneC[i], cum: cum[i], ch: i > 0 && k !== curKey ? pctChange(newC[i], newC[i - 1]) : null, partial: k === curKey })).reverse();
    const growthTable = card(`Growth by ${G}`, table({ rows, dense: true, sort: { key: 'k', dir: 'desc' }, columns: [
      { key: 'k', label: fmt.words(G), render: (r) => h('span', null, bucketLabel(r.k, state.gran), r.partial ? h('span', { class: 'muted small' }, ' (so far)') : null) }, { key: 'n', label: 'New sign-ups', align: 'right', render: (r) => h('b', null, fmt.n(r.n)) },
      { key: 'ch', label: `Change vs previous ${G}`, align: 'right', render: (r) => (r.ch == null ? '–' : h('span', { class: r.ch > 0 ? 'up' : r.ch < 0 ? 'dn' : 'flat' }, fmt.change(r.ch))) },
      { key: 'c', label: has.completion ? 'Completed' : 'Saved progress', align: 'right', render: (r) => fmt.n(r.c) }, { key: 'cum', label: 'Total so far', align: 'right', render: (r) => fmt.n(r.cum) }] }), null, 'flush');

    // ---- audience
    const countBy = (f, label) => { const m = new Map(); for (const u of inR) { const k = f(u); if (k == null || k === '') continue; m.set(k, (m.get(k) || 0) + 1); } return [...m].map(([k, v]) => ({ key: k, label: label(k), value: v })); };
    const countMany = (f) => { const m = new Map(); for (const u of inR) for (const k of f(u)) m.set(k, (m.get(k) || 0) + 1); return [...m].map(([k, v]) => ({ key: k, label: courseName(k), value: v })); };
    const pie = (title, items, centre, explain, onPick) => card(title, items.length ? h('div', null, donut({ items, center: centre, onPick }), explain ? note(explain) : null) : h('p', { class: 'muted small' }, 'No answers in this period.'));
    const panels = [
      pie('Who they are ("I am a…")', countBy((u) => u.role || 'unknown', (k) => d.roles[k] || 'Not given'), 'sign-ups', null, (it) => goUsers({ role: it.key })),
      has.courses ? pie('Courses they clicked', countMany((u) => u.courses), 'clicks', 'Courses each person clicked on csa.mq.edu.au. One person can click several, so the total can be higher than the number of sign-ups.', (it) => goUsers({ course: it.key })) : null,
      has.inst ? pie('Institution', countBy((u) => u.inst, (k) => k), 'answers', 'Asked of students and educators.', (it) => goUsers({ institution: it.key })) : null,
      has.level ? pie('Study level', countBy((u) => u.level, (k) => k), 'answers', 'Asked of students.') : null,
      has.sector ? pie('Industry sector', countBy((u) => u.sector, (k) => k), 'answers', 'Asked of industry professionals.') : null,
      has.org ? pie('Organisation', countBy((u) => u.org, (k) => k), 'answers') : null,
      pie('Email type', countBy((u) => u.et, (k) => d.email_types[k] || k), 'sign-ups', 'From the email domain: university/school, government, personal (Gmail, Outlook…), or company.'),
      has.source ? pie('Where they come from', countBy((u) => u.source, (k) => k), 'sign-ups', 'UTM source of the sign-up link, else the referring website.', (it) => goUsers({ source: it.key })) : null,
      has.country ? pie('Country', countBy((u) => u.country || 'Unknown', (k) => k), 'sign-ups') : null,
    ].filter(Boolean);
    const missing = [!has.source && 'where people came from (UTM / referrer)', !has.country && 'country', !has.completion && 'simulation progress (started, facilities secured, completed, badge)'].filter(Boolean);
    const missingNote = missing.length ? h('div', { class: 'notice small' }, `Not sent by the csa.mq.edu.au Tracking API yet: ${missing.join(', ')}. These panels appear automatically once CSA adds the fields (see docs/CSA_INTEGRATION.md).`) : null;

    // ---- funnel
    const started = inR.filter((u) => u.started || u.completed).length, badge_ = inR.filter((u) => u.badge).length;
    const steps = [['Signed up', inR.length], ...(has.saved || !has.completion ? [['Saved their progress', saved]] : []),
      ...(has.completion ? [['Started the simulation', started], ['Secured all six facilities', done], ['Badge emailed', badge_]] : [])];
    const funnel = card('Simulation funnel', h('div', { class: 'funnel' }, steps.map(([l, v]) => h('div', { class: 'fn-row' }, h('span', { class: 'fn-l' }, l),
      h('div', { class: 'fn-t' }, h('div', { class: 'fn-f', style: { width: `${inR.length ? Math.max(1, (100 * v) / inR.length) : 0}%` } })), h('b', null, fmt.n(v)), h('span', { class: 'muted small fn-p' }, inR.length ? fmt.pct((100 * v) / inR.length, 0) : '–')))),
      note(has.completion ? 'From the simulation progress sent by csa.mq.edu.au.' : '"Saved their progress" = the visitor saved their simulation progress on csa.mq.edu.au. Completion steps appear once CSA sends them.'));
    clear(host).append(kpis, h('div', { class: 'g2' }, growth, running), h('div', { class: 'g2' }, ...panels), ...(missingNote ? [missingNote] : []), funnel, growthTable);
  };
  const drawFilters = () => {
    const fromIn = h('input', { type: 'date', value: state.from, onchange: () => { state.from = fromIn.value; draw(); } });
    const toIn = h('input', { type: 'date', value: state.to, onchange: () => { state.to = toIn.value; draw(); } });
    clear(filters).append(
      segmented([['30d', '30 days'], ['3m', '3 months'], ['6m', '6 months'], ['12m', '12 months'], ['all', 'All time'], ['custom', 'Custom']], state.range, (v) => { state.range = v; drawFilters(); draw(); }),
      ...(state.range === 'custom' ? [h('span', { class: 'row small' }, 'From ', fromIn, ' to ', toIn)] : []),
      segmented([['day', 'Daily'], ['week', 'Weekly'], ['month', 'Monthly']], state.gran, (v) => { state.gran = v; drawFilters(); draw(); }),
      h('select', { onchange: (e) => { state.role = e.target.value; draw(); } }, h('option', { value: '' }, 'All audiences'),
        Object.entries(d.roles).map(([k, l]) => h('option', { value: k, selected: state.role === k }, l))));
  };
  drawFilters(); draw();
  return h('div', { class: 'stack' }, head, filters, host);
}

// ================================================================== Users
async function usersView(ctx) {
  const U = state.users;
  const edit = ctx.can('vcr', 'edit'), canDl = ctx.canDownload('vcr');
  const stats = await api.get('/api/vcr/stats');
  const C = Object.fromEntries(stats.columns.map((c, i) => [c, i]));
  const uniq = (col) => [...new Set(stats.rows.map((r) => r[C[col]]).filter(Boolean))].sort((a, b) => String(a).localeCompare(String(b)));
  const sources = uniq('source'), institutions = uniq('institution');
  const hasCompletion = stats.rows.some((r) => r[C.completed] || r[C.started]);
  const courseIds = Object.keys(stats.courses);
  const host = h('div');
  const params = () => ({ q: U.q, role: U.role, source: U.source, status: U.status, course: U.course, institution: U.institution, sort: U.sort, dir: U.dir });
  const load = async () => {
    clear(host).append(spinner());
    const r = await api.get('/api/vcr/users' + qs({ ...params(), limit: 50, offset: U.offset }));
    const th = (key, label) => h('th', { class: `sortable ${U.sort === key ? 'sorted' : ''}`, onclick: () => { U.dir = U.sort === key && U.dir === 'desc' ? 'asc' : 'desc'; U.sort = key; U.offset = 0; load(); } }, label, U.sort === key ? (U.dir === 'asc' ? ' ▲' : ' ▼') : '');
    const prog = (u) => (u.sim_completed_at ? badge('Completed', 'green') : u.facilities_secured != null ? `${u.facilities_secured}/${u.facilities_total || 6} facilities`
      : u.sim_started_at ? 'Started' : u.saved_at ? h('span', { title: when(u.saved_at) }, badge('Saved progress', 'teal')) : h('span', { class: 'muted' }, '–'));
    const where = (u) => [u.institution || u.organisation, u.study_level || u.industry_sector].filter(Boolean);
    clear(host).append(
      r.rows.length ? h('div', { class: 'table-wrap' }, h('table', { class: 'tbl dense' },
        h('thead', null, h('tr', null, th('name', 'Name'), th('email', 'Email'), th('role', 'Audience'), th('institution', 'Institution / organisation'), h('th', null, 'Courses clicked'),
          th('registered_at', 'Signed up'), th('last_seen_at', 'Last seen'), h('th', null, 'Progress'), h('th', null, 'Marketing'), edit ? h('th', null, '') : null)),
        h('tbody', null, r.rows.map((u) => h('tr', null,
          h('td', null, h('b', null, fullName(u))), h('td', null, u.email),
          h('td', null, audLabel(u, stats.roles) || h('span', { class: 'muted' }, 'Not given')),
          h('td', null, where(u).length ? [h('div', null, where(u)[0]), where(u)[1] ? h('div', { class: 'muted small' }, where(u)[1]) : null] : '–'),
          h('td', { class: 'small' }, u.courses_clicked.length ? u.courses_clicked.map((x) => r.courses[x] || x).join(', ') : '–'),
          h('td', null, when(u.registered_at)), h('td', { class: 'small' }, u.last_seen_at ? ago(u.last_seen_at) : '–'),
          h('td', null, prog(u)), h('td', null, u.marketing_opt_in === 1 ? badge('Yes', 'teal') : u.marketing_opt_in === 0 ? 'No' : '–'),
          edit ? h('td', null, h('button', { class: 'icon-btn danger', title: 'Remove from this app', onclick: () => confirmDialog('Remove person', `Remove ${u.email} from this app? Use this for privacy requests or test sign-ups. If csa.mq.edu.au still has this person, the next sync adds them again.`, async () => { await api.del(`/api/vcr/users/${u.id}`); toast('Removed'); load(); }, 'Remove') }, icon('trash', 15))) : null))))) : h('div', { class: 'empty small' }, 'No one matches these filters.'),
      h('div', { class: 'pager' }, h('span', { class: 'muted small' }, r.total ? `${fmt.n(r.offset + 1)}–${fmt.n(Math.min(r.offset + r.rows.length, r.total))} of ${fmt.n(r.total)}` : '0 people'),
        h('div', { class: 'row' }, btn('Previous', () => { U.offset = Math.max(0, U.offset - 50); load(); }, 'secondary'), btn('Next', () => { U.offset += 50; load(); }, 'secondary'))));
    host.querySelectorAll('.pager button')[0].disabled = r.offset === 0; host.querySelectorAll('.pager button')[1].disabled = r.offset + r.rows.length >= r.total;
  };
  let timer;
  const search = h('input', { type: 'search', class: 'search-in', placeholder: 'Search name, email, institution…', value: U.q, oninput: () => { clearTimeout(timer); timer = setTimeout(() => { U.q = search.value; U.offset = 0; load(); }, 250); } });
  const sel = (key, first, opts) => h('select', { onchange: (e) => { U[key] = e.target.value; U.offset = 0; load(); } }, h('option', { value: '' }, first), opts.map(([v, l]) => h('option', { value: v, selected: U[key] === v }, l)));
  const statusOpts = [['saved', 'Saved progress'], ['not_saved', 'Not saved'], ...(hasCompletion ? [['completed', 'Completed the simulation'], ['not_completed', 'Not completed']] : [])];
  load();
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Users'), h('p', null, 'Everyone who filled in the Foundation simulation form on csa.mq.edu.au. Newest first.')),
    canDl ? btn('Export CSV', async () => download(`vcr_foundation_users_${new Date().toISOString().slice(0, 10)}.csv`, await api.blob('/api/vcr/users/export.csv' + qs(params()))), 'secondary', 'download') : null),
  card(null, h('div', null, h('div', { class: 'list-tools' }, search, h('div', { class: 'row wrap' },
    sel('role', 'All audiences', [...Object.entries(stats.roles), ['unknown', 'Not given']]),
    courseIds.length ? sel('course', 'Any course clicked', courseIds.map((k) => [k, stats.courses[k]])) : null,
    institutions.length ? sel('institution', 'All institutions', institutions.map((s) => [s, s])) : null,
    sources.length > 1 ? sel('source', 'All sources', sources.map((s) => [s, s])) : null,
    sel('status', 'Any progress', statusOpts))), host), null, 'flush'));
}

// ================================================================== Register interest
async function interestView(ctx) {
  const d = await api.get('/api/vcr/interest');
  const edit = ctx.can('vcr', 'edit'), canDl = ctx.canDownload('vcr');
  const I = state.interest;
  const head = h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Register interest'),
    h('p', null, `"Register Interest" on the csa.mq.edu.au course pages${d.last_pull ? ` · last synced ${ago(d.last_pull)}` : ''}`)),
    canDl && d.people.length ? btn('Export CSV', async () => download(`csa_register_interest_${new Date().toISOString().slice(0, 10)}.csv`, await api.blob('/api/vcr/interest/export.csv' + qs({ course: I.course }))), 'secondary', 'download') : null);
  if (!d.courses.length) {
    return h('div', { class: 'stack' }, head, card(null, empty('No register-interest data yet', 'Click counts and the details people leave appear after the first sync with the csa.mq.edu.au Tracking API (/admin/course-interest).')));
  }
  const clicks = d.courses.reduce((s, c) => s + (c.clicks || 0), 0), people = d.people.length;
  const optIn = d.people.filter((p) => p.marketing_opt_in === 1).length;
  const kpis = h('div', { class: 'g4' },
    kpi('Register-interest clicks', fmt.n(clicks), 'Browser sessions that clicked "Register Interest" (all courses)', 'blue'),
    kpi('People who left details', fmt.n(people), `${clicks ? fmt.pct((100 * people) / clicks, 0) : '–'} of clicks`, 'navy'),
    kpi('Agreed to marketing', fmt.n(optIn), people ? `${fmt.pct((100 * optIn) / people, 0)} of people who left details` : '–', 'orange'),
    kpi('Courses', fmt.n(d.courses.length), 'with at least one click or sign-up', 'grey'));

  // per-course table
  const perCourse = card('By course', table({ rows: d.courses, dense: true, sort: { key: 'clicks', dir: 'desc' }, columns: [
    { key: 'name', label: 'Course', render: (c) => h('div', null, h('b', null, c.name), h('div', { class: 'muted small' }, c.course_id)) },
    { key: 'clicks', label: 'Clicks', align: 'right', render: (c) => (c.clicks == null ? '–' : h('b', null, fmt.n(c.clicks))) },
    { key: 'clicks_change', label: 'Change', align: 'right', render: (c) => (c.clicks_change == null ? h('span', { class: 'muted small' }, 'first count') : h('span', { class: c.clicks_change > 0 ? 'up' : c.clicks_change < 0 ? 'dn' : 'flat', title: c.change_since ? `since ${when(c.change_since)}` : '' }, `${c.clicks_change > 0 ? '+' : ''}${fmt.n(c.clicks_change)}`)) },
    { key: 'people', label: 'Left details', align: 'right', render: (c) => fmt.n(c.people) },
    { key: 'conv', label: 'Of clicks', align: 'right', render: (c) => (c.clicks ? fmt.pct((100 * c.people) / c.clicks, 0) : '–') },
    { key: 'opt_in', label: 'Marketing yes', align: 'right', render: (c) => fmt.n(c.opt_in) },
    { key: 'latest_signup', label: 'Latest', render: (c) => (c.latest_signup ? ago(c.latest_signup) : '–') }] }), null, 'flush');

  // click counts over time (one point per sync where the number changed; carried forward per day)
  const ids = d.courses.slice().sort((a, b) => (b.clicks || 0) - (a.clicks || 0)).map((c) => c.course_id).slice(0, CATEGORICAL.length);
  let trend = null;
  if (d.points.length) {
    const first = new Date(d.points[0].taken_at), now = new Date();
    const days = [];
    for (let x = new Date(first.getFullYear(), first.getMonth(), first.getDate()); x <= now; x = new Date(x.getTime() + DAY)) days.push(dkey(x));
    const byCourse = Object.fromEntries(ids.map((id) => [id, d.points.filter((p) => p.course_id === id)]));
    const series = ids.map((id, i) => {
      let j = 0, last = null; const pts = byCourse[id];
      return { name: d.names[id] || id, color: CATEGORICAL[i], format: fmt.n, data: days.map((k) => { while (j < pts.length && dkey(new Date(pts[j].taken_at)) <= k) last = pts[j++].count; return last; }) };
    });
    trend = card('Clicks over time', days.length > 1 ? lineChart({ labels: days, series, height: 240, yMin: 0, yFormat: fmt.n })
      : h('p', { class: 'muted small' }, 'The trend starts building after a few syncs: each sync saves the click counts whenever they change.'),
    null);
  }
  const aud = new Map(); for (const p of d.people) { const k = audLabel(p, d.roles) || 'Not given'; aud.set(k, (aud.get(k) || 0) + 1); }
  const audD = card('Who left details', people ? donut({ items: [...aud].map(([k, v]) => ({ key: k, label: k, value: v })), center: 'people' }) : h('p', { class: 'muted small' }, 'Nobody has left details yet.'));

  // people list
  const listHost = h('div');
  const drawList = () => {
    const q = I.q.toLowerCase();
    const rows = d.people.filter((p) => (!I.course || p.course_id === I.course) && (!q || [p.email, p.first_name, p.last_name, p.institution, p.organisation].some((x) => (x || '').toLowerCase().includes(q))));
    clear(listHost).append(table({ rows, dense: true, emptyText: 'No one matches.', sort: { key: 'created_at', dir: 'desc' }, columns: [
      { key: 'name', label: 'Name', render: (p) => h('b', null, fullName(p)) }, { key: 'email', label: 'Email' },
      { key: 'course_id', label: 'Course', render: (p) => d.names[p.course_id] || p.course_id },
      { key: 'audience', label: 'Audience', render: (p) => audLabel(p, d.roles) || '–' },
      { key: 'institution', label: 'Institution / organisation', render: (p) => [p.institution || p.organisation, p.study_level || p.industry_sector].filter(Boolean).join(' · ') || '–' },
      { key: 'marketing_opt_in', label: 'Marketing', render: (p) => (p.marketing_opt_in === 1 ? badge('Yes', 'teal') : p.marketing_opt_in === 0 ? 'No' : '–') },
      { key: 'created_at', label: 'Registered', render: (p) => when(p.created_at) }] }));
  };
  let timer;
  const search = h('input', { type: 'search', class: 'search-in', placeholder: 'Search name, email, institution…', value: I.q, oninput: () => { clearTimeout(timer); timer = setTimeout(() => { I.q = search.value; drawList(); }, 200); } });
  const courseSel = h('select', { onchange: (e) => { I.course = e.target.value; drawList(); } }, h('option', { value: '' }, 'All courses'),
    d.courses.map((c) => h('option', { value: c.course_id, selected: I.course === c.course_id }, c.name)));
  drawList();
  const list = card('People who left their details', h('div', null, h('div', { class: 'list-tools' }, search, h('div', { class: 'row wrap' }, courseSel)), listHost), null, 'flush');

  // course names (csa.mq.edu.au only sends ids)
  const names = edit ? card('Course names', h('div', { class: 'stack' }, h('p', { class: 'muted small', style: { margin: 0 } }, 'csa.mq.edu.au sends course ids only. Names are guessed from the id; correct them here.'),
    ...d.courses.map((c) => {
      const inp = h('input', { type: 'text', value: c.name, style: { flex: '1' } });
      return h('div', { class: 'row' }, h('code', { style: { minWidth: '160px' } }, c.course_id), inp,
        btn('Save', async () => { try { await api.put('/api/vcr/courses', { course_id: c.course_id, name: inp.value }); toast('Saved'); refresh(); } catch (e) { toast(e.message, 'err'); } }, 'secondary'));
    }))) : null;
  return h('div', { class: 'stack' }, head, kpis, perCourse, h('div', { class: 'g2' }, trend || audD, trend ? audD : h('div')), list, names);
}

// ================================================================== Import CSV
function importView() {
  const out = h('div');
  let file = null;
  const input = h('input', { type: 'file', accept: '.csv,.xlsx', hidden: true, onchange: () => { if (input.files[0]) pick(input.files[0]); } });
  const label = h('div', { class: 'small' });
  const zone = h('div', { class: 'drop', onclick: () => input.click() }, icon('upload', 26), h('h3', null, 'CSV or Excel export from csa.mq.edu.au'),
    h('p', { class: 'small' }, 'One row per person. Required: email. Recognised columns: id, firstName / first_name, lastName, email, audience, institution, studyLevel, industrySector, organisation, marketingConsent, createdAt, savedAt, lastSeenAt, coursesClicked (ids separated by ;), and optionally utm_source, referrer, country, simulation_completed_at, facilities_secured, badge_sent_at.'), label, input);
  zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('over'); }); zone.addEventListener('dragleave', () => zone.classList.remove('over'));
  zone.addEventListener('drop', (e) => { e.preventDefault(); zone.classList.remove('over'); if (e.dataTransfer.files[0]) pick(e.dataTransfer.files[0]); });
  const send = async (dry) => { const fd = new FormData(); fd.append('file', file); fd.append('dry_run', dry ? '1' : '0'); return api.upload('/api/vcr/import', fd); };
  async function pick(f) {
    file = f; clear(label).append(h('b', null, f.name), ` · ${fmt.bytes(f.size)}`);
    clear(out).append(spinner('Checking the file…'));
    try {
      const r = await send(true);
      clear(out).append(card('Preview', h('div', { class: 'stack' },
        h('p', { style: { margin: 0 } }, h('b', null, `${fmt.n(r.usable)} of ${fmt.n(r.rows)} rows usable: `), `${fmt.n(r.new)} new people, ${fmt.n(r.existing)} already here (they are updated; nobody is duplicated).`),
        r.errors.length ? h('div', { class: 'notice' }, h('ul', { class: 'plain' }, r.errors.map((e) => h('li', null, e)))) : null,
        table({ rows: r.sample, dense: true, columns: [{ key: 'first_name', label: 'First name' }, { key: 'last_name', label: 'Last name' }, { key: 'email', label: 'Email' }, { key: 'role', label: 'Audience' }, { key: 'registered_at', label: 'Signed up', render: (x) => (x.registered_at || '').slice(0, 16).replace('T', ' ') }] }),
        h('div', { class: 'row' }, btn(`Import ${fmt.n(r.usable)} people`, async (e) => { e.currentTarget.disabled = true; try { const x = await send(false); toast(`Imported: ${x.created} new, ${x.updated} updated`); location.hash = '#/vcr'; } catch (er) { toast(er.message, 'err'); e.currentTarget.disabled = false; } }, 'primary', 'check')))));
    } catch (e) { clear(out).append(h('div', { class: 'err-box' }, e.message)); }
  }
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Import CSV'), h('p', null, 'To back-fill people or load an export while the API connection is not set up. Re-importing is safe: people are matched by CSA id, then email.'))), zone, out);
}

// ================================================================== CSA connection
async function connectionView() {
  const c = await api.get('/api/vcr/integration');
  const st = (ok, yes, no) => (ok ? badge(yes, 'teal') : badge(no, 'grey'));
  const copy = (text) => h('button', { class: 'btn btn-sm', type: 'button', onclick: async () => { try { await navigator.clipboard.writeText(text); toast('Copied'); } catch { toast('Copy failed', 'err'); } } }, icon('file', 14), 'Copy');
  const sync = btn('Sync now', async (e) => {
    e.currentTarget.disabled = true;
    try { const r = await api.post('/api/vcr/sync', {}); toast(`Synced: ${r.received} visitors (${r.created} new, ${r.updated} updated) · ${r.interest_received} register-interest records`); refresh(); } catch (er) { toast(er.message, 'err'); e.currentTarget.disabled = false; }
  }, 'primary', 'refresh');
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'CSA connection'), h('p', null, 'How this app gets data from csa.mq.edu.au. Details: docs/CSA_INTEGRATION.md in the repository.'))),
    h('div', { class: 'g2' },
      card('1 · Tracking API (main)', h('div', { class: 'stack' },
        h('p', { style: { margin: 0 } }, st(c.pull_configured, `Every ${c.pull_minutes} min`, 'Not configured'), ' ', c.last_pull ? `Last sync ${ago(c.last_pull)}` : 'Never synced'),
        h('p', { class: 'muted small', style: { margin: 0 } }, c.pull_configured
          ? h('span', null, 'Reading ', h('code', null, c.pull_url + '/admin/visitors'), ' and ', h('code', null, c.pull_url + '/admin/course-interest'), '.')
          : h('span', null, 'In Railway → Variables set ', h('code', null, 'CSA_API_URL=https://csa.mq.edu.au/api/v1'), ' and ', h('code', null, 'CSA_API_TOKEN'), ' (a read-only key from the CSA team). Never put the key in code or chat.')),
        c.pull_configured ? h('div', { class: 'row' }, sync) : null)),
      card('2 · Real-time push (optional)', h('div', { class: 'stack' },
        h('p', { style: { margin: 0 } }, st(c.webhook_configured, 'Ready', 'Not configured'), ' ', c.last_webhook ? `Last received ${ago(c.last_webhook)}` : 'Nothing received yet'),
        h('p', { class: 'muted small', style: { margin: 0 } }, 'Only needed if CSA later wants to push sign-ups instantly. They POST to this URL, signed with the shared secret CSA_WEBHOOK_SECRET.'),
        h('div', { class: 'row' }, h('code', { class: 'codebox' }, c.webhook_url), copy(c.webhook_url))))),
    card('Status', h('p', { style: { margin: 0 } }, `${fmt.n(c.users)} simulation users and ${fmt.n(c.interest)} register-interest records stored · ${fmt.n(c.courses.length)} courses known.`)),
    card('Recent activity', table({ rows: c.log, dense: true, emptyText: 'No sync activity yet.', columns: [
      { key: 'finished_at', label: 'When', render: (r) => ago(r.finished_at) }, { key: 'kind', label: 'Via', render: (r) => ({ webhook: 'Webhook', pull: 'API sync', csv: 'CSV import' }[r.kind] || r.kind) },
      { key: 'status', label: 'Result', render: (r) => badge(r.status === 'ok' ? 'OK' : r.status === 'partial' ? 'Partly' : 'Failed', r.status === 'ok' ? 'teal' : r.status === 'partial' ? 'orange' : 'red') },
      { key: 'received', label: 'Received', align: 'right' }, { key: 'created', label: 'New', align: 'right' }, { key: 'updated', label: 'Updated', align: 'right' },
      { key: 'error', label: 'Details', render: (r) => r.error || '' }] }), null, 'flush'));
}

export { TEAL };
