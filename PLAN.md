# Plan: Elasticsearch search lab

Brief: `docs/BRIEF.md` (copied from `documentation/briefs/06-search-engine.md` by `new-project.sh`).

Language: **Python 3.12 + FastAPI**, not the brief's Java (decision 2). Inspired by `github.com/DarshanGupta17/elastic-search` (Python/FastAPI + React). Claude writes all code; Darshan does the walkthrough at the end, then we write the learning doc together.

## Core rule in my own words

(Darshan writes this after the walkthrough: how the analyzer turns text into tokens, how a posting list answers a phrase by intersection, why a typo still matches under fuzziness AUTO, why the primary shard count is fixed but replicas are not, and what yellow health means on one node.)

## Environment (overrides the brief)

| Thing | Brief says | This repo |
|---|---|---|
| Language | Java 21, Spring Boot 3, Maven | Python 3.12, FastAPI, uvicorn, `uv` |
| Elasticsearch | 8.15.0, `127.0.0.1:9200`, 1 GB heap | 8.15.0, host port **9060** (extra-services block), heap **512 MB** by default (`ES_JAVA_OPTS` in `.env`) |
| ES client | `elasticsearch-java` 8.15 | official `elasticsearch` Python client, 8.x, sync, called from threads |
| Streaming JSON | Jackson streaming | `ijson` (C backend) |
| Page | static files served by Spring, Chart.js from a CDN | static files served by FastAPI on **8006**, Chart.js vendored in `viz/vendor/` |
| Ports | 8000 | page + API 8006, Elasticsearch 9060, Lane B mock 5106 |
| Postgres / Redis | none | none (the template's Postgres service is removed) |
| Shell | PowerShell, `mvn` | WSL, `make up / down / test / test-int / dev / logs / data / scan` |

**One command runs everything.** `make up` (`docker compose up -d --build --wait`) starts `elasticsearch` and `app`, both healthy. On its first start the app writes `products.json` (200,000 seeded records) into the `dataset` volume. Open `http://localhost:8006`.

## Design

### Processes

- **`elasticsearch`**: one node, `discovery.type=single-node`, security off, cluster name `search-lab`, data in the `esdata` volume, published on `127.0.0.1:9060`.
- **`app`** (FastAPI, port 8006): serves `viz/` (bind-mounted read-only at `/srv/viz`), `/api/*` and the WebSocket `/ws/indexing`. Holds the dataset file in the `dataset` volume at `/data/products.json`. `mem_limit: 512m` (see the upload check).

### Modules (`server/app/`)

Pure modules have no I/O and no clock. They are the part to learn.

| Module | Kind | What it holds |
|---|---|---|
| `dataset.py` | pure + file | the catalogue table and seeded generator, record validation and coercion, the streaming reader that skips invalid and duplicate records, the chunk-fed validator used by upload |
| `progress.py` | pure | `snapshot(...)`: percent, docs/sec, ETA, batch counts |
| `query.py` | pure | `build_search(request) -> dict` (the Elasticsearch body) and `explain(request) -> str` |
| `inverted.py` | pure | `postings(doc_tokens)` and `intersect(postings, tokens)` |
| `engine.py` | seam | `SearchEngine` protocol and `ElasticEngine`, the real adapter |
| `indexer.py` | core loop | `Indexer`: start, pause, resume, reset, throttled publishing |
| `metrics.py` | state | session-only search latency and indexing throughput (last 120 points each) |
| `main.py` | HTTP | `create_app(engine, data_dir, clock)`, routes, WebSocket, error mapping, static files |
| `__main__.py` | CLI | `python -m app` runs uvicorn; `python -m app generate N` writes the dataset |

Seams (CLAUDE.md rule): Elasticsearch sits behind `SearchEngine`; time sits behind a `clock` callable (`time.monotonic` in production). `server/tests/fakes.py` has `FakeEngine` (an in-memory dict of documents, a lowercase word-split analyzer, fixed cluster answers, optional per-id failures, a gate that lets a test step one bulk call at a time) and `FakeClock`. Fast tests use only the fakes.

### Dataset rules

1. A record is **valid** when it is an object, `name` is present and not null, and `id` is an integer or a string of digits. Anything else is skipped with a reason (`Missing id`, `Missing name`, `Invalid id`, `Not an object`).
2. A valid record whose `id` was already seen is skipped (`Duplicate id N`). The first one wins.
3. Other fields are coerced, never rejected: `price` and `rating` to float (missing or non-numeric → `0.0`), `quantity` to int (→ `0`), the string fields to `str` (missing → `""`).
4. The file root must be a JSON array; otherwise the file is rejected (`JSON root must be an array`). Broken JSON is rejected (`Invalid JSON: ...`).
5. Everything streams: one record in memory at a time, plus the set of seen ids. `# shortcut: the seen-id set costs about 70 bytes per record; fine up to a few million records`.
6. Scan results (`total_records`, `valid_unique`, first 20 error lines) are cached per file (path, mtime, size). The generator and a successful upload fill the cache directly, so no second pass is needed.

Generator: `generate(n, path, seed=42)`, `1 ≤ n ≤ 1,000,000`. The catalogue table (five categories, each with subcategories, brands, features, materials, a price range) is the reference repo's. `name = "{brand} {feature} {material} {product_type}"`, rating 1.0–5.0 (1 dp), quantity 0–1000, price inside the category range (2 dp), currency `INR`, `product_url = https://example.com/products/{id}`, ids 1..n. The same seed gives the same bytes.

### Index `products`

Settings: `number_of_shards` 1–9 (default 3), `number_of_replicas` 0–5 (default 0), `refresh_interval` (default `1s`; accepted form `-1` or digits followed by `ms`, `s` or `m`). Mapping: `id` long; `name` text with `name.keyword`; `description` text; `category`, `subcategory`, `brand`, `currency`, `product_url` keyword; `price` double; `rating` float; `quantity` integer. Standard analyzer.

### Indexer rules

Status is one of `idle`, `preparing`, `running`, `paused`, `completed`, `error`.

1. **Start** is allowed from `idle`, `completed`, `error` and `paused`. From `preparing` or `running` it is refused (409 `Indexing already running`). Start zeroes the counters, sets `preparing`, then: read the dataset stats (cached, or one scan), **delete and recreate** the index with `refresh_interval: -1`, set `running`. Start from `paused` drops the paused run first. So counters and index always agree.
2. **Loop**: take the next batch (up to `batch_size` valid unique records) from the one open stream; send one `_bulk` request with `_id = id`; add its successes to `indexed` and its per-item errors to `failed`; `current_batch += 1`; publish.
3. **Pause** (only while `running`, else 409) sets a flag. The loop checks the flag **between batches**: the batch in flight finishes, then status becomes `paused` and the loop waits. If that batch was the last one, there is nothing left to pause: the run finishes as `completed`. **Resume** (only when paused or pause is pending, else 409) clears the flag and the loop reads on from the same open stream. Nothing is re-scanned and nothing is sent twice.
4. **End of stream**: restore `refresh_interval` to the chosen value, call `_refresh`, set `completed`.
5. A bulk request that raises (Elasticsearch unreachable) sets `error` and `last_error`, and ends the run. No valid record in the file is also `error` (`No valid records in dataset`).
6. **Reset** (any status) cancels the run, deletes the index, zeroes the counters, sets `idle`. The dataset file stays.
7. **Publishing**: a snapshot goes to every WebSocket client at most once per 350 ms; a status change always goes out at once.
8. Reading a batch and sending it both run in worker threads (`asyncio.to_thread`), so the event loop keeps serving the page during a run.

### Progress maths (`progress.snapshot`)

`active_seconds` is time spent in `running` only; paused time does not count.

- `processed = indexed + failed`
- `percent = round(processed / total_valid × 100, 2)`, `0` when `total_valid = 0`
- `docs_per_second = round(indexed / active_seconds, 2)`, `0` when `active_seconds = 0`
- `eta_seconds = round((total_valid − processed) / docs_per_second, 1)`, `null` when `docs_per_second = 0`
- `total_batches = ceil(total_valid / batch_size)`
- `throughput_history`: one point `{t, dps}` per published snapshot while running, where `dps` is the documents indexed since the previous point divided by the time since it, and `t` is `active_seconds`. Only the last 60 points are kept.

### Search rules (`query.build_search`)

Request: `{q, mode, page, size, category, brand, price_min, price_max, rating_min, sort}`. Defaults: `mode: "fulltext"`, `page: 1`, `size: 15`, `sort: "relevance"`. `q` is trimmed; blank means no text clause.

Text clause by mode:

| Mode | Clause |
|---|---|
| `fulltext` | `{"multi_match": {"query": q, "fields": ["name^3", "description", "brand^2", "category"], "type": "best_fields", "fuzziness": "AUTO"}}` |
| `fuzzy` | `{"multi_match": {"query": q, "fields": ["name", "description", "brand"], "fuzziness": "AUTO"}}` |
| `prefix` | `{"bool": {"should": [{"multi_match": {"query": q, "fields": ["name", "description"], "type": "phrase_prefix"}}, {"prefix": {"brand": {"value": q, "case_insensitive": true}}}, {"prefix": {"category": {"value": q, "case_insensitive": true}}}], "minimum_should_match": 1}}` (decision 12) |
| `exact` | `{"term": {"name.keyword": {"value": q, "case_insensitive": true}}}` |

Filters, in this order, go in `bool.filter`: `{"term": {"category": {"value": v, "case_insensitive": true}}}`, the same for `brand`, `{"range": {"price": {"gte": min, "lte": max}}}` with only the bounds given, `{"range": {"rating": {"gte": min}}}`.

Query shape: text and filters → `{"bool": {"must": [text], "filter": [...]}}`; text only → `{"bool": {"must": [text]}}`; filters only → `{"bool": {"filter": [...]}}`; neither → `{"match_all": {}}`.

Sort: `relevance` → `["_score", {"rating": "desc"}]`; `price_asc` → `[{"price": "asc"}]`; `price_desc` → `[{"price": "desc"}]`; `rating_desc` → `[{"rating": "desc"}]`.

Body: `{"from": (page − 1) × size, "size": size, "track_total_hits": true, "explain": true, "query": ..., "sort": ...}`. `explain: true` is there only because it makes each hit carry `_shard` (`"[products][2]"`) and `_node`; the `_explanation` trees are dropped from the response.

Rejected with 400: unknown `mode` or `sort`, `page < 1`, `size` outside 1–100, `price_min > price_max`, and `from + size > 10,000` (Elasticsearch's `max_result_window`).

`explain(request)` returns one plain sentence naming the mode, the fields, each filter and the sort, e.g. `Fuzzy search for "Samsng" on name, description and brand (terms within 1–2 edits still match), sorted by relevance.`

### Inverted index panel (`inverted.py`)

Sample documents: 1 `Prestige Ceramic Pan`, 2 `Prestige Steel Pan`, 3 `Samsung Mobile Phone`. `engine.analyze(text)` runs `_analyze` with the standard analyzer and returns the tokens. `postings({1: [...], 2: [...], 3: [...]})` builds `term → sorted doc ids`. `intersect(postings, tokens)` returns the ids present in every token's posting list (empty when a token is unknown or there are no tokens).

## API contract (`http://localhost:8006`)

Every error is `{"error": "<message>"}` with 400 (bad input), 404 (index does not exist), 409 (wrong state) or 503 (Elasticsearch unreachable). FastAPI's default 422 is mapped to 400. Anything unexpected is a 500 with `{"error": "Internal error"}`; the detail goes to the app log.

**Snapshot** (returned by every `/api/index/*` action, by `GET /api/index/progress`, and sent on the WebSocket):

```json
{"status": "running", "total_detected": 200000, "total_valid": 200000, "indexed": 50000, "failed": 0,
 "percent": 25.0, "docs_per_second": 5000.0, "eta_seconds": 30.0,
 "current_batch": 10, "total_batches": 40, "batch_size": 5000, "elapsed_seconds": 10.0,
 "throughput_history": [{"t": 9.7, "dps": 5120.0}], "last_error": null}
```

| Method and path | Request | 200 response |
|---|---|---|
| `GET /api/health` | | `{"connected": true, "cluster_name": "search-lab", "version": "8.15.0", "status": "green", "nodes": 1}`. Elasticsearch down: still 200, `{"connected": false, "error": "..."}` |
| `GET /api/dataset/info` | | `{"exists": true, "size_bytes": 81234567, "total_records": 200000, "valid_unique": 200000, "errors_sample": []}` |
| `POST /api/dataset/upload` | multipart field `file` | the same shape as info. 400 for broken JSON, a non-array root, or no valid record (the old file is kept). 409 while status is `preparing`, `running` or `paused` |
| `POST /api/index/start` | `{"batch_size": 1000, "shards": 3, "replicas": 0, "refresh_interval": "1s"}` (all optional; `batch_size` one of 500, 1000, 2000, 5000, 10000) | snapshot. 400 bad value or no dataset file; 409 already running |
| `POST /api/index/pause` | | snapshot. 409 unless running |
| `POST /api/index/resume` | | snapshot. 409 unless paused |
| `POST /api/index/reset` | | snapshot with status `idle` |
| `GET /api/index/progress` | | snapshot |
| `GET /api/index/stats` | | `{"exists": true, "doc_count": 200000, "store_size_bytes": 61234567}`; no index: `{"exists": false, "doc_count": 0, "store_size_bytes": 0}` |
| `GET /api/index/settings` | | `{"exists": true, "number_of_shards": 3, "number_of_replicas": 0, "refresh_interval": "1s"}`; no index: `{"exists": false}` |
| `PUT /api/index/settings` | `{"replicas": 1, "refresh_interval": "5s"}` (either or both) | the new settings, same shape as GET. 404 no index; 400 bad value or empty body; 409 for `refresh_interval` while status is `preparing`, `running` or `paused` |
| `GET /api/index/mapping` | | `{"exists": true, "mapping": {...}}` |
| `GET /api/shards` | | `{"shards": [{"shard": 0, "primary": true, "state": "STARTED", "docs": 66712, "store_bytes": 20412345, "node": "a1b2c3"}, {"shard": 0, "primary": false, "state": "UNASSIGNED", "docs": null, "store_bytes": null, "node": null}]}`, sorted by shard, primary first. No index: `{"shards": []}` |
| `GET /api/cluster/health` | | `{"cluster_name": "search-lab", "status": "yellow", "number_of_nodes": 1, "active_shards": 3, "active_primary_shards": 3, "unassigned_shards": 3}` |
| `GET /api/cluster/stats` | | `{"docs_count": 200000, "store_size_bytes": 61234567, "jvm_heap_used_percent": 41}` |
| `GET /api/analytics/categories` | | `{"categories": [{"key": "Kitchen", "count": 40112}]}` (terms, size 25) |
| `GET /api/analytics/brands` | | `{"brands": [{"key": "Samsung", "count": 6701}]}` (terms, size 25) |
| `GET /api/analytics/prices` | | `{"avg_price_by_category": [{"category": "Kitchen", "avg_price": 15012.4, "count": 40112}]}` |
| `GET /api/analytics/ratings` | | `{"rating_distribution": [{"rating": 1, "count": 24880}]}` (histogram, interval 1) |
| `GET /api/analytics/session` | | `{"search": {"latency": [{"n": 1, "ms": 12}], "total_searches": 1, "avg_latency_ms": 12.0}, "indexing": {"throughput": [{"t": 9.7, "dps": 5120.0}], "total_indexed": 200000, "total_failed": 0}}` (works without an index) |
| `POST /api/search` | see Search rules | `{"results": [{"id": 17, "name": "...", "brand": "Samsung", "category": "Electronics", "price": 50123.5, "rating": 4.2, "quantity": 310, "score": 7.413, "shard": 2}], "total": 6701, "took_ms": 9, "page": 1, "size": 15, "shards": {"total": 3, "successful": 3, "failed": 0}, "query": {...}, "explanation": "..."}`. `query` is the whole request body sent to Elasticsearch (`from`, `size`, `track_total_hits`, `explain`, `query`, `sort`). `score` is `null` under a price or rating sort. 404 no index |
| `POST /api/analyze` | `{"text": "prestige pan"}` | `{"tokens": ["prestige", "pan"], "postings": {"ceramic": [1], "mobile": [3], "pan": [1, 2], "phone": [3], "prestige": [1, 2], "samsung": [3], "steel": [2]}, "matching_ids": [1, 2], "sample_docs": [{"id": 1, "name": "Prestige Ceramic Pan"}, {"id": 2, "name": "Prestige Steel Pan"}, {"id": 3, "name": "Samsung Mobile Phone"}]}`. 400 for blank text |
| `WS /ws/indexing` | | the snapshot on connect, then snapshots as the indexer publishes them. Client frames are ignored |
| `GET /` and static | | `viz/index.html` and the other files in `viz/` |

The analytics, mapping and shard endpoints return 404 `Index does not exist` when there is no index, except where the table says otherwise.

## Visualiser (`viz/`, plain HTML/CSS/JS, no build step, served by the app)

Screen, labels and click flow are the brief's ("Screen" and "Click flow" sections), word for word where it quotes text. The page was rewritten from scratch in December 2026; its layout and tooltips were inspired by the reference repo. Additions and fixed points:

- Tabs Index, Search, Analytics, Cluster; under 600 px they are one full-width segmented control and every tab is one column.
- Header: health pill (green / yellow / red / `Disconnected`), `N node(s)`, `products (N docs)`, refresh button. On load, health is tried 5 times, 800 ms apart. Health and index stats are polled every 5 s.
- WebSocket `/ws/indexing`, reconnect every 2 s. On `completed` the header doc count, shard tree and category list refresh.
- Buttons follow the status: Start is enabled in `idle`, `completed`, `error`, `paused`; Pause only in `running`; Resume only in `paused`. The amber shard note shows whenever the index exists.
- Batch size select (500 / 1000 / 2000 / 5000 / 10000); Primary shards 1–9; Replicas 0–5; Refresh interval text.
- Search re-runs 300 ms after a mode, filter, sort or page change. A failed search shows the error and keeps the old results. Category is a select filled from `/api/analytics/categories`; Brand is a text input with suggestions from `/api/analytics/brands`. The `Electronics` chip sets category `Electronics` and max price 10000; `Samsng` switches to Fuzzy.
- "Shards that answered": one row per primary shard `0 .. shards.total − 1`, with the number of returned hits whose `shard` is that number.
- After "Apply" on Live settings: refetch health, shards and settings at once and again after 1 s (health takes a moment to turn yellow).
- An action log (last 50 lines, newest first) records every action and status change.
- Workspace visualiser rules apply: light background, dark text, one accent colour for "the thing that just happened", health colours only on health, text at least 14 px, key numbers at least 28 px, state changes animate 300–600 ms, `prefers-reduced-motion` respected.
- Chart.js 4 from `viz/vendor/chart.umd.min.js` (under 1 MB; the pre-commit hook blocks larger files).

Lane B builds against `tests/mock/server.mjs` (Node, no dependencies, port 5106): it serves `viz/`, answers every endpoint above in the contract's shape, simulates an indexing run on the WebSocket, and turns health yellow when replicas > 0. Lane B also writes `tests/clickflow.mjs` (Playwright), which drives the brief's click flow 1–6 at 1280 px and 390 px against any base URL.

## Test cases (numbers from the brief)

### Dataset (`test_dataset.py`)

1. `{"name": "x"}` → skipped, `Missing id`. `{"id": 1}` → `Missing name`. `{"id": "abc", "name": "x"}` → `Invalid id`. `{"id": "7", "name": "x"}` → valid, id 7. A string in the array → `Not an object`.
2. Ids `[1, 2, 2, 3]` → 3 valid, 1 `Duplicate id 2`; the first record with id 2 is the one kept.
3. `{"id": 1, "name": "x"}` → price 0.0, rating 0.0, quantity 0, other strings `""`. `price: "12.5"` → 12.5. `price: "abc"` → 0.0.
4. `generate(1000, seed=42)` twice → identical bytes. Ids 1..1000. Only the five categories. Every name equals `"{brand} {feature} {material} {product_type}"` from its category's table. Rating within 1.0–5.0 with 1 dp; quantity within 0–1000; currency `INR`; `product_url` `https://example.com/products/{id}`; price within the category range.
5. `generate(0)` and `generate(1_000_001)` raise.
6. Scan of a 5-record file with one missing id and one duplicate → `total_records` 5, `valid_unique` 3, two error lines.
7. Root `{}` → `JSON root must be an array`. Truncated file → `Invalid JSON`.
8. The chunk-fed validator, fed 7 bytes at a time, returns the same stats as the scan of the same file.
9. Streaming: validating 100,000 generated records peaks under 64 MB of new Python memory (`tracemalloc`).

### Progress (`test_progress.py`)

10. `total_valid` 200,000, `indexed` 50,000, `failed` 0, `active_seconds` 10, `batch_size` 5000 → percent 25.0, docs/sec 5000.0, ETA 30.0, `total_batches` 40.
11. `indexed` 0, `active_seconds` 0 → percent 0, docs/sec 0, ETA `null`.
12. `total_valid` 0 → percent 0, `total_batches` 0, ETA `null`.
13. `indexed` 199,000, `failed` 1,000 of 200,000 → percent 100.0, ETA 0.
14. `total_valid` 1,000 with batch 500 → 2 batches; 1,001 → 3; 200,000 with batch 10000 → 20.
15. 75 history points in → the last 60 out.

### Query builder (`test_query.py`)

16. `{q: "Samsng", mode: "fuzzy"}` → exactly `{"from": 0, "size": 15, "track_total_hits": true, "explain": true, "query": {"bool": {"must": [{"multi_match": {"query": "Samsng", "fields": ["name", "description", "brand"], "fuzziness": "AUTO"}}]}}, "sort": ["_score", {"rating": "desc"}]}`.
17. `fulltext`, `prefix` and `exact` each give exactly the clause in the Search rules table.
18. No text, no filters → `{"match_all": {}}`. `q: "   "` counts as no text.
19. The `Electronics` chip, `{category: "Electronics", price_max: 10000}` → `{"bool": {"filter": [{"term": {"category": {"value": "Electronics", "case_insensitive": true}}}, {"range": {"price": {"lte": 10000}}}]}}`.
20. All filters with text → `must` has the text clause and `filter` has category, brand, price (`gte` and `lte`), rating, in that order.
21. Each sort value gives its clause. `page: 3, size: 15` → `from: 30`.
22. 400 cases: mode `nope`, sort `nope`, `page: 0`, `size: 101`, `price_min: 10, price_max: 5`, `page: 667, size: 15` (`from` 9,990, `from + size` 10,005). `page: 666, size: 15` (`from` 9,975, `from + size` 9,990) is accepted.
23. `explain` names the mode and every filter; with no text it says it matches all documents.

### Inverted index (`test_inverted.py`)

24. The three sample documents → postings `{"ceramic": [1], "mobile": [3], "pan": [1, 2], "phone": [3], "prestige": [1, 2], "samsung": [3], "steel": [2]}`.
25. `prestige pan` → `[1, 2]`. `samsung phone` → `[3]`. `prestige phone` → `[]`. `laptop` → `[]`. No tokens → `[]`.

### Indexer on fakes (`test_indexer.py`)

Dataset for these: 2,500 valid records plus 3 invalid and 2 duplicates (2,505 detected).

26. Batch 1000 → bulk calls of 1000, 1000, 500; `total_batches` 3; status `completed`; the fake holds 2,500 documents; `refresh_interval` was `-1` during the run and is `1s` after; refresh was called once; `total_detected` 2,505.
27. Pause during batch 1 → status `paused` after that batch with 1,000 documents, and the count stays 1,000. Resume → `completed` with 2,500; every id was sent exactly once; the dataset stream was opened once.
28. Start, complete, Start, complete → 2,500 documents (index recreated, not doubled).
29. Start while running → 409 and the first run still completes with 2,500.
30. Start from `paused` → a fresh run: 2,500 documents, counters restarted from 0.
31. A bulk call that raises → status `error`, `last_error` set.
32. The fake fails every id divisible by 100 → `failed` 25, `indexed` 2,475, percent 100.0, status `completed`.
33. Pause when idle → 409. Resume when running without a pending pause → 409.
34. Reset during a run → status `idle`, counters 0, no index.
35. Publishing with the fake clock: batches 0.1 s apart → non-forced snapshots are at least 0.35 s apart; every status change is published.
36. 100 s pass on the fake clock while paused → `elapsed_seconds` does not grow.
37. A file with no valid record → status `error`, `No valid records in dataset`.

### HTTP on fakes (`test_api.py`)

38. Every route in the contract answers with the contract's keys.
39. Error mapping: start with `batch_size: 3` → 400 `{error}`; `shards: 10` → 400; `replicas: 6` → 400; `refresh_interval: "soon"` → 400; search with no index → 404; any engine call raising a connection error → 503; `GET /api/health` with the engine down → 200 `{"connected": false, ...}`.
40. Upload: a valid 5-record file → 200 with `total_records` 5 and the file replaced; `{}` → 400 and the old file kept; upload while running → 409.
41. `POST /api/analyze {"text": "prestige pan"}` → `matching_ids` `[1, 2]`; blank text → 400.
42. WebSocket: the first frame is the current snapshot; after Start, frames arrive and the last has status `completed`.
43. `PUT /api/index/settings {"replicas": 1}` → `number_of_replicas` 1; `{}` → 400; `refresh_interval` during a run → 409.
44. `GET /` returns `index.html` from the viz directory.

### Integration on real Elasticsearch 8.15.0 (`test_integration.py`, testcontainers, `make test-int`)

45. Index 1,000 generated products with the real `Indexer` → `count` 1,000 and every `_version` is 1.
46. `Samsng` in `fuzzy` → at least one hit and every hit's name or brand contains `Samsung`. `Samsng` in `exact` → 0 hits.
47. Each of the four modes and each sort runs without error; every hit has a shard number in `0..2`.
48. Analyze `prestige pan` → `[1, 2]`; `samsung phone` → `[3]` (real `_analyze`).
49. Start twice in a row → `count` 1,000.
50. Pause after the first batch (batch 500), Resume → `count` 1,000, every `_version` 1.
51. `PUT` replicas 1 → cluster health `yellow`, `/api/shards` lists 3 unassigned replicas. Back to 0 → `green`.
52. Analytics: categories sum to 1,000; ratings buckets are 1..5; prices has five categories.

### Real stack, once (recorded in HANDOFF.md)

53. `make up`, Start with batch 5000 on the 200,000-record file → completes; header shows `products (200,000 docs)`.
54. A 1 GB generated file uploaded through `POST /api/dataset/upload` finishes with the app container inside its 512 MB limit (peak from `docker stats`).
55. The brief's click flow 1–6 in headless Chromium at 1280 px and 390 px.

## Failure modes to inject

| Failure | My prediction | What actually happened |
|---|---|---|
| Set replicas to 1 on the single node | | |
| Search `Samsng` in Exact name, then Prefix, then Fuzzy | | |
| Search while indexing is running (refresh interval is `-1`) | | |
| `docker compose stop elasticsearch` in the middle of a run, then start it and press Start | | |
| Index with batch 500, then batch 10000: compare docs/sec | | |
| Index with 1 primary shard, then 9 | | |
| Upload a file with duplicate ids and records without a name | | |
| Ask for page 700 of a match-all search | | |
| Search `prestige fry` in Prefix, then `prestige non` | | |

## Decisions made without asking

1. **Name `elasticsearch-search-lab`.** Says what it is; no number code.
2. **Python 3.12 + FastAPI, not Java.** Darshan's instruction for this run: skip Java when it means too much coding and setup. It does here: Maven is not installed (installing needs `sudo`), a Spring Boot JVM would take about 400 MB on a machine that had 1.7 GB free with Elasticsearch still to start, and the typed Java client needs far more code for the same queries. The reference repo is already Python/FastAPI and is Darshan's own, so most of the backend is an adaptation. Brief 08 made the same switch.
3. **Claude writes all the code.** Darshan learns from the walkthrough.
4. **The reference repo:** this lab was inspired by it. The page and the parts that had come from it (mapping, query building, aggregations, request models, compose health check, their tests and help texts) were rewritten from scratch in December 2026. The React + Tailwind + recharts build, the wildcard `should` clauses in its search, resume by re-reading the file from the top and the endpoints the brief does not list (`/api/dataset/facets`, `/api/dataset/warm`, `/api/index/create`, `/api/search-shards`) are not part of this lab.
5. **Elasticsearch on host port 9060**, not 9200 (SETUP.md port scheme).
6. **Elasticsearch heap 512 MB by default**, not 1 GB. The machine had about 1.7 GB of free memory at planning time; the node used 942 MB of RAM at 512 MB heap. Raise it with `ES_JAVA_OPTS` in `.env`.
7. **No Postgres or Redis.** The brief needs neither; the template's Postgres service is removed.
8. **Page and API on 8006** from one process. 5106 is used only by the Lane B mock.
9. **Chart.js vendored, not from a CDN.** The workspace rule is that everything runs locally and offline.
10. **The dataset is generated by the app on first start** (200,000 records, `DATASET_SIZE`), into a named volume, so `make up` alone gives a working page and no root-owned files land in the repo. `make data N=1000000` regenerates it.
11. **Sync Elasticsearch client called from threads**, as the reference does; no second HTTP stack.
12. **Prefix mode is not the brief's query.** `multi_match` with `type: phrase_prefix` over `brand` and `category` fails on Elasticsearch 8.15: `Can only use phrase prefix queries on text fields - not on [category] which is of type [keyword]` (checked on a real node; `lenient: true` returns nothing). So the phrase prefix runs on the two text fields and a case-insensitive `prefix` query covers `brand` and `category`.
13. **Percent counts indexed plus failed**, so a run with failures still ends at 100%. Docs/sec is indexed ÷ running time; paused time is excluded, so a pause does not drag the rate down.
14. **The throughput chart shows the rate between snapshots**, not the running average, so a slowdown is visible.
15. **Start from `paused` is a fresh start; Start while running is refused (409).** Both follow from the brief's "Start deletes and recreates the index".
16. **Refresh interval cannot be changed during a run (409)**, because the run holds it at `-1` and restores the chosen value at the end. Replicas can be changed at any time.
17. **Upload is refused during a run (409)**; the run is reading that file.
18. **A page past Elasticsearch's 10,000-result window is a 400** with a plain message.
19. **Upload translates the brief's JVM heap check**: the app container has `mem_limit: 512m`, and the 1 GB upload must finish inside it. The upload is read in 1 MiB chunks, written to a `.part` file and validated chunk by chunk, then renamed over the old file.
20. **`make test` uses only fakes; `make test-int` starts Elasticsearch with testcontainers** (512 MB heap). With little free memory, run it with the stack down.
21. **Brand is a text input with suggestions, category a select**, both filled from the analytics endpoints, as in the reference UI.
22. **The click-flow script is committed** at `tests/clickflow.mjs`, so a later redesign can re-run it.
23. **Reviews run per batch** (T1–T4, T5–T7, T8), two reviewers each, not per ticket.
24. **The `Electronics` chip also clears the search text and sets Full-text.** The brief only says it sets the category and the max price. With an earlier text such as `Samsng` left in the box, the chip would show that text's results (or none), not the filter. Cleared, it shows a pure filter query (`bool.filter` only, test 19).
25. **Start and Reset run one at a time** (one lock in the indexer). Found in review: two Start requests arriving while a paused run was being dropped both went through and indexed the file twice.
26. **A pause that lands on the last batch does not pause.** Found in review: the run sat in `paused` at 100% with refresh still off until someone pressed Resume.
27. **The app's own search port returns a neutral result** (`hits`, `total`, `took_ms`, `shards`), parsed inside the Elasticsearch adapter, so the fake does not have to imitate Elasticsearch's response format. Found in review.
28. **The page was redesigned as a "Grid Specimen"** (`DESIGN.md`, `PRODUCT.md`), replacing the reference UI's layout and colours. Three things differ from the brief's "Screen" text: tokens are letters built from grid cells instead of pills, the `term → [ids]` map is a ruled table instead of a code block, and results say `rating 4.7` instead of `★ 4.7`. Labels, ids and the click flow are unchanged.

## Who writes what this time

- Tests: Claude
- Core: Claude
- Visualiser: Claude
