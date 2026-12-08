import { h, clear, icon, fmt, ago, badge, btn, card, kpi, empty, table, segmented, toast, confirmDialog, download, spinner } from '../ui.js';
import { api, qs } from '../api.js';
import { lineChart, barChart, donut } from '../charts.js';

// Virtual Cyber Range Monitoring: free-simulation sign-ups on csa.mq.edu.au (pushed by webhook, pulled by API, or imported from CSV).
// Themed teal: everything inside `.mod.vr` uses the teal brand variables (see app.css).
const TEAL = '#0F766E';
const state = { range: '3m', gran: 'week', role: '', from: '', to: '', users: { q: '', role: '', source: '', status: '', sort: 'registered_at', dir: 'desc', offset: 0 } };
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

export async function vcrPage(ctx) {
  const [section = 'overview'] = ctx.hash.replace(/^#\/vcr\/?/, '').split('/');
  const edit = ctx.can('vcr', 'edit');
  const link = (key, label, ic) => h('a', { href: `#/vcr${key === 'overview' ? '' : '/' + key}`, class: key === section || (key === 'overview' && !section) ? 'active' : '' }, icon(ic, 18), label);
  const side = h('aside', { class: 'side' }, h('h4', null, 'Virtual Cyber Range'),
    link('overview', 'Free simulation', 'chart'), link('users', 'Users', 'users'),
    edit ? [h('div', { class: 'sep' }), link('import', 'Import CSV', 'upload'), link('connection', 'CSA connection', 'link')] : null,
    h('div', { class: 'side-foot' }, 'Data from csa.mq.edu.au'));
  let body;
  if (section === 'users') body = await usersView(ctx);
  else if (section === 'import' && edit) body = importView();
  else if (section === 'connection' && edit) body = await connectionView();
  else body = await overviewView(ctx);
  return ctx.shell('vcr', null, h('div', { class: 'mod vr' }, side, h('div', { class: 'content' }, body)), { bare: true });
}

// ================================================================== Free simulation dashboard
async function overviewView(ctx) {
  const d = await api.get('/api/vcr/stats');
  const edit = ctx.can('vcr', 'edit');
  const C = Object.fromEntries(d.columns.map((c, i) => [c, i]));
  const all = d.rows.map((r) => ({ t: new Date(r[C.registered_at]), role: r[C.role], source: r[C.source], country: r[C.country], et: r[C.email_type],
    opt: r[C.opt_in], started: r[C.started], completed: r[C.completed], badge: r[C.badge] }));
  const fresh = [d.last_webhook ? `last pushed ${ago(d.last_webhook)}` : null, d.last_pull ? `last pulled ${ago(d.last_pull)}` : null].filter(Boolean).join(' · ');
  const head = h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Virtual Cyber Range – free simulation'),
    h('p', null, `${fmt.n(all.length)} people signed up for the free Macronis simulation on csa.mq.edu.au${fresh ? ' · ' + fresh : ''}`)),
    h('div', { class: 'row' }, h('a', { class: 'btn', href: '#/vcr/users' }, icon('users', 16), 'Users'), edit ? h('a', { class: 'btn btn-primary', href: '#/vcr/connection' }, icon('link', 16), 'CSA connection') : null));
  if (!all.length) {
    return h('div', null, head, card(null, empty('No sign-ups yet', 'Sign-ups appear here as soon as csa.mq.edu.au sends them (webhook or API). Until the API is ready, you can import a CSV export from the CSA back end.',
      edit ? h('div', { class: 'row', style: { justifyContent: 'center' } }, h('a', { class: 'btn', href: '#/vcr/connection' }, 'Set up the connection'), h('a', { class: 'btn btn-primary', href: '#/vcr/import' }, icon('upload', 16), 'Import CSV')) : null)));
  }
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
    // this week / last week, this month / last month (calendar)
    const wk0 = bucketStart(now, 'week'), lastWk0 = new Date(wk0.getTime() - 7 * DAY), mo0 = bucketStart(now, 'month'), lastMo0 = new Date(mo0.getFullYear(), mo0.getMonth() - 1, 1);
    const cnt = (a, b) => pool.filter((u) => u.t >= a && u.t < b).length;
    const thisWk = cnt(wk0, to), lastWkSame = cnt(lastWk0, new Date(lastWk0.getTime() + (now - wk0))), thisMo = cnt(mo0, to);
    const lastMoSame = cnt(lastMo0, new Date(Math.min(mo0, lastMo0.getTime() + (now - mo0))));
    const done = inR.filter((u) => u.completed).length, opt = inR.filter((u) => u.opt === 1).length, optKnown = inR.filter((u) => u.opt != null).length;
    const kpis = h('div', { class: 'g4' },
      kpi('Sign-ups in period', fmt.n(inR.length), h('span', null, deltaBadge(pctChange(inR.length, prev.length)), ' vs the previous period'), 'blue'),
      kpi('This week', fmt.n(thisWk), h('span', null, deltaBadge(pctChange(thisWk, lastWkSame)), ' vs same days last week'), 'navy'),
      kpi('This month', fmt.n(thisMo), h('span', null, deltaBadge(pctChange(thisMo, lastMoSame)), ' vs same days last month'), 'orange'),
      kpi('Completed the simulation', fmt.n(done), `${fmt.pct(inR.length ? (100 * done) / inR.length : null)} of sign-ups${optKnown ? ` · ${fmt.pct((100 * opt) / optKnown, 0)} want updates` : ''}`, 'grey'));

    // ---- growth buckets
    const keys = [];
    for (let b = bucketStart(from, state.gran); b < to; b = nextBucket(b, state.gran)) keys.push(dkey(b));
    const idx = new Map(keys.map((k, i) => [k, i]));
    const newC = keys.map(() => 0), doneC = keys.map(() => 0);
    for (const u of inR) { const i = idx.get(dkey(bucketStart(u.t, state.gran))); if (i != null) { newC[i] += 1; if (u.completed) doneC[i] += 1; } }
    const before = pool.filter((u) => u.t < from).length;
    let run = before; const cum = newC.map((v) => (run += v));
    const G = { day: 'day', week: 'week', month: 'month' }[state.gran];
    const growth = card(`New sign-ups per ${G}`, barChart({ labels: keys, height: 240, yFormat: fmt.n, xFormat: (k) => bucketTick(k, state.gran), titleFormat: (k) => bucketLabel(k, state.gran),
      series: [{ name: 'New sign-ups', data: newC, color: TEAL, format: fmt.n }, { name: 'Completed the simulation', data: doneC, color: '#f2a600', format: fmt.n }] }));
    const running = card('Total sign-ups over time', lineChart({ labels: keys, height: 240, yMin: 0, yFormat: fmt.n, xFormat: (k) => bucketTick(k, state.gran),
      series: [{ name: 'Total sign-ups', data: cum, color: TEAL, format: fmt.n }], legend: false }));
    const curKey = dkey(bucketStart(now, state.gran));
    const rows = keys.map((k, i) => ({ k, n: newC[i], c: doneC[i], cum: cum[i], ch: i > 0 && k !== curKey ? pctChange(newC[i], newC[i - 1]) : null, partial: k === curKey })).reverse();
    const growthTable = card(`Growth by ${G}`, table({ rows, dense: true, sort: { key: 'k', dir: 'desc' }, columns: [
      { key: 'k', label: fmt.words(G), render: (r) => h('span', null, bucketLabel(r.k, state.gran), r.partial ? h('span', { class: 'muted small' }, ' (so far)') : null) }, { key: 'n', label: 'New sign-ups', align: 'right', render: (r) => h('b', null, fmt.n(r.n)) },
      { key: 'ch', label: `Change vs previous ${G}`, align: 'right', render: (r) => (r.ch == null ? '–' : h('span', { class: r.ch > 0 ? 'up' : r.ch < 0 ? 'dn' : 'flat' }, fmt.change(r.ch))) },
      { key: 'c', label: 'Completed', align: 'right', render: (r) => fmt.n(r.c) }, { key: 'cum', label: 'Total so far', align: 'right', render: (r) => fmt.n(r.cum) }] }), null, 'flush');

    // ---- audience
    const countBy = (f, label) => { const m = new Map(); for (const u of inR) { const k = f(u); m.set(k, (m.get(k) || 0) + 1); } return [...m].map(([k, v]) => ({ key: k, label: label(k), value: v })); };
    const pickTo = (key) => (it) => { Object.assign(state.users, { q: '', role: '', source: '', status: '', offset: 0 }, { [key]: it.key }); location.hash = '#/vcr/users'; };
    const roleD = donut({ items: countBy((u) => u.role, (k) => d.roles[k] || 'Not given'), center: 'sign-ups', onPick: pickTo('role') });
    const srcD = donut({ items: countBy((u) => u.source, (k) => k), center: 'sign-ups', onPick: pickTo('source') });
    const etD = donut({ items: countBy((u) => u.et, (k) => d.email_types[k] || k), center: 'sign-ups' });
    const hasCountry = inR.some((u) => u.country);
    const ctD = hasCountry ? donut({ items: countBy((u) => u.country || 'Unknown', (k) => k), center: 'sign-ups' }) : h('p', { class: 'muted small' }, 'Country is not sent by csa.mq.edu.au yet. See CSA connection for the fields to ask for.');
    const audience = h('div', { class: 'g2' },
      card('Who they are ("I am a…")', roleD), card('Where they come from', h('div', null, srcD, h('p', { class: 'muted small', style: { margin: '10px 0 0' } }, 'UTM source of the sign-up link, else the referring website. "Direct / unknown" = typed in or no tracking.'))),
      card('Email type', h('div', null, etD, h('p', { class: 'muted small', style: { margin: '10px 0 0' } }, 'From the email domain: university/school, government, personal (Gmail, Outlook…), or company.'))),
      card('Country', ctD));

    // ---- funnel
    const started = inR.filter((u) => u.started || u.completed).length, badge_ = inR.filter((u) => u.badge).length;
    const steps = [['Signed up', inR.length], ['Started the simulation', started], ['Secured all six facilities', done], ['Badge emailed', badge_]];
    const funnel = card('Simulation funnel', h('div', { class: 'funnel' }, steps.map(([l, v]) => h('div', { class: 'fn-row' }, h('span', { class: 'fn-l' }, l),
      h('div', { class: 'fn-t' }, h('div', { class: 'fn-f', style: { width: `${inR.length ? Math.max(1, (100 * v) / inR.length) : 0}%` } })), h('b', null, fmt.n(v)), h('span', { class: 'muted small fn-p' }, inR.length ? fmt.pct((100 * v) / inR.length, 0) : '–')))),
      h('p', { class: 'muted small', style: { margin: '10px 0 0' } }, 'Progress steps fill in once csa.mq.edu.au sends simulation progress (see CSA connection).'));
    clear(host).append(kpis, h('div', { class: 'g2' }, growth, running), audience, funnel, growthTable);
  };
  const drawFilters = () => {
    const fromIn = h('input', { type: 'date', value: state.from, onchange: () => { state.from = fromIn.value; draw(); } });
    const toIn = h('input', { type: 'date', value: state.to, onchange: () => { state.to = toIn.value; draw(); } });
    clear(filters).append(
      segmented([['30d', '30 days'], ['3m', '3 months'], ['6m', '6 months'], ['12m', '12 months'], ['all', 'All time'], ['custom', 'Custom']], state.range, (v) => { state.range = v; drawFilters(); draw(); }),
      ...(state.range === 'custom' ? [h('span', { class: 'row small' }, 'From ', fromIn, ' to ', toIn)] : []),
      segmented([['day', 'Daily'], ['week', 'Weekly'], ['month', 'Monthly']], state.gran, (v) => { state.gran = v; drawFilters(); draw(); }),
      h('select', { onchange: (e) => { state.role = e.target.value; draw(); } }, h('option', { value: '' }, 'All roles'),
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
  const sources = [...new Set(stats.rows.map((r) => r[2]))].sort();
  const host = h('div');
  const params = () => ({ q: U.q, role: U.role, source: U.source, status: U.status, sort: U.sort, dir: U.dir });
  const load = async () => {
    clear(host).append(spinner());
    const r = await api.get('/api/vcr/users' + qs({ ...params(), limit: 50, offset: U.offset }));
    const th = (key, label) => h('th', { class: `sortable ${U.sort === key ? 'sorted' : ''}`, onclick: () => { U.dir = U.sort === key && U.dir === 'desc' ? 'asc' : 'desc'; U.sort = key; U.offset = 0; load(); } }, label, U.sort === key ? (U.dir === 'asc' ? ' ▲' : ' ▼') : '');
    const prog = (u) => (u.sim_completed_at ? badge('Completed', 'green') : u.facilities_secured != null ? `${u.facilities_secured}/${u.facilities_total || 6} facilities` : u.sim_started_at ? 'Started' : h('span', { class: 'muted' }, '–'));
    clear(host).append(
      r.rows.length ? h('div', { class: 'table-wrap' }, h('table', { class: 'tbl dense' },
        h('thead', null, h('tr', null, th('name', 'Name'), th('email', 'Email'), th('role', 'Role'), th('source', 'Source'), th('country', 'Country'), th('registered_at', 'Signed up'), h('th', null, 'Simulation'), h('th', null, 'Updates'), edit ? h('th', null, '') : null)),
        h('tbody', null, r.rows.map((u) => h('tr', null,
          h('td', null, h('b', null, [u.first_name, u.last_name].filter(Boolean).join(' ') || '–')), h('td', null, u.email),
          h('td', null, stats.roles[u.role] || h('span', { class: 'muted' }, 'Not given')),
          h('td', null, u.source, u.campaign ? h('div', { class: 'muted small' }, u.campaign) : null), h('td', null, u.country || '–'),
          h('td', null, new Date(u.registered_at).toLocaleString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' })),
          h('td', null, prog(u)), h('td', null, u.marketing_opt_in === 1 ? badge('Yes', 'teal') : u.marketing_opt_in === 0 ? 'No' : '–'),
          edit ? h('td', null, h('button', { class: 'icon-btn danger', title: 'Remove from this app', onclick: () => confirmDialog('Remove person', `Remove ${u.email} from this app? Use this for privacy requests or test sign-ups. If csa.mq.edu.au still has this person, a full re-sync adds them again.`, async () => { await api.del(`/api/vcr/users/${u.id}`); toast('Removed'); load(); }, 'Remove') }, icon('trash', 15))) : null))))) : h('div', { class: 'empty small' }, 'No one matches these filters.'),
      h('div', { class: 'pager' }, h('span', { class: 'muted small' }, r.total ? `${fmt.n(r.offset + 1)}–${fmt.n(Math.min(r.offset + r.rows.length, r.total))} of ${fmt.n(r.total)}` : '0 people'),
        h('div', { class: 'row' }, btn('Previous', () => { U.offset = Math.max(0, U.offset - 50); load(); }, 'secondary'), btn('Next', () => { U.offset += 50; load(); }, 'secondary'))));
    host.querySelectorAll('.pager button')[0].disabled = r.offset === 0; host.querySelectorAll('.pager button')[1].disabled = r.offset + r.rows.length >= r.total;
  };
  let timer;
  const search = h('input', { type: 'search', class: 'search-in', placeholder: 'Search name or email…', value: U.q, oninput: () => { clearTimeout(timer); timer = setTimeout(() => { U.q = search.value; U.offset = 0; load(); }, 250); } });
  const sel = (key, first, opts) => h('select', { onchange: (e) => { U[key] = e.target.value; U.offset = 0; load(); } }, h('option', { value: '' }, first), opts.map(([v, l]) => h('option', { value: v, selected: U[key] === v }, l)));
  load();
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Users'), h('p', null, 'Everyone who signed up for the free simulation. Newest first.')),
    canDl ? btn('Export CSV', async () => download(`vcr_free_simulation_users_${new Date().toISOString().slice(0, 10)}.csv`, await api.blob('/api/vcr/users/export.csv' + qs(params()))), 'secondary', 'download') : null),
  card(null, h('div', null, h('div', { class: 'list-tools' }, search, h('div', { class: 'row wrap' },
    sel('role', 'All roles', [...Object.entries(stats.roles), ['unknown', 'Not given']]), sel('source', 'All sources', sources.map((s) => [s, s])),
    sel('status', 'Any progress', [['completed', 'Completed the simulation'], ['not_completed', 'Not completed']]))), host), null, 'flush'));
}

// ================================================================== Import CSV (until the API is live)
function importView() {
  const out = h('div');
  let file = null;
  const input = h('input', { type: 'file', accept: '.csv,.xlsx', hidden: true, onchange: () => { if (input.files[0]) pick(input.files[0]); } });
  const label = h('div', { class: 'small' });
  const zone = h('div', { class: 'drop', onclick: () => input.click() }, icon('upload', 26), h('h3', null, 'CSV or Excel export from csa.mq.edu.au'),
    h('p', { class: 'small' }, 'One row per person. Columns: first_name, last_name, email, role, registered_at (required: email). Optional: id, marketing_opt_in, utm_source, utm_medium, utm_campaign, referrer, country, simulation_started_at, simulation_completed_at, facilities_secured, badge_sent_at.'), label, input);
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
        table({ rows: r.sample, dense: true, columns: [{ key: 'first_name', label: 'First name' }, { key: 'last_name', label: 'Last name' }, { key: 'email', label: 'Email' }, { key: 'role', label: 'Role' }, { key: 'registered_at', label: 'Signed up', render: (x) => (x.registered_at || '').slice(0, 16).replace('T', ' ') }] }),
        h('div', { class: 'row' }, btn(`Import ${fmt.n(r.usable)} people`, async (e) => { e.currentTarget.disabled = true; try { const x = await send(false); toast(`Imported: ${x.created} new, ${x.updated} updated`); location.hash = '#/vcr'; } catch (er) { toast(er.message, 'err'); e.currentTarget.disabled = false; } }, 'primary', 'check')))));
    } catch (e) { clear(out).append(h('div', { class: 'err-box' }, e.message)); }
  }
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Import CSV'), h('p', null, 'For the period before the CSA API is connected, or to back-fill older sign-ups. Re-importing is safe: people are matched by email.'))), zone, out);
}

// ================================================================== CSA connection
async function connectionView() {
  const c = await api.get('/api/vcr/integration');
  const st = (ok, yes, no) => (ok ? badge(yes, 'teal') : badge(no, 'grey'));
  const copy = (text) => h('button', { class: 'btn btn-sm', type: 'button', onclick: async () => { try { await navigator.clipboard.writeText(text); toast('Copied'); } catch { toast('Copy failed', 'err'); } } }, icon('file', 14), 'Copy');
  const sync = (full) => btn(full ? 'Full re-sync' : 'Sync now', async (e) => {
    e.currentTarget.disabled = true;
    try { const r = await api.post('/api/vcr/sync', { full }); toast(`Synced: ${r.received} received, ${r.created} new, ${r.updated} updated`); refresh(); } catch (er) { toast(er.message, 'err'); e.currentTarget.disabled = false; }
  }, full ? 'secondary' : 'primary', 'refresh');
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'CSA connection'), h('p', null, 'How csa.mq.edu.au sends free-simulation sign-ups to this app. Full field list: docs/CSA_INTEGRATION.md in the repository.'))),
    h('div', { class: 'g2' },
      card('1 · Real-time push (webhook)', h('div', { class: 'stack' },
        h('p', { style: { margin: 0 } }, st(c.webhook_configured, 'Ready', 'Not configured'), ' ', c.last_webhook ? `Last received ${ago(c.last_webhook)}` : 'Nothing received yet'),
        h('p', { class: 'muted small', style: { margin: 0 } }, 'Give the CSA web team this URL. They POST every sign-up and progress event to it, signed with the shared secret CSA_WEBHOOK_SECRET.'),
        h('div', { class: 'row' }, h('code', { class: 'codebox' }, c.webhook_url), copy(c.webhook_url)))),
      card('2 · Scheduled pull (API)', h('div', { class: 'stack' },
        h('p', { style: { margin: 0 } }, st(c.pull_configured, `Every ${c.pull_minutes} min`, 'Not configured'), ' ', c.last_pull ? `Last pull ${ago(c.last_pull)}` : 'Never pulled'),
        h('p', { class: 'muted small', style: { margin: 0 } }, c.pull_configured ? h('span', null, 'Pulling from ', h('code', null, c.pull_url), c.cursor ? ` · changes since ${new Date(c.cursor).toLocaleString('en-AU')}` : '') : 'Set CSA_API_URL and CSA_API_TOKEN in Railway → Variables once the CSA API exists.'),
        c.pull_configured ? h('div', { class: 'row' }, sync(false), sync(true)) : null))),
    card('Status', h('p', { style: { margin: 0 } }, `${fmt.n(c.users)} people stored.`)),
    card('Recent activity', table({ rows: c.log, dense: true, emptyText: 'No sync activity yet.', columns: [
      { key: 'finished_at', label: 'When', render: (r) => ago(r.finished_at) }, { key: 'kind', label: 'Via', render: (r) => ({ webhook: 'Webhook', pull: 'API pull', csv: 'CSV import' }[r.kind] || r.kind) },
      { key: 'status', label: 'Result', render: (r) => badge(r.status === 'ok' ? 'OK' : r.status === 'partial' ? 'Partly' : 'Failed', r.status === 'ok' ? 'teal' : r.status === 'partial' ? 'orange' : 'red') },
      { key: 'received', label: 'Received', align: 'right' }, { key: 'created', label: 'New', align: 'right' }, { key: 'updated', label: 'Updated', align: 'right' },
      { key: 'error', label: 'Details', render: (r) => r.error || '' }] }), null, 'flush'));
}

export { TEAL };
