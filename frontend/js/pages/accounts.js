// Account & Permission Management (admins only).
// Routes: #/accounts  ·  #/accounts/u/{id}  ·  #/accounts/matrix  ·  #/accounts/audit
import { h, clear, icon, fmt, kpi, card, btn, badge, empty, modal, confirmDialog, toast, ago, avatar } from '../ui.js';
import { api } from '../api.js';

const ROLE = { admin: ['Admin', 'red'], manager: ['Manager', 'orange'], member: ['Staff', 'blue'] };
const LEVEL_LABEL = { none: 'No access', view: 'View', edit: 'Edit', manage: 'Manage' };
const ACTION = { login: 'Signed in', login_failed: 'Failed sign-in', login_blocked: 'Sign-in locked (too many attempts)', account_created: 'Account created',
  account_updated: 'Account updated', password_reset: 'Password reset', password_changed: 'Password changed', signed_out: 'Signed out everywhere',
  login_removed: 'Sign-in removed', account_deleted: 'Account deleted' };
const SHORT = { coursera: 'Coursera' };

export async function accountsPage(ctx) {
  const [a, b] = ctx.hash.replace(/^#\/accounts\/?/, '').split('/');
  const tab = a === 'u' ? 'people' : a || 'people';
  const sub = h('div', { class: 'subnav' }, h('div', { class: 'subnav-in' }, [['people', 'People & accounts', ''], ['matrix', 'Permission matrix', 'matrix'], ['audit', 'Audit log', 'audit']]
    .map(([k, l, path]) => h('a', { href: `#/accounts${path ? '/' + path : ''}`, class: k === tab ? 'active' : '' }, l))));
  let body;
  if (a === 'u' && b) body = await personPage(+b);
  else if (a === 'matrix') body = await matrixPage();
  else if (a === 'audit') body = await auditPage();
  else body = await peoplePage();
  return ctx.shell('admin', sub, body);
}

const reload = () => window.dispatchEvent(new HashChangeEvent('hashchange'));
const accessChips = (acc, meta) => h('div', { class: 'chips' }, Object.keys(meta.modules).map((m) => {
  const p = acc.perms[m];
  return h('span', { class: `acc-chip lv-${p.level}`, title: `${meta.modules[m].label}: ${LEVEL_LABEL[p.level]}${p.download ? ' + download' : ''}` }, `${SHORT[m]} · ${LEVEL_LABEL[p.level]}`, p.download ? h('b', null, ' ↓') : null);
}));

// ------------------------------------------------------------------ people list
const listState = { q: '', role: 'all', status: 'active' };
async function peoplePage() {
  const meta = await api.get('/api/accounts');
  const A = meta.accounts;
  const host = h('div');
  const draw = () => {
    const q = listState.q.toLowerCase();
    const rows = A.filter((x) => (listState.role === 'all' || x.role === listState.role) && (listState.status === 'all' || (listState.status === 'active' ? x.status === 'active' : listState.status === 'nologin' ? !x.has_login : x.status === 'inactive'))
      && (!q || `${x.name} ${x.username} ${x.email || ''} ${x.title || ''}`.toLowerCase().includes(q)));
    clear(host).append(card(null, rows.length ? h('div', { class: 'table-wrap' }, h('table', { class: 'tbl' },
      h('thead', null, h('tr', null, ['Person', 'Username', 'Email', 'Role', 'Access', 'Status', 'Last sign-in'].map((x) => h('th', null, x)))),
      h('tbody', null, rows.map((x) => h('tr', { class: 'clickable', onclick: (e) => { if (!e.target.closest('a')) location.hash = `#/accounts/u/${x.id}`; } },
        h('td', null, h('a', { class: 'row-link person', href: `#/accounts/u/${x.id}` }, avatar(x, 30), h('span', null, h('div', { class: 'name' }, x.name), h('div', { class: 'sub' }, x.title || '')))),
        h('td', null, x.username), h('td', null, x.email || h('span', { class: 'neg' }, 'Missing')),
        h('td', null, badge(...ROLE[x.role]), x.custom_permissions ? h('div', { class: 'sub' }, 'custom rights') : null),
        h('td', null, accessChips(x, meta)),
        h('td', null, x.status !== 'active' ? badge('Inactive', 'grey') : !x.has_login ? badge('No sign-in', 'grey') : x.must_change_password ? badge('Awaiting first sign-in', 'orange') : badge('Active', 'green')),
        h('td', { class: 'nowrap' }, x.last_login ? ago(x.last_login) : '—')))))) : empty('Nobody matches these filters'), null, 'flush'));
  };
  draw();
  const active = A.filter((x) => x.status === 'active' && x.has_login);
  return h('div', { class: 'stack' },
    h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Accounts & permissions'), h('p', null, 'Create accounts, issue passwords and decide what each person can see and change. Only admins can open this module.')),
      btn('Create account', () => accountForm(null, meta), 'red', 'plus')),
    h('div', { class: 'g4' }, kpi('Active sign-ins', active.length, `${A.length} people in total`, 'blue'), kpi('Admins', A.filter((x) => x.role === 'admin' && x.status === 'active').length, 'full access to everything', 'red'),
      kpi('Awaiting first sign-in', A.filter((x) => x.must_change_password && x.has_login).length, 'temporary password not yet replaced', 'orange'),
      kpi('No sign-in', A.filter((x) => !x.has_login).length, 'sign-in removed', 'navy')),
    h('div', { class: 'filterbar' }, h('label', null, icon('search', 16), h('input', { placeholder: 'Search name, username, email', value: listState.q, oninput: (e) => { listState.q = e.target.value; draw(); } })),
      h('label', null, 'Role', h('select', { onchange: (e) => { listState.role = e.target.value; draw(); } }, [['all', 'All roles'], ['admin', 'Admin'], ['manager', 'Manager'], ['member', 'Staff']].map(([v, l]) => h('option', { value: v, selected: listState.role === v }, l)))),
      h('label', null, 'Show', h('select', { onchange: (e) => { listState.status = e.target.value; draw(); } }, [['active', 'Active'], ['inactive', 'Inactive'], ['nologin', 'Without sign-in'], ['all', 'Everyone']].map(([v, l]) => h('option', { value: v, selected: listState.status === v }, l))))),
    host);
}

// ------------------------------------------------------------------ permission editor
function permEditor(meta, role, perms) {
  const box = h('div', { class: 'perm-grid' });
  const state = JSON.parse(JSON.stringify(perms));
  const draw = (r) => {
    clear(box);
    if (r === 'admin') { box.append(h('div', { class: 'notice blue' }, 'Admins always have full access to every module, plus Accounts and Administration.')); return; }
    box.append(h('div', { class: 'perm-row head' }, h('span', null, 'Module'), h('span', null, 'Access'), h('span', null, 'Download')));
    Object.entries(meta.modules).forEach(([m, spec]) => {
      const dl = h('input', { type: 'checkbox', checked: !!state[m].download, disabled: state[m].level === 'none', onchange: (e) => { state[m].download = e.target.checked; } });
      const help = h('small', { class: 'muted' }, spec.help[state[m].level] || 'Module hidden from this person.');
      const sel = h('select', { onchange: (e) => { state[m].level = e.target.value; if (state[m].level === 'none') state[m].download = false; draw(r); } },
        spec.levels.map((l) => h('option', { value: l, selected: l === state[m].level }, LEVEL_LABEL[l])));
      box.append(h('div', { class: 'perm-row' }, h('span', null, h('b', null, spec.label)), h('span', null, sel, help), h('label', { class: 'row small' }, dl, h('span', null, spec.help.download))));
    });
  };
  draw(role);
  return { el: box, value: () => state, setRole: (r) => { if (r !== 'admin') Object.assign(state, JSON.parse(JSON.stringify(meta.role_defaults[r]))); draw(r); } };
}

// ------------------------------------------------------------------ create / edit account
function accountForm(acc, meta, after) {
  const v = acc || { role: 'member', status: 'active', weekly_capacity_hrs: 37.5 };
  const f = (name, label, attrs = {}) => { const input = h('input', { value: v[name] ?? '', ...attrs }); return [input, h('label', { class: `field ${attrs.wide ? 'wide' : ''}` }, h('span', { class: 'field-label' }, label, attrs.required ? ' *' : ''), input, attrs.help ? h('small', null, attrs.help) : null)]; };
  const [name, nameF] = f('name', 'Full name', { required: true });
  const [email, emailF] = f('email', 'Email', { type: 'email', required: true, help: 'Required. Used to sign in as an alternative to the username.' });
  const [username, userF] = f('username', 'Username', { placeholder: 'Generated from the name', help: 'Letters, numbers, dot, dash, underscore.' });
  const [title, titleF] = f('title', 'Job title');
  const [dept, deptF] = f('department', 'Team / department');
  const role = h('select', null, Object.entries(ROLE).map(([k, [l]]) => h('option', { value: k, selected: v.role === k }, l)));
  const status = h('select', null, [['active', 'Active'], ['inactive', 'Inactive (cannot sign in)']].map(([k, l]) => h('option', { value: k, selected: v.status === k }, l)));
  const editor = permEditor(meta, v.role, acc ? acc.perms : meta.role_defaults[v.role] || meta.role_defaults.member);
  role.addEventListener('change', () => editor.setRole(role.value));
  if (!acc) name.addEventListener('blur', async () => { if (name.value.trim() && !username.value.trim()) { try { username.value = (await api.get(`/api/accounts/username-hint?name=${encodeURIComponent(name.value)}`)).username; } catch { /* ignore */ } } });
  const pwMode = h('select', null, h('option', { value: 'generate' }, 'Generate a secure temporary password'), h('option', { value: 'manual' }, 'Set a temporary password myself'));
  const pw = h('input', { type: 'password', autocomplete: 'new-password', placeholder: '10+ characters, upper and lower case, a number', hidden: true });
  pwMode.addEventListener('change', () => { pw.hidden = pwMode.value !== 'manual'; });
  const err = h('div', { class: 'form-error', hidden: true });
  const body = h('div', null, h('div', { class: 'form-grid' },
    h('h3', { class: 'form-section' }, 'Person'), nameF, emailF, userF, h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Role'), role, h('small', null, 'Admin = everything · Manager · Staff')),
    titleF, deptF, acc ? h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Account status'), status) : null,
    !acc ? [h('h3', { class: 'form-section' }, 'Sign-in'),
      h('label', { class: 'field wide' }, h('span', { class: 'field-label' }, 'Password'), pwMode, pw, h('small', null, 'They must replace it and confirm their email the first time they sign in.'))] : null,
    h('h3', { class: 'form-section' }, 'Permissions'), h('div', { class: 'wide' }, editor.el)), err);
  modal({ title: acc ? `Edit ${acc.name}` : 'Create account', wide: true, body, actions: (close) => [btn('Cancel', close), btn(acc ? 'Save changes' : 'Create account', async (e) => {
    const b = e.currentTarget; b.disabled = true; err.hidden = true;
    const payload = { name: name.value, email: email.value, username: username.value, title: title.value, department: dept.value, role: role.value,
      weekly_capacity_hrs: acc ? acc.weekly_capacity_hrs : null, permissions: role.value === 'admin' ? null : editor.value() };
    if (acc) Object.assign(payload, { status: status.value, hourly_rate: acc.hourly_rate, skills: acc.skills });
    else Object.assign(payload, { can_sign_in: true, password: pwMode.value === 'manual' ? pw.value : null });
    try {
      if (acc) { await api.put(`/api/accounts/${acc.id}`, payload); close(); toast('Account saved. Their open sessions were signed out if access changed.'); (after || reload)(); }
      else { const r = await api.post('/api/accounts', payload); close(); showCredentials(payload.name, r.username, r.temp_password, payload.email); }
    } catch (ex) { err.textContent = ex.message; err.hidden = false; b.disabled = false; }
  }, 'primary')] });
}

function copyBtn(text) {
  return btn('Copy', async (e) => {
    try { await navigator.clipboard.writeText(text); toast('Copied'); } catch { const r = document.createRange(); r.selectNodeContents(e.currentTarget.previousSibling); getSelection().removeAllRanges(); getSelection().addRange(r); }
  }, 'secondary');
}
function showCredentials(name, username, temp, email) {
  modal({ title: temp ? 'Account created – share these sign-in details' : 'Account created', body: h('div', { class: 'stack' },
    h('p', { style: { margin: 0 } }, `${name} can now ${temp ? 'sign in' : 'be found in Accounts'}.`),
    h('div', { class: 'cred' }, h('span', null, 'Username'), h('code', null, username), copyBtn(username)),
    temp ? h('div', { class: 'cred' }, h('span', null, 'Temporary password'), h('code', null, temp), copyBtn(temp)) : null,
    email ? h('div', { class: 'cred' }, h('span', null, 'Email'), h('code', null, email)) : null,
    temp ? h('div', { class: 'notice' }, 'This password is shown only once. Send it through a private channel. At first sign-in they must set their own password and confirm their email.') : null),
  actions: (close) => [btn('Done', () => { close(); reload(); }, 'primary')] });
}

// ------------------------------------------------------------------ person page
async function personPage(id) {
  const [meta, log] = await Promise.all([api.get('/api/accounts'), api.get('/api/accounts/audit?limit=500')]);
  const acc = meta.accounts.find((x) => x.id === id);
  if (!acc) return h('div', { class: 'err-box' }, 'Account not found. ', h('a', { href: '#/accounts' }, 'Back to accounts'));
  const editor = permEditor(meta, acc.role, acc.perms);
  const mine = log.filter((x) => x.target === acc.username || x.actor === acc.name).slice(0, 25);
  const act = (label, ic, kind, title, msg, fn) => btn(label, () => confirmDialog(title, msg, fn, label, kind === 'danger' ? 'danger' : 'primary'), kind, ic);
  return h('div', { class: 'stack' },
    h('div', { class: 'crumbs' }, h('a', { href: '#/accounts' }, 'Accounts'), ' / ', acc.name),
    h('div', { class: 'page-head' }, h('div', { class: 'row' }, avatar(acc, 52), h('div', null, h('h1', null, acc.name), h('p', null, `${acc.title || ''}${acc.department ? ' · ' + acc.department : ''}`),
      h('div', { class: 'row wrap', style: { marginTop: '6px' } }, badge(...ROLE[acc.role]), acc.status !== 'active' ? badge('Inactive', 'grey') : !acc.has_login ? badge('No sign-in', 'grey') : acc.must_change_password ? badge('Awaiting first sign-in', 'orange') : badge('Active', 'green')))),
    btn('Edit details', () => accountForm(acc, meta), 'secondary', 'edit')),
    h('div', { class: 'g12' },
      card('Permissions', h('div', { class: 'stack' }, editor.el, acc.role !== 'admin' ? h('div', { class: 'row' }, btn('Save permissions', async () => {
        await api.put(`/api/accounts/${acc.id}`, { ...acc, permissions: editor.value() }); toast('Permissions saved. Open sessions were signed out so the change applies now.'); reload();
      }, 'primary', 'check'), btn('Reset to role defaults', () => { editor.setRole(acc.role); }, 'ghost')) : null)),
      h('div', { class: 'stack' },
        card('Account', h('dl', { class: 'dl' }, h('dt', null, 'Username'), h('dd', null, acc.username), h('dt', null, 'Email'), h('dd', null, acc.email || '—'),
          h('dt', null, 'Created'), h('dd', null, acc.created_at ? fmt.date(acc.created_at.slice(0, 10)) : '—'), h('dt', null, 'Last sign-in'), h('dd', null, acc.last_login ? ago(acc.last_login) : 'Never'))),
        card('Security actions', h('div', { class: 'stack' },
          act(acc.has_login ? 'Reset password' : 'Give sign-in access', 'key', 'secondary', acc.has_login ? 'Reset password' : 'Give sign-in access',
            `Create a new temporary password for ${acc.name}? ${acc.has_login ? 'Their current sessions will be signed out.' : ''}`,
            async () => { const r = await api.post(`/api/accounts/${acc.id}/reset-password`); showCredentials(acc.name, r.username, r.temp_password, acc.email); }),
          acc.has_login ? act('Sign out everywhere', 'logout', 'secondary', 'Sign out everywhere', `End all of ${acc.name}'s sessions now?`, async () => { await api.post(`/api/accounts/${acc.id}/sign-out`); toast('All sessions ended'); reload(); }) : null,
          acc.has_login ? act('Remove sign-in', 'lock', 'secondary', 'Remove sign-in', `${acc.name} will no longer be able to sign in. The account and its history are kept.`, async () => { await api.post(`/api/accounts/${acc.id}/remove-login`); toast('Sign-in removed'); reload(); }) : null,
          act('Delete account', 'trash', 'danger', 'Delete account', `Delete ${acc.name}? This cannot be undone.`, async () => { await api.del(`/api/accounts/${acc.id}`); toast('Account deleted'); location.hash = '#/accounts'; }))),
        card('Recent activity', mine.length ? auditTable(mine) : empty('No activity recorded'), null, 'flush'))));
}

// ------------------------------------------------------------------ permission matrix (quick edits)
async function matrixPage() {
  const meta = await api.get('/api/accounts');
  const mods = Object.entries(meta.modules);
  const rows = meta.accounts.filter((x) => x.status === 'active');
  const save = async (acc, perms) => {
    try { await api.put(`/api/accounts/${acc.id}`, { ...acc, permissions: perms }); toast(`Saved ${acc.name}`); acc.perms = perms; } catch (e) { toast(e.message, 'err'); }
  };
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Permission matrix'), h('p', null, 'Change access for many people at once. Each change is saved immediately and signs that person out of open sessions.'))),
    card(null, h('div', { class: 'table-wrap' }, h('table', { class: 'tbl matrix' },
      h('thead', null, h('tr', null, h('th', null, 'Person'), h('th', null, 'Role'), mods.map(([, s]) => h('th', null, s.label)))),
      h('tbody', null, rows.map((acc) => h('tr', null,
        h('td', null, h('a', { class: 'row-link person', href: `#/accounts/u/${acc.id}` }, avatar(acc, 26), h('span', { class: 'name' }, acc.name))), h('td', null, badge(...ROLE[acc.role])),
        mods.map(([m, s]) => h('td', null, acc.role === 'admin' ? h('span', { class: 'muted small' }, 'Full access') : h('div', { class: 'row' },
          h('select', { onchange: (e) => { const p = JSON.parse(JSON.stringify(acc.perms)); p[m].level = e.target.value; if (p[m].level === 'none') p[m].download = false; save(acc, p); } },
            s.levels.map((l) => h('option', { value: l, selected: acc.perms[m].level === l }, LEVEL_LABEL[l]))),
          h('label', { class: 'row small', title: s.help.download }, h('input', { type: 'checkbox', checked: acc.perms[m].download, onchange: (e) => { const p = JSON.parse(JSON.stringify(acc.perms)); p[m].download = e.target.checked; save(acc, p); } }), '↓'))))))))), null, 'flush'),
    card('What each level allows', h('div', { class: 'g3' }, mods.map(([, s]) => h('div', null, h('h3', null, s.label), h('dl', { class: 'dl', style: { gridTemplateColumns: '90px 1fr', marginTop: '8px' } },
      ...Object.entries(s.help).flatMap(([k, t]) => [h('dt', null, k === 'download' ? 'Download' : LEVEL_LABEL[k]), h('dd', null, t)])))))));
}

// ------------------------------------------------------------------ audit log
function auditTable(rows) {
  return h('div', { class: 'table-wrap' }, h('table', { class: 'tbl dense' }, h('thead', null, h('tr', null, ['When', 'Who', 'Action', 'Account', 'Detail', 'IP'].map((x) => h('th', null, x)))),
    h('tbody', null, rows.map((r) => h('tr', { class: ['login_failed', 'login_blocked'].includes(r.action) ? 'row-orange' : '' }, h('td', { class: 'nowrap' }, ago(r.created_at)), h('td', null, r.actor || '—'),
      h('td', null, ACTION[r.action] || r.action), h('td', null, r.target || '—'), h('td', { class: 'small' }, r.detail || ''), h('td', { class: 'small muted' }, r.ip || ''))))));
}
async function auditPage() {
  const rows = await api.get('/api/accounts/audit?limit=500');
  return h('div', { class: 'stack' }, h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Audit log'), h('p', null, 'Sign-ins, failed attempts and every change to accounts and permissions (latest 500).'))),
    card(null, rows.length ? auditTable(rows) : empty('Nothing recorded yet'), null, 'flush'));
}
