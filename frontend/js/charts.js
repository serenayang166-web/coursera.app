// Dependency-free SVG/HTML charts. Palette: blue / orange / red / navy (+ lighter tints).
import { h, svg, fmt, tip, clear } from './ui.js';

export const COLORS = { blue: '#1D5FD1', orange: '#F28C28', red: '#D62839', navy: '#0F2A55', sky: '#6FA0E8', sand: '#F6B96B', wine: '#8F1D2B', grey: '#8A97A8' };
export const SERIES = [COLORS.blue, COLORS.orange, COLORS.red, COLORS.navy, COLORS.sky, COLORS.sand, COLORS.wine, COLORS.grey];
// 20 distinguishable line colours, anchored on the brand blue / orange / red / navy.
export const MANY = ['#1D5FD1', '#F28C28', '#D62839', '#0F2A55', '#3BA7C9', '#B5651D', '#7A3DB8', '#2E8B57', '#E85D9A', '#6B7A8F',
  '#9C1C2B', '#F6B96B', '#5C8DE8', '#4E342E', '#00897B', '#C2185B', '#8BC34A', '#283593', '#FF7043', '#455A64'];

function niceScale(min, max, count = 5) {
  if (max === min) max = min + 1;
  const step0 = (max - min) / count, mag = Math.pow(10, Math.floor(Math.log10(step0))), norm = step0 / mag;
  const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step, ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(10));
  return { lo, hi, ticks };
}

// A div that re-renders its content whenever its width changes.
function responsive(renderFn, minHeight) {
  const box = h('div', { class: 'chart-box', style: minHeight ? { minHeight: `${minHeight}px` } : null });
  let last = 0, raf = 0;
  const draw = () => { const w = Math.floor(box.clientWidth); if (w < 40 || w === last) return; last = w; clear(box).append(renderFn(w)); };
  const ro = new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(draw); });
  queueMicrotask(() => { if (box.isConnected || true) ro.observe(box); });
  box.redraw = () => { last = 0; draw(); };
  return box;
}

const legendOf = (series, hidden, toggle) => h('div', { class: 'legend' }, series.map((s, i) =>
  h('button', { type: 'button', class: `legend-item ${hidden.has(i) ? 'off' : ''}`, onclick: () => toggle(i), title: 'Click to show/hide' },
    h('span', { class: 'swatch', style: { background: s.color } }), s.name)));

// ---------------------------------------------------------------- line chart
export function lineChart({ labels, series, height = 260, yFormat = fmt.compact, xFormat = fmt.short, area = false, yMin, markers = [], legend = true, dashed = [], legendRight = false, onPick }) {
  series.forEach((s, i) => { s.color = s.color || SERIES[i % SERIES.length]; });
  const hidden = new Set();
  const wrap = h('div', { class: 'chart-wrap' });
  const box = responsive((W) => {
    const m = { l: 54, r: 14, t: 10, b: 26 }, iw = W - m.l - m.r, ih = height - m.t - m.b;
    const vis = series.filter((_, i) => !hidden.has(i));
    const vals = vis.flatMap((s) => s.data).filter((v) => v != null && isFinite(v));
    const lo0 = yMin != null ? yMin : Math.min(0, ...(vals.length ? vals : [0]));
    const sc = niceScale(lo0, Math.max(...(vals.length ? vals : [1])));
    const x = (i) => m.l + (labels.length <= 1 ? iw / 2 : (i * iw) / (labels.length - 1));
    const y = (v) => m.t + ih - ((v - sc.lo) / (sc.hi - sc.lo)) * ih;
    const g = svg('svg', { width: W, height, viewBox: `0 0 ${W} ${height}`, role: 'img' });
    for (const t of sc.ticks) {
      g.append(svg('line', { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: 'grid' }),
        svg('text', { x: m.l - 8, y: y(t) + 4, class: 'axis', 'text-anchor': 'end' }, yFormat(t)));
    }
    const every = Math.max(1, Math.ceil(labels.length / Math.max(2, Math.floor(iw / 70))));
    labels.forEach((l, i) => { if (i % every === 0) g.append(svg('text', { x: x(i), y: height - 6, class: 'axis', 'text-anchor': 'middle' }, xFormat(l))); });
    for (const mk of markers) {
      const i = labels.indexOf(mk.at); if (i < 0) continue;
      g.append(svg('line', { x1: x(i), x2: x(i), y1: m.t, y2: m.t + ih, class: 'marker-line' }),
        svg('text', { x: x(i) + 4, y: m.t + 11, class: 'marker-text' }, mk.text));
    }
    series.forEach((s, si) => {
      if (hidden.has(si)) return;
      let d = '', started = false, first = null, lastI = null;
      s.data.forEach((v, i) => {
        if (v == null || !isFinite(v)) { started = false; return; }
        d += `${started ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; started = true;
        if (first == null) first = i; lastI = i;
      });
      if (area && first != null) g.append(svg('path', { d: `${d}L${x(lastI)},${y(sc.lo)}L${x(first)},${y(sc.lo)}Z`, fill: s.color, opacity: 0.12 }));
      g.append(svg('path', { d, fill: 'none', stroke: s.color, 'stroke-width': 2.2, 'stroke-linejoin': 'round', 'stroke-dasharray': dashed.includes(si) || s.dashed ? '5 4' : null }));
      if (labels.length <= 80 && series.length <= 24) s.data.forEach((v, i) => { if (v != null && isFinite(v)) g.append(svg('circle', { cx: x(i), cy: y(v), r: 2.6, fill: s.color })); });
    });
    const guide = svg('line', { y1: m.t, y2: m.t + ih, class: 'guide', visibility: 'hidden' });
    const dots = svg('g', null);
    g.append(guide, dots);
    const hit = svg('rect', { x: m.l, y: m.t, width: iw, height: ih, fill: 'transparent' });
    hit.addEventListener('mousemove', (e) => {
      const r = hit.getBoundingClientRect();
      const i = Math.max(0, Math.min(labels.length - 1, Math.round(((e.clientX - r.left) / r.width) * (labels.length - 1))));
      guide.setAttribute('x1', x(i)); guide.setAttribute('x2', x(i)); guide.setAttribute('visibility', 'visible');
      clear(dots);
      const pts = [];
      series.forEach((s, si) => { if (hidden.has(si)) return; const v = s.data[i]; if (v == null) return;
        dots.append(svg('circle', { cx: x(i), cy: y(v), r: 4.5, fill: '#fff', stroke: s.color, 'stroke-width': 2 })); pts.push({ s, v }); });
      if (pts.length > 6) pts.sort((a, b) => b.v - a.v);
      const shown = pts.slice(0, 12).map(({ s, v }) => h('div', { class: 'tip-row' }, h('span', { class: 'swatch', style: { background: s.color } }), h('span', null, s.name), h('b', null, (s.format || yFormat)(v))));
      tip.show(h('div', null, h('div', { class: 'tip-title' }, fmt.date(labels[i]) === '–' ? labels[i] : fmt.date(labels[i])), shown, pts.length > 12 ? h('div', { class: 'muted' }, `+${pts.length - 12} more`) : null), e.clientX, e.clientY);
      hit.onclick = onPick ? () => onPick(labels[i]) : null;
    });
    hit.addEventListener('mouseleave', () => { guide.setAttribute('visibility', 'hidden'); clear(dots); tip.hide(); });
    g.append(hit);
    return g;
  }, height);
  const render = () => {
    clear(wrap);
    const lg = legend && series.length > 1 ? legendOf(series, hidden, (i) => { hidden.has(i) ? hidden.delete(i) : hidden.add(i); render(); }) : null;
    if (legendRight && lg) { lg.classList.add('side'); wrap.classList.add('lr'); wrap.append(box, lg); } else { if (lg) wrap.append(lg); wrap.append(box); }
    box.redraw();
  };
  render();
  return wrap;
}

// ---------------------------------------------------------------- bar chart (grouped / stacked)
export function barChart({ labels, series, height = 240, stacked = false, yFormat = fmt.compact, xFormat = (l) => l, legend = true, titleFormat }) {
  series.forEach((s, i) => { s.color = s.color || SERIES[i % SERIES.length]; });
  const wrap = h('div', { class: 'chart-wrap' });
  if (legend && series.length > 1) wrap.append(legendOf(series, new Set(), () => {}));
  wrap.append(responsive((W) => {
    const m = { l: 54, r: 10, t: 10, b: 28 }, iw = W - m.l - m.r, ih = height - m.t - m.b;
    const totals = labels.map((_, i) => (stacked ? series.reduce((a, s) => a + (s.data[i] || 0), 0) : Math.max(...series.map((s) => s.data[i] || 0))));
    const sc = niceScale(0, Math.max(1, ...totals));
    const y = (v) => m.t + ih - ((v - sc.lo) / (sc.hi - sc.lo)) * ih;
    const g = svg('svg', { width: W, height, viewBox: `0 0 ${W} ${height}`, role: 'img' });
    for (const t of sc.ticks) g.append(svg('line', { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: 'grid' }), svg('text', { x: m.l - 8, y: y(t) + 4, class: 'axis', 'text-anchor': 'end' }, yFormat(t)));
    const band = iw / labels.length, bw = Math.max(2, Math.min(40, band * 0.72 / (stacked ? 1 : series.length)));
    const every = Math.max(1, Math.ceil(labels.length / Math.max(2, Math.floor(iw / 64))));
    labels.forEach((l, i) => {
      const cx = m.l + band * i + band / 2;
      if (i % every === 0) g.append(svg('text', { x: cx, y: height - 8, class: 'axis', 'text-anchor': 'middle' }, xFormat(l)));
      let acc = 0;
      series.forEach((s, si) => {
        const v = s.data[i] || 0; if (!v) return;
        const bx = stacked ? cx - bw / 2 : cx - (bw * series.length) / 2 + si * bw;
        const top = stacked ? y(acc + v) : y(v), bh = stacked ? y(acc) - y(acc + v) : y(0) - y(v);
        acc += v;
        const r = svg('rect', { x: bx, y: top, width: bw - (stacked ? 0 : 1), height: Math.max(0, bh), fill: s.color, rx: 2 });
        r.addEventListener('mousemove', (e) => tip.show(h('div', null, h('div', { class: 'tip-title' }, titleFormat ? titleFormat(l) : fmt.date(l) === '–' ? l : fmt.date(l)), h('div', { class: 'tip-row' }, h('span', { class: 'swatch', style: { background: s.color } }), h('span', null, s.name), h('b', null, (s.format || yFormat)(v)))), e.clientX, e.clientY));
        r.addEventListener('mouseleave', () => tip.hide());
        g.append(r);
      });
    });
    return g;
  }, height));
  return wrap;
}

// ---------------------------------------------------------------- donut (share of a whole)
// Categorical slots in fixed order (validated: colour-blind safe on white). Slices beyond the palette fold into "Other".
export const CATEGORICAL = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2'];
export function donut({ items, size = 170, center, colors = CATEGORICAL, other = 'Other', otherColor = '#A3ACB9', onPick }) {
  let data = items.filter((d) => d.value > 0).sort((a, b) => b.value - a.value);
  if (data.length > colors.length) {
    const rest = data.slice(colors.length - 1);
    data = [...data.slice(0, colors.length - 1), { label: other, value: rest.reduce((a, d) => a + d.value, 0), other: true, members: rest.map((d) => d.label) }];
  }
  const total = data.reduce((a, d) => a + d.value, 0);
  data.forEach((d, i) => { d.color = d.color || (d.other ? otherColor : colors[i % colors.length]); });
  const wrap = h('div', { class: 'donut-wrap' });
  if (!total) { wrap.append(h('p', { class: 'muted small' }, 'No data in this period.')); return wrap; }
  const r = size / 2, ri = r * 0.62;
  const g = svg('svg', { width: size, height: size, viewBox: `0 0 ${size} ${size}`, role: 'img', class: 'donut' });
  const rows = [];
  let a0 = -Math.PI / 2;
  const pt = (rad, a) => [r + rad * Math.cos(a), r + rad * Math.sin(a)];
  data.forEach((d, i) => {
    const frac = d.value / total, a1 = a0 + frac * Math.PI * 2;
    let el;
    if (frac >= 0.9999) el = svg('circle', { cx: r, cy: r, r: (r + ri) / 2, fill: 'none', stroke: d.color, 'stroke-width': r - ri });
    else {
      const big = a1 - a0 > Math.PI ? 1 : 0, [x0, y0] = pt(r, a0), [x1, y1] = pt(r, a1), [x2, y2] = pt(ri, a1), [x3, y3] = pt(ri, a0);
      el = svg('path', { d: `M${x0},${y0} A${r},${r} 0 ${big} 1 ${x1},${y1} L${x2},${y2} A${ri},${ri} 0 ${big} 0 ${x3},${y3} Z`, fill: d.color, stroke: '#fff', 'stroke-width': 2 });
    }
    const pct = (100 * d.value) / total;
    const show = (e) => { el.classList.add('hot'); rows[i]?.classList.add('hot');
      tip.show(h('div', null, h('div', { class: 'tip-title' }, d.label), h('div', { class: 'tip-row' }, h('span', { class: 'swatch', style: { background: d.color } }), h('span', null, `${pct.toFixed(1)}%`), h('b', null, fmt.n(d.value))),
        d.members ? h('div', { class: 'muted small' }, d.members.slice(0, 8).join(', ') + (d.members.length > 8 ? '…' : '')) : null), e.clientX, e.clientY); };
    const hide = () => { el.classList.remove('hot'); rows[i]?.classList.remove('hot'); tip.hide(); };
    el.addEventListener('mousemove', show); el.addEventListener('mouseleave', hide);
    if (onPick && !d.other) { el.style.cursor = 'pointer'; el.addEventListener('click', () => onPick(d)); }
    g.append(el);
    d._show = show; d._hide = hide;
    a0 = a1;
  });
  g.append(svg('text', { x: r, y: r - 2, 'text-anchor': 'middle', class: 'donut-num' }, fmt.n(total)), svg('text', { x: r, y: r + 16, 'text-anchor': 'middle', class: 'donut-sub' }, center || 'total'));
  const legend = h('div', { class: 'donut-legend' }, data.map((d, i) => {
    const row = h('button', { type: 'button', class: 'dl-row', title: d.members ? d.members.join(', ') : d.label, onclick: () => { if (onPick && !d.other) onPick(d); } },
      h('span', { class: 'swatch', style: { background: d.color } }), h('span', { class: 'dl-label' }, d.label), h('b', null, fmt.n(d.value)), h('span', { class: 'dl-pct' }, `${((100 * d.value) / total).toFixed(1)}%`));
    rows[i] = row; return row;
  }));
  wrap.append(g, legend);
  return wrap;
}
