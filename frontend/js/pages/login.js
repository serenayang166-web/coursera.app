import { h, icon } from '../ui.js';
import { api, session } from '../api.js';

export function loginPage(onDone) {
  const err = h('div', { class: 'form-error', hidden: true });
  const u = h('input', { name: 'username', autocomplete: 'username', required: true, autofocus: true }), p = h('input', { name: 'password', type: 'password', autocomplete: 'current-password', required: true });
  const submit = h('button', { class: 'btn btn-primary', style: { width: '100%', justifyContent: 'center', padding: '11px' } }, 'Sign in');
  const form = h('form', { class: 'stack', onsubmit: async (e) => {
    e.preventDefault(); submit.disabled = true; err.hidden = true;
    try { const r = await api.post('/api/auth/login', { username: u.value, password: p.value }); session.token = r.token; session.user = r.user; location.hash = '#/'; await onDone(); }
    catch (ex) { err.textContent = ex.message; err.hidden = false; submit.disabled = false; }
  } },
  h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Username'), u), h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Password'), p), err, submit);
  return h('div', { class: 'login-wrap' },
    h('div', { class: 'login-art' }, h('div', { class: 'login-logo' }, h('img', { src: '/img/logo.png', alt: 'Macquarie University Cyber Skills Academy' })),
      h('h1', null, 'Cyber Skills Academy'), h('p', null, 'The internal workspace for monitoring Cyber Skills Academy courses and specialisations on Coursera.'),
      h('ul', null, ['Coursera enrolment, completion and conversion trends', 'Specialisation figures straight from the dashboard PDFs', 'Executive reports in Word and PDF']
        .map((t) => h('li', null, icon('check', 18), t)))),
    h('div', { class: 'login-form' }, h('div', { class: 'login-box' }, h('h2', null, 'Sign in'), h('p', { class: 'muted', style: { margin: '0 0 22px' } }, 'Internal use only. Access is provided by your administrator.'), form)));
}
