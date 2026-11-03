// Pure calculations over the /api/coursera/data matrix (shared by All Courses and All Specialisations).
export const METRICS = ['visitors', 'enrollments', 'starters', 'completions'];
export const rate = (n, d) => (n != null && d ? (100 * n) / d : null);

// index of the last real data point for entity e at or before date index i
export function lastReal(e, i) { for (let k = i; k >= 0; k--) if (e.has[k]) return k; return -1; }

export function rowAt(e, i) {
  const j = lastReal(e, i);
  if (j < 0) return null;
  const k = lastReal(e, j - 1);
  const cur = Object.fromEntries(METRICS.map((m) => [m, e.cum[m][j]]));
  const prev = k >= 0 ? Object.fromEntries(METRICS.map((m) => [m, e.cum[m][k]])) : null;
  const rates = (c) => ({ started: rate(c.starters, c.enrollments), completed: rate(c.completions, c.enrollments), conversion: rate(c.enrollments, c.visitors) });
  const rc = rates(cur), rp = prev ? rates(prev) : null;
  const d = (m) => (cur[m] == null ? null : cur[m] - (prev ? prev[m] || 0 : 0));
  return { e, j, k, cur, prev, rates: rc, prevRates: rp, delta: Object.fromEntries(METRICS.map((m) => [m, d(m)])),
    rateDelta: rp ? { started: diff(rc.started, rp.started), completed: diff(rc.completed, rp.completed), conversion: diff(rc.conversion, rp.conversion) } : null };
}
const diff = (a, b) => (a == null || b == null ? null : a - b);

export function totalsAt(entities, i) {
  const rows = entities.map((e) => rowAt(e, i)).filter(Boolean);
  const sum = (f) => rows.reduce((a, r) => a + (f(r) || 0), 0);
  const cur = Object.fromEntries(METRICS.map((m) => [m, sum((r) => r.cur[m])]));
  const prev = Object.fromEntries(METRICS.map((m) => [m, sum((r) => (r.prev ? r.prev[m] : 0))]));
  const delta = Object.fromEntries(METRICS.map((m) => [m, cur[m] - prev[m]]));
  const rates = (c) => ({ started: rate(c.starters, c.enrollments), completed: rate(c.completions, c.enrollments), conversion: rate(c.enrollments, c.visitors) });
  const rc = rates(cur), rp = rates(prev);
  return { cur, prev, delta, rates: rc, rateDelta: { started: diff(rc.started, rp.started), completed: diff(rc.completed, rp.completed), conversion: diff(rc.conversion, rp.conversion) }, n: rows.length };
}

// date indexes with at least one real data point
export function realDates(m) { return m.dates.map((d, i) => i).filter((i) => m.entities.some((e) => e.has[i])); }
