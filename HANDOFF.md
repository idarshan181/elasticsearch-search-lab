# Hand-off: Elasticsearch search lab

Brief 06, built in auto mode in Python 3.12 + FastAPI instead of Java (see decision 2). Every ticket T0–T9 is done, reviewed and pushed. `make test` (198) and `make test-int` (10, real Elasticsearch 8.15.0) are green, `make scan` finds no leaks, and the click flow passes on the real stack at 1280 px and 390 px.

## Run it

    make up        # Elasticsearch 8.15.0 + the app; first start writes 200,000 products (about 30 s)
    open http://localhost:8006
    make down      # stops everything and removes both volumes

`make test` runs the fast tests on fakes (no Docker). `make test-int` starts a real Elasticsearch through testcontainers: run it with the stack down, the machine has room for one node only. `node tests/clickflow.mjs http://127.0.0.1:8006` drives the page.

## What works

Each step below was driven in headless Chromium against `make up`, not the mock, twice in a row. Each passed at 1280×800 and 390×844 with no console errors, no request to another origin, no horizontal scroll, no text under 14 px and no control under 44 px at 390.

| Step (brief click flow) | Result on the real stack |
|---|---|
| 1 Load | Health pill `green`, `1 node`, `products (N docs)`, `Live updates: connected`. |
| 2 Start, batch 5000 | `preparing`, then `running`; tiles, bar and throughput chart move; 200,000 documents at about 26,000 docs/sec (7.7 s of indexing). `completed` updates the header to `products (200,000 docs)`. |
| 3 Pause, Resume | Pause stops after the batch in flight (Indexed holds still for 1.5 s); a replicas-only Apply works while paused; Resume continues from the same file position; Indexed ends equal to Valid unique, every `_version` is 1 (integration test 50). |
| 4 Analyze phrase | `prestige pan` gives tokens `prestige`, `pan` and matching ids `1, 2`; `samsung phone` gives `3`. |
| 5 Search | `Samsng` chip switches to Fuzzy: 6,674 hits, first result Samsung, stats `took · hits · shards 3/3`, the inspector shows `POST /products/_search` and the JSON. Exact name `Samsng`: 0 hits, no error. Electronics chip: category Electronics, max price 10000, all results Electronics. A failed search shows the error and keeps the old results. |
| 6 Replicas 1, Apply | Health `yellow`; the Cluster tab shows 3 UNASSIGNED replicas. Back to 0: `green`. |
| Analytics | All six charts draw from real aggregations. |
| 1 GiB upload (test 54) | 2,315,951 records (3 invalid) streamed and validated in 21 s; app container peak 341 MiB of its 512 MiB limit, not OOM-killed. |

Found only on the real stack and fixed: the `paused` WebSocket frame can arrive before the Pause HTTP response, and the page used to go back to `running` (`0ada306`).

## Decisions made without asking

Full entries in [PLAN.md](PLAN.md#decisions-made-without-asking).

1. Name `elasticsearch-search-lab`.
2. Python + FastAPI, not Java: Maven is not installed (needs `sudo`), memory is tight, and the reference repo is Python.
3. Claude wrote all the code.
4. Inspired by `DarshanGupta17/elastic-search`. The page and the parts that had come from that repo (mapping, query building, aggregations, request models, compose health check, their tests and help texts) were rewritten from scratch in December 2026.
5. Elasticsearch on host port 9060.
6. Elasticsearch heap 512 MB, not 1 GB (`ES_JAVA_OPTS` in `.env`).
7. No Postgres or Redis.
8. Page and API on 8006 from one process.
9. Chart.js vendored, not from a CDN.
10. The app generates the dataset on first start, into a volume.
11. Sync Elasticsearch client called from threads.
12. Prefix mode differs from the brief: `phrase_prefix` fails on keyword fields in 8.15, so `brand` and `category` use a `prefix` query.
13. Percent counts indexed + failed; docs/sec excludes paused time.
14. The throughput chart shows the rate between snapshots.
15. Start from `paused` is a fresh start; Start while running is 409.
16. Refresh interval cannot change during a run (409); replicas can.
17. Upload is refused during a run (409).
18. A page past the 10,000-result window is a 400.
19. The brief's JVM heap check became a 512 MB container limit on the app.
20. `make test` on fakes, `make test-int` on real Elasticsearch.
21. Brand is a text input with suggestions, category a select.
22. The click-flow script is committed.
23. Reviews ran per batch (T1–T4, T5–T7, T8).
24. The Electronics chip also clears the text and sets Full-text.
25. Start and Reset run one at a time (one lock).
26. A pause that lands on the last batch completes the run.
27. The search port returns a neutral result; the adapter parses Elasticsearch.
28. The page was redesigned as a "Grid Specimen" (`DESIGN.md`, `PRODUCT.md`).

## Review findings rejected

Each with its reason in [TICKETS.md](TICKETS.md#review).

- `explain` says "sorted by relevance (then rating)": that is the real sort.
- `progress.throughput_point` as scope creep: the indexer uses it.
- `inverted.SAMPLE_DOCS` as dead code: `/api/analyze` uses it.
- A `batch_size < 1` guard in the pure progress maths: the API only accepts five sizes.
- Shrinking the 100,000-record streaming test: those are PLAN.md's numbers, and the suite runs in 9 s.
- Strict integer request types: values are range-checked after coercion.
- Real query semantics in the fake: the builder tests pin the JSON, integration tests prove behaviour.
- Removing the README mock row: the mock exists now.
- Electronics ≤ 10,000 possibly empty: thousands qualify.
- A third health refetch after Apply: the node turns yellow within 1 s.
- Reconnect backoff: the brief says every 2 s.
- Origin checks in the mock: local test double.
- The click flow imports the `playwright` package; `PLAYWRIGHT_PATH` overrides it.

## Frontend to-do (ranked)

The ten items found while driving the first page are all closed. The redesign closed some; the rest were fixed with it.

1. **Search results all come from shard 0.** Fixed: a line under the shard rows says every shard runs the query and the rows count only the hits on this page. Why it happens (each shard scores with its own term statistics; without a text query, ties go to the lowest shard number) is explained in [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md#why-a-page-can-come-from-one-shard).
2. **Long result list at 390 px.** Fixed by compacting: each result is three lines (name, details, id and score), filters are two across, and the search button sits beside its field. 15 results take about 1,400 px, down from 1,950. The inspector and shard rows still come after them.
3. **Inverted index panel empty before the first Analyze.** Fixed: the default phrase runs on load and the sample documents are always listed.
4. **Code blocks cut long JSON.** Fixed: no height limit, the whole JSON shows.
5. **`#c-name` wraps at 390 px.** Fixed: the name takes a full row.
6. **Throughput chart x-axis.** Fixed: tenths of a second, with an axis title.
7. **Rating distribution, bucket 5.** Fixed: buckets are labelled `1.0–1.9` to `4.0–4.9` and `5.0 only`.
8. **`.tip` info buttons at 390 px.** Fixed: a 16 px icon with a 44 px tap area that no longer stretches the heading.
9. **Charts have only an `aria-label`.** Fixed: each chart has a visually hidden table with the same numbers; the click flow checks it.
10. **Accent overlap.** Fixed: the flash, the newest log line and answering shards are blue. Green is left for primary shards, the progress bar, and healthy or completed states.

Open:

- Replica rows are blue because the brief asks for it, and blue is now also the accent. They use the pale wash; the accent uses solid blue.
