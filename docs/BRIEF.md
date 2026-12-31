# 06 — Elasticsearch visualizer: bulk index, inverted index, shards, fuzzy search

Read [README.md](README.md) first; it sets the environment, layout, build steps and visualiser rules.

**Detail level: reference repo.** Behaviour below was read from a public demo (Python + React). Build it from this brief in Java; do not copy the reference code.

## What it shows

Hundreds of thousands of products stream into a real Elasticsearch index at thousands of docs per second, a phrase is broken into tokens and posting lists, and a typo search ("Samsng") still finds Samsung, with the exact query JSON and the shards that answered.

## Stack

- Java 21, Spring Boot 3 (web, websocket), Maven, the official `co.elastic.clients:elasticsearch-java` 8.15 client, Jackson streaming for the dataset.
- Elasticsearch `8.15.0` single node, security off, `ES_JAVA_OPTS=-Xms1g -Xmx1g`, bound to `127.0.0.1:9200`. On Windows, if ES exits at boot, set `vm.max_map_count=262144` in WSL2 (`wsl -d docker-desktop sysctl -w vm.max_map_count=262144`).
- Frontend: static HTML/JS served by Spring, Chart.js from a CDN for the charts.

## Dataset

A generator command (`mvn -q exec:java -Dexec.args="generate 200000"`) writes `data/products.json` (JSON array). Default 200,000 records so a laptop indexes it in under a minute; accept up to 1,000,000. Five categories (Electronics, Beauty, Kitchen, Art & Craft, Home & Living), each with subcategories, brands, features, materials and a price range. Name = `"{brand} {feature} {material} {product_type}"`; rating 1.0–5.0 (1 dp); quantity 0–1000; currency `INR`; `product_url` `https://example.com/products/{id}`. Seeded random so runs repeat.

Validation per record: `id` (integer) and `name` required; duplicate ids skipped; other fields coerced (missing price/rating → 0).

## Index `products`

Settings from the UI: shards (1–9, default 3), replicas (0–5, default 0), refresh interval (default `1s`). Mapping: `id` long; `name` text + `name.keyword`; `description` text; `category`, `subcategory`, `brand`, `currency`, `product_url` keyword; `price` double; `rating` float; `quantity` integer. Standard analyzer.

## Indexing (unit-test the progress maths)

- Set `refresh_interval: -1` during the run, restore it and call refresh at the end.
- Stream the file; send `_bulk` batches of the chosen size (500 / 1000 / 2000 / 5000 / 10000, default 1000), `_id = id`.
- "Start" deletes and recreates the index, so counters and index always agree.
- Pause suspends the producer between batches (a flag the loop waits on); Resume continues from the same file position. No re-scan.
- Progress snapshot: `{status, total_valid, indexed, failed, percent, docs_per_second, eta_seconds, current_batch, total_batches, elapsed_seconds, throughput_history (last 60), last_error}`. Statuses: idle, preparing, running, paused, completed, error.
- Push snapshots over WebSocket `/ws/indexing` at most every 350 ms, plus on every status change.

## Search

`POST /api/search {q, mode, page, size=15, category?, brand?, price_min?, price_max?, rating_min?, sort?}`. `track_total_hits: true`. Filters go in `bool.filter` (case-insensitive `term` on category and brand; `range` on price and rating). Text clause by mode:
- **Full-text** (default): `multi_match` on `name^3, description, brand^2, category`, `best_fields`, fuzziness `AUTO`.
- **Fuzzy**: `multi_match` on name, description, brand with fuzziness `AUTO`.
- **Prefix**: `multi_match` type `phrase_prefix` on name, description, brand, category.
- **Exact name**: `term` on `name.keyword`, case-insensitive.
- No text and no filters → `match_all`. Sort: relevance (`_score`, then rating), price ↑, price ↓, rating ↓.

Set `explain: true` so each hit returns its real `_shard` and `_node`. Response: `{results:[{id, name, brand, category, price, rating, quantity, score, shard}], total, took_ms, shards:{total, successful, failed}, query (the ES JSON), explanation (one plain sentence)}`.

## Inverted index panel

`POST /api/analyze {text}` runs `_analyze` (standard analyzer) and builds a posting map over three sample docs: 1 "Prestige Ceramic Pan", 2 "Prestige Steel Pan", 3 "Samsung Mobile Phone". Return tokens, `term → [doc ids]`, and the intersection of the phrase's postings. "prestige pan" → `[1, 2]`; "samsung phone" → `[3]`.

## Other endpoints

`GET /api/health` (ES connected, cluster name, version, health, nodes), `GET /api/dataset/info`, `POST /api/dataset/upload` (multipart, streamed to disk, validated while streaming), `POST /api/index/start|pause|resume|reset`, `GET /api/index/progress|stats|settings|mapping`, `PUT /api/index/settings {replicas?, refresh_interval?}`, `GET /api/shards` (`_cat/shards`), `GET /api/cluster/health|stats`, `GET /api/analytics/{categories|brands|prices|ratings|session}`. Errors are 4xx/5xx with `{error}`.

## Screen

Title "Elasticsearch Visualizer", subtitle "Educational cluster dashboard". Tabs: Index, Search, Analytics, Cluster. Header right: health pill (green / yellow / red / Disconnected), "N node(s)", "products (N docs)", refresh button. On phone the tabs become a full-width segmented control and each tab is one column.

**Index tab**
- "Indexing control": tiles Detected, Valid unique, Indexed, Failed, Docs/sec, ETA; green progress bar; line "Batch X/Y · P% · elapsed Ns". Form: Batch size select, Primary shards, Replicas, Refresh interval. Amber note when the index exists: "Primary shard count is fixed at index creation. Reset the index to change shards." Buttons "Upload JSON", "Start", "Pause", "Resume", "Reset index" (red; inline confirm "Delete products index? The JSON file is kept. Confirm / Cancel").
- "Throughput (live)": area chart of docs/sec.
- "Inverted index": input (default "prestige pan"), "Analyze phrase", tokens as pills, the `term → [ids]` map in a code block, "Matching doc IDs".
- "Live settings": replicas and refresh interval with "Apply" (calls PUT; the shard tree updates).

**Search tab**
- "Search playground": input "Search products…", mode pills Full-text / Fuzzy / Prefix / Exact name, chips "Samsung mobile", "Prestige frying pan", "Samsng" (switches to Fuzzy), "Face wash", "Electronics" (sets category Electronics, max price 10000). Filters: Category, Brand, Min price, Max price, Min rating, Sort. Changing a mode, filter or sort re-runs the search (debounced 300 ms).
- Stats: "took Nms · hits N · shards S/T".
- "Results": rows with name, `#id`, "brand · category · ₹price · ★ rating", "score X.XXX · shard N"; Prev / page / Next.
- "Query inspector": the explanation sentence, `POST /products/_search`, pretty JSON of the query.
- "Shards that answered": one row per primary shard with the number of returned hits from it (from each hit's `_shard`).

**Analytics tab**: Products by category (horizontal bars), Top brands, Avg price by category, Rating distribution, Search latency (session), Indexing throughput (session). "Refresh".

**Cluster tab**: stats (Name, Health, Nodes, Active shards, Primary shards, Unassigned, Documents, Store size, JVM heap %), a shard tree (Primary N — docs · size · state in green, Replica N in blue), mapping and settings JSON.

## Click flow

1. Load → health retried 5 times 800 ms apart; header fills; WebSocket connects (reconnect every 2 s).
2. "Start" → status preparing → snapshots drive tiles, bar and chart → completed refreshes the header doc count.
3. "Pause" → stops after the current batch; "Resume" → continues from the same position.
4. "Analyze phrase" → tokens, posting map and intersection update.
5. Search → results, stats, inspector and shard rows update together; a failed search shows the error and keeps old results.
6. Set Replicas 1 and Apply → cluster health turns yellow on a single node; the tree shows unassigned replicas. This is what yellow means: replicas have nowhere to go.

## Walkthrough: check you understand it

Green health → Start with batch 5000 (bar and docs/sec climb) → Pause, Resume → "prestige pan" in the inverted index → "Samsng" in Fuzzy → open the Query inspector and "Shards that answered" → replicas 1 → yellow health.

## Run (PowerShell)

```powershell
Copy-Item .env.example .env
docker compose up -d elasticsearch
mvn -q exec:java "-Dexec.args=generate 200000"
mvn spring-boot:run
Start-Process http://localhost:8000
```

## Acceptance checks

- Unit tests: record validation (missing id, duplicate id, coercion); progress maths (percent, docs/sec, ETA); query builder output JSON for each mode and filter set.
- Integration test (Testcontainers ES): index 1,000 generated products; "Samsng" in Fuzzy returns a Samsung product; "prestige pan" analyze returns `[1, 2]`.
- Start twice in a row leaves the index count equal to the valid record count.
- Pause then Resume indexes every record exactly once.
- Uploading a 1 GB file does not raise heap use above the configured JVM size.
