import { h, fmt, card, btn, badge, kpi, toast, formModal } from '../ui.js';
import { api } from '../api.js';

export async function adminPage(ctx) {
  if (!ctx.isAdmin()) return ctx.shell('', null, h('div', { class: 'err-box' }, 'Administrators only.'));
  const s = await api.get('/api/admin/system');
  const act = (scope, action, label, kind, warn) => btn(label, () => formModal({ title: label, submitLabel: 'Continue', fields: [
    { name: 'confirm', label: `${warn} Type CONFIRM to proceed.`, required: true, wide: true }],
  onSubmit: async (v) => { await api.post('/api/admin/demo', { scope, action, confirm: v.confirm }); toast('Done'); window.dispatchEvent(new HashChangeEvent('hashchange')); } }), kind);
  const C = s.counts;
  return ctx.shell('', null, h('div', { class: 'stack' },
    h('div', { class: 'page-head' }, h('div', null, h('h1', null, 'Administration'), h('p', null, 'System status and data management.'))),
    h('div', { class: 'g4' }, kpi('Database', s.database === 'pg' ? 'PostgreSQL' : 'SQLite', s.database === 'pg' ? 'production' : 'local development', 'navy'),
      kpi('Courses', C.cs_courses, `${fmt.n(C.cs_weekly)} weekly rows`, 'blue'), kpi('Specialisations', C.cs_specs, `${C.cs_spec_snapshots} PDF snapshots`, 'orange'),
      kpi('Executive reports', C.cs_reports, `${fmt.bytes(C.report_bytes)} of Word/PDF files`, 'red')),
    card('AI features', h('p', { style: { margin: 0 } }, s.ai_enabled ? [badge('Enabled', 'blue'), ` Model ${s.ai_model}`] : [badge('Not configured', 'grey'), ' Set ANTHROPIC_API_KEY in Railway → Variables to enable AI PDF reading and AI insights.'])),
    card('Coursera data', h('div', { class: 'stack' }, h('p', { class: 'muted', style: { margin: 0 } }, 'Coursera data started from the bundled 2025 and 2026 exports (Cyber Security courses only). Reloading restores that starting point. Generated executive reports are kept.'),
      h('div', { class: 'row wrap' }, act('coursera', 'clear', 'Clear all Coursera data', 'danger', 'Delete all courses, weekly data, specialisations and snapshots?'),
        act('coursera', 'load', 'Reload bundled Coursera data', 'secondary', 'Re-import the bundled 2025/2026 files and recreate the specialisation list (only when Coursera data is empty).')))),
    card('Accounts', h('p', { style: { margin: 0 } }, 'Create accounts, issue passwords and set what each person can view, edit or download in ', h('a', { href: '#/accounts' }, 'Accounts & permissions'), '.'))));
}
