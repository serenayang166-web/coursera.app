// Thin fetch wrapper: attaches the JWT, parses JSON, and signals session expiry.
const KEY = 'csahub.token';
let memoryToken = null; // fallback when the browser blocks localStorage
export const session = {
  get token() { try { return localStorage.getItem(KEY) ?? memoryToken; } catch { return memoryToken; } },
  set token(v) { memoryToken = v || null; try { v ? localStorage.setItem(KEY, v) : localStorage.removeItem(KEY); } catch { /* storage blocked */ } },
  user: null,
};
let onExpired = () => {};
export const setExpiredHandler = (fn) => { onExpired = fn; };

async function request(method, path, body, opts = {}) {
  const headers = {};
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  let payload;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  const res = await fetch(path, { method, headers, body: payload });
  if (opts.blob && res.ok) return res.blob();
  let data = null;
  try { data = await res.json(); } catch { /* empty */ }
  if (res.status === 401 && !path.includes('/auth/login')) { onExpired(); throw new Error(data?.error || 'Session expired.'); }
  if (!res.ok) throw new Error(data?.error || `Request failed (${res.status})`);
  return data;
}
export const api = {
  get: (p) => request('GET', p), post: (p, b) => request('POST', p, b ?? {}), put: (p, b) => request('PUT', p, b ?? {}),
  patch: (p, b) => request('PATCH', p, b ?? {}), del: (p) => request('DELETE', p), blob: (p) => request('GET', p, undefined, { blob: true }),
  upload: (p, form) => request('POST', p, form),
};
export const qs = (o) => { const p = new URLSearchParams(); for (const [k, v] of Object.entries(o)) if (v != null && v !== '') p.set(k, v); const s = p.toString(); return s ? `?${s}` : ''; };
