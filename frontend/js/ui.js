// Small DOM + UI toolkit (no dependencies). All text is inserted with textContent, so user data cannot inject HTML.
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  applyAttrs(el, attrs);
  append(el, children);
  return el;
}
export function svg(tag, attrs, ...children) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'class') el.setAttribute('class', v);
    else el.setAttribute(k, v);
  }
  append(el, children);
  return el;
}
function applyAttrs(el, attrs) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style' && typeof v === 'object') { for (const [sk, sv] of Object.entries(v)) { if (sv == null) continue; if (sk.startsWith('--')) el.style.setProperty(sk, sv); else el.style[sk] = sv; } }
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (['value', 'checked', 'disabled', 'selected', 'readOnly', 'multiple'].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
}
function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
}
export const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };

// ---------- formatting
const nf = new Intl.NumberFormat('en-AU');
export const fmt = {
  n: (v) => (v == null ? '–' : nf.format(Math.round(v))),
  compact: (v) => (v == null ? '–' : new Intl.NumberFormat('en-AU', { notation: 'compact', maximumFractionDigits: 1 }).format(v)),
  pct: (v, d = 1) => (v == null ? '–' : `${Number(v).toFixed(d)}%`),
  pp: (v) => (v == null ? '–' : `${v > 0 ? '+' : ''}${Number(v).toFixed(1)} pp`),
  change: (v) => (v == null ? '–' : `${v > 0 ? '+' : ''}${Number(v).toFixed(1)}%`),
  money: (v) => (v == null ? '–' : new Intl.NumberFormat('en-AU', { style: 'currency', currency: 'AUD', maximumFractionDigits: 0 }).format(v)),
  moneyK: (v) => (v == null ? '–' : '$' + new Intl.NumberFormat('en-AU', { notation: 'compact', maximumFractionDigits: 1 }).format(v)),
  date: (s) => (s ? new Date(s + (s.length === 10 ? 'T00:00:00' : '')).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' }) : '–'),
  short: (s) => (s ? new Date(s + (s.length === 10 ? 'T00:00:00' : '')).toLocaleDateString('en-AU', { day: 'numeric', month: 'short' }) : '–'),
  bytes: (n) => (n == null ? '–' : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB` : `${(n / 1048576).toFixed(1)} MB`),
  dmy: (s) => (s ? `${s.slice(8, 10)}-${s.slice(5, 7)}-${s.slice(0, 4)}` : '–'),
  ratio: (v) => (v == null ? '–' : Number(v).toFixed(2)),
  words: (s) => (s ? String(s).replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()) : '–'),
};
export const ago = (iso) => {
  if (!iso) return '–';
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return 'just now'; if (m < 60) return `${m} min ago`;
  if (m < 1440) return `${Math.round(m / 60)} h ago`; return `${Math.round(m / 1440)} d ago`;
};
export const todayIso = () => new Date().toISOString().slice(0, 10);

// ---------- icons (24x24 stroke icons)
const ICONS = {
  home: 'M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10',
  chart: 'M4 20V10M10 20V4M16 20v-8M22 20H2',
  board: 'M4 4h6v16H4zM14 4h6v9h-6z',
  users: 'M16 11a4 4 0 10-8 0 4 4 0 008 0zM4 21c0-4 4-6 8-6s8 2 8 6',
  plus: 'M12 5v14M5 12h14', edit: 'M4 20h4l10-10-4-4L4 16zM13 7l4 4', trash: 'M5 7h14M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3',
  upload: 'M12 16V4M7 9l5-5 5 5M4 20h16', download: 'M12 4v12M7 11l5 5 5-5M4 20h16', alert: 'M12 3l10 18H2zM12 10v5M12 18v.5',
  check: 'M4 12l5 5L20 6', x: 'M5 5l14 14M19 5L5 19', gear: 'M12 15a3 3 0 100-6 3 3 0 000 6zM19 12a7 7 0 00-.1-1.2l2-1.5-2-3.4-2.3 1a7 7 0 00-2-1.2L14.2 3h-4l-.4 2.7a7 7 0 00-2 1.2l-2.3-1-2 3.4 2 1.5A7 7 0 005 12c0 .4 0 .8.1 1.2l-2 1.5 2 3.4 2.3-1a7 7 0 002 1.2l.4 2.7h4l.4-2.7a7 7 0 002-1.2l2.3 1 2-3.4-2-1.5c.1-.4.1-.8.1-1.2z',
  flag: 'M5 21V4M5 4h12l-2 4 2 4H5', clock: 'M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2', arrow: 'M5 12h14M13 6l6 6-6 6',
  search: 'M11 18a7 7 0 100-14 7 7 0 000 14zM21 21l-5-5', logout: 'M10 4H4v16h6M15 8l4 4-4 4M19 12H9', key: 'M14 10a4 4 0 11-3.5 6L3 16v-3h3v-2h2l2.5-1A4 4 0 0114 10z',
  layers: 'M12 3l9 5-9 5-9-5zM3 13l9 5 9-5', shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z', db: 'M4 6c0-2 16-2 16 0v12c0 2-16 2-16 0zM4 12c0 2 16 2 16 0M4 6c0 2 16 2 16 0',
  up: 'M6 15l6-6 6 6', folder: 'M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z', file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  image: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9.5a1 1 0 100-.1', eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 100-6 3 3 0 000 6z', lock: 'M6 11h12v9H6zM9 11V8a3 3 0 016 0v3', grid: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z', list: 'M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01', link: 'M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1', down: 'M6 9l6 6 6-6', refresh: 'M20 11a8 8 0 10-2.3 5.7M20 4v7h-7',
};
export function icon(name, size = 18) {
  return svg('svg', { viewBox: '0 0 24 24', width: size, height: size, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: 'icon' },
    svg('path', { d: ICONS[name] || ICONS.flag }));
}

// ---------- small components
export const badge = (text, kind = 'neutral', title) => h('span', { class: `badge b-${kind}`, title }, text);
export const HEALTH = {
  healthy: ['On track', 'blue'], at_risk: ['At risk', 'orange'], critical: ['Critical', 'red'], on_hold: ['On hold', 'grey'], inactive: ['Inactive', 'grey'],
};
export const healthBadge = (hl, reasons) => badge(HEALTH[hl][0], HEALTH[hl][1], (reasons || []).join(' '));
export const progress = (pct, kind = 'blue') => h('div', { class: 'progress', title: `${Math.round(pct)}%` }, h('div', { class: `bar bg-${kind}`, style: { width: `${Math.max(0, Math.min(100, pct || 0))}%` } }));
export const btn = (label, onClick, kind = 'secondary', ic) => h('button', { class: `btn btn-${kind}`, type: 'button', onclick: onClick }, ic ? icon(ic, 16) : null, label);
export const spinner = (msg = 'Loading…') => h('div', { class: 'loading' }, h('div', { class: 'spin' }), msg);
export const empty = (title, text, action) => h('div', { class: 'empty' }, h('h3', null, title), text ? h('p', null, text) : null, action || null);
export const kpi = (label, value, sub, kind = 'blue', delta) => h('div', { class: `kpi k-${kind}` },
  h('div', { class: 'kpi-label' }, label), h('div', { class: 'kpi-value' }, value),
  sub != null ? h('div', { class: 'kpi-sub' }, sub) : null,
  delta != null ? h('div', { class: `kpi-delta ${delta > 0 ? 'up' : delta < 0 ? 'down' : ''}` }, delta > 0 ? '▲ ' : delta < 0 ? '▼ ' : '', fmt.change(Math.abs(delta)).replace('+', ''), ' vs prev') : null);
export const card = (title, body, actions, cls = '') => h('section', { class: `card ${cls}` },
  (title || actions) ? h('div', { class: 'card-head' }, h('h2', null, title), h('div', { class: 'card-actions' }, actions)) : null, body);

// ---------- toast / tooltip
export function toast(msg, kind = 'ok') {
  const t = h('div', { class: `toast t-${kind}` }, msg);
  document.getElementById('toasts').append(t);
  setTimeout(() => t.classList.add('out'), 3800);
  setTimeout(() => t.remove(), 4300);
}
export const tip = {
  show(html, x, y) {
    const el = document.getElementById('tooltip');
    clear(el); append(el, [html]); el.hidden = false;
    const w = el.offsetWidth, hgt = el.offsetHeight;
    el.style.left = `${Math.min(window.innerWidth - w - 8, x + 14)}px`;
    el.style.top = `${Math.min(window.innerHeight - hgt - 8, y + 14)}px`;
  },
  hide() { document.getElementById('tooltip').hidden = true; },
};

// ---------- modal & forms
export function modal({ title, body, actions, wide }) {
  const close = () => { back.remove(); document.removeEventListener('keydown', onKey); };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  const back = h('div', { class: 'modal-back', onmousedown: (e) => { if (e.target === back) close(); } },
    h('div', { class: `modal ${wide ? 'wide' : ''}`, role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
      h('div', { class: 'modal-head' }, h('h2', null, title), h('button', { class: 'icon-btn', onclick: close, 'aria-label': 'Close' }, icon('x'))),
      h('div', { class: 'modal-body' }, body), actions ? h('div', { class: 'modal-foot' }, actions(close)) : null));
  document.addEventListener('keydown', onKey);
  document.body.append(back);
  const first = back.querySelector('input,select,textarea'); if (first) first.focus();
  return close;
}
export function confirmDialog(title, message, onYes, yesLabel = 'Delete', kind = 'danger') {
  modal({ title, body: h('p', null, message), actions: (close) => [
    btn('Cancel', close), btn(yesLabel, async () => { close(); await onYes(); }, kind)] });
}
export function formModal({ title, fields, values = {}, onSubmit, submitLabel = 'Save', wide }) {
  fields = fields.filter(Boolean);
  const inputs = {};
  const form = h('form', { class: 'form-grid', onsubmit: (e) => e.preventDefault() });
  const errBox = h('div', { class: 'form-error', hidden: true });
  for (const f of fields) {
    if (f.section) { form.append(h('h3', { class: 'form-section' }, f.section)); continue; }
    let input;
    const v = values[f.name] ?? f.default ?? '';
    if (f.type === 'checks') {
      const sel = new Set((values[f.name] || []).map(String));
      const search = h('input', { placeholder: 'Filter…', class: 'checks-filter', oninput: () => { const q = search.value.toLowerCase(); list.querySelectorAll('label').forEach((l) => { l.hidden = q && !l.textContent.toLowerCase().includes(q); }); } });
      const list = h('div', { class: 'checks' }, (f.options || []).map((o) => o.group ? h('div', { class: 'checks-group' }, o.group)
        : h('label', null, h('input', { type: 'checkbox', value: o.value, checked: sel.has(String(o.value)) }), h('span', null, o.label), o.hint ? h('small', null, o.hint) : null)));
      input = h('div', { class: 'checks-wrap' }, (f.options || []).length > 8 ? search : null, list, (f.options || []).length ? null : h('small', { class: 'muted' }, f.emptyText || 'Nothing to choose from.'));
      input.getValue = () => [...list.querySelectorAll('input:checked')].map((i) => Number(i.value));
    } else if (f.type === 'swatches') {
      let cur = v || f.options[0];
      const hex = h('input', { value: cur, maxlength: 7, style: { width: '110px' }, oninput: () => { if (/^#[0-9a-fA-F]{6}$/.test(hex.value)) { cur = hex.value; mark(); } } });
      const sw = f.options.map((col) => h('button', { type: 'button', class: 'swatch-btn', style: { background: col }, title: col, onclick: () => { cur = col; hex.value = col; mark(); } }));
      const mark = () => sw.forEach((b) => b.classList.toggle('on', b.title.toLowerCase() === cur.toLowerCase()));
      mark();
      input = h('div', { class: 'swatches' }, sw, hex);
      input.getValue = () => cur;
    } else if (f.type === 'textarea') input = h('textarea', { rows: f.rows || 3, value: v });
    else if (f.type === 'select') input = h('select', null, ...f.options.map((o) => { const op = typeof o === 'object' ? o : { value: o, label: fmt.words(o) }; return h('option', { value: op.value ?? '', selected: String(op.value ?? '') === String(v ?? '') }, op.label); }));
    else if (f.type === 'checkbox') input = h('input', { type: 'checkbox', checked: !!(values[f.name] ?? f.default) });
    else input = h('input', { type: f.type || 'text', value: v, step: f.step || (f.type === 'number' ? 'any' : null), min: f.min, max: f.max, placeholder: f.placeholder, autocomplete: f.type === 'password' ? 'new-password' : 'off' });
    if (f.required) input.required = true;
    inputs[f.name] = input;
    form.append(h(['checks', 'swatches'].includes(f.type) ? 'div' : 'label', { class: `field ${f.wide ? 'wide' : ''} ${f.type === 'checkbox' ? 'check' : ''}` },
      f.type === 'checkbox' ? [input, h('span', null, f.label)] : [h('span', { class: 'field-label' }, f.label, f.required ? ' *' : ''), input],
      f.help ? h('small', null, f.help) : null));
  }
  const collect = () => {
    const out = {};
    for (const f of fields) {
      if (f.section) continue;
      const el = inputs[f.name];
      if (el.getValue) out[f.name] = el.getValue();
      else if (f.type === 'checkbox') out[f.name] = el.checked;
      else if (f.type === 'number') out[f.name] = el.value === '' ? null : Number(el.value);
      else if (f.type === 'select' && f.numeric) out[f.name] = el.value === '' ? null : Number(el.value);
      else out[f.name] = el.value === '' ? null : el.value;
    }
    return out;
  };
  return modal({ title, wide, body: [form, errBox], actions: (close) => [btn('Cancel', close), btn(submitLabel, async (e) => {
    if (!form.reportValidity()) return;
    const b = e.currentTarget; b.disabled = true; errBox.hidden = true;
    try { await onSubmit(collect()); close(); } catch (err) { errBox.textContent = err.message; errBox.hidden = false; b.disabled = false; }
  }, 'primary')] });
}

// ---------- sortable table
export function table({ columns, rows, onRow, rowHref, emptyText = 'Nothing here yet.', sort: initialSort, dense, rowClass }) {
  let sortKey = initialSort?.key, dir = initialSort?.dir || 'desc';
  const wrap = h('div', { class: 'table-wrap' });
  const draw = () => {
    let data = rows.slice();
    const col = columns.find((c) => c.key === sortKey);
    if (col) data.sort((a, b) => {
      const va = col.sortValue ? col.sortValue(a) : a[col.key], vb = col.sortValue ? col.sortValue(b) : b[col.key];
      if (va == null && vb == null) return 0; if (va == null) return 1; if (vb == null) return -1;
      return (typeof va === 'string' ? va.localeCompare(vb) : va - vb) * (dir === 'asc' ? 1 : -1);
    });
    clear(wrap);
    if (!data.length) { wrap.append(h('div', { class: 'empty small' }, emptyText)); return; }
    wrap.append(h('table', { class: `tbl ${dense ? 'dense' : ''}` },
      h('thead', null, h('tr', null, columns.map((c) => h('th', { class: `${c.align || ''} ${c.sortable === false ? '' : 'sortable'} ${c.key === sortKey ? 'sorted' : ''}`, style: c.width ? { width: c.width } : null,
        onclick: c.sortable === false ? null : () => { dir = sortKey === c.key && dir === 'desc' ? 'asc' : 'desc'; sortKey = c.key; draw(); } },
        c.label, c.key === sortKey ? (dir === 'asc' ? ' ▲' : ' ▼') : '')))),
      h('tbody', null, data.map((r) => h('tr', { class: `${onRow || rowHref ? 'clickable' : ''} ${rowClass ? rowClass(r) : ''}`,
        onclick: (e) => { if (e.target.closest('a,button,input,select,textarea,label')) return; if (onRow) onRow(r); else if (rowHref) location.hash = rowHref(r).replace(/^#/, ''); } },
        columns.map((c, ci) => { const content = c.render ? c.render(r) : (r[c.key] ?? '–'); return h('td', { class: c.align || '' }, ci === 0 && rowHref ? h('a', { class: 'row-link', href: rowHref(r) }, content) : content); }))))));
  };
  draw();
  return wrap;
}
export function tabs(items, active, onChange) {
  return h('div', { class: 'tabs', role: 'tablist' }, items.map(([key, label, count]) => h('button', { class: `tab ${key === active ? 'active' : ''}`, role: 'tab', 'aria-selected': key === active, onclick: () => onChange(key) },
    label, count != null ? h('span', { class: 'tab-count' }, count) : null)));
}
export function segmented(options, value, onChange) {
  return h('div', { class: 'segmented' }, options.map(([v, label]) => h('button', { type: 'button', class: v === value ? 'on' : '', onclick: () => onChange(v) }, label)));
}
export function download(filename, blob) {
  const a = h('a', { href: URL.createObjectURL(blob), download: filename });
  document.body.append(a); a.click(); a.remove();
}

// ---------- people
export const initials = (name) => (name || '?').split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase();
const AV_COLORS = ['#1D5FD1', '#F28C28', '#D62839', '#0F2A55', '#3BA7C9', '#7A3DB8', '#2E8B57', '#B5651D'];
export const avatarColor = (id) => AV_COLORS[Math.abs(Number(id) || 0) % AV_COLORS.length];
export const avatar = (p, size = 26) => h('span', { class: 'av', title: p.name || '', style: { width: `${size}px`, height: `${size}px`, fontSize: `${Math.round(size * 0.4)}px`, background: avatarColor(p.id) } }, initials(p.name));
export function people(list, max = 4, size = 26, withNames = false) {
  if (!list || !list.length) return h('span', { class: 'muted small' }, 'Unassigned');
  if (withNames && list.length <= 2) return h('span', { class: 'people named' }, list.map((p) => h('span', { class: 'person' }, avatar(p, size), p.name)));
  return h('span', { class: 'people', title: list.map((p) => p.name).join(', ') }, list.slice(0, max).map((p) => avatar(p, size)), list.length > max ? h('span', { class: 'av more', style: { width: `${size}px`, height: `${size}px` } }, `+${list.length - max}`) : null);
}
