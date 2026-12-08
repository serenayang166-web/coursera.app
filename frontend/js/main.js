import { h, clear, icon, spinner, toast, formModal, btn } from './ui.js';
import { api, session, setExpiredHandler } from './api.js';
import { loginPage } from './pages/login.js';
import { homePage } from './pages/home.js';
import { courseraPage } from './pages/coursera.js';
import { prolearnPage } from './pages/prolearn.js';
import { vcrPage } from './pages/vcr.js';
import { adminPage } from './pages/admin.js';
import { accountsPage } from './pages/accounts.js';

const app = document.getElementById('app');
// [pattern, page, module required ('admin' = admin role)]
const routes = [
  [/^#\/?$/, homePage, null], [/^#\/coursera(\/.*)?$/, courseraPage, 'coursera'], [/^#\/prolearn(\/.*)?$/, prolearnPage, 'prolearn'], [/^#\/vcr(\/.*)?$/, vcrPage, 'vcr'],
  [/^#\/accounts(\/.*)?$/, accountsPage, 'admin'], [/^#\/admin(\/.*)?$/, adminPage, 'admin'],
];
export const MODULES = [
  ['coursera', 'Coursera Monitoring', 'chart', '#/coursera'], ['prolearn', 'ProLearn Monitoring', 'users', '#/prolearn'], ['vcr', 'Virtual Cyber Range', 'shield', '#/vcr'], ['admin', 'Accounts', 'shield', '#/accounts'],
];
// top navigation: Home · Coursera Monitoring · ProLearn Monitoring · Virtual Cyber Range (Accounts and Administration live in the avatar menu)
const NAV = [['coursera', 'Coursera Monitoring', 'chart', '#/coursera', 'coursera'], ['prolearn', 'ProLearn Monitoring', 'users', '#/prolearn', 'prolearn'],
  ['vcr', 'Virtual Cyber Range', 'grid', '#/vcr', 'vcr']];
let token = 0; // guards against late async renders after navigation

const LEVELS = ['none', 'view', 'edit', 'manage'];
export const isAdmin = () => !!session.user && session.user.role === 'admin';
// can('coursera') = has any access; can('coursera', 'edit'); can('admin') = admin role
export const can = (module, level = 'view') => {
  if (!session.user) return false;
  if (module === 'admin') return isAdmin();
  const p = session.user.perms?.[module];
  return !!p && LEVELS.indexOf(p.level) >= LEVELS.indexOf(level);
};
export const canDownload = (module) => can(module) && !!session.user.perms?.[module]?.download;

function shell(section, sub, content, opts = {}) {
  const u = session.user;
  const roleLabel = { admin: 'admin', manager: 'manager', member: 'staff' }[u.role] || u.role;
  const initials = u.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase();
  let pop = null;
  const menu = h('div', { class: 'menu' },
    h('button', { class: 'row btn-ghost', style: { border: 0, background: 'none' }, onclick: (e) => { e.stopPropagation(); if (pop) { pop.remove(); pop = null; return; }
      pop = h('div', { class: 'menu-pop' }, h('div', { class: 'menu-info' }, h('b', null, u.name), h('span', null, `${u.username} · ${roleLabel}`)),
        h('button', { onclick: changePassword }, icon('key', 16), 'Change password'),
        isAdmin() ? h('button', { onclick: () => { location.hash = '#/accounts'; } }, icon('shield', 16), 'Accounts & permissions') : null,
        isAdmin() ? h('button', { onclick: () => { location.hash = '#/admin'; } }, icon('gear', 16), 'Administration') : null,
        h('button', { onclick: signOut }, icon('logout', 16), 'Sign out'));
      menu.append(pop); document.addEventListener('click', () => { pop?.remove(); pop = null; }, { once: true }); } },
      h('div', { class: 'avatar' }, initials)));
  const link = (href, label, ic, cls, active) => h('a', { href, class: `${cls || ''} ${active ? 'active' : ''}` }, icon(ic, 17), h('span', null, label));
  return h('div', null,
    h('header', { class: 'topbar' }, h('div', { class: 'topbar-in' },
      h('a', { class: 'brand', href: '#/', title: 'Cyber Skills Academy home' }, h('img', { src: '/img/logo.png', alt: 'Macquarie University Cyber Skills Academy', class: 'brand-logo' }), h('span', { class: 'brand-name' }, 'Cyber Skills Academy')),
      h('nav', { class: 'nav' }, link('#/', 'Home', 'home', '', section === 'home'),
        NAV.filter((n) => can(n[4])).map(([key, label, ic, href]) => link(href, label, ic, key, section === key))),
      h('div', { class: 'userbox' }, h('span', { class: `badge b-${u.role === 'admin' ? 'red' : u.role === 'manager' ? 'orange' : 'blue'}` }, roleLabel), menu))),
    sub || null, h('main', { class: opts.bare ? 'bare' : null }, content));
}

export function changePassword(forced) {
  const first = forced === true;
  formModal({ title: first ? 'Complete your account' : 'Change password', submitLabel: first ? 'Save and continue' : 'Update password',
    values: { email: session.user.email || '' }, fields: [
      first ? { section: 'Welcome to Cyber Skills Academy. Please confirm your email and replace the temporary password you were given.' } : null,
      { name: 'email', label: 'Your email', type: 'email', required: true, wide: true },
      { name: 'current', label: first ? 'Temporary password' : 'Current password', type: 'password', required: true, wide: true },
      { name: 'new', label: 'New password', type: 'password', required: true, wide: true, help: 'At least 10 characters with upper and lower case letters and a number.' }].filter(Boolean),
    onSubmit: async (v) => { const r = await api.post('/api/auth/change-password', v); session.token = r.token; session.user = r.user; toast(first ? 'Your account is ready' : 'Password updated'); } });
}
function signOut() { session.token = null; session.user = null; location.hash = '#/'; render(); }
setExpiredHandler(() => { if (session.user) { session.token = null; session.user = null; toast('Session expired. Please sign in again.', 'err'); render(); } });

export async function render() {
  const my = ++token;
  if (!session.token) { clear(app).append(loginPage(async () => { await boot(); })); return; }
  if (!session.user) {
    try { session.user = (await api.get('/api/auth/me')).user; } catch { session.token = null; clear(app).append(loginPage(boot)); return; }
  }
  const hash = location.hash || '#/';
  const found = routes.find(([re]) => re.test(hash));
  const [, page, module] = found || routes[0];
  if (module && !can(module)) {
    clear(app).append(shell('', null, h('div', { class: 'card', style: { maxWidth: '640px' } }, h('h2', null, 'No access'),
      h('p', { class: 'muted' }, 'Your account does not have access to this module. Ask an administrator if you need it.'), h('a', { class: 'btn', href: '#/' }, 'Back to home'))));
    return;
  }
  clear(app).append(shell('', null, spinner()));
  try {
    const out = await page({ hash, shell, isAdmin, can, canDownload, isCurrent: () => my === token });
    if (my !== token) return;
    clear(app).append(out);
    window.scrollTo(0, 0);
    if (session.user.must_change_password && !render.warned) { render.warned = true; toast('Please change your temporary password.'); changePassword(true); }
  } catch (e) {
    if (my !== token) return;
    clear(app).append(shell('', null, h('div', { class: 'err-box' }, h('b', null, 'Something went wrong. '), e.message, h('div', { style: { marginTop: '10px' } }, btn('Retry', render)))));
  }
}
async function boot() { session.user = null; render.warned = false; await render(); }
window.addEventListener('hashchange', render);
render();
