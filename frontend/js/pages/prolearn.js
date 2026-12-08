import { h, clear, icon, fmt, ago, badge, btn, card, kpi, empty, table, tabs, segmented, toast, formModal, confirmDialog, download, spinner } from '../ui.js';
import { api, qs } from '../api.js';
import { lineChart } from '../charts.js';

// ProLearn Monitoring: enrolments and module completion from Moodle exports (participants list + completion report).
// The module is themed purple: everything inside `.mod.pl` uses the purple brand variables (see app.css).
const PURPLE = '#6B2FB3';
const LINES = ['#6B2FB3', '#E0479E', '#2F80ED', '#F2994A', '#27AE60', '#3B1A73', '#B47AEA', '#00A3A3', '#EB5757', '#8D6E63'];
const STATUS = { completed: ['Completed', 'green'], in_progress: ['In progress', 'purple'], not_started: ['Not started', 'grey'], unknown: ['No completion data', 'grey'] };
const ROLE = { student: 'Student', staff: 'Staff / manager', exclude: 'Excluded (test account)' };
const state = { growthShow: 10, tab: 'completed', q: '' };
const refresh = () => window.dispatchEvent(new HashChangeEvent('hashchange'));
const pctOf = (n, d) => (d ? (100 * n) / d : null);
const rbar = (v, color = PURPLE) => h('div', { class: 'rbar' }, h('span', { class: 'v' }, v == null ? '–' : `${Math.round(v)}%`),
  h('div', { class: 't' }, h('div', { class: 'f', style: { width: `${Math.max(0, Math.min(100, v || 0))}%`, background: color } })));
const delta = (v) => (v == null ? h('span', { class: 'flat' }, '–') : h('span', { class: v > 0 ? 'up' : v < 0 ? 'dn' : 'flat' }, v > 0 ? `+${fmt.n(v)}` : fmt.n(v)));

export async function prolearnPage(ctx) {
  const parts = ctx.hash.replace(/^#\/prolearn\/?/, '').split('/');
  const [section = 'overview', arg, arg2] = parts;
  const edit = ctx.can('prolearn', 'edit');
  const ov = await api.get('/api/prolearn/overview');
  const link = (href, label, ic, active, title) => h('a', { href, class: active ? 'active' : '', title: title || label }, icon(ic, 18), h('span', { class: 'side-txt' }, label));
  const side = h('aside', { class: 'side' }, h('h4', null, 'ProLearn Monitoring'),
    link('#/prolearn', 'All courses', 'chart', section === 'overview' || section === ''),
    ov.courses.length ? [h('h4', null, 'Courses'), ov.courses.map((c) => link(`#/prolearn/course/${c.id}`, c.name, 'layers', section === 'course' && arg === String(c.id)))] : null,
    edit ? [h('div', { class: 'sep' }), link('#/prolearn/upload', 'Upload files', 'upload', section === 'upload'), link('#/prolearn/courses', 'Manage courses', 'gear', section === 'courses'),
      link('#/prolearn/people', 'People & roles', 'users', section === 'people')] : null,
    h('div', { class: 'side-foot' }, 'Cyber Skills Academy · ProLearn'));
  let body;
  if (section === 'course' && arg) body = await courseView(ctx, Number(arg), arg2);
  else if (section === 'upload' && edit) body = uploadView(ov, arg);
  else if (section === 'courses' && edit) body = manageView(ov);
  else if (section === 'people' && edit) body = await peopleView();
  else body = overviewView(ctx, ov);
  return ctx.shell('prolearn', null, h('div', { class: 'mod pl' }, side, h('div', { class: 'content' }, body)), { bare: true });
}

// ================================================================== All courses
function overviewView(ctx, ov) {
  const edit = ctx.can('prolearn', 'edit');
  const T = ov.totals;
  const head = h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'ProLearn Monitoring'),
    h('p', null, ov.courses.length ? `${T.courses} course${T.courses === 1 ? '' : 's'} · last upload ${fmt.date(T.last_upload)} · students only (staff and managers are not counted)` : 'Enrolments and completion of the ProLearn practical-extension courses')),
    edit ? h('div', { class: 'row' }, h('a', { class: 'btn', href: '#/prolearn/courses' }, icon('plus', 16), 'New course'), h('a', { class: 'btn btn-primary', href: '#/prolearn/upload' }, icon('upload', 16), 'Upload files')) : null);
  if (!ov.courses.length) {
    return h('div', null, head, card(null, empty('No courses yet', 'Create a course for each ProLearn practical extension, then upload its Moodle participants list and completion report.',
      edit ? h('a', { class: 'btn btn-primary', href: '#/prolearn/courses' }, icon('plus', 16), 'Create the first course') : null)));
  }
  if (!T.courses_with_data) {
    return h('div', null, head, card(null, empty('No uploads yet', 'Upload the participants list and the completion report of a course to start tracking.',
      edit ? h('a', { class: 'btn btn-primary', href: '#/prolearn/upload' }, icon('upload', 16), 'Upload files') : null)));
  }
  const kpis = h('div', { class: 'g4' },
    kpi('Enrolled students', fmt.n(T.enrolled), T.delta != null ? h('span', null, delta(T.delta), ' since the previous uploads') : 'Latest upload of each course', 'blue'),
    kpi('Unique students', fmt.n(T.unique_students), 'A student in two courses counts once', 'navy'),
    kpi('Completed', fmt.n(T.completed), `${fmt.pct(T.completion_rate)} completion rate`, 'orange'),
    kpi('Not started yet', fmt.n(T.not_started), `${fmt.n(T.in_progress)} in progress`, 'grey'));

  // ---- running total chart
  const live = ov.courses.filter((c) => c.latest);
  const total = ov.dates.map((_, i) => { const v = live.map((c) => c.line[i]).filter((x) => x != null); return v.length ? v.reduce((a, b) => a + b, 0) : null; });
  const chart = card('Enrolled students over time', h('div', null,
    lineChart({ labels: ov.dates, height: 280, legendRight: live.length > 3, yMin: 0, yFormat: fmt.n,
      series: [{ name: 'All courses', data: total, color: '#3B1A73', format: fmt.n }, ...live.map((c, i) => ({ name: c.name, data: c.line, color: LINES[(i + 1) % LINES.length], format: fmt.n }))] }),
    h('p', { class: 'muted small', style: { margin: '8px 0 0' } }, 'Each point is an upload. Between uploads a course keeps its last known number.')));

  // ---- Table 1: course statistics
  const rows = ov.courses.map((c) => ({ ...c, l: c.latest || {} }));
  const t1 = card('Course statistics', table({ rows, rowHref: (r) => `#/prolearn/course/${r.id}`, sort: { key: 'enrolled', dir: 'desc' }, columns: [
    { key: 'name', label: 'Course', render: (r) => h('span', null, h('b', null, r.name), r.moodle_id ? h('div', { class: 'muted small' }, `Moodle ID ${r.moodle_id}`) : null) },
    { key: 'last', label: 'Last upload', sortValue: (r) => r.l.date || '', render: (r) => (r.l.date ? fmt.date(r.l.date) : h('span', { class: 'muted' }, 'No uploads')) },
    { key: 'enrolled', label: 'Enrolled', align: 'right', sortValue: (r) => r.l.enrolled ?? -1, render: (r) => h('b', null, fmt.n(r.l.enrolled)) },
    { key: 'delta', label: 'Since last upload', align: 'right', sortValue: (r) => r.l.delta ?? -1e9, render: (r) => h('span', null, delta(r.l.delta),
      r.l.delta != null && r.previous?.enrolled ? h('span', { class: 'muted small' }, ` (${fmt.change(pctOf(r.l.delta, r.previous.enrolled))})`) : null) },
    { key: 'completed', label: 'Completed', align: 'right', sortValue: (r) => r.l.completed ?? -1, render: (r) => fmt.n(r.l.completed) },
    { key: 'in_progress', label: 'In progress', align: 'right', sortValue: (r) => r.l.in_progress ?? -1, render: (r) => fmt.n(r.l.in_progress) },
    { key: 'not_started', label: 'Not started', align: 'right', sortValue: (r) => r.l.not_started ?? -1, render: (r) => fmt.n(r.l.not_started) },
    { key: 'rate', label: 'Completion %', sortValue: (r) => r.l.completion_rate ?? -1, render: (r) => rbar(r.l.completion_rate) },
    { key: 'uploads', label: 'Uploads', align: 'right' }] }), null, 'flush');

  // ---- Table 2: enrolment growth by upload date
  const t2Host = h('div');
  const drawT2 = () => {
    const n = state.growthShow === 'all' ? ov.dates.length : state.growthShow;
    const idx = ov.dates.map((_, i) => i).slice(-n);
    const cellOf = (line, i) => {
      const v = line[i]; const p = i > 0 ? line[i - 1] : null;
      const g = v != null && p != null && p > 0 ? pctOf(v - p, p) : null;
      return h('td', { class: 'right' }, v == null ? h('span', { class: 'muted' }, '–') : [h('b', null, fmt.n(v)), g != null ? h('div', { class: `small ${g > 0 ? 'up' : g < 0 ? 'dn' : 'flat'}` }, fmt.change(g)) : null]);
    };
    clear(t2Host).append(card('Enrolment growth by upload date', h('div', null,
      h('div', { class: 'table-wrap' }, h('table', { class: 'tbl dense' },
        h('thead', null, h('tr', null, h('th', null, 'Course'), idx.map((i) => h('th', { class: 'right' }, fmt.short(ov.dates[i]))))),
        h('tbody', null, live.map((c) => h('tr', null, h('td', null, h('a', { href: `#/prolearn/course/${c.id}` }, c.name)), idx.map((i) => cellOf(c.line, i)))),
          h('tr', { class: 'total-row' }, h('td', null, h('b', null, 'All courses')), idx.map((i) => cellOf(total, i)))))),
      h('p', { class: 'muted small', style: { margin: '8px 0 0' } }, 'Enrolled students at each upload date, with % growth against the previous date.')),
    segmented([[5, 'Last 5'], [10, 'Last 10'], ['all', 'All']], state.growthShow, (v) => { state.growthShow = v; drawT2(); }), 'flush'));
  };
  drawT2();
  return h('div', { class: 'stack' }, head, kpis, chart, t1, t2Host, insights(ov));
}

function insights(ov) {
  const live = ov.courses.filter((c) => c.latest);
  const items = [];
  const grow = live.filter((c) => c.latest.delta > 0).sort((a, b) => b.latest.delta - a.latest.delta);
  if (grow.length) items.push(['positive', `${grow[0].name} grew the most`, `+${fmt.n(grow[0].latest.delta)} students since ${fmt.date(grow[0].previous.date)}.`]);
  const stale = live.filter((c) => (Date.now() - new Date(c.latest.date + 'T00:00:00')) / 864e5 > 14);
  if (stale.length) items.push(['watch', `${stale.length} course${stale.length > 1 ? 's have' : ' has'} no upload in the last 14 days`, stale.map((c) => `${c.name} (${fmt.date(c.latest.date)})`).join(', ')]);
  const idle = live.filter((c) => c.latest.enrolled >= 3 && c.latest.not_started / c.latest.enrolled >= 0.5);
  if (idle.length) items.push(['negative', 'Many students have not started', idle.map((c) => `${c.name}: ${c.latest.not_started} of ${c.latest.enrolled}`).join(' · ') + '. Consider a reminder email.']);
  const best = live.filter((c) => c.latest.enrolled >= 3 && c.latest.completion_rate != null).sort((a, b) => b.latest.completion_rate - a.latest.completion_rate)[0];
  if (best && best.latest.completion_rate > 0) items.push(['positive', `Highest completion: ${best.name}`, `${fmt.pct(best.latest.completion_rate)} of enrolled students completed all modules.`]);
  const empty_ = ov.courses.filter((c) => !c.latest);
  if (empty_.length) items.push(['watch', 'Courses without uploads', empty_.map((c) => c.name).join(', ')]);
  if (!items.length) return null;
  return card('Insights', h('div', { class: 'ins' }, items.map(([k, t, d]) => h('div', { class: `ins-item ${k}` }, h('div', { class: 'ic' }, icon(k === 'negative' ? 'alert' : k === 'watch' ? 'clock' : 'up', 16)), h('div', null, h('b', null, t), h('p', null, d))))));
}

// ================================================================== One course
async function courseView(ctx, id, snapArg) {
  const d = await api.get(`/api/prolearn/courses/${id}` + qs({ snapshot: snapArg }));
  const edit = ctx.can('prolearn', 'edit'), canDl = ctx.canDownload('prolearn');
  const cur = d.current;
  const sel = d.snapshots.length > 1 ? h('select', { onchange: (e) => { location.hash = `#/prolearn/course/${id}/${e.target.value}`; } },
    d.snapshots.map((s, i) => h('option', { value: s.id, selected: cur && s.id === cur.id }, `${fmt.date(s.date)}${i === 0 ? ' (latest)' : ''}`))) : null;
  const head = h('div', { class: 'page-head' }, h('div', null, h('h1', null, d.name),
    h('p', null, [d.moodle_id ? `Moodle course ID ${d.moodle_id}` : null, d.short_name, `${d.uploads} upload${d.uploads === 1 ? '' : 's'}`, cur ? `showing ${fmt.date(cur.date)}` : null].filter(Boolean).join(' · '))),
    h('div', { class: 'row wrap' }, sel ? h('label', { class: 'row small muted' }, 'Upload ', sel) : null,
      cur && canDl ? btn('Export students', async () => download(`prolearn_${d.short_name || d.id}_${cur.date}.csv`, await api.blob(`/api/prolearn/courses/${id}/export.csv` + qs({ snapshot: cur.id, list: 'all' }))), 'secondary', 'download') : null,
      edit ? h('a', { class: 'btn btn-primary', href: `#/prolearn/upload/${id}` }, icon('upload', 16), 'Upload files') : null));
  if (!cur) return h('div', null, head, card(null, empty('No uploads yet', 'Upload this course\'s participants list and completion report.', edit ? h('a', { class: 'btn btn-primary', href: `#/prolearn/upload/${id}` }, icon('upload', 16), 'Upload files') : null)));
  const S = cur.summary;
  const prev = d.series.find((s, i) => d.series[i + 1]?.id === cur.id);
  const at = d.series.find((s) => s.id === cur.id) || {};
  const kpis = h('div', { class: 'g4' },
    kpi('Enrolled students', fmt.n(S.enrolled), prev ? h('span', null, delta(at.delta), ` since ${fmt.date(prev.date)}`) : 'First upload', 'blue'),
    kpi('Completed', fmt.n(S.completed), `${fmt.pct(S.completion_rate)} of enrolled`, 'orange'),
    kpi('In progress', fmt.n(S.in_progress), `${cur.modules.length} modules in this course`, 'navy'),
    kpi('Not started', fmt.n(S.not_started), '0 modules completed', 'grey'));
  const notes = [];
  if (!cur.has_roles) notes.push('Students = participants who also appear in the completion report (the participants file had no Roles column).');
  if (S.staff) notes.push(`${S.staff} staff / manager account${S.staff > 1 ? 's are' : ' is'} not counted.`);
  if (S.excluded) notes.push(`${S.excluded} excluded test account${S.excluded > 1 ? 's' : ''}.`);
  if (S.completion_only) notes.push(`${S.completion_only} person(s) are in the completion report but no longer in the participants list.`);

  // ---- changes since the previous upload
  const ch = cur.changes;
  const changeCard = ch ? card(`Changes since ${fmt.date(ch.previous_date)}`, h('div', { class: 'g3 top' },
    changeList('New students', ch.new, 'up', (p) => p.email),
    changeList('Left the course', ch.left, 'dn', (p) => p.email),
    changeList('Newly completed', ch.newly_completed, 'up', (p) => (p.completed_at ? `completed ${fmt.date(p.completed_at.slice(0, 10))}` : p.email)))) : null;

  // ---- trend + module completion
  const trend = card('Enrolled and completed over time', d.series.length > 1
    ? lineChart({ labels: d.series.map((s) => s.date), height: 230, yMin: 0, yFormat: fmt.n, series: [
      { name: 'Enrolled', data: d.series.map((s) => s.enrolled), color: PURPLE, format: fmt.n },
      { name: 'Completed', data: d.series.map((s) => s.completed), color: '#27AE60', format: fmt.n },
      { name: 'Not started', data: d.series.map((s) => s.not_started), color: '#9AA3AF', format: fmt.n }] })
    : h('p', { class: 'muted' }, 'The trend appears after the second upload.'));
  const enrolledIn = cur.students.filter((p) => p.in_completion).length;
  const modules = card('Students who completed each module', h('div', { class: 'mods' }, cur.module_counts.map((m, i) =>
    h('div', { class: 'mod-row' }, h('span', { class: 'mod-n' }, i + 1), h('span', { class: 'mod-name' }, m.name), rbar(pctOf(m.done, enrolledIn)), h('span', { class: 'mod-c' }, `${m.done} / ${enrolledIn}`)))));

  // ---- lists
  const lists = {
    completed: cur.students.filter((p) => p.status === 'completed'),
    in_progress: cur.students.filter((p) => p.status === 'in_progress'),
    not_started: cur.students.filter((p) => p.status === 'not_started' || p.status === 'unknown'),
    not_counted: cur.not_counted,
  };
  const listHost = h('div');
  const search = h('input', { type: 'search', placeholder: 'Search name or email…', value: state.q, class: 'search-in', oninput: () => { state.q = search.value; drawList(); } });
  function drawList() {
    const q = state.q.trim().toLowerCase();
    const rows = (state.tab === 'uploads' ? [] : lists[state.tab] || []).filter((p) => !q || p.full_name.toLowerCase().includes(q) || p.email.includes(q));
    const roleCell = (p) => (edit ? roleSelect(p) : badge(p.in_participants ? ROLE[p.role] : 'Not in participants', 'grey'));
    const name = (p) => h('span', null, h('b', null, p.full_name), h('div', { class: 'muted small' }, p.email));
    const dots = (p) => h('span', { class: 'mdots' }, cur.modules.map((m, i) => { const s = p.module_status[i] || {}; return h('i', { class: s.done ? 'on' : '', title: `${m}: ${s.done ? `completed${s.date ? ' ' + fmt.date(s.date.slice(0, 10)) : ''}` : 'not completed'}` }); }));
    const cols = {
      completed: [{ key: 'full_name', label: 'Student', render: name }, { key: 'completed_at', label: 'Completed on', render: (p) => (p.completed_at ? fmt.date(p.completed_at.slice(0, 10)) : '–') },
        { key: 'days_since_completed', label: 'Completed for', align: 'right', render: (p) => (p.days_since_completed == null ? '–' : `${fmt.n(p.days_since_completed)} day${p.days_since_completed === 1 ? '' : 's'}`) },
        { key: 'modules_done', label: 'Modules', render: dots }],
      in_progress: [{ key: 'full_name', label: 'Student', render: name }, { key: 'modules_done', label: 'Modules done', render: (p) => h('span', null, h('b', null, `${p.modules_done} / ${p.modules_total}`), ' ', dots(p)) },
        { key: 'last_activity_at', label: 'Last module completed', render: (p) => (p.last_activity_at ? fmt.date(p.last_activity_at.slice(0, 10)) : '–') }],
      not_started: [{ key: 'full_name', label: 'Student', render: name },
        cur.has_access ? { key: 'last_access', label: 'Last access to course', render: (p) => p.last_access || 'Never' } : { key: 'modules_done', label: 'Modules done', render: (p) => `0 / ${p.modules_total}` },
        { key: 'status', label: 'Status', render: (p) => badge(STATUS[p.status][0], STATUS[p.status][1]) }],
      not_counted: [{ key: 'full_name', label: 'Person', render: name }, { key: 'role_reason', label: 'Why not counted', render: (p) => (p.in_participants ? p.role_reason : 'In the completion report but not in the participants list') }],
    };
    clear(listHost);
    if (state.tab === 'uploads') {
      listHost.append(table({ rows: d.snapshots, sort: { key: 'date', dir: 'desc' }, columns: [
        { key: 'date', label: 'Snapshot date', render: (s) => h('a', { href: `#/prolearn/course/${id}/${s.id}` }, fmt.date(s.date)) },
        { key: 'participants_file', label: 'Participants file' }, { key: 'completion_file', label: 'Completion file' },
        { key: 'created_by', label: 'Uploaded by' }, { key: 'created_at', label: 'When', render: (s) => ago(s.created_at) },
        edit ? { key: 'x', label: '', sortable: false, render: (s) => h('button', { class: 'icon-btn danger', title: 'Delete this upload', onclick: () => confirmDialog('Delete upload', `Delete the upload of ${fmt.date(s.date)}? The course's other uploads are kept.`, async () => { await api.del(`/api/prolearn/snapshots/${s.id}`); toast('Upload deleted'); location.hash = `#/prolearn/course/${id}`; refresh(); }) }, icon('trash', 15)) } : null].filter(Boolean) }));
      return;
    }
    const columns = [...cols[state.tab], { key: 'role', label: state.tab === 'not_counted' ? 'Counted as' : 'Role', sortable: false, render: roleCell }];
    listHost.append(table({ rows, columns, dense: true, sort: { key: state.tab === 'completed' ? 'completed_at' : 'full_name', dir: state.tab === 'completed' ? 'desc' : 'asc' },
      emptyText: q ? 'No one matches the search.' : { completed: 'No student has completed this course yet.', in_progress: 'No student is part-way through.', not_started: 'Every enrolled student has started.', not_counted: 'Everyone in the files is counted as a student.' }[state.tab] }));
  }
  if (!lists[state.tab] && state.tab !== 'uploads') state.tab = 'completed';
  const tabBar = h('div');
  const drawTabs = () => clear(tabBar).append(tabs([['completed', 'Completed', lists.completed.length], ['in_progress', 'In progress', lists.in_progress.length], ['not_started', 'Not started', lists.not_started.length],
    ['not_counted', 'Not counted', lists.not_counted.length], ['uploads', 'Uploads', d.snapshots.length]], state.tab, (k) => { state.tab = k; drawTabs(); drawList(); }));
  drawTabs(); drawList();
  const listCard = card('Students', h('div', null, tabBar, h('div', { class: 'list-tools' }, search,
    canDl ? btn('Export this list', async () => download(`prolearn_${d.short_name || d.id}_${cur.date}_${state.tab}.csv`, await api.blob(`/api/prolearn/courses/${id}/export.csv` + qs({ snapshot: cur.id, list: state.tab === 'not_counted' || state.tab === 'uploads' ? 'all' : state.tab }))), 'secondary', 'download') : null),
    listHost), null, 'flush');
  return h('div', { class: 'stack' }, head, kpis, notes.length ? h('div', { class: 'notice blue' }, notes.join(' ')) : null, changeCard, h('div', { class: 'g2' }, trend, modules), listCard);
}

function changeList(title, items, kind, sub) {
  return h('div', { class: 'chg' }, h('div', { class: 'chg-h' }, h('b', { class: kind }, `${kind === 'dn' && items.length ? '−' : '+'}${items.length}`), ' ', title),
    items.length ? h('ul', null, items.slice(0, 12).map((p) => h('li', null, h('span', null, p.full_name), h('small', { class: 'muted' }, sub(p)))), items.length > 12 ? h('li', { class: 'muted small' }, `and ${items.length - 12} more`) : null)
      : h('p', { class: 'muted small' }, 'None'));
}

function roleSelect(p) {
  const auto = p.role_reason !== 'Set in People & roles';
  const s = h('select', { class: 'role-sel', title: p.role_reason, onchange: async () => {
    try { await api.put('/api/prolearn/roles', { email: p.email, role: s.value }); toast(s.value === 'auto' ? 'Back to automatic' : `${p.full_name}: ${ROLE[s.value]}`); refresh(); } catch (e) { toast(e.message, 'err'); }
  } }, h('option', { value: 'auto', selected: auto }, `Automatic (${p.in_participants ? ROLE[p.role] : 'not enrolled'})`),
  Object.entries(ROLE).map(([k, l]) => h('option', { value: k, selected: !auto && p.role === k }, l)));
  return s;
}

// ================================================================== Upload: course -> two files -> check -> import
function uploadView(ov, preselect) {
  let courseId = preselect && ov.courses.some((c) => String(c.id) === preselect) ? preselect : (ov.courses.length === 1 ? String(ov.courses[0].id) : '');
  const files = { participants: null, completion: null };
  const stepHost = h('div'), out = h('div');
  const steps = (n) => clear(stepHost).append(h('div', { class: 'steps' }, ['Choose course', 'Add both files', 'Check', 'Import'].map((l, i) => h('div', { class: `step ${i + 1 < n ? 'done' : i + 1 === n ? 'on' : ''}` }, h('b', null, i + 1), l))));
  const courseSel = h('select', { class: !courseId ? 'need' : '', onchange: () => { courseId = courseSel.value; courseSel.className = courseId ? '' : 'need'; reset(); } },
    h('option', { value: '' }, '— Choose a course —'), ov.courses.map((c) => h('option', { value: c.id, selected: String(c.id) === courseId }, c.name)));
  const newCourse = btn('New course', () => courseForm(null, (r) => { location.hash = `#/prolearn/upload/${r.id}`; refresh(); }), 'secondary', 'plus');
  const dateIn = h('input', { type: 'date', max: new Date().toISOString().slice(0, 10) });
  const zone = (key, title, how) => {
    const input = h('input', { type: 'file', accept: '.xlsx,.csv', hidden: true, onchange: () => { if (input.files[0]) set(input.files[0]); } });
    const label = h('div', { class: 'small' });
    const box = h('div', { class: 'drop pl-drop', onclick: () => input.click() }, icon(key === 'participants' ? 'users' : 'check', 26), h('h3', null, title), h('p', { class: 'small' }, how), label, input);
    const set = (f) => { if (!/\.(xlsx|csv)$/i.test(f.name)) { toast('Use the .xlsx or .csv file exported from Moodle.', 'err'); return; } files[key] = f; box.classList.add('has'); clear(label).append(h('b', null, f.name), ` · ${fmt.bytes(f.size)}`); reset(); };
    box.addEventListener('dragover', (e) => { e.preventDefault(); box.classList.add('over'); }); box.addEventListener('dragleave', () => box.classList.remove('over'));
    box.addEventListener('drop', (e) => { e.preventDefault(); box.classList.remove('over'); if (e.dataTransfer.files[0]) set(e.dataTransfer.files[0]); });
    return box;
  };
  const checkBtn = btn('Check files', check, 'primary', 'check');
  function reset() { clear(out); const ready = courseId && files.participants && files.completion; checkBtn.disabled = !ready; steps(!courseId ? 1 : ready ? 3 : 2); }
  const form = () => { const fd = new FormData(); fd.append('course_pk', courseId); fd.append('participants', files.participants); fd.append('completion', files.completion); if (dateIn.value) fd.append('snapshot_date', dateIn.value); return fd; };
  async function check() {
    clear(out).append(spinner('Reading and cross-checking the two files…'));
    let r;
    try { r = await api.upload('/api/prolearn/upload/check', form()); } catch (e) { clear(out).append(h('div', { class: 'err-box' }, e.message)); return; }
    steps(4);
    const S = r.summary;
    const imp = btn(`Import upload of ${fmt.date(r.date)}`, async (e) => {
      e.currentTarget.disabled = true;
      try { const res = await api.upload('/api/prolearn/upload/import', form()); toast(`${res.replaced ? 'Replaced' : 'Imported'}: ${res.summary.enrolled} enrolled students`); location.hash = `#/prolearn/course/${res.course_pk}`; }
      catch (er) { toast(er.message, 'err'); e.currentTarget.disabled = false; }
    }, 'primary', 'check');
    imp.disabled = r.errors.length > 0;
    clear(out).append(h('div', { class: 'stack' },
      r.errors.map((x) => h('div', { class: 'err-box' }, h('b', null, 'Cannot import: '), x)),
      r.warnings.length ? h('div', { class: 'notice' }, h('ul', { class: 'plain' }, r.warnings.map((w) => h('li', null, w)))) : null,
      card(`Result for ${r.course.name} · ${fmt.date(r.date)}`, h('div', { class: 'stack' },
        h('p', { class: 'muted small', style: { margin: 0 } }, `Snapshot date: ${r.date_source === 'file name' ? 'taken from the completion file name' : r.date_source === 'form' ? 'as you set it' : 'today (no date found in the file names)'}. ${r.participants_rows} people in the participants list, ${r.completion_rows} in the completion report, ${r.modules.length} modules: ${r.modules.join(' · ')}.`),
        h('div', { class: 'g4' }, kpi('Enrolled students', fmt.n(S.enrolled), `${S.staff} staff / managers not counted`, 'blue'), kpi('Completed', fmt.n(S.completed), `${fmt.pct(S.completion_rate)}`, 'orange'),
          kpi('In progress', fmt.n(S.in_progress), null, 'navy'), kpi('Not started', fmt.n(S.not_started), null, 'grey')),
        table({ rows: r.people, dense: true, columns: [
          { key: 'full_name', label: 'Person', render: (p) => h('span', null, h('b', null, p.full_name), h('div', { class: 'muted small' }, p.email)) },
          { key: 'role', label: 'Counted as', render: (p) => h('span', null, badge(!p.in_participants ? 'Not enrolled' : ROLE[p.role], p.role === 'student' && p.in_participants ? 'purple' : 'grey'), h('div', { class: 'muted small' }, p.role_reason)) },
          { key: 'status', label: 'Status', render: (p) => (p.role === 'student' ? badge(STATUS[p.status][0], STATUS[p.status][1]) : '–') },
          { key: 'modules_done', label: 'Modules', align: 'right', render: (p) => (p.in_completion ? `${p.modules_done} / ${p.modules_total}` : '–') }] })),
      h('div', { class: 'row' }, btn('Back', reset, 'secondary'), imp), 'flush')));
  }
  reset();
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Upload files'),
    h('p', null, 'Upload the Moodle participants list and the completion report of one course, exported on the same day. They are cross-checked so only students are counted.'))),
  stepHost,
  card('1 · Course', h('div', { class: 'row wrap' }, courseSel, newCourse, h('label', { class: 'row small muted', style: { marginLeft: 'auto' } }, 'Snapshot date ', dateIn, h('span', null, '(optional: taken from the completion file name, otherwise today)')))),
  h('div', { class: 'g2' },
    zone('participants', 'Participants list', 'Moodle course › Participants › select all › "Download table data as" Excel or CSV. Usually named courseid_<id>_participants.'),
    zone('completion', 'Completion report', 'Moodle course › Reports › Activity completion › Download in Excel or CSV. Usually named completion-<course>-<date>.')),
  h('div', { class: 'row' }, checkBtn), out);
}

// ================================================================== Manage courses
function courseForm(c, done) {
  formModal({ title: c ? 'Edit course' : 'New ProLearn course', submitLabel: c ? 'Save' : 'Create course', values: c || {}, fields: [
    { name: 'name', label: 'Course name', required: true, wide: true, placeholder: 'e.g. AI Security Extension' },
    { name: 'moodle_id', label: 'Moodle course ID', placeholder: 'e.g. 1005', help: 'The id=… in the course URL. Filled in automatically from the participants file name if left empty.' },
    { name: 'short_name', label: 'Moodle short name', placeholder: 'e.g. ai_security_ext', help: 'Used to check the completion file belongs to this course.' },
    { name: 'launch_date', label: 'Launch date', type: 'date' },
    { name: 'description', label: 'Notes', type: 'textarea', wide: true }],
  onSubmit: async (v) => { const r = c ? await api.put(`/api/prolearn/courses/${c.id}`, v) : await api.post('/api/prolearn/courses', v); toast(c ? 'Course saved' : 'Course created'); done(r); } });
}

function manageView(ov) {
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Manage courses'), h('p', null, 'One course per ProLearn practical extension. Uploads always belong to one course.')),
    btn('New course', () => courseForm(null, () => refresh()), 'primary', 'plus')),
  card(null, table({ rows: ov.courses, rowHref: (r) => `#/prolearn/course/${r.id}`, sort: { key: 'name', dir: 'asc' }, emptyText: 'No courses yet. Create the first one.', columns: [
    { key: 'name', label: 'Course', render: (r) => h('b', null, r.name) }, { key: 'moodle_id', label: 'Moodle ID' }, { key: 'short_name', label: 'Short name' },
    { key: 'launch_date', label: 'Launch', render: (r) => fmt.date(r.launch_date) }, { key: 'uploads', label: 'Uploads', align: 'right' },
    { key: 'latest', label: 'Latest upload', sortValue: (r) => r.latest?.date || '', render: (r) => (r.latest ? `${fmt.date(r.latest.date)} · ${r.latest.enrolled} enrolled` : '–') },
    { key: 'x', label: '', sortable: false, render: (r) => h('div', { class: 'row' },
      h('button', { class: 'icon-btn', title: 'Edit', onclick: () => courseForm(r, () => refresh()) }, icon('edit', 15)),
      h('button', { class: 'icon-btn danger', title: 'Delete', onclick: () => confirmDialog('Delete course', `Delete ${r.name} and all ${r.uploads} of its uploads? This cannot be undone.`, async () => { await api.del(`/api/prolearn/courses/${r.id}`); toast('Course deleted'); refresh(); }) }, icon('trash', 15))) }] }), null, 'flush'));
}

// ================================================================== People & roles
async function peopleView() {
  const rows = await api.get('/api/prolearn/roles');
  const add = () => formModal({ title: 'Set how a person is counted', submitLabel: 'Save', fields: [
    { name: 'email', label: 'Email address', type: 'email', required: true, wide: true },
    { name: 'role', label: 'Count as', type: 'select', options: Object.entries(ROLE).map(([value, label]) => ({ value, label })) },
    { name: 'note', label: 'Note', wide: true, placeholder: 'e.g. CSA test account' }],
  onSubmit: async (v) => { await api.put('/api/prolearn/roles', v); toast('Saved'); refresh(); } });
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'People & roles'),
    h('p', null, 'Only students are counted. Use this list for exceptions, such as test accounts or staff who appear as students.')), btn('Add person', add, 'primary', 'plus')),
  h('div', { class: 'notice blue' }, h('b', null, 'How people are counted automatically: '),
    'if the participants file has a Roles column, only "Student" counts. Without it, a participant counts as a student when they also appear in the completion report (Moodle lists only learners there); everyone else is staff or a manager. A rule below always wins, for every course and every upload, including past ones.'),
  card(null, table({ rows, sort: { key: 'email', dir: 'asc' }, emptyText: 'No exceptions yet. You can also change a person\'s role directly in a course\'s student list.', columns: [
    { key: 'email', label: 'Person', render: (r) => h('span', null, h('b', null, r.full_name || r.email), r.full_name ? h('div', { class: 'muted small' }, r.email) : null) },
    { key: 'role', label: 'Counted as', render: (r) => badge(ROLE[r.role], r.role === 'student' ? 'purple' : 'grey') }, { key: 'note', label: 'Note' },
    { key: 'updated_by', label: 'Set by', render: (r) => `${r.updated_by || '–'} · ${ago(r.updated_at)}` },
    { key: 'x', label: '', sortable: false, render: (r) => h('button', { class: 'icon-btn danger', title: 'Remove rule (back to automatic)', onclick: async () => { await api.put('/api/prolearn/roles', { email: r.email, role: 'auto' }); toast('Back to automatic'); refresh(); } }, icon('trash', 15)) }] }), null, 'flush'));
}
