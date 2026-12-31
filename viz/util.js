// Small helpers: constants, formatting, DOM, fetch. No page state here.
const nf = new Intl.NumberFormat('en-US');
const pf = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Numbers the spec names (PLAN.md "Visualiser", brief "Click flow").
export const K = {
  DEBOUNCE_MS: 300, HEALTH_TRIES: 5, HEALTH_GAP_MS: 800, RECONNECT_MS: 2000, POLL_MS: 5000,
  APPLY_REFETCH_MS: 1000, RESULT_WINDOW: 10000, LOG_MAX: 50, PAGE_SIZE: 15, HIGHLIGHT_MS: 2000,
};

export const $ = (id) => document.getElementById(id);
export const num = (n) => (n == null ? '–' : nf.format(Math.round(n)));
export const price = (n) => (n == null ? '–' : '₹' + pf.format(n));
export const eta = (s) => (s == null ? '–' : Math.round(s) + 's');
export const score = (s) => (s == null ? '–' : Number(s).toFixed(3));
export const plural = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`;
export const bytes = (n) => {
  if (n == null) return '–';
  const u = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i ? n.toFixed(1) : String(n)) + ' ' + u[i];
};

// h('li', {class: 'x', text: 'hi', 'data-a': 1}, child, child)
export function h(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids.flat().filter((k) => k != null));
  return e;
}

// Reduced motion is read live: the user can flip the OS setting while the page is open.
const mq = matchMedia('(prefers-reduced-motion: reduce)');
export const motion = { reduce: mq.matches };
const motionListeners = [];
mq.addEventListener('change', (e) => { motion.reduce = e.matches; motionListeners.forEach((f) => f()); });
export const onMotionChange = (f) => motionListeners.push(f);

// Set text and mark it "just changed" with the accent. CSS animates the mark, or keeps it static under reduced motion.
export function setText(el, text) {
  text = String(text);
  if (el.textContent === text) return;
  el.textContent = text;
  el.classList.remove('flash');
  void el.offsetWidth;
  el.classList.add('flash');
  clearTimeout(el._flashTimer);
  el._flashTimer = setTimeout(() => el.classList.remove('flash'), K.HIGHLIGHT_MS);
}

// Show or hide a message element (errors, upload and apply notes). Skips the write when nothing changed,
// so a role="alert" is not announced again.
export function setMsg(id, msg) {
  const el = $(id);
  if (el.textContent === (msg || '') && el.hidden === !msg) return;
  el.hidden = !msg;
  el.textContent = msg || '';
}

// Sequence guard: `const ok = guard(); await ...; if (!ok()) return;` drops responses from superseded calls.
export function sequence() {
  let n = 0;
  return () => { const mine = ++n; return () => mine === n; };
}

// Fetch JSON; throws Error(message) using the body's `error` field.
export async function api(method, url, body) {
  let res;
  try {
    const opts = { method, headers: {} };
    if (body instanceof FormData) opts.body = body;
    else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers['content-type'] = 'application/json'; }
    res = await fetch(url, opts);
  } catch (e) {
    throw new Error('Cannot reach the server: ' + e.message);
  }
  let data = null;
  try { data = await res.json(); } catch { /* non-JSON body */ }
  if (!res.ok) throw new Error((data && data.error) || `HTTP ${res.status}`);
  return data;
}
// GET that records its error in `errs` and returns null, for screens that load several endpoints at once.
export const tryGet = (errs) => async (path) => {
  try { return await api('GET', path); } catch (e) { errs.push(e.message); return null; }
};

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
