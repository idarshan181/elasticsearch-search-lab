# Tickets: Elasticsearch search lab

Vertical slices from [PLAN.md](PLAN.md). A ticket starts only when every ticket in "Blocked by" is done.

How to work a ticket:
1. Set its status to `in progress`.
2. Write the failing tests first, then the code, until the ticket's tests and all earlier tests pass (`make test`).
3. Commit with the ticket id in the message, e.g. `T3: query builder for the four search modes`.
4. Set its status to `done`, fill in the commit hash, and add one line to "Notes" for anything the next ticket must know.

Run mode: two lanes. Lane A is the backend chain T1 to T7, in order. Lane B is T8, built in a worktree against the API contract in PLAN.md with a mock server, once T0 is done. Reviews run per batch (T1–T4, T5–T7, T8): a spec review and a standards review on the batch's diff, findings applied. Then merge Lane B, drive the click flow on the real stack, and push once at the end.

| # | Ticket | Blocked by | Lane | Status | Commit |
|---|---|---|---|---|---|
| T0 | Scaffold | none | – | done | ec8df97 |
| T1 | Dataset: generator, validation, streaming reader | T0 | A | done | be5d3d2 |
| T2 | Progress maths | T0 | A | done | aaa885f |
| T3 | Query builder | T0 | A | done | 606960e |
| T4 | Inverted index postings | T0 | A | done | 5cb6aa0 |
| T5 | Engine seam, fakes, indexer | T1, T2 | A | done | 1a37752 |
| T6 | HTTP API, WebSocket, upload | T3, T4, T5 | A | done | f978690 |
| T7 | Elasticsearch adapter and integration tests | T6 | A | done | 4308471 |
| T8 | Visualiser, mock server, click-flow script | T0 | B | done | 661ac14 |
| T9 | Real stack: merge, click flow, 1 GB upload | T7, T8 | – | done | 0ada306 |

## What each ticket delivers

**T0 Scaffold.** From `~/Developer/system-design`, run `bin/new-project.sh 06 elasticsearch-search-lab python "Elasticsearch search lab"`. It keeps this PLAN.md and TICKETS.md and creates the private GitHub repo. Then:
- `server/pyproject.toml` (Python ≥ 3.12; `fastapi`, `uvicorn[standard]`, `elasticsearch>=8.15,<9`, `ijson`, `python-multipart`; test extra `pytest`, `pytest-asyncio`, `httpx`, `testcontainers`), `server/Dockerfile` (`python:3.12-slim` + `uv`).
- `compose.yaml`: `elasticsearch` (8.15.0, single node, security off, cluster `search-lab`, `ES_JAVA_OPTS` default `-Xms512m -Xmx512m`, `127.0.0.1:9060:9200`, volume `esdata`, healthcheck on `_cluster/health`) and `app` (`127.0.0.1:8006:8006`, `./viz:/srv/viz:ro`, volume `dataset:/data`, `mem_limit: 512m`, depends on a healthy `elasticsearch`, healthcheck on `/api/health`). No Postgres.
- Makefile: `up` adds `--build`; `test` runs `pytest -m "not integration"`; `test-int` runs `pytest -m integration`; `dev` (`docker compose up --build`, attached); `logs`; `data` (`docker compose exec app python -m app generate $(N)`, `N` default 200000).
- `.env.example` with `API_PORT=8006`, `VIZ_PORT=5106`, `ES_PORT=9060`, `ES_JAVA_OPTS`, `DATASET_SIZE=200000`; CLAUDE.md ports line; `.gitignore` adds `data/`, `*.egg-info/`, `.claude/worktrees/`.
- Stub app: `GET /api/health` answers from Elasticsearch; `viz/index.html` placeholder.

Done when `make up` reports both services healthy, `curl localhost:8006/api/health` shows `"connected": true`, and `make down` removes everything.

**T1 Dataset.** `app/dataset.py`: catalogue table, `generate`, `validate`, `normalize`, `iter_valid`, `scan`, the chunk-fed validator, the stats cache. `python -m app generate N`. Tests 1–9.

**T2 Progress maths.** `app/progress.py`. Tests 10–15.

**T3 Query builder.** `app/query.py`: `build_search`, `explain`, a `BadRequest` error for the 400 cases. Tests 16–23.

**T4 Inverted index postings.** `app/inverted.py`: sample documents, `postings`, `intersect`. Tests 24–25.

**T5 Engine seam, fakes, indexer.** `app/engine.py` (the `SearchEngine` protocol only), `tests/fakes.py` (`FakeEngine`, `FakeClock`), `app/indexer.py`, `app/metrics.py`. Tests 26–37.

**T6 HTTP API, WebSocket, upload.** `app/main.py` with `create_app(engine, data_dir, clock)`: every route in the contract, error mapping, upload, WebSocket, static files, dataset generation on first start. Tests 38–44.

**T7 Elasticsearch adapter and integration tests.** `ElasticEngine` in `app/engine.py`, wired in `python -m app`. `tests/test_integration.py` behind the `integration` marker with testcontainers (Elasticsearch 8.15.0, 512 MB heap). README: what it shows, run, ports. Tests 45–52. Done when `make test-int` passes, `make test` still runs without Docker, and on `make up` a Start from `curl` indexes the 200,000 records.

**T8 Visualiser, mock server, click-flow script.** `viz/index.html`, `app.js`, `style.css`, `vendor/chart.umd.min.js`; `tests/mock/server.mjs` (port 5106); `tests/clickflow.mjs`. Everything in PLAN.md's Visualiser section. Done when the brief's click flow 1–6 passes on the mock at 1280 px and at 390 px, with no console errors, no horizontal scroll and no text under 14 px.

**T9 Real stack.** Merge Lane B. `make up`. Tests 53–55. `make test && make test-int && make scan`, push, HANDOFF.md.

## Notes

- T0: `make up` builds and starts `elasticsearch` (9060) and `app` (8006), both healthy in about 30 s; Elasticsearch uses about 975 MB of RAM at 512 MB heap, the app 71 MB. `server/app/main.py` is a stub (health + static files) that T6 replaces. `.env` is read by compose only.
- T1: `dataset.generate(n, path, seed=42) -> Stats`, `scan(path) -> Stats`, `get_stats(path) -> Stats` (cached by path+mtime+size), `remember(path, stats)`, `iter_valid(path) -> Iterator[dict]`, `validate(rec) -> str|None`, `normalize(rec) -> dict`, `ChunkValidator().feed(bytes)` / `.finish() -> Stats`. `Stats(total_records, valid_unique, errors)` dataclass; error lines look like `Record 3: Duplicate id 2`. Whole-file rejects raise `DatasetError(ValueError)` (scan, finish and feed); upload should write the `.part` file, `finish()`, then `os.replace` and `remember(path, stats)`. Note ijson's coroutine ends itself after the root array closes, so trailing bytes are ignored.
- T2: `progress.snapshot(*, status, total_detected, total_valid, indexed, failed, active_seconds, batch_size, current_batch=0, history=(), last_error=None) -> dict` (the full contract snapshot, all keyword-only; `elapsed_seconds` = `active_seconds`; history trimmed to the last 60); `progress.throughput_point(prev_indexed, prev_t, indexed, t) -> {"t", "dps"}` builds one history point (rate since the previous snapshot), the indexer appends it.
- T3: `query.build_search(request: dict) -> dict` (ES body; absent or `None` keys use defaults, blank `q`/`category`/`brand` count as absent), `query.explain(request: dict) -> str`, `query.BadRequest(ValueError)` for every 400 (the API maps it; it carries a plain message). Both functions validate, so `explain` raises the same errors. Numbers must be real JSON numbers (a string `price_min` is a 400).
- T4: `inverted.SAMPLE_DOCS: dict[int, str]`, `inverted.postings(doc_tokens: dict[int, list[str]]) -> dict[str, list[int]]` (terms and ids sorted), `inverted.intersect(index, tokens: list[str]) -> list[int]`. Callers get tokens from `engine.analyze(text)` and build `postings` from `analyze` of each `SAMPLE_DOCS` value.
- T5: `engine.SearchEngine` protocol (sync: `health`, `recreate_index(shards, replicas, refresh_interval)`, `delete_index`, `bulk(docs) -> (ok, failed)`, `refresh`, `get_settings`, `put_settings(*, replicas=None, refresh_interval=None)`, `index_stats`, `get_mapping`, `shards`, `cluster_health`, `cluster_stats`, `aggregate(name)`, `search(body) -> raw ES response`, `analyze(text)`), `engine.EngineUnavailable` (503), `engine.IndexMissing` (404), `engine.PRODUCTS_MAPPING`. `Indexer(engine, dataset_path, clock, publish=None, metrics=None)` with async `start(batch_size=1000, shards=3, replicas=0, refresh_interval="1s")`, `pause()`, `resume()`, `reset()` (all return a snapshot), sync `snapshot()`, `wait_status(*statuses)`; raises `StateError` (409) and `query.BadRequest` (400, validates batch size, shards, replicas, refresh interval, missing file); `publish` may be sync or async and takes the snapshot dict. `Metrics`: `record_search(ms)`, `record_bulk(ok, failed)`, `record_throughput(point)`, `search_stats()`, `indexing_stats()`. Reset/Start wait for the batch in flight to finish (cannot interrupt a bulk call). `FakeEngine` knobs: `down`, `bulk_error`, `fail_if`, `clock`+`bulk_seconds`, `gate` (Semaphore) with `bulk_entered` queue.
- T6: `main.create_app(engine, data_dir, clock=time.monotonic, viz_dir=None) -> FastAPI` (viz dir defaults to `$VIZ_DIR`); module-level `app` reads `ELASTICSEARCH_URL`, `DATA_DIR`, `VIZ_DIR`, `DATASET_SIZE` (the last at startup). The module-level `app` uses a `_LazyEngine` placeholder that imports `ElasticEngine` on first use; T7 replaces it. Tests use `with TestClient(...)` (a run lives on the app loop) and read WebSocket frames instead of polling. `POST /api/search` returns the whole ES body (from, size, sort, query) under `query`. Upload streams 1 MiB chunks to `products.json.part` through `ChunkValidator`, then `os.replace` + `remember`.
- T7: `engine.ElasticEngine(url)` implements `SearchEngine` with the sync client (`_guard` maps `elastic_transport.TransportError` and ES 503 to `EngineUnavailable`, `NotFoundError` to `IndexMissing`; `get_settings`, `index_stats` and `shards` turn a missing index into the empty answer instead). The module-level `app` now builds `ElasticEngine` directly. `index_stats.doc_count` counts primaries only and, with refresh interval -1, stays 0 until the final refresh. Real stack measured: 200,000 docs, batch 5000, 26,076 docs/sec, 7.7 s active (8.5 s wall incl. start), app container 109 MiB. `make test-int`: 10 passed in 22.6 s with testcontainers (Ryuk image already local).

- T8: built in a worktree against `tests/mock/server.mjs` (port 5106, no dependencies), merged at `b6de6bc`. Plain ES modules (`viz/app.js`, `util.js`, `charts.js`), Chart.js 4.6.3 vendored (222 KB). Element ids for scripts are listed at the top of `viz/app.js`. `tests/clickflow.mjs [baseUrl]` drives click flow 1–6 at 1280 and 390 px, plus a sweep per tab (console errors, other origins, overflow, text under 14 px, controls under 44 px at 390).
- T9: on the real stack the click flow first failed: the `paused` WebSocket frame arrived before the Pause HTTP response (status still `running`), and the page went back to `running`; fixed in `0ada306` (an action response is dropped when a frame arrived during the request). After that, two full runs printed `all steps ok`. The Top brands chart shows the top 10 of the 25 brands the endpoint returns. 1 GiB upload (2,315,951 records, 3 invalid): 21 s, app container peak 341 MiB of its 512 MiB, not OOM-killed.

## Review

### Applied after the T1–T4 review (`bb54bb8`)

Non-finite and non-numeric values coerce to 0 (bool is not a number); ids outside the signed 64-bit range are `Invalid id`; falsy text keeps its value; BOM files are plain `Invalid JSON`; `generate` removes its `.part` file on failure; ETA from the unrounded rate, percent capped at 100, floats consistently; `build_search` returns a copy of the sort clause, rejects list/dict `mode` and `sort` and non-finite bounds; `__main__` separates usage errors; why-comments and `# shortcut:` notes added; autouse cache-clearing fixture (`dataset.clear_cache()`); extra tests. One item not done as written: a literal `1e999` in a file cannot become `0.0`, because ijson's C backend rejects it as `Invalid JSON` (pinned by a test); `"inf"`, `"nan"` strings and Python infinities do coerce to 0.

### Rejected

- `explain` ending "sorted by relevance (then rating)": kept. The sort clause really is `_score` then rating, and PLAN.md gives its sentence only as an example.
- `progress.throughput_point` as scope creep: kept. The indexer (T5) uses it and the rate-between-snapshots maths is pure.
- `inverted.SAMPLE_DOCS` as dead code: kept. `POST /api/analyze` (T6) uses it.
- A guard for `batch_size < 1` in `progress.snapshot`: not added. The API accepts only the five batch sizes, so the pure function never sees 0.
- Marking the 100,000-record streaming test slow or shrinking it: kept. 100,000 records and 64 MB are PLAN.md test 9's numbers and the fast suite runs in about 6 s.

### Applied after the T5–T7 review (`7ee1e34`, `1987ee3`, `51b4d3b`, `732d78f`)

- `7ee1e34` indexer: one lock across `start()` and `reset()` (no second run from a racing Start, no Start overwritten by a Reset); Reset always ends `idle` with zero counters even when the engine is down; Pause during the last batch completes the run; the dataset stream is closed on every exit; a failing `publish` callback is logged, not an error; history holds only rate samples (no forced-emit zero points); limits and defaults in one place (`validate_settings`); why-comments; `FakeEngine` versions per id, bulk creating a missing index, distinct replica rows, documented limits; gate timeouts.
- `1987ee3` seam and HTTP: `search` returns a neutral result and the adapter parses Elasticsearch (so `shards` has exactly three keys); adapter moved to `app/elastic.py`, mapping to `app/mapping.py`; `close()` on the protocol and lifespan teardown; app factory `app.main:build` (importing the app builds nothing and does not load `elasticsearch`); fixed `Elasticsearch is not reachable` message; JSON 500 handler; health answers `connected: false` for any failure; `refresh_interval` default in settings; analytics routes without leaked query parameters; WebSocket snapshot under the lock, binary frames tolerated, 1 s send timeout; upload through a unique temp file with a status re-check before the swap; stronger integration tests 45, 47, 49, 50 and shared test helpers.
- `51b4d3b` `uv` image pinned (0.13.1), image installs from `server/uv.lock`; README: `make data` caveat, mock server and click flow.
- `732d78f` integration: the app under test gets its own engine, since shutdown closes it.

### Rejected after the T5–T7 review

- Strict integer types in `StartBody` and `SettingsBody`: pydantic's default coercion (`"1000"`, `1000.0`) is kept. Every value is range-checked after coercion and the page sends real integers, so strictness adds no safety here.
- Making `FakeEngine.search` apply filters, sort and real matching: the fake's search exists for shape and error-path tests. Query semantics are pinned by the exact-JSON builder tests and proven on real Elasticsearch by the integration tests; the fake's limits are in its docstring.
- Removing the README's mock-server row: overtaken, the mock was merged with Lane B and the README now documents it.

### Applied after the T8 review (`07f4ede`)

Live settings send only changed fields (a replicas-only Apply during a run no longer gets 409); page counter changes only after a successful search; inputs are not reverted by the poll; start-up progress does not overwrite a newer frame; `products (– docs)` while disconnected; sequence guards on every loader; only `JSON.parse` is guarded; the alert region is written only on change; the poll skips hidden tabs; WebSocket connect and disconnect are logged; "1 hit"; cluster numbers 28 px; 44 px touch targets under 600 px; 300–400 ms enter animations, chart update animation, all off under reduced motion (watched live); accent only for "just happened", neutral ink for chrome, darker green for graphics; readable disabled buttons; real tooltips (`role="tooltip"`, Escape); dead code removed; named constants; duplicates merged; render split from side effects. Mock: malformed URLs answer 404 instead of crashing, stream errors handled, JSON body cap, non-object bodies. Click flow: Pause as soon as indexing starts and fail if the run completes first, Valid unique read only when non-zero, fuzzy checks the first result only, try/finally restores replicas and routes, no fixed sleep except the 1.5 s freeze check, other-origin WebSockets watched.

### Rejected after the T8 review

- Electronics at or under 10,000 possibly empty on real data: the generator's Electronics range is 199–150,000, so thousands of the 200,000 qualify (confirmed on the real stack).
- A third health refetch 3 s after Apply: PLAN.md says at once and after 1 s; the real node turned yellow within 1 s, and the 5 s poll covers the rest.
- The Electronics chip clearing the text and setting Full-text: kept, recorded as PLAN.md decision 24.
- Reconnect backoff: the brief says reconnect every 2 s.
- Origin and content-type checks and a close-frame echo in the mock: it is a local test double on 127.0.0.1 with fake state.
- The hard-coded default Playwright path: the repo installs no Node dependencies by design; `PLAYWRIGHT_PATH` overrides it.
