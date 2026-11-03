import { h, icon, fmt } from '../ui.js';
import { api, session } from '../api.js';
import { totalsAt, realDates } from '../metrics.js';

// Home: one large button per module the user can open.
export async function homePage(ctx) {
  const [cm, acc] = await Promise.all([
    ctx.can('coursera') ? api.get('/api/coursera/data?kind=courses').catch(() => null) : null,
    ctx.isAdmin() ? api.get('/api/accounts').catch(() => null) : null]);
  const stat = (v, l) => h('div', { class: 'hub-stat' }, h('b', null, v), h('span', null, l));
  const first = session.user.name.split(' ')[0];
  const cards = [];
  if (ctx.can('coursera')) {
    const real = cm ? realDates(cm) : [];
    let cs = [stat('0', 'courses yet')];
    if (real.length) {
      const T = totalsAt(cm.entities, real[real.length - 1]);
      cs = [stat(cm.entities.length, 'Courses'), stat(fmt.n(T.cur.enrollments), 'Total enrolled'), stat(`+${fmt.n(T.delta.enrollments)}`, `Week of ${fmt.short(cm.dates[real[real.length - 1]])}`)];
    }
    cards.push(h('a', { class: 'hub-card coursera', href: '#/coursera' }, h('div', { class: 'hub-ic' }, icon('chart', 28)), h('h2', null, 'Coursera Monitoring'),
      h('p', null, 'Running totals, weekly stats, end-of-week growth and insights for every Cyber Security course and specialisation.'), h('div', { class: 'hub-stats' }, cs), h('span', { class: 'hub-go' }, 'Open dashboard', icon('arrow', 16))));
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
