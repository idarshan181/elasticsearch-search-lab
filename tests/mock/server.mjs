// Mock of the Elasticsearch lab backend (contract in PLAN.md). Node 24, no dependencies.
// Usage: node tests/mock/server.mjs   (127.0.0.1:5106, or PORT env)
import http from 'node:http';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const VIZ = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../viz');
const PORT = Number(process.env.PORT || 5106);
const TOTAL_VALID = 200000, TOTAL_DETECTED = 200005;
const BATCHES = [500, 1000, 2000, 5000, 10000];
const PUBLISH_MS = 350, JSON_BODY_MAX = 2_000_000; // JSON bodies only; uploads are not capped

// ---- state ----
let dataset = { exists: true, size_bytes: 81234567, total_records: TOTAL_DETECTED, valid_unique: TOTAL_VALID, errors_sample: ['Row 17: Missing id', 'Row 90: Duplicate id 4'] };
let idx = null; // {shards, replicas, refresh}
const run = fresh();
function fresh() { return { status: 'idle', indexed: 0, failed: 0, batch: 0, batch_size: 1000, active: 0, history: [], pause: false, last_error: null, startedAt: 0 }; }
let totalIndexedEver = 0, latency = [], lastThroughput = [], searchN = 0;
const clients = new Set();

const snapshot = () => {
  const r = run, tv = r.status === 'idle' ? 0 : TOTAL_VALID, processed = r.indexed + r.failed;
  const dps = r.active > 0 ? +(r.indexed / r.active).toFixed(2) : 0;
  return {
    status: r.status, total_detected: r.status === 'idle' ? 0 : TOTAL_DETECTED, total_valid: tv, indexed: r.indexed, failed: r.failed,
    percent: tv ? +(processed / tv * 100).toFixed(2) : 0, docs_per_second: dps,
    eta_seconds: dps ? +((tv - processed) / dps).toFixed(1) : null,
    current_batch: r.batch, total_batches: tv ? Math.ceil(tv / r.batch_size) : 0, batch_size: r.batch_size,
    elapsed_seconds: +r.active.toFixed(1), throughput_history: r.history.slice(-60), last_error: r.last_error,
  };
};

// ---- websocket ----
function frame(text) {
  const p = Buffer.from(text), n = p.length;
  const h = n < 126 ? Buffer.from([0x81, n]) : n < 65536 ? Buffer.from([0x81, 126, n >> 8, n & 255]) : (() => { const b = Buffer.alloc(10); b[0] = 0x81; b[1] = 127; b.writeBigUInt64BE(BigInt(n), 2); return b; })();
  return Buffer.concat([h, p]);
}
let lastPub = 0;
function publish(force) {
  const now = Date.now();
  if (!force && now - lastPub < PUBLISH_MS) return;
  lastPub = now;
  const f = frame(JSON.stringify(snapshot()));
  for (const s of clients) s.write(f);
}

// ---- simulated indexing run ----
let timer = null, runId = 0;
const stepMs = () => 100 + run.batch_size / 50;
function setStatus(s) { run.status = s; publish(true); }
function step(id) {
  if (id !== runId || run.status !== 'running') return;
  const left = TOTAL_VALID - run.indexed - run.failed, n = Math.min(run.batch_size, left), ms = stepMs();
  run.indexed += n; run.batch++; run.active += ms / 1000;
  run.history.push({ t: +run.active.toFixed(1), dps: +(n / (ms / 1000)).toFixed(1) });
  if (run.history.length > 60) run.history.shift();
  if (run.indexed + run.failed >= TOTAL_VALID) { totalIndexedEver = run.indexed; lastThroughput = run.history.slice(); return setStatus('completed'); }
  if (run.pause) { run.pause = false; return setStatus('paused'); }
  publish(false);
  timer = setTimeout(() => step(id), stepMs());
}
function begin(body) {
  clearTimeout(timer); runId++;
  const id = runId, bs = body.batch_size ?? 1000;
  Object.assign(run, fresh(), { batch_size: bs, status: 'preparing' });
  idx = { shards: body.shards ?? 3, replicas: body.replicas ?? 0, refresh: body.refresh_interval ?? '1s' };
  publish(true);
  timer = setTimeout(() => { if (id !== runId) return; setStatus('running'); timer = setTimeout(() => step(id), stepMs()); }, 700);
}
function resumeRun() { run.pause = false; setStatus('running'); timer = setTimeout(() => step(runId), stepMs()); }

// ---- search ----
const P = (id, name, brand, category, price, rating, quantity, description = '') => ({ id, name, brand, category, price, rating, quantity, description });
const PRODUCTS = [
  P(3, 'Samsung Smart Plastic Mobile', 'Samsung', 'Electronics', 50123.5, 4.2, 310), P(4, 'Samsung Wireless Glass Headphone', 'Samsung', 'Electronics', 7999, 4.5, 120),
  P(5, 'Samsung Portable Metal Charger', 'Samsung', 'Electronics', 1499, 3.9, 800), P(6, 'Samsung Ultra Steel Television', 'Samsung', 'Electronics', 64999, 4.7, 40),
  P(7, 'Sony Wireless Plastic Headphone', 'Sony', 'Electronics', 9999, 4.4, 200), P(8, 'Apple Smart Glass Mobile', 'Apple', 'Electronics', 79999, 4.8, 55),
  P(9, 'Prestige Non-stick Steel Frying Pan', 'Prestige', 'Kitchen', 1299, 4.1, 410), P(10, 'Prestige Ceramic Pan', 'Prestige', 'Kitchen', 899, 4.0, 300),
  P(11, 'Hawkins Pressure Steel Cooker', 'Hawkins', 'Kitchen', 2499, 4.6, 150), P(12, 'Milton Insulated Steel Bottle', 'Milton', 'Kitchen', 599, 4.3, 700),
  P(13, 'Lakme Foaming Herbal Face Wash', 'Lakme', 'Beauty', 349, 4.0, 900), P(14, 'Himalaya Gentle Neem Face Wash', 'Himalaya', 'Beauty', 199, 4.4, 950),
  P(15, 'Maybelline Matte Cream Lipstick', 'Maybelline', 'Beauty', 549, 4.2, 500), P(16, 'Nivea Soft Moisturising Cream', 'Nivea', 'Beauty', 299, 4.5, 620),
  P(17, 'Faber Acrylic Paint Set', 'Faber', 'Art & Craft', 799, 4.1, 260), P(18, 'Camlin Wooden Colour Pencil Kit', 'Camlin', 'Art & Craft', 249, 4.6, 840),
  P(19, 'Fevicryl Glitter Craft Glue', 'Fevicryl', 'Art & Craft', 99, 3.8, 990), P(20, 'Godrej Cotton Bed Sheet', 'Godrej', 'Home & Living', 1899, 4.0, 330),
  P(21, 'Wakefit Memory Foam Pillow', 'Wakefit', 'Home & Living', 999, 4.3, 480), P(22, 'Philips Decor LED Lamp', 'Philips', 'Home & Living', 1299, 4.5, 390),
  P(23, 'Samsung Compact Plastic Phone Case', 'Samsung', 'Electronics', 499, 3.7, 970), P(24, 'Prestige Induction Glass Cooktop', 'Prestige', 'Kitchen', 3999, 4.4, 90),
  ...Array.from({ length: 30 }, (_, i) => P(100 + i, `Generic Basic Plastic Item ${i + 1}`, ['Acme', 'Zenith', 'Orion'][i % 3], ['Electronics', 'Kitchen', 'Beauty', 'Art & Craft', 'Home & Living'][i % 5], 100 + i * 700, +(1 + (i % 9) * 0.5).toFixed(1), 10 + i)),
];
const lev = (a, b) => { const d = Array.from({ length: a.length + 1 }, (_, i) => [i]); for (let j = 1; j <= b.length; j++) d[0][j] = j; for (let i = 1; i <= a.length; i++) for (let j = 1; j <= b.length; j++) d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)); return d[a.length][b.length]; };
const toks = (s) => s.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
const auto = (w) => (w.length <= 2 ? 0 : w.length <= 5 ? 1 : 2);
function textScore(p, q, mode) {
  const qt = toks(q), name = toks(p.name), brand = toks(p.brand), all = [...name, ...brand, ...toks(p.category), ...toks(p.description)];
  if (mode === 'exact') return p.name.toLowerCase() === q.toLowerCase() ? 1 : 0;
  let s = 0;
  for (const t of qt) {
    if (mode === 'prefix') { if (all.some((w) => w.startsWith(t)) || p.brand.toLowerCase().startsWith(t)) s += 1; }
    else { const f = (w) => (w === t ? 1 : lev(w, t) <= auto(t) ? 0.5 : 0); const best = Math.max(0, ...all.map(f)); s += best + (name.some((w) => f(w)) ? 1 : 0) * 2; }
  }
  return s;
}
const dsl = (b) => {
  const { q = '', mode = 'fulltext', page = 1, size = 15, category, brand, price_min, price_max, rating_min, sort = 'relevance' } = b, t = String(q).trim(), mm = (fields, extra = {}) => ({ multi_match: { query: t, fields, ...extra } });
  const text = !t ? null : { fulltext: () => mm(['name^3', 'description', 'brand^2', 'category'], { type: 'best_fields', fuzziness: 'AUTO' }), fuzzy: () => mm(['name', 'description', 'brand'], { fuzziness: 'AUTO' }),
    prefix: () => ({ bool: { should: [mm(['name', 'description'], { type: 'phrase_prefix' }), { prefix: { brand: { value: t, case_insensitive: true } } }, { prefix: { category: { value: t, case_insensitive: true } } }], minimum_should_match: 1 } }),
    exact: () => ({ term: { 'name.keyword': { value: t, case_insensitive: true } } }) }[mode]();
  const f = [];
  if (category) f.push({ term: { category: { value: category, case_insensitive: true } } });
  if (brand) f.push({ term: { brand: { value: brand, case_insensitive: true } } });
  if (price_min != null || price_max != null) f.push({ range: { price: { ...(price_min != null && { gte: price_min }), ...(price_max != null && { lte: price_max }) } } });
  if (rating_min != null) f.push({ range: { rating: { gte: rating_min } } });
  const query = text && f.length ? { bool: { must: [text], filter: f } } : text ? { bool: { must: [text] } } : f.length ? { bool: { filter: f } } : { match_all: {} };
  const sorts = { relevance: ['_score', { rating: 'desc' }], price_asc: [{ price: 'asc' }], price_desc: [{ price: 'desc' }], rating_desc: [{ rating: 'desc' }] };
  return { from: (page - 1) * size, size, track_total_hits: true, explain: true, query, sort: sorts[sort] };
};
function explain(b) {
  const t = String(b.q || '').trim(), names = { fulltext: 'Full-text', fuzzy: 'Fuzzy', prefix: 'Prefix', exact: 'Exact name' }, fields = { fulltext: 'name, description, brand and category', fuzzy: 'name, description and brand', prefix: 'name, description, brand and category', exact: 'name' };
  const mode = b.mode || 'fulltext', f = [];
  if (b.category) f.push(`category is ${b.category}`); if (b.brand) f.push(`brand is ${b.brand}`);
  if (b.price_min != null) f.push(`price at least ${b.price_min}`); if (b.price_max != null) f.push(`price at most ${b.price_max}`); if (b.rating_min != null) f.push(`rating at least ${b.rating_min}`);
  const srt = { relevance: 'relevance', price_asc: 'price ascending', price_desc: 'price descending', rating_desc: 'rating descending' }[b.sort || 'relevance'];
  return `${t ? `${names[mode]} search for "${t}" on ${fields[mode]}${mode === 'fuzzy' ? ' (terms within 1–2 edits still match)' : ''}` : 'Match all documents'}${f.length ? `, filtered by ${f.join(', ')}` : ''}, sorted by ${srt}.`;
}
function search(b) {
  if (!idx || run.status === 'idle') throw new Err(404, 'Index does not exist');
  const { mode = 'fulltext', page = 1, size = 15, sort = 'relevance' } = b;
  if (!['fulltext', 'fuzzy', 'prefix', 'exact'].includes(mode)) throw new Err(400, `Unknown mode: ${mode}`);
  if (!['relevance', 'price_asc', 'price_desc', 'rating_desc'].includes(sort)) throw new Err(400, `Unknown sort: ${sort}`);
  if (!(page >= 1)) throw new Err(400, 'page must be at least 1');
  if (!(size >= 1 && size <= 100)) throw new Err(400, 'size must be between 1 and 100');
  if (b.price_min != null && b.price_max != null && b.price_min > b.price_max) throw new Err(400, 'price_min must not be greater than price_max');
  if ((page - 1) * size + size > 10000) throw new Err(400, 'Result window is too large: from + size must be at most 10,000');
  const t = String(b.q || '').trim();
  let hits = PRODUCTS.map((p) => ({ p, s: t ? textScore(p, t, mode) : 1 })).filter(({ p, s }) => s > 0
    && (!b.category || p.category.toLowerCase() === String(b.category).toLowerCase()) && (!b.brand || p.brand.toLowerCase() === String(b.brand).toLowerCase())
    && (b.price_min == null || p.price >= b.price_min) && (b.price_max == null || p.price <= b.price_max) && (b.rating_min == null || p.rating >= b.rating_min));
  const cmp = { relevance: (x, y) => y.s - x.s || y.p.rating - x.p.rating, price_asc: (x, y) => x.p.price - y.p.price, price_desc: (x, y) => y.p.price - x.p.price, rating_desc: (x, y) => y.p.rating - x.p.rating }[sort];
  hits.sort(cmp);
  const total = hits.length, ms = 3 + Math.floor(Math.random() * 12), body = dsl(b);
  latency.push({ n: ++searchN, ms }); latency = latency.slice(-120);
  return {
    results: hits.slice((page - 1) * size, page * size).map(({ p, s }) => ({ id: p.id, name: p.name, brand: p.brand, category: p.category, price: p.price, rating: p.rating, quantity: p.quantity, score: sort === 'relevance' ? +(s * 1.7 + 0.3).toFixed(3) : null, shard: p.id % idx.shards })),
    total, took_ms: ms, page, size, shards: { total: idx.shards, successful: idx.shards, failed: 0 }, query: body, explanation: explain(b),
  };
}

// ---- other handlers ----
class Err extends Error { constructor(code, msg) { super(msg); this.code = code; } }
const needIdx = () => { if (!idx) throw new Err(404, 'Index does not exist'); };
const busy = () => ['preparing', 'running', 'paused'].includes(run.status);
const health = () => (idx && idx.replicas > 0 ? 'yellow' : 'green');
const docCount = () => (idx ? run.indexed : 0);
const settingsOut = () => (idx ? { exists: true, number_of_shards: idx.shards, number_of_replicas: idx.replicas, refresh_interval: idx.refresh } : { exists: false });
function shardsOut() {
  if (!idx) return { shards: [] };
  const out = [];
  for (let s = 0; s < idx.shards; s++) {
    const docs = Math.floor(docCount() / idx.shards) + (s < docCount() % idx.shards ? 1 : 0);
    out.push({ shard: s, primary: true, state: 'STARTED', docs, store_bytes: docs * 300, node: 'a1b2c3' });
    for (let r = 0; r < idx.replicas; r++) out.push({ shard: s, primary: false, state: 'UNASSIGNED', docs: null, store_bytes: null, node: null });
  }
  return { shards: out };
}
const CATS = [['Kitchen', 40112, 15012.4], ['Electronics', 39890, 48210.9], ['Beauty', 40033, 1210.5], ['Art & Craft', 39900, 640.2], ['Home & Living', 40065, 4410.7]];
const sc = () => (docCount() / TOTAL_VALID);
const intInRange = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
const POSTINGS = { ceramic: [1], mobile: [3], pan: [1, 2], phone: [3], prestige: [1, 2], samsung: [3], steel: [2] };
function analyze(b) {
  const t = String(b.text ?? '').trim();
  if (!t) throw new Err(400, 'text must not be blank');
  const tokens = toks(t);
  const lists = tokens.map((x) => POSTINGS[x] || []);
  const matching = tokens.length ? lists.reduce((a, l) => a.filter((i) => l.includes(i))) : [];
  return { tokens, postings: POSTINGS, matching_ids: matching, sample_docs: [{ id: 1, name: 'Prestige Ceramic Pan' }, { id: 2, name: 'Prestige Steel Pan' }, { id: 3, name: 'Samsung Mobile Phone' }] };
}
function putSettings(b) {
  needIdx();
  if (!b || (b.replicas === undefined && b.refresh_interval === undefined)) throw new Err(400, 'Body must contain replicas or refresh_interval');
  if (b.replicas !== undefined && !intInRange(b.replicas, 0, 5)) throw new Err(400, 'replicas must be between 0 and 5');
  if (b.refresh_interval !== undefined) {
    if (typeof b.refresh_interval !== 'string' || !/^(-1|\d+(ms|s|m))$/.test(b.refresh_interval)) throw new Err(400, 'refresh_interval must be -1 or digits followed by ms, s or m');
    if (busy()) throw new Err(409, 'refresh_interval cannot change while indexing is active');
    idx.refresh = b.refresh_interval;
  }
  if (b.replicas !== undefined) idx.replicas = b.replicas;
  return settingsOut();
}
function start(b) {
  if (['preparing', 'running'].includes(run.status)) throw new Err(409, 'Indexing already running');
  if (!dataset.exists) throw new Err(400, 'No dataset file');
  if (b.batch_size !== undefined && !BATCHES.includes(b.batch_size)) throw new Err(400, 'batch_size must be one of 500, 1000, 2000, 5000, 10000');
  if (b.shards !== undefined && !intInRange(b.shards, 1, 9)) throw new Err(400, 'shards must be between 1 and 9');
  if (b.replicas !== undefined && !intInRange(b.replicas, 0, 5)) throw new Err(400, 'replicas must be between 0 and 5');
  if (b.refresh_interval !== undefined && !/^(-1|\d+(ms|s|m))$/.test(String(b.refresh_interval))) throw new Err(400, 'refresh_interval must be -1 or digits followed by ms, s or m');
  begin(b); return snapshot();
}
function upload(buf, type) {
  if (busy()) throw new Err(409, 'Cannot upload while indexing is active');
  const m = /boundary=(.+)$/.exec(type || ''); if (!m) throw new Err(400, 'Expected multipart/form-data');
  const text = buf.toString('utf8'), start = text.indexOf('\r\n\r\n'), end = text.lastIndexOf('\r\n--' + m[1]);
  if (start < 0 || end < 0) throw new Err(400, 'Missing file');
  const body = text.slice(start + 4, end);
  let arr; try { arr = JSON.parse(body); } catch (e) { throw new Err(400, `Invalid JSON: ${e.message}`); }
  if (!Array.isArray(arr)) throw new Err(400, 'JSON root must be an array');
  const seen = new Set(), errs = [];
  arr.forEach((r, i) => {
    if (!r || typeof r !== 'object' || Array.isArray(r)) return errs.push(`Row ${i}: Not an object`);
    if (r.id == null) return errs.push(`Row ${i}: Missing id`);
    if (r.name == null) return errs.push(`Row ${i}: Missing name`);
    if (!(Number.isInteger(r.id) || /^\d+$/.test(String(r.id)))) return errs.push(`Row ${i}: Invalid id`);
    if (seen.has(String(r.id))) return errs.push(`Row ${i}: Duplicate id ${r.id}`);
    seen.add(String(r.id));
  });
  if (!seen.size) throw new Err(400, 'No valid records in dataset');
  dataset = { exists: true, size_bytes: Buffer.byteLength(body), total_records: arr.length, valid_unique: seen.size, errors_sample: errs.slice(0, 20) };
  return dataset;
}

async function api(req, url, raw) {
  const m = req.method, p = url.pathname;
  const json = () => { let v; try { v = raw.length ? JSON.parse(raw.toString()) : {}; } catch { throw new Err(400, 'Invalid JSON body'); } return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; };
  const is = (mm, pp) => m === mm && p === pp;
  if (is('GET', '/api/health')) return { connected: true, cluster_name: 'search-lab', version: '8.15.0', status: health(), nodes: 1 };
  if (is('GET', '/api/dataset/info')) return dataset;
  if (is('POST', '/api/dataset/upload')) return upload(raw, req.headers['content-type']);
  if (is('POST', '/api/index/start')) return start(json());
  if (is('POST', '/api/index/pause')) { if (run.status !== 'running') throw new Err(409, 'Not running'); run.pause = true; return snapshot(); }
  if (is('POST', '/api/index/resume')) {
    if (run.status === 'running' && run.pause) { run.pause = false; return snapshot(); }
    if (run.status !== 'paused') throw new Err(409, 'Not paused'); resumeRun(); return snapshot();
  }
  if (is('POST', '/api/index/reset')) { clearTimeout(timer); runId++; Object.assign(run, fresh()); idx = null; publish(true); return snapshot(); }
  if (is('GET', '/api/index/progress')) return snapshot();
  if (is('GET', '/api/index/stats')) return idx ? { exists: true, doc_count: docCount(), store_size_bytes: docCount() * 300 } : { exists: false, doc_count: 0, store_size_bytes: 0 };
  if (is('GET', '/api/index/settings')) return settingsOut();
  if (is('PUT', '/api/index/settings')) return putSettings(json());
  if (is('GET', '/api/index/mapping')) { needIdx(); return { exists: true, mapping: { properties: { id: { type: 'long' }, name: { type: 'text', fields: { keyword: { type: 'keyword' } } }, description: { type: 'text' }, category: { type: 'keyword' }, subcategory: { type: 'keyword' }, brand: { type: 'keyword' }, currency: { type: 'keyword' }, product_url: { type: 'keyword' }, price: { type: 'double' }, rating: { type: 'float' }, quantity: { type: 'integer' } } } }; }
  if (is('GET', '/api/shards')) return shardsOut();
  if (is('GET', '/api/cluster/health')) { const s = shardsOut().shards, un = s.filter((x) => x.state === 'UNASSIGNED').length; return { cluster_name: 'search-lab', status: health(), number_of_nodes: 1, active_shards: s.length - un, active_primary_shards: idx ? idx.shards : 0, unassigned_shards: un }; }
  if (is('GET', '/api/cluster/stats')) return { docs_count: docCount(), store_size_bytes: docCount() * 300, jvm_heap_used_percent: 41 };
  if (is('GET', '/api/analytics/categories')) { needIdx(); return { categories: CATS.map(([key, c]) => ({ key, count: Math.round(c * sc()) })) }; }
  if (is('GET', '/api/analytics/brands')) { needIdx(); return { brands: ['Samsung', 'Prestige', 'Sony', 'Apple', 'Lakme', 'Philips', 'Godrej', 'Nivea'].map((key, i) => ({ key, count: Math.round((9000 - i * 900) * sc()) })) }; }
  if (is('GET', '/api/analytics/prices')) { needIdx(); return { avg_price_by_category: CATS.map(([category, count, avg_price]) => ({ category, avg_price, count: Math.round(count * sc()) })) }; }
  if (is('GET', '/api/analytics/ratings')) { needIdx(); return { rating_distribution: [1, 2, 3, 4, 5].map((rating, i) => ({ rating, count: Math.round([24880, 30100, 40200, 60300, 44520][i] * sc()) })) }; }
  if (is('GET', '/api/analytics/session')) return { search: { latency, total_searches: searchN, avg_latency_ms: latency.length ? +(latency.reduce((a, x) => a + x.ms, 0) / latency.length).toFixed(1) : 0 }, indexing: { throughput: run.history.length ? run.history : lastThroughput, total_indexed: totalIndexedEver || run.indexed, total_failed: run.failed } };
  if (is('POST', '/api/search')) return search(json());
  if (is('POST', '/api/analyze')) return analyze(json());
  throw new Err(404, 'Not found');
}

const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.md': 'text/markdown', '.woff2': 'font/woff2' };
const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x'), chunks = [], isUpload = url.pathname === '/api/dataset/upload';
  const send = (code, obj) => { if (res.headersSent) return res.end(); res.writeHead(code, { 'content-type': 'application/json' }); res.end(JSON.stringify(obj)); };
  let size = 0, tooBig = false;
  req.on('data', (c) => { size += c.length; if (!isUpload && size > JSON_BODY_MAX) tooBig = true; else if (!tooBig) chunks.push(c); });
  req.on('end', async () => {
    if (tooBig) return send(413, { error: 'Request body too large' });
    if (url.pathname.startsWith('/api/')) {
      try { send(200, await api(req, url, Buffer.concat(chunks))); } catch (e) { if (e instanceof Err) send(e.code, { error: e.message }); else { console.error(e); send(500, { error: String(e.message) }); } }
      return;
    }
    let rel; try { rel = decodeURIComponent(url.pathname === '/' ? '/index.html' : url.pathname); } catch { return send(404, { error: 'Not found' }); }
    const file = path.join(VIZ, rel);
    if (!file.startsWith(VIZ + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return send(404, { error: 'Not found' });
    res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'cache-control': 'no-store' });
    fs.createReadStream(file).on('error', () => res.destroy()).pipe(res);
  });
});
server.on('upgrade', (req, socket) => {
  if (new URL(req.url, 'http://x').pathname !== '/ws/indexing' || !req.headers['sec-websocket-key']) return socket.destroy();
  const acc = crypto.createHash('sha1').update(req.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
  socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${acc}\r\n\r\n`);
  clients.add(socket); socket.write(frame(JSON.stringify(snapshot())));
  socket.on('data', (d) => { if ((d[0] & 15) === 8) socket.end(); }); // client frames ignored except close
  socket.on('close', () => clients.delete(socket)); socket.on('error', () => clients.delete(socket));
});
server.listen(PORT, '127.0.0.1', () => console.log(`mock on http://127.0.0.1:${PORT}`));
