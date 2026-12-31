// Click flow 1-6 of docs/BRIEF.md in headless Chromium at 1280x800 and 390x844.
// Usage: node tests/clickflow.mjs [baseUrl]   (default http://127.0.0.1:5106)
// Env: LONG_MS (default 180000, waits on indexing), SHORT_MS (default 20000, UI/API waits),
//      SHOTS_DIR (screenshots), PLAYWRIGHT_PATH.
import os from 'node:os';
import fs from 'node:fs';
import path from 'node:path';

const PW = process.env.PLAYWRIGHT_PATH || 'playwright';
let chromium;
try { ({ chromium } = await import(PW)); } catch { console.error(`Playwright not found at ${PW}; set PLAYWRIGHT_PATH`); process.exit(2); }

const BASE = (process.argv[2] || 'http://127.0.0.1:5106').replace(/\/$/, '');
const LONG = Number(process.env.LONG_MS || 180000), SHORT = Number(process.env.SHORT_MS || 20000);
const SHOTS = process.env.SHOTS_DIR || fs.mkdtempSync(path.join(os.tmpdir(), 'clickflow-'));
fs.mkdirSync(SHOTS, { recursive: true });
const VIEWPORTS = [{ name: '1280', width: 1280, height: 800 }, { name: '390', width: 390, height: 844 }];
let failures = 0;

const n = (s) => Number(String(s).replace(/[^\d.]/g, ''));
const txt = (page, id) => page.locator('#' + id).innerText();
const waitFor = (page, fn, arg, timeout = SHORT) => page.waitForFunction(fn, arg, { timeout, polling: 100 });
const waitText = (page, id, re, timeout = SHORT) => waitFor(page, ([i, src]) => new RegExp(src).test(document.getElementById(i).textContent.trim()), [id, re.source], timeout);

async function step(vp, name, fn) {
  try { await fn(); console.log(`ok   [${vp}] ${name}`); }
  catch (e) { failures++; console.log(`FAIL [${vp}] ${name}: ${String(e.message).split('\n')[0]}`); }
}

function watch(page, base) {
  const w = { errors: [], other: [], reset() { this.errors.length = 0; this.other.length = 0; } };
  page.on('console', (m) => { if (m.type() === 'error') w.errors.push('console: ' + m.text() + ' @ ' + m.location().url); });
  page.on('pageerror', (e) => w.errors.push('pageerror: ' + e.message));
  page.on('request', (r) => { const u = r.url(); if (/^(data|blob|about):/.test(u)) return; if (new URL(u).origin !== base) w.other.push(u); });
  return w;
}

// Visible text nodes smaller than 14px (canvas text is not in the DOM, so it is excluded).
const smallText = () => {
  const bad = [], tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t; (t = tw.nextNode());) {
    const el = t.parentElement;
    if (!t.textContent.trim() || !el || /^(SCRIPT|STYLE|OPTION)$/.test(el.tagName) || !el.checkVisibility({ visibilityProperty: true })) continue;
    const fs = parseFloat(getComputedStyle(el).fontSize);
    if (fs < 14) bad.push(`${fs}px "${t.textContent.trim().slice(0, 30)}"`);
  }
  return bad;
};

async function runViewport(browser, vp) {
  const ctx = await browser.newContext({ viewport: { width: vp.width, height: vp.height } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(SHORT);
  const origin = new URL(BASE).origin, w = watch(page, origin), V = vp.name;
  const shot = (n2) => page.screenshot({ path: path.join(SHOTS, `${V}-${n2}.png`), fullPage: true }).catch((e) => console.log(`     screenshot ${n2} failed: ${e.message}`));
  const tab = async (t) => { await page.click('#tab-' + t); await waitFor(page, (x) => !document.getElementById('panel-' + x).hidden, t); };
  let wsSeen = false;
  page.on('websocket', (s) => { if (new URL(s.url()).host !== new URL(BASE).host) w.other.push(s.url()); else if (s.url().includes('/ws/indexing')) wsSeen = true; });

  await step(V, 'step 1 load: health, header, websocket', async () => {
    await page.goto(BASE + '/');
    await waitText(page, 'health-pill', /^(green|yellow)$/, LONG);
    await waitText(page, 'node-count', /^\d+ nodes?$/);
    await waitText(page, 'doc-count', /^products \([\d,]+ docs\)$/);
    await waitText(page, 'ws-state', /connected/);
    if (!wsSeen) throw new Error('no WebSocket to /ws/indexing');
    await shot('1-load');
  });

  await step(V, 'reset: start from idle', async () => {
    await page.click('#reset-btn');
    await page.locator('#reset-confirm').waitFor({ state: 'visible' });
    const t = await txt(page, 'reset-confirm');
    if (!/Delete products index\? The JSON file is kept\./.test(t) || !/Confirm/.test(t) || !/Cancel/.test(t)) throw new Error('confirm text: ' + t);
    await page.click('#reset-confirm-yes');
    await waitText(page, 'status', /^idle$/, SHORT);
    await waitText(page, 'doc-count', /^products \(0 docs\)$/);
  });

  let valid = 0;
  await step(V, 'step 2 start: running, tiles, bar, chart move', async () => {
    // after Reset the tile is filled by GET /api/dataset/info, which may be slow on a real stack
    await waitFor(page, () => Number(document.getElementById('tile-valid').textContent.replace(/,/g, '')) > 0, null, LONG);
    valid = n(await txt(page, 'tile-valid'));
    await page.evaluate(() => {
      const el = document.getElementById('status'); window.__st = [el.textContent.trim()];
      new MutationObserver(() => { const t = el.textContent.trim(); if (window.__st.at(-1) !== t) window.__st.push(t); }).observe(el, { childList: true, characterData: true, subtree: true });
    });
    await page.selectOption('#batch-size', '5000');
    await page.click('#start-btn');
    await waitText(page, 'status', /^(preparing|running)$/);
    await waitText(page, 'status', /^running$/, LONG);
    await waitFor(page, () => Number(document.getElementById('tile-indexed').textContent.replace(/,/g, '')) > 0, null, LONG);
    // Pause at once, so the pause is really tested (a run that finishes first fails step 3)
    await page.click('#pause-btn');
    if (!(Number(await page.getAttribute('#progress-bar', 'aria-valuenow')) > 0)) throw new Error('bar did not move');
    await waitFor(page, () => Chart.getChart('chart-throughput').data.datasets[0].data.length > 0, null, LONG);
    const box = await page.locator('#chart-throughput').boundingBox();
    if (!box || box.width < 10 || box.height < 10) throw new Error('chart has no size');
    if (!(await page.evaluate(() => window.__st)).includes('running')) throw new Error('never saw running');
    await shot('2-running');
  });

  await step(V, 'step 3 pause, replicas-only Apply while paused, resume, completed', async () => {
    await waitFor(page, () => /^(paused|completed)$/.test(document.getElementById('status').textContent.trim()), null, LONG);
    if ((await txt(page, 'status')) !== 'paused') throw new Error('run completed before the pause took effect: Pause was not tested');
    const frozen = await txt(page, 'tile-indexed');
    // The only fixed wait in this script: nothing can be awaited for "no change", so look again after 1.5 s.
    await page.waitForTimeout(1500);
    if ((await txt(page, 'tile-indexed')) !== frozen) throw new Error('Indexed changed while paused');
    if (n(frozen) >= valid) throw new Error('already finished before pause');
    await shot('3-paused');
    // Replicas-only Apply must work during a run (refresh_interval would be 409); put replicas back afterwards.
    try {
      await page.fill('#live-replicas', '1');
      await page.click('#apply-btn');
      await waitFor(page, () => /Applied/.test(document.getElementById('live-msg').textContent) && document.getElementById('live-error').hidden);
    } finally {
      await page.fill('#live-replicas', '0');
      await page.click('#apply-btn');
      await waitFor(page, () => document.getElementById('live-replicas').value === '0' && /Applied|Nothing/.test(document.getElementById('live-msg').textContent));
    }
    await page.click('#resume-btn');
    await waitFor(page, (x) => Number(document.getElementById('tile-indexed').textContent.replace(/,/g, '')) > x, n(frozen), LONG);
    await waitText(page, 'status', /^completed$/, LONG);
    const indexed = n(await txt(page, 'tile-indexed')), v = n(await txt(page, 'tile-valid'));
    if (indexed !== v) throw new Error(`Indexed ${indexed} != Valid unique ${v}`);
    if (Number(await page.getAttribute('#progress-bar', 'aria-valuenow')) !== 100) throw new Error('bar not at 100');
    await waitText(page, 'doc-count', new RegExp(`^products \\(${indexed.toLocaleString('en-US')} docs\\)$`));
    // the fill has a 0.4 s width transition: screenshot only once it has reached the end of the bar
    await waitFor(page, () => { const f = document.getElementById('progress-fill').getBoundingClientRect(), b = document.getElementById('progress-bar').getBoundingClientRect(); return f.width >= b.width - 1; });
    await shot('3-completed');
  });

  await step(V, 'step 4 analyze phrase', async () => {
    if ((await page.inputValue('#analyze-input')) !== 'prestige pan') throw new Error('default is not "prestige pan"');
    await page.click('#analyze-btn');
    await waitText(page, 'matching', /^1, 2$/);
    const toks = await page.locator('#tokens .token').allInnerTexts();
    if (toks.join(',') !== 'prestige,pan') throw new Error('tokens ' + toks);
    await page.fill('#analyze-input', 'samsung phone');
    await page.click('#analyze-btn');
    await waitText(page, 'matching', /^3$/);
    // tokens are built on the page grid: every letter starts just after a 24 px line, with one cell size for the phrase
    await waitFor(page, () => document.getAnimations().length === 0);
    const cells = await page.evaluate(() => [...document.querySelectorAll('#tokens .glyphs')].map((g) => { const r = g.querySelector('i').getBoundingClientRect(); return { x: (r.left + scrollX) % 24, y: (r.top + scrollY) % 24, w: r.width }; }));
    if (cells.length !== 2 || cells.some((c) => Math.abs(c.x - 1) > 0.6 || Math.abs(c.y - 1) > 0.6 || c.w !== cells[0].w)) throw new Error('tokens off the grid: ' + JSON.stringify(cells));
    await shot('4-analyze');
  });

  await step(V, 'step 5a search: Samsng chip, fuzzy, inspector, shards', async () => {
    await tab('search');
    await page.click('#chip-samsng');
    await waitFor(page, () => document.querySelectorAll('#results li').length > 0 && /^took/.test(document.getElementById('search-stats').textContent));
    if ((await page.getAttribute('#mode-fuzzy', 'aria-pressed')) !== 'true') throw new Error('mode is not Fuzzy');
    const rows = await page.locator('#results li').evaluateAll((l) => l.map((x) => (x.querySelector('.r-name').textContent + ' ' + x.querySelector('.r-brand').textContent)));
    if (!rows.length) throw new Error('no results for Samsng in Fuzzy');
    if (!rows[0].includes('Samsung')) throw new Error('first result is not Samsung: ' + rows[0]); // later hits may be other fuzzy matches
    const m = /^took \d+ms · hits [\d,]+ · shards (\d+)\/(\d+)$/.exec(await txt(page, 'search-stats'));
    if (!m) throw new Error('stats line: ' + (await txt(page, 'search-stats')));
    if ((await txt(page, 'inspect-endpoint')) !== 'POST /products/_search') throw new Error('endpoint');
    if (!(await txt(page, 'inspect-json')).includes('"fuzziness"')) throw new Error('no fuzziness in query JSON');
    const sr = await page.locator('#shard-rows li').allInnerTexts();
    if (sr.length !== Number(m[2])) throw new Error(`shard rows ${sr.length} != primaries ${m[2]}`);
    const sum = sr.reduce((a, t) => a + Number(/(\d+) hits?/.exec(t)[1]), 0);
    if (sum !== rows.length) throw new Error(`shard hits ${sum} != results ${rows.length}`);
    await shot('5-fuzzy');
  });

  await step(V, 'step 5b search: Exact name gives 0 results, no error', async () => {
    await page.click('#mode-exact');
    await waitFor(page, () => !document.getElementById('results-empty').hidden && document.querySelectorAll('#results li').length === 0);
    if (!(await page.locator('#search-error').isHidden())) throw new Error('error shown: ' + (await txt(page, 'search-error')));
    if (!/hits 0 /.test(await txt(page, 'search-stats'))) throw new Error('stats: ' + (await txt(page, 'search-stats')));
  });

  await step(V, 'step 5c search: Electronics chip', async () => {
    await page.click('#chip-electronics');
    await waitFor(page, () => document.querySelectorAll('#results li').length > 0);
    if ((await page.inputValue('#f-category')) !== 'Electronics') throw new Error('category');
    if (n(await page.inputValue('#f-pmax')) !== 10000) throw new Error('max price');
    const cats = await page.locator('#results .r-category').allInnerTexts();
    if (!cats.length || cats.some((c) => c !== 'Electronics')) throw new Error('categories: ' + [...new Set(cats)]);
    await shot('5-electronics');
  });

  await step(V, 'step 5d failed search keeps old results and shows error', async () => {
    const before = await page.locator('#results').innerText();
    const count = await page.locator('#results li').count();
    await page.route('**/api/search', (r) => r.fulfill({ status: 503, contentType: 'application/json', body: '{"error":"Elasticsearch unavailable"}' }));
    try {
      await page.selectOption('#f-sort', 'price_asc');
      await waitFor(page, () => !document.getElementById('search-error').hidden);
      if (!/Elasticsearch unavailable/.test(await txt(page, 'search-error'))) throw new Error('error text: ' + (await txt(page, 'search-error')));
      if ((await page.locator('#results li').count()) !== count || (await page.locator('#results').innerText()) !== before) throw new Error('old results were replaced');
      await shot('5-error');
    } finally { await page.unroute('**/api/search'); }
    await page.selectOption('#f-sort', 'relevance');
    await waitFor(page, () => document.getElementById('search-error').hidden);
  });

  await step(V, 'step 6 replicas 1: yellow, unassigned replicas; back to 0: green', async () => {
    try {
      await tab('index');
      await page.fill('#live-replicas', '1');
      await page.click('#apply-btn');
      await waitText(page, 'health-pill', /^yellow$/, LONG);
      await tab('cluster');
      await waitFor(page, () => [...document.querySelectorAll('#shard-tree .replica')].some((e) => /UNASSIGNED/.test(e.textContent)), null, LONG);
      await waitFor(page, () => document.getAnimations().length === 0);
      await shot('6-yellow');
    } finally { // never leave a real index yellow
      await tab('index');
      await page.fill('#live-replicas', '0');
      await page.click('#apply-btn');
    }
    await waitText(page, 'health-pill', /^green$/, LONG);
  });

  await step(V, 'analytics: six charts, no error', async () => {
    await tab('analytics');
    await page.click('#analytics-refresh');
    const ids = ['categories', 'brands', 'prices', 'ratings', 'latency', 'session'].map((s) => 'chart-' + s);
    await waitFor(page, (l) => l.every((i) => { const c = document.getElementById(i); return c && c.clientWidth > 0 && c.clientHeight > 0 && window.Chart.getChart(i); }), ids);
    if (!(await page.locator('#analytics-error').isHidden())) throw new Error(await txt(page, 'analytics-error'));
    // each chart carries its numbers as a table with one row per point
    const bad = await page.evaluate((l) => l.filter((i) => { const c = window.Chart.getChart(i); return !c.data.labels.length || c.canvas.parentElement.querySelectorAll('tbody tr').length !== c.data.labels.length; }), ids);
    if (bad.length) throw new Error('no data table: ' + bad);
    // screenshot only once the bars and lines have finished drawing
    await waitFor(page, (l) => l.every((i) => window.Chart.getChart(i).getDatasetMeta(0).data.every((e) => { const a = e.getProps(['x', 'y']), z = e.getProps(['x', 'y'], true); return a.x === z.x && a.y === z.y; })), ids);
    await shot('analytics');
  });

  // Sweep: fresh load with a healthy, indexed stack; each tab must be clean.
  w.reset();
  await page.goto(BASE + '/');
  await waitText(page, 'health-pill', /^green$/, LONG);
  for (const t of ['index', 'search', 'analytics', 'cluster']) {
    await step(V, `tab ${t}: no errors, no other origin, no overflow, text >= 14px`, async () => {
      await tab(t);
      if (t === 'search') { await page.click('#chip-samsung-mobile'); await waitFor(page, () => document.querySelectorAll('#results li').length > 0); }
      if (t === 'analytics') { await page.click('#analytics-refresh'); await waitFor(page, () => window.Chart.getChart('chart-categories')); }
      if (t === 'cluster') { await page.click('#cluster-refresh'); await waitFor(page, () => document.getElementById('c-name').textContent !== '–' && document.querySelectorAll('#shard-tree li').length > 0); }
      if (t === 'index') await waitText(page, 'doc-count', /^products \([\d,]+ docs\)$/);
      await waitFor(page, () => document.getAnimations().length === 0); // let CSS animations finish before measuring
      const problems = [];
      if (w.errors.length) problems.push('errors: ' + w.errors.join(' | '));
      if (w.other.length) problems.push('other origin: ' + w.other.join(' '));
      const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
      if (o.sw > o.iw) problems.push(`overflow ${o.sw} > ${o.iw}`);
      if (vp.width < 600) { // 44 px touch targets under 600 px
        const tiny = await page.evaluate(() => [...document.querySelectorAll('button, input, select')].filter((e) => e.checkVisibility() && e.type !== 'hidden').map((e) => [e.id || e.className, e.getBoundingClientRect()]).filter(([, r]) => r.height < 43.5).map(([id, r]) => `${id} ${Math.round(r.width)}x${Math.round(r.height)}`));
        if (tiny.length) problems.push('small touch targets: ' + tiny.slice(0, 4).join(', '));
      }
      const small = await page.evaluate(smallText);
      if (small.length) problems.push('small text: ' + small.slice(0, 3).join(', '));
      await shot('tab-' + t);
      if (problems.length) throw new Error(problems.join('; '));
    });
  }
  await ctx.close();
}

const browser = await chromium.launch();
try { for (const vp of VIEWPORTS) await runViewport(browser, vp); }
finally { await browser.close(); }
console.log(`screenshots: ${SHOTS}`);
console.log(failures ? `${failures} step(s) FAILED` : 'all steps ok');
process.exit(failures ? 1 : 0);
