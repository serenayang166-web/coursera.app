import { h, icon, fmt } from '../ui.js';
import { api, session } from '../api.js';
import { totalsAt, realDates } from '../metrics.js';

// Home: one large button per module the user can open.
export async function homePage(ctx) {
  const [cm, sm, pl, vr, acc] = await Promise.all([
    ctx.can('coursera') ? api.get('/api/coursera/data?kind=courses').catch(() => null) : null,
    ctx.can('coursera') ? api.get('/api/coursera/data?kind=specs').catch(() => null) : null,
    ctx.can('prolearn') ? api.get('/api/prolearn/overview').catch(() => null) : null,
    ctx.can('vcr') ? api.get('/api/vcr/stats').catch(() => null) : null,
    ctx.isAdmin() ? api.get('/api/accounts').catch(() => null) : null]);
  const stat = (v, l) => h('div', { class: 'hub-stat' }, h('b', null, v), h('span', null, l));
  const first = session.user.name.split(' ')[0];
  const cards = [];
  if (ctx.can('coursera')) {
    // Latest totals for courses and for specialisations, each from its own latest upload
    const latest = (m) => { const r = m ? realDates(m) : []; return r.length ? { i: r[r.length - 1], date: m.dates[r[r.length - 1]], T: totalsAt(m.entities, r[r.length - 1]), n: m.entities.length } : null; };
    const C = latest(cm), S = latest(sm);
    let cs = [stat('0', 'courses yet')];
    if (C || S) {
      const total = (C ? C.T.cur.enrollments : 0) + (S ? S.T.cur.enrollments : 0);
      // weekly change: only the parts uploaded for the same week as the newest data
      const last = [C, S].filter(Boolean).map((x) => x.date).sort().pop();
      const wk = [C, S].filter((x) => x && x.date === last).reduce((a, x) => a + x.T.delta.enrollments, 0);
      cs = [
        h('div', { class: 'hub-total' }, h('b', null, fmt.n(total)), h('span', null, 'Total enrolled students'),
          h('em', null, `${wk >= 0 ? '+' : ''}${fmt.n(wk)} week of ${fmt.short(last)}`)),
        stat(cm ? cm.entities.length : 0, 'Courses'), stat(C ? fmt.n(C.T.cur.enrollments) : '0', 'Course enrolments'),
        stat(sm ? sm.entities.length : 0, 'Specialisations'), stat(S ? fmt.n(S.T.cur.enrollments) : '0', 'Specialisation enrolments')];
    }
    cards.push(h('a', { class: 'hub-card coursera', href: '#/coursera' }, h('div', { class: 'hub-ic' }, icon('chart', 28)), h('h2', null, 'Coursera Monitoring'),
      h('p', null, 'Running totals, weekly stats, end-of-week growth and insights for every Cyber Security course and specialisation.'), h('div', { class: 'hub-stats' }, cs), h('span', { class: 'hub-go' }, 'Open dashboard', icon('arrow', 16))));
  }
  if (ctx.can('prolearn')) {
    const t = pl?.totals;
    cards.push(h('a', { class: 'hub-card prolearn', href: '#/prolearn' }, h('div', { class: 'hub-ic' }, icon('users', 28)), h('h2', null, 'ProLearn Monitoring'),
      h('p', null, 'Student enrolments, growth and module completion for the ProLearn practical-extension courses in the Virtual Cyber Range.'),
      h('div', { class: 'hub-stats' }, t ? [stat(t.courses, 'Courses'), stat(fmt.n(t.enrolled), 'Enrolled students'), stat(fmt.n(t.completed), 'Completed')] : null),
      h('span', { class: 'hub-go' }, 'Open dashboard', icon('arrow', 16))));
  }
  if (ctx.can('vcr')) {
    const rows = vr?.rows || [], wk = new Date(); wk.setDate(wk.getDate() - 7);
    cards.push(h('a', { class: 'hub-card vcr', href: '#/vcr' }, h('div', { class: 'hub-ic' }, icon('grid', 28)), h('h2', null, 'Virtual Cyber Range'),
      h('p', null, 'Who signs up for the free Macronis simulation on csa.mq.edu.au: growth by week and month, roles, sources and completion.'),
      h('div', { class: 'hub-stats' }, vr ? [stat(fmt.n(rows.length), 'Sign-ups'), stat(`+${fmt.n(rows.filter((r) => new Date(r[0]) >= wk).length)}`, 'Last 7 days'), stat(fmt.n(rows.filter((r) => r[7]).length), 'Completed')] : null),
      h('span', { class: 'hub-go' }, 'Open dashboard', icon('arrow', 16))));
  }
  if (ctx.isAdmin()) {
    const a = acc?.accounts || [];
    cards.push(h('a', { class: 'hub-card acc', href: '#/accounts' }, h('div', { class: 'hub-ic' }, icon('shield', 28)), h('h2', null, 'Accounts & Permissions'),
      h('p', null, 'Create staff accounts, issue passwords, and decide who can view, edit or download in each module. Admins only.'),
      h('div', { class: 'hub-stats' }, stat(a.filter((x) => x.has_login && x.status === 'active').length, 'Active sign-ins'), stat(a.filter((x) => x.role === 'admin').length, 'Admins'),
        stat(a.filter((x) => x.must_change_password).length, 'Pending first sign-in')), h('span', { class: 'hub-go' }, 'Manage accounts', icon('arrow', 16))));
  }
  return ctx.shell('home', null, h('div', null,
    h('div', { class: 'hero' }, h('h1', null, `Welcome back, ${first}`), h('p', null, cards.length ? 'Choose where you want to work today.' : 'Your account has no modules yet. Ask an administrator for access.')),
    h('div', { class: `hub n${cards.length}` }, cards)));
}
