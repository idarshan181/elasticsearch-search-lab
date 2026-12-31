# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary: Darshan, a software engineer learning system design by building and breaking each mechanism. He uses this page alone, at a desk, to run the walkthrough in `docs/BRIEF.md`: green health, Start with batch 5000, Pause and Resume, "prestige pan" in the inverted index, "Samsng" in Fuzzy, the Query inspector and "Shards that answered", replicas 1 and yellow health. He fills in the predictions table in `PLAN.md` as he goes.

Secondary, later: engineers who see the lab in a demo video or a portfolio link. They have not read the brief and must understand what happened from the screen alone.

## Product Purpose

A local lab that makes a search engine visible with a real Elasticsearch 8.15 node. A product catalogue streams into the `products` index in bulk batches; a phrase is broken into tokens by the standard analyzer and answered by intersecting posting lists; a typo still finds its target under fuzziness AUTO; each hit names the shard that returned it; and the cluster panels show what one node does with primaries and replicas. Success: after one run the viewer can explain how text becomes tokens, how posting lists answer a phrase, why "Samsng" still finds Samsung, why the primary shard count is fixed while replicas are not, and why one node turns yellow.

## Positioning

Every number on the page comes from a real Elasticsearch node: tokens from `_analyze`, hits, scores and shard numbers from `_search` with the exact query JSON shown, shard rows from `_cat/shards`, health from `_cluster/health`, throughput from real `_bulk` calls. Nothing is simulated or pre-animated.

## Operating Context

- Runs at `http://localhost:8006`; one FastAPI process serves `viz/`, `/api/*` and the WebSocket `/ws/indexing`. One `make up`, cleanup with `make down`.
- Indexing progress arrives over the WebSocket (snapshots at most every 350 ms, plus every status change). Health and index stats are polled every 5 s.
- A 200,000-product run takes about 8–10 s at batch 5000, so the indexing phase is short and watched; most of the session is analyzing phrases and running searches.
- Used alongside `docs/BRIEF.md`, `PLAN.md` (predictions table), `WALKTHROUGH.md`, and the terminal (`docker compose stop elasticsearch` to break it).

## Capabilities and Constraints

- Every label and control in the brief's "Screen" section stays with its exact text: title "Elasticsearch Visualizer", subtitle "Educational cluster dashboard"; tabs Index, Search, Analytics, Cluster; header health pill, "N node(s)", "products (N docs)", refresh; "Indexing control" tiles, progress line, form, amber shard note, "Upload JSON", "Start", "Pause", "Resume", "Reset index" with its inline confirm; "Throughput (live)"; "Inverted index" with "Analyze phrase"; "Live settings" with "Apply"; "Search playground" with mode pills and chips; stats line; "Results"; "Query inspector"; "Shards that answered"; the six analytics charts; the cluster stats, shard tree, mapping and settings.
- The element ids listed at the top of `viz/app.js` and the click flow `tests/clickflow.mjs` must keep working (it is run against the mock on 5106 and the real stack on 8006).
- The API contract in `PLAN.md` does not change.
- Plain HTML, CSS and JavaScript ES modules in `viz/`, no build step, no framework. Chart.js is vendored in `viz/vendor/`; nothing is fetched from another origin at runtime.
- Workspace visualiser rules: light background and dark text; one accent colour for "the thing that just happened"; text at least 14 px; key numbers 28 px or larger; every state change animates 300–600 ms; `prefers-reduced-motion` respected; one column under 600 px.
- The brief asks for a green progress bar, primary shard rows in green and replica rows in blue.
- Terms used on screen: index, document, token, analyzer, posting list, shard, primary, replica, refresh interval, batch, fuzzy, score.

## Evidence on Hand

- Live data only: 200,000 seeded generated products (five categories: Electronics, Beauty, Kitchen, Art & Craft, Home & Living; names like "Samsung Smart Metal Smartphone"), and the three sample documents of the inverted-index panel ("Prestige Ceramic Pan", "Prestige Steel Pan", "Samsung Mobile Phone").
- No users, testimonials or metrics exist; none may be invented.

## Product Principles

1. **Text becomes tokens is the headline.** The inverted index (phrase, tokens, posting lists, intersection) is the first thing the page explains; indexing, search results and the cluster views support it.
2. **Show the machinery, not just the answer.** Every result carries the query JSON that produced it, its score and its shard.
3. **Every number is real.** Show only what Elasticsearch returned; never fake a hit, a token or a shard.
4. **Every change has a cause on screen.** Each status change, search and setting change leaves a log line.
5. **The lab is meant to be broken.** Yellow health, a failed search or a stopped node is shown as clearly as a success.

## Accessibility & Inclusion

Text at least 14 px, key numbers 28 px or larger, WCAG AA contrast, full keyboard use of tabs and controls, 44 px touch targets under 600 px, `prefers-reduced-motion` respected.
