/* Elasticsearch Visualizer: plain ES modules, no build step. Talks only to its own origin.

Element ids used by tests/clickflow.mjs (all stable):
  Header:    health-pill node-count doc-count refresh-btn
  Tabs:      tab-index tab-search tab-analytics tab-cluster   panels: panel-index panel-search panel-analytics panel-cluster
  Index:     status ws-state tile-detected tile-valid tile-indexed tile-failed tile-dps tile-eta progress-bar progress-fill
             progress-line last-error index-form batch-size shards replicas refresh shard-note upload-btn file-input start-btn
             pause-btn resume-btn reset-btn reset-confirm reset-confirm-text reset-confirm-yes reset-confirm-no control-error
             dataset-line upload-msg chart-throughput
  Inverted:  analyze-input analyze-btn analyze-error tokens postings match-plane matching sample-docs tip-inverted
  Live set.: live-replicas live-refresh apply-btn live-msg live-error
  Search:    search-form q search-btn modes mode-fulltext mode-fuzzy mode-prefix mode-exact chip-samsung-mobile chip-prestige
             chip-samsng chip-face-wash chip-electronics f-category f-brand brand-list f-pmin f-pmax f-rating f-sort search-stats
             search-error results results-empty prev-btn next-btn page-label inspect-explanation inspect-endpoint inspect-json
             shard-rows shard-rows-empty tip-shards
  Analytics: analytics-refresh analytics-error chart-categories chart-brands chart-prices chart-ratings chart-latency chart-session
  Cluster:   cluster-refresh cluster-error c-name c-health c-nodes c-active c-primary c-unassigned c-docs c-store c-heap
             shard-tree shard-tree-empty mapping-json settings-json
  Log:       log (aria-live="polite")
*/
import { $, K, h, num, price, eta, score, plural, bytes, setText, setMsg, sequence, api, tryGet, sleep } from './util.js';
import { draw } from './charts.js';
import { glyphRow, LONGEST } from './glyphs.js';

const BUSY = ['preparing', 'running', 'paused'];
const state = {
  status: 'idle', pausePending: false, busy: new Set(), snap: null, dataset: null,
  gotFrame: false, frames: 0, wsUp: false, prevStatus: null,
  liveBase: { replicas: 0, refresh_interval: '1s' }, // what the Live settings inputs were last filled with
};
const showError = setMsg;

// ---------- action log ----------
function log(msg) {
  const ol = $('log');
  ol.prepend(h('li', { class: 'enter', text: `${new Date().toLocaleTimeString('en-GB')}  ${msg}` }));
  while (ol.children.length > K.LOG_MAX) ol.lastChild.remove();
}
// Run an action: disable its button while in flight, show its error next to the control, never touch old state on failure.
async function act(btnId, errId, label, fn) {
  if (state.busy.has(btnId)) return;
  state.busy.add(btnId); updateButtons();
  showError(errId, '');
  try { return await fn(); }
  catch (e) { showError(errId, e.message); log(`${label} failed: ${e.message}`); }
  finally { state.busy.delete(btnId); updateButtons(); }
}

// ---------- tabs ----------
const TABS = ['index', 'search', 'analytics', 'cluster'];
function selectTab(name, focus) {
  for (const t of TABS) {
    const on = t === name;
    $('tab-' + t).setAttribute('aria-selected', on);
    $('tab-' + t).tabIndex = on ? 0 : -1;
    $('panel-' + t).hidden = !on;
  }
  if (focus) $('tab-' + name).focus();
  if (name === 'analytics') loadAnalytics();
  if (name === 'cluster') loadCluster();
  if (name === 'search') loadFacets();
}
TABS.forEach((t, i) => {
  $('tab-' + t).addEventListener('click', () => selectTab(t));
  $('tab-' + t).addEventListener('keydown', (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (step) { e.preventDefault(); selectTab(TABS[(i + step + TABS.length) % TABS.length], true); }
    else if (e.key === 'Home') { e.preventDefault(); selectTab(TABS[0], true); }
    else if (e.key === 'End') { e.preventDefault(); selectTab(TABS.at(-1), true); }
  });
});

// ---------- tooltips: real elements, shown on hover and focus, Escape dismisses ----------
document.querySelectorAll('.tip').forEach((b) => {
  const tip = $(b.getAttribute('aria-describedby')), show = () => { tip.hidden = false; }, hide = () => { tip.hidden = true; };
  b.addEventListener('mouseenter', show); b.addEventListener('focus', show);
  b.addEventListener('mouseleave', hide); b.addEventListener('blur', hide);
  b.addEventListener('keydown', (e) => { if (e.key === 'Escape') hide(); });
});

// ---------- header: health, index stats ----------
const healthSeq = sequence(), infoSeq = sequence();
function renderHealth(hd) {
  const up = !!(hd && hd.connected), pill = $('health-pill');
  pill.className = 'pill health-' + (up ? hd.status : 'disconnected');
  setText(pill, up ? hd.status : 'Disconnected');
  $('node-count').textContent = up ? plural(hd.nodes, 'node', 'nodes') : '– nodes';
  pill.title = !up && hd && hd.error ? hd.error : 'Green: every shard copy is placed. Yellow: a replica has no node to go to. Red: a primary shard is missing.';
  if (!up) { setText($('doc-count'), 'products (– docs)'); $('shard-note').hidden = true; }
}
async function loadHealth() {
  const ok = healthSeq();
  let hd = null;
  try { hd = await api('GET', '/api/health'); } catch { /* shown as Disconnected */ }
  if (ok()) renderHealth(hd);
  return hd;
}
async function loadHealthWithRetry() {
  for (let i = 0; i < K.HEALTH_TRIES; i++) {
    const hd = await loadHealth();
    if (hd && hd.connected) return;
    if (i < K.HEALTH_TRIES - 1) await sleep(K.HEALTH_GAP_MS);
  }
}
// fill: also write the Live settings inputs from the server (on load, and when a run ends).
async function loadIndexInfo(fill = false) {
  const ok = infoSeq();
  try {
    const [st, se] = await Promise.all([api('GET', '/api/index/stats'), api('GET', '/api/index/settings')]);
    if (!ok()) return;
    setText($('doc-count'), `products (${num(st.doc_count)} docs)`);
    $('shard-note').hidden = !st.exists;
    if (fill && se.exists) fillLive({ replicas: se.number_of_replicas, refresh_interval: se.refresh_interval });
  } catch { /* keep the previous header on a poll failure */ }
}
function fillLive(vals) {
  for (const [k, v] of Object.entries(vals)) { $(k === 'replicas' ? 'live-replicas' : 'live-refresh').value = v; state.liveBase[k] = v; }
}
async function loadDataset() {
  try {
    state.dataset = await api('GET', '/api/dataset/info');
    renderDataset(state.dataset); renderTiles(state.snap);
  } catch (e) { $('dataset-line').textContent = 'Dataset: ' + e.message; }
}
function renderDataset(d) {
  $('dataset-line').textContent = d.exists
    ? `Dataset: ${num(d.total_records)} records, ${num(d.valid_unique)} valid unique, ${bytes(d.size_bytes)}` + (d.errors_sample && d.errors_sample.length ? `. First problems: ${d.errors_sample.slice(0, 3).join('; ')}` : '')
    : 'Dataset: no file';
}

// ---------- indexing snapshot: rendering ----------
function updateButtons() {
  const s = state.status, b = state.busy;
  $('start-btn').disabled = !['idle', 'completed', 'error', 'paused'].includes(s) || b.has('start-btn');
  $('pause-btn').disabled = s !== 'running' || state.pausePending || b.has('pause-btn');
  $('resume-btn').disabled = s !== 'paused' || b.has('resume-btn');
  $('reset-btn').disabled = b.has('reset-btn');
  $('upload-btn').disabled = BUSY.includes(s) || b.has('upload-btn');
  for (const id of ['start-btn', 'pause-btn', 'resume-btn', 'reset-btn', 'upload-btn']) $(id).classList.toggle('busy', b.has(id));
}
const EMPTY = { status: 'idle', total_detected: 0, total_valid: 0, indexed: 0, failed: 0, percent: 0, docs_per_second: 0, eta_seconds: null, current_batch: 0, total_batches: 0, elapsed_seconds: 0, throughput_history: [], last_error: null };
function renderTiles(s) { // Detected / Valid unique fall back to the dataset numbers while idle
  s = s || EMPTY;
  const d = state.dataset, idle = s.status === 'idle';
  setText($('tile-detected'), num(idle && d ? d.total_records : s.total_detected));
  setText($('tile-valid'), num(idle && d ? d.valid_unique : s.total_valid));
}
function renderSnapshot(s) {
  renderTiles(s);
  setText($('tile-indexed'), num(s.indexed));
  setText($('tile-failed'), num(s.failed));
  setText($('tile-dps'), num(s.docs_per_second));
  setText($('tile-eta'), eta(s.eta_seconds));
  const pct = Math.max(0, Math.min(100, s.percent));
  $('progress-fill').style.width = pct + '%';
  $('progress-bar').setAttribute('aria-valuenow', pct);
  $('progress-bar').setAttribute('aria-valuetext', pct + '%');
  $('progress-line').textContent = `Batch ${num(s.current_batch)}/${num(s.total_batches)} · ${pct}% · elapsed ${Math.round(s.elapsed_seconds)}s`;
  showError('last-error', s.last_error ? 'Last error: ' + s.last_error : '');
  const hist = s.throughput_history || [];
  draw('chart-throughput', 'line', hist.map((p) => p.t.toFixed(1)), hist.map((p) => p.dps), { label: 'Throughput, docs per second', fill: true, xtitle: 'seconds of indexing', ytitle: 'docs/sec', live: true });
  $('status').className = 'badge s-' + s.status;
  setText($('status'), s.status);
}
// Every snapshot (WebSocket frame or action response) comes here: state, render, then side effects of a status change.
function onSnapshot(s) {
  state.snap = s;
  if (s.status !== 'running') state.pausePending = false;
  state.status = s.status;
  renderSnapshot(s);
  updateButtons();
  if (s.status === state.prevStatus) return;
  const was = state.prevStatus; state.prevStatus = s.status;
  if (was !== null || s.status !== 'idle') log(`Status: ${s.status}` + (s.status === 'completed' ? ` (${num(s.indexed)} indexed, ${num(s.failed)} failed)` : ''));
  if (['completed', 'idle', 'error'].includes(s.status)) { loadIndexInfo(true); refreshAfterIndexChange(); }
  else if (s.status === 'preparing') refreshAfterIndexChange();
  else if (was === 'preparing') loadIndexInfo();
}
function refreshAfterIndexChange() {
  loadIndexInfo(); loadHealth(); loadFacets(true);
  if (!$('panel-cluster').hidden) loadCluster();
  if (!$('panel-analytics').hidden) loadAnalytics();
}

// ---------- websocket ----------
function connectWs() {
  const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/indexing');
  ws.onopen = () => { state.wsUp = true; $('ws-state').textContent = 'Live updates: connected'; log('WebSocket connected'); };
  ws.onmessage = (m) => {
    let s;
    try { s = JSON.parse(m.data); } catch { return; } // ignore a malformed frame
    state.gotFrame = true;
    state.frames++;
    onSnapshot(s);
  };
  ws.onclose = () => {
    $('ws-state').textContent = 'Live updates: reconnecting…';
    if (state.wsUp) log('WebSocket disconnected, retrying every 2 s');
    state.wsUp = false;
    setTimeout(connectWs, K.RECONNECT_MS);
  };
  ws.onerror = () => ws.close();
}

// ---------- index actions ----------
async function indexAction(btnId, path, label, body) {
  const framesBefore = state.frames;
  const snap = await act(btnId, 'control-error', label, () => api('POST', path, body));
  if (!snap) return;
  // a WebSocket frame that arrived while the request was in flight is newer than this response: keep it
  if (state.frames !== framesBefore) return;
  if (btnId === 'pause-btn' && snap.status === 'running') { state.pausePending = true; log('Pause requested: stops after the current batch'); }
  onSnapshot(snap);
}
$('start-btn').addEventListener('click', () => {
  const body = { batch_size: Number($('batch-size').value), shards: Number($('shards').value), replicas: Number($('replicas').value), refresh_interval: $('refresh').value.trim() };
  log(`Start: batch ${body.batch_size}, ${body.shards} shards, ${body.replicas} replicas, refresh ${body.refresh_interval}`);
  indexAction('start-btn', '/api/index/start', 'Start', body);
});
$('pause-btn').addEventListener('click', () => indexAction('pause-btn', '/api/index/pause', 'Pause'));
$('resume-btn').addEventListener('click', () => { log('Resume'); indexAction('resume-btn', '/api/index/resume', 'Resume'); });
$('reset-btn').addEventListener('click', () => { $('reset-confirm').hidden = false; $('reset-confirm-no').focus(); });
$('reset-confirm-no').addEventListener('click', () => { $('reset-confirm').hidden = true; $('reset-btn').focus(); });
$('reset-confirm-yes').addEventListener('click', async () => {
  $('reset-confirm').hidden = true;
  log('Reset index');
  await indexAction('reset-btn', '/api/index/reset', 'Reset');
  $('reset-btn').focus();
});
$('reset-confirm').addEventListener('keydown', (e) => { if (e.key === 'Escape') $('reset-confirm-no').click(); });

$('upload-btn').addEventListener('click', () => $('file-input').click());
$('file-input').addEventListener('change', async () => {
  const f = $('file-input').files[0];
  if (!f) return;
  const fd = new FormData(); fd.append('file', f);
  setMsg('upload-msg', '');
  const d = await act('upload-btn', 'control-error', 'Upload', () => api('POST', '/api/dataset/upload', fd));
  $('file-input').value = '';
  if (!d) return;
  state.dataset = d; renderDataset(d); renderTiles(state.snap);
  setMsg('upload-msg', `Uploaded ${f.name}: ${num(d.total_records)} records, ${num(d.valid_unique)} valid unique.`);
  log(`Uploaded ${f.name}: ${num(d.valid_unique)} valid unique of ${num(d.total_records)}`);
});

// ---------- inverted index ----------
// Shift the token block onto the page's 24 px grid (lines at 24k, so a cell starts at 24k + 1).
// Uses offsets, not getBoundingClientRect: the panel's enter animation must not count.
function alignTokens() {
  const el = $('tokens');
  if (!el.offsetParent) return; // the Index tab is hidden
  let x = -(parseFloat(el.style.getPropertyValue('--gx')) || 0), y = 0; // --gy is padding, inside the box
  for (let e = el; e; e = e.offsetParent) { x += e.offsetLeft; y += e.offsetTop; }
  const up = (v) => (((1 - v) % 24) + 24) % 24, gx = up(x);
  el.style.setProperty('--gx', (gx > 12 ? gx - 24 : gx) + 'px'); // to the nearer line: a phone keeps its width
  el.style.setProperty('--gy', up(y) + 'px');
}
// Whatever moves the block (a wrapping header, an error line, a font swap, the tab coming back) resizes one of these.
const alignSoon = new ResizeObserver(() => requestAnimationFrame(alignTokens));
for (const el of [document.body, document.querySelector('.top'), document.querySelector('.ix-inverted')]) alignSoon.observe(el);
async function analyze() {
  const text = $('analyze-input').value;
  const r = await act('analyze-btn', 'analyze-error', 'Analyze', () => api('POST', '/api/analyze', { text }));
  if (!r) return;
  // each token: its letters built from grid cells, the word as text, then its posting list on the cells below
  // one cell size for the whole phrase, set by its longest token
  $('tokens').style.setProperty('--longest', Math.max(1, ...r.tokens.map((t) => Math.min([...t].length, LONGEST))));
  $('tokens').replaceChildren(...r.tokens.map((t) => h('div', { class: 'tok-col enter' },
    glyphRow(t),
    h('span', { class: 'token', text: t }),
    h('div', { class: 'tok-ids', role: 'group', 'aria-label': `${t}: docs ${(r.postings[t] || []).join(', ') || 'none'}` },
      ...(r.postings[t] || []).map((id) => h('span', { class: 'id-cell' + (r.matching_ids.includes(id) ? ' hit' : ''), text: String(id) }))))));
  $('postings').replaceChildren(...Object.entries(r.postings).map(([t, ids]) => h('li', { class: r.tokens.includes(t) ? 'in-query' : '' },
    h('span', { class: 'p-term', text: t }), h('span', { class: 'p-ids', text: ids.join(' · ') }))));
  setText($('matching'), r.matching_ids.length ? r.matching_ids.join(', ') : 'none');
  $('match-plane').classList.toggle('empty', !r.matching_ids.length);
  $('match-plane').classList.remove('arrive'); void $('match-plane').offsetWidth; $('match-plane').classList.add('arrive');
  $('sample-docs').replaceChildren(...r.sample_docs.map((d) => h('li', {}, h('span', { class: 'doc-id', text: String(d.id) }), ` ${d.name}`)));
  log(`Analyze "${text}": tokens ${r.tokens.join(', ')}; matching ${r.matching_ids.join(', ') || 'none'}`);
}
$('analyze-btn').addEventListener('click', analyze);
$('analyze-input').addEventListener('keydown', (e) => { if (e.key === 'Enter') analyze(); });

// ---------- live settings ----------
async function applySettings() {
  // Send only what the user changed: refresh_interval is refused (409) during a run, replicas never is.
  const want = { replicas: Number($('live-replicas').value), refresh_interval: $('live-refresh').value.trim() };
  const body = Object.fromEntries(Object.entries(want).filter(([k, v]) => v !== state.liveBase[k]));
  setMsg('live-msg', '');
  if (!Object.keys(body).length) { setMsg('live-msg', 'Nothing to change.'); return; }
  const r = await act('apply-btn', 'live-error', 'Apply', () => api('PUT', '/api/index/settings', body));
  if (!r) return;
  const got = { replicas: r.number_of_replicas, refresh_interval: r.refresh_interval };
  fillLive(Object.fromEntries(Object.keys(body).map((k) => [k, got[k]])));
  setMsg('live-msg', `Applied: ${Object.keys(body).map((k) => `${k.replace('_', ' ')} ${got[k]}`).join(', ')}.`);
  log(`Settings applied: ${JSON.stringify(body)}`);
  const refetch = () => { loadHealth(); loadIndexInfo(); if ($('panel-cluster').hidden) loadShards(); else loadCluster(); };
  refetch(); setTimeout(refetch, K.APPLY_REFETCH_MS);
}
$('apply-btn').addEventListener('click', applySettings);

// ---------- search ----------
const sq = { mode: 'fulltext', page: 1, want: 1, seq: sequence(), timer: null, size: K.PAGE_SIZE };
function setMode(m) {
  sq.mode = m;
  document.querySelectorAll('#modes .pill-btn').forEach((b) => b.setAttribute('aria-pressed', b.dataset.mode === m));
}
function ensureOption(sel, value) {
  if (![...sel.options].some((o) => o.value === value)) sel.append(h('option', { value, text: value }));
}
// A change re-runs the search after the debounce. The page shown only changes once the response arrives.
function schedule(page = 1) {
  sq.want = page;
  clearTimeout(sq.timer);
  sq.timer = setTimeout(runSearch, K.DEBOUNCE_MS);
}
const numOrNull = (id) => { const v = $(id).value.trim(); return v === '' ? null : Number(v); };
function searchBody() {
  const b = { q: $('q').value, mode: sq.mode, page: sq.want, size: sq.size, sort: $('f-sort').value };
  if ($('f-category').value) b.category = $('f-category').value;
  if ($('f-brand').value.trim()) b.brand = $('f-brand').value.trim();
  for (const [k, id] of [['price_min', 'f-pmin'], ['price_max', 'f-pmax'], ['rating_min', 'f-rating']]) { const v = numOrNull(id); if (v != null) b[k] = v; }
  return b;
}
async function runSearch() {
  clearTimeout(sq.timer);
  const ok = sq.seq();
  showError('search-error', '');
  const body = searchBody();
  let r;
  try { r = await api('POST', '/api/search', body); }
  catch (e) {
    if (ok()) { showError('search-error', 'Search failed: ' + e.message); log(`Search failed: ${e.message}`); }
    return; // keep the previous results, stats, pager and inspector
  }
  if (!ok()) return;
  sq.page = r.page; sq.size = r.size;
  renderSearchStats(r); renderResults(r); renderPager(r); renderInspector(r); renderShardRows(r);
  log(`Search "${body.q}" (${sq.mode}): ${num(r.total)} hits in ${r.took_ms} ms`);
}
const renderSearchStats = (r) => { $('search-stats').textContent = `took ${r.took_ms}ms · hits ${num(r.total)} · shards ${r.shards.successful}/${r.shards.total}`; };
function renderResults(r) {
  $('results').replaceChildren(...r.results.map((x) => h('li', { class: 'enter' },
    h('div', {}, h('span', { class: 'r-name', text: x.name }), h('span', { class: 'r-id', text: `#${x.id}` }),
      h('div', { class: 'muted' }, h('span', { class: 'r-brand', text: x.brand }), ' · ', h('span', { class: 'r-category', text: x.category }), ` · ${price(x.price)} · rating ${x.rating}`)),
    h('div', { class: 'r-score', text: `score ${score(x.score)} · shard ${x.shard}` }))));
  $('results-empty').hidden = r.results.length > 0;
  $('results-empty').textContent = 'No results.';
}
function renderPager(r) {
  const pages = Math.max(1, Math.min(Math.ceil(r.total / r.size), Math.floor(K.RESULT_WINDOW / r.size)));
  $('page-label').textContent = `Page ${r.page} of ${num(pages)}`;
  $('prev-btn').disabled = r.page <= 1;
  $('next-btn').disabled = r.page >= pages;
}
function renderInspector(r) {
  $('inspect-explanation').textContent = r.explanation;
  $('inspect-json').textContent = JSON.stringify(r.query, null, 2);
}
function renderShardRows(r) { // one row per primary shard; the accent marks shards that returned hits
  const rows = [];
  for (let s = 0; s < r.shards.total; s++) {
    const n = r.results.filter((x) => x.shard === s).length;
    rows.push(h('li', { class: 'enter' + (n ? ' hit' : '') }, h('span', { text: `Shard ${s}` }), h('span', { text: plural(n, 'hit', 'hits') })));
  }
  $('shard-rows').replaceChildren(...rows);
  $('shard-rows-empty').hidden = true;
}
$('search-form').addEventListener('submit', (e) => { e.preventDefault(); sq.want = 1; runSearch(); });
$('q').addEventListener('input', () => schedule());
document.querySelectorAll('#modes .pill-btn').forEach((b) => b.addEventListener('click', () => { setMode(b.dataset.mode); schedule(); }));
for (const id of ['f-category', 'f-brand', 'f-pmin', 'f-pmax', 'f-rating', 'f-sort']) $(id).addEventListener(id === 'f-category' || id === 'f-sort' ? 'change' : 'input', () => schedule());
$('prev-btn').addEventListener('click', () => schedule(Math.max(1, sq.page - 1)));
$('next-btn').addEventListener('click', () => schedule(sq.page + 1));
const textChip = (id, q, mode) => $(id).addEventListener('click', () => { $('q').value = q; setMode(mode); schedule(); });
textChip('chip-samsung-mobile', 'Samsung mobile', 'fulltext');
textChip('chip-prestige', 'Prestige frying pan', 'fulltext');
textChip('chip-samsng', 'Samsng', 'fuzzy');
textChip('chip-face-wash', 'Face wash', 'fulltext');
$('chip-electronics').addEventListener('click', () => { // clears the text so the filter result is not hidden by an old query
  $('q').value = ''; setMode('fulltext');
  ensureOption($('f-category'), 'Electronics'); $('f-category').value = 'Electronics'; $('f-pmax').value = '10000';
  schedule();
});
const facetSeq = sequence();
async function loadFacets(force) {
  if (!force && $('f-category').options.length > 1) return;
  const ok = facetSeq();
  try {
    const [c, b] = await Promise.all([api('GET', '/api/analytics/categories'), api('GET', '/api/analytics/brands')]);
    if (!ok()) return;
    const cur = $('f-category').value;
    $('f-category').replaceChildren(h('option', { value: '', text: 'All' }), ...c.categories.map((x) => h('option', { value: x.key, text: x.key })));
    if (cur) { ensureOption($('f-category'), cur); $('f-category').value = cur; }
    $('brand-list').replaceChildren(...b.brands.map((x) => h('option', { value: x.key })));
  } catch { /* no index yet: filters stay as they are */ }
}

// ---------- analytics ----------
const analyticsSeq = sequence();
// The buckets are 1 wide, but ratings stop at 5: the last one holds only the exact 5.0 ratings.
const ratingRange = (n) => (n >= 5 ? '5.0 only' : `${n}.0–${n}.9`);
async function loadAnalytics() {
  const ok = analyticsSeq(), errs = [], get = tryGet(errs);
  const [c, b, p, r, s] = await Promise.all(['categories', 'brands', 'prices', 'ratings', 'session'].map((k) => get('/api/analytics/' + k)));
  if (!ok()) return;
  if (c) draw('chart-categories', 'hbar', c.categories.map((x) => x.key), c.categories.map((x) => x.count), { label: 'Products by category' });
  // the endpoint returns up to 25 brands (the Brand filter suggests them all); the chart shows the top 10
  if (b) { const top = b.brands.slice(0, 10); draw('chart-brands', 'hbar', top.map((x) => x.key), top.map((x) => x.count), { label: 'Top brands' }); }
  if (p) draw('chart-prices', 'bar', p.avg_price_by_category.map((x) => x.category), p.avg_price_by_category.map((x) => x.avg_price), { label: 'Average price (₹) by category' });
  if (r) draw('chart-ratings', 'bar', r.rating_distribution.map((x) => ratingRange(x.rating)), r.rating_distribution.map((x) => x.count), { label: 'Rating distribution', xtitle: 'rating' });
  if (s) {
    draw('chart-latency', 'line', s.search.latency.map((x) => x.n), s.search.latency.map((x) => x.ms), { label: 'Search latency, ms', xtitle: 'search number', ytitle: 'ms' });
    draw('chart-session', 'line', s.indexing.throughput.map((x) => x.t.toFixed(1)), s.indexing.throughput.map((x) => x.dps), { label: 'Indexing throughput, docs per second', fill: true, xtitle: 'seconds into each run', ytitle: 'docs/sec' });
  }
  const uniq = [...new Set(errs)];
  showError('analytics-error', uniq.length ? 'Some charts could not load: ' + uniq.join('; ') : '');
}
$('analytics-refresh').addEventListener('click', () => act('analytics-refresh', 'analytics-error', 'Analytics refresh', loadAnalytics));

// ---------- cluster ----------
const clusterSeq = sequence();
async function loadShards() {
  const ok = clusterSeq();
  try { const r = await api('GET', '/api/shards'); if (ok()) { renderShards(r.shards); showError('cluster-error', ''); } }
  catch (e) { if (ok()) showError('cluster-error', e.message); }
}
function renderShards(list) {
  $('shard-tree').replaceChildren(...list.map((s) => h('li', { class: 'enter shard-row ' + (s.primary ? 'primary' : 'replica') + (s.state === 'UNASSIGNED' ? ' unassigned' : '') },
    h('span', { text: `${s.primary ? 'Primary' : 'Replica'} ${s.shard}` }),
    h('span', { text: s.state === 'STARTED' ? `${num(s.docs)} docs · ${bytes(s.store_bytes)} · ${s.state}` : s.state }))));
  $('shard-tree-empty').hidden = list.length > 0;
}
async function loadCluster() {
  const ok = clusterSeq(), errs = [], get = tryGet(errs);
  const [hd, cs, sh, mp, st] = await Promise.all([get('/api/cluster/health'), get('/api/cluster/stats'), get('/api/shards'), get('/api/index/mapping'), get('/api/index/settings')]);
  if (!ok()) return;
  if (hd) {
    setText($('c-name'), hd.cluster_name); setText($('c-health'), hd.status); setText($('c-nodes'), num(hd.number_of_nodes));
    setText($('c-active'), num(hd.active_shards)); setText($('c-primary'), num(hd.active_primary_shards)); setText($('c-unassigned'), num(hd.unassigned_shards));
  }
  if (cs) { setText($('c-docs'), num(cs.docs_count)); setText($('c-store'), bytes(cs.store_size_bytes)); setText($('c-heap'), cs.jvm_heap_used_percent + '%'); }
  if (sh) renderShards(sh.shards);
  if (mp) $('mapping-json').textContent = JSON.stringify(mp.mapping, null, 2);
  else if (sh && sh.shards.length === 0) $('mapping-json').textContent = 'No index.';
  if (st) $('settings-json').textContent = JSON.stringify(st, null, 2);
  // "Index does not exist" is a normal state before the first run, not an error to show
  const real = [...new Set(errs)].filter((m) => !(m === 'Index does not exist' && sh && sh.shards.length === 0));
  showError('cluster-error', real.join('; '));
}
$('cluster-refresh').addEventListener('click', () => act('cluster-refresh', 'cluster-error', 'Cluster refresh', loadCluster));

// ---------- header refresh, polling, start-up ----------
$('refresh-btn').addEventListener('click', async () => {
  log('Refresh');
  await Promise.all([loadHealth(), loadIndexInfo(), loadDataset()]);
});
async function init() {
  updateButtons(); renderSnapshot(EMPTY); state.prevStatus = 'idle';
  connectWs();
  loadDataset();
  // A WebSocket frame is newer than this answer: ignore the answer once a frame has arrived.
  api('GET', '/api/index/progress').then((s) => { if (!state.gotFrame) onSnapshot(s); }).catch(() => {});
  await loadHealthWithRetry();
  await loadIndexInfo(true);
  analyze(); // the headline panel opens already worked: the default phrase, its tokens and their postings
  log('Page loaded');
  setInterval(() => { if (!document.hidden) { loadHealth(); loadIndexInfo(); } }, K.POLL_MS);
}
init();
