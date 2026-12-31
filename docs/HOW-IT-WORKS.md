# Elasticsearch Search Lab: how it works

**Start here:** run `make up`, open http://localhost:8006, and keep this doc beside the page. Every section below matches something you can see on the page or in the code.

Read one section at a time. Some end with a **Checkpoint**: one question to answer before you move on.

Words in *italics* the first time are in the [Glossary](#glossary) at the bottom.

---

## 1. The whole thing in 30 seconds

You have 200,000 products and a search box. Checking every product for every search is too slow, so the work is done in advance, when the products are written:

1. **Split:** an *analyzer* cuts each text into *tokens*.
2. **Invert:** for each token, keep the list of documents that contain it (the *inverted index*).
3. **Search:** cut the query the same way, fetch the lists for its tokens, combine and *score* them.
4. **Spread:** cut the index into *shards*, so each can be searched on its own and copied to another machine.

The price is paid on the write side. The index must be built, it takes disk space, and a new document is not searchable at once.

> **In one line:** do the work at write time, so that a search only reads short lists.

---

## 2. What we built

### The pieces

| Piece | Where | Job |
|---|---|---|
| Page | `viz/` | Tabs Index, Search, Analytics, Cluster |
| App | `server/app/` (FastAPI, port 8006) | Serves the page and the API, runs the indexing loop |
| Elasticsearch 8.15.0 | container, one node | Stores the `products` index and answers searches |
| Dataset | `/data/products.json` in a volume | Seeded generated products |

The app has a 512 MB memory limit ([compose.yaml:34](../compose.yaml#L34)). Elasticsearch gets a 512 MB Java *heap* by default ([compose.yaml:9](../compose.yaml#L9)).

### The two paths

```
write:  products.json -> Indexer -> _bulk (one batch at a time) -> shards -> refresh -> searchable
read:   browser -> POST /api/search -> build_search -> _search -> every shard -> merged page
```

### Why the core looks the way it does

The parts that decide things are pure: [`build_search`](../server/app/query.py#L111) turns a request into an Elasticsearch body, [`progress.snapshot`](../server/app/progress.py#L8) does the progress maths, and [`postings`](../server/app/inverted.py#L6) with [`intersect`](../server/app/inverted.py#L15) show the inverted index.

Elasticsearch sits behind a *seam*, [`SearchEngine`](../server/app/engine.py#L23), with a real adapter ([`ElasticEngine`](../server/app/elastic.py#L77)) and an in-memory fake ([`FakeEngine`](../server/tests/fakes.py)). Time sits behind a `clock` argument ([main.py:89](../server/app/main.py#L89)).

---

## 3. From text to tokens

The index mapping uses the default, the [standard analyzer](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/analysis-standard-analyzer.html). It does two things to a text:

1. **Tokenize:** split at word boundaries, using the Unicode text segmentation rules.
2. **Lowercase** each token.

It can also remove *stop words*, but that is off by default.

`Prestige Ceramic Pan` becomes `prestige`, `ceramic`, `pan`.

The same analysis runs on the text of a query. A search compares tokens with tokens, not strings with strings. Press **Analyze phrase** to see it: the app asks Elasticsearch for the tokens with the `_analyze` API ([elastic.py:187-189](../server/app/elastic.py#L187-L189)).

> **In one line:** what is in the index is not your text, it is the tokens made from your text.

---

## 4. The inverted index

A normal table goes from document to words. An inverted index goes from word to documents. The list of documents for one term is its *posting list*.

For the panel's three sample documents ([inverted.py:3](../server/app/inverted.py#L3)):

| Term | Posting list |
|---|---|
| `ceramic` | 1 |
| `mobile` | 3 |
| `pan` | 1, 2 |
| `phone` | 3 |
| `prestige` | 1, 2 |
| `samsung` | 3 |
| `steel` | 2 |

To find the documents that contain **all** words of `prestige pan`, intersect the two lists: `[1, 2] ∩ [1, 2] = [1, 2]`. A word with no list makes the result empty ([inverted.py:15-22](../server/app/inverted.py#L15-L22)). Nothing reads the documents themselves.

### What the panel leaves out

The panel is a teaching model. The app builds these lists itself in Python from three documents ([main.py:253-260](../server/app/main.py#L253-L260)); it does not read the lists inside Elasticsearch. The real thing differs in three ways:

- **Any word is enough by default.** A `match` or `multi_match` query combines the words with [`OR`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/query-dsl-match-query.html), not `AND`. The Search tab does not set `operator`, so a document with one of your words can match; documents that fit better score higher.
- **A phrase needs positions.** Intersection says both words are present, not that they are side by side or in order. A [phrase query](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/query-dsl-match-query-phrase-prefix.html) also checks where each word stands.
- **Scoring needs counts.** The index also records how often and in how many documents a term occurs (section 7).

> **In one line:** look up each word's list, then combine the lists; `AND` intersects, `OR` unites.

---

## 5. `text` against `keyword`

A string field has one of two types here ([mapping.py:4-14](../server/app/mapping.py#L4-L14)):

| | [`text`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/text.html) | [`keyword`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/keyword.html) |
|---|---|---|
| Stored in the index as | tokens | the whole value, as written |
| Good for | full-text search | exact match, filters, sorting, aggregations |
| In this lab | `name`, `description` | `brand`, `category`, `subcategory`, `currency`, `product_url` |

`name` is both. `name` is `text`, and `name.keyword` is a second copy of the whole string as a `keyword`. That is a *multi-field*: one value in the source, two ways to search it.

A `keyword` value keeps its capital letters. Where the lab wants case to be ignored it has to ask, with `case_insensitive` on the query ([query.py:72-74](../server/app/query.py#L72-L74)).

> **In one line:** `text` is for finding words, `keyword` is for matching values.

**Checkpoint:** why would a "Products by category" chart be a problem if `category` were `text`?

---

## 6. The four search modes

All four are each built by its own small function, listed in [`_TEXT_CLAUSES`](../server/app/query.py#L67-L97). The **Query inspector** shows the JSON that was sent.

| Mode | Query | Looks at | Use it for |
|---|---|---|---|
| Full-text | [`multi_match`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/query-dsl-multi-match-query.html), `best_fields`, fuzziness `AUTO` ([query.py:77-78](../server/app/query.py#L77-L78)) | `name^3`, `description`, `brand^2`, `category` | the normal search box |
| Fuzzy | `multi_match`, fuzziness `AUTO` ([query.py:81-82](../server/app/query.py#L81-L82)) | `name`, `description`, `brand` | the same without weights |
| Prefix | `bool.should` of three clauses ([query.py:85-89](../server/app/query.py#L85-L89)) | `name`, `description`, `brand`, `category` | a half-typed query |
| Exact name | [`term`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/query-dsl-term-query.html) ([query.py:93](../server/app/query.py#L93)) | `name.keyword` | the whole name and nothing else |

`name^3` multiplies the score from `name` by 3. [`best_fields`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/query-dsl-multi-match-query.html) takes the score of the single best field, not the sum. Full-text and Fuzzy are close relatives here: both allow typos.

A `multi_match` analyzes the query for each field's type. On a `text` field the query becomes lowercase tokens. On the `keyword` fields `brand` and `category` the whole query string is one term, capitals included.

### Why Prefix is three clauses

The brief asked for one `multi_match` of type `phrase_prefix` over all four fields. That fails on Elasticsearch 8.15, because a phrase prefix works only on `text` fields (checked on a real node; decision 12 in [PLAN.md](../PLAN.md#decisions-made-without-asking)). So:

- `name` and `description` get `phrase_prefix`: the words in order, with the **last** word treated as the start of a word.
- `brand` and `category` get a [`prefix`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/query-dsl-prefix-query.html) query: the whole stored value starts with what you typed, ignoring case.

`minimum_should_match: 1` means one of the three clauses is enough.

### Filters

Category, brand, price and rating go into `bool.filter` ([query.py:100-108](../server/app/query.py#L100-L108)). A clause in [filter context](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/query-filter-context.html) answers yes or no and adds nothing to the score.

### Fuzziness `AUTO` and edit distance

*Edit distance* is the number of one-character changes that turn one term into another: change, add or remove a character, or [swap two neighbours](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/query-dsl-match-query.html) (on by default).

[`AUTO`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/common-options.html#fuzziness) picks the number allowed from the length of the term:

| Term length | Edits allowed |
|---|---|
| 1–2 characters | 0 |
| 3–5 characters | 1 |
| 6 or more | 2 |

Each term of the query gets its own allowance. So `philps` (6 characters) is within reach of `philips`. The distance is counted between terms as they are stored, so on a `keyword` field a capital and a small letter are different characters.

> **In one line:** short words must be right, longer words may be a little wrong.

---

## 7. Scoring and order

The default [similarity is BM25](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/index-modules-similarity.html). Roughly, a term counts for more when:

- it appears more often in the field,
- it is rare across documents,
- the field is short.

**Each shard works out "rare" for itself.** The default search type, [`query_then_fetch`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/search-search.html), uses term statistics local to each shard, so the same document could score a little differently on another shard. `dfs_query_then_fetch` collects global statistics first, at the cost of an extra round trip. The lab uses the default.

### The sort the lab sends

With **Relevance** it is not just the score. It is [`["_score", {"rating": "desc"}]`](../server/app/query.py#L9): score first, then the higher rating. The price and rating sorts use one field only, and then the results carry no score.

### Why a page can come from one shard

Look at **Shards that answered**. It can show every hit from one shard, while the stats line says all shards took part. Both are true:

1. **Every shard runs the query.** Each returns its own best candidates.
2. **One node merges them** into one ranking and keeps the first 15: higher score first, then higher rating.

What fills the page from one shard depends on the search.

**With a text query: small score differences.** Generated products look alike, so on one shard thousands of matches share exactly the same score. But each shard computes "rare" from its own documents, so that shared score differs a little from shard to shard. Measured on this lab's 200,000 products with 3 shards:

| Search | Top score, shard 0 | shard 1 | shard 2 | First 15 hits |
|---|---|---|---|---|
| Fuzzy, `Samsng` | **3.110** | 3.096 | 3.087 | all shard 0 |
| Full-text, `samsung mobile` | **11.197** | 11.145 | 11.114 | all shard 0 |
| Full-text, `prestige frying pan` | 31.933 | 31.736 | **31.975** | all shard 2 |

A lead in the second decimal is enough. The score is compared first, so a 4.9-rated product on the leading shard comes before a 5.0-rated one on another shard. With `dfs_query_then_fetch` the scores become equal, and the same three searches return hits from more than one shard.

**With no text: a real tie.** Every match scores 1.0, so rating decides, and many products share the top rating of 5.0. Hits equal in **both** still need an order: the merge takes the lower shard number first, then the order inside the shard. Elasticsearch 8.15 [merges with Lucene's `TopDocs.merge`](https://github.com/elastic/elasticsearch/blob/v8.15.0/server/src/main/java/org/elasticsearch/action/search/SearchPhaseController.java#L249), whose [default tie-breaker is shard index, then doc id](https://github.com/apache/lucene/blob/releases/lucene/9.11.1/lucene/core/src/java/org/apache/lucene/search/TopDocs.java#L32-L41). So the page is all shard 0.

The shard rows count only the hits on the current page ([app.js:360-368](../viz/app.js#L360-L368)), not the matches on each shard.

For a stable order across pages, real applications add a unique [tie-breaker field](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/paginate-search-results.html) to the sort.

> **In one line:** every shard answers; tiny score differences, or ties, decide whose answers you see.

---

## 8. Shards and replicas

A *shard* is a self-contained Lucene index holding part of your documents. There are two kinds:

- a **primary** takes the writes,
- a **replica** is a copy of a primary. It protects against losing a node, and it can serve searches.

Elasticsearch picks the shard from the document's [routing value](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/mapping-routing-field.html), by default its `_id`:

```
routing_factor = num_routing_shards / num_primary_shards
shard          = (hash(_routing) % num_routing_shards) / routing_factor
```

In effect: hash the id, and the hash picks the primary.

### Why the primary count is fixed and the replica count is not

The formula depends on the number of primaries. Change the number and existing documents would be looked for in the wrong place. So it is [set when the index is created](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/scalability.html). To get a different number you build a new index: [split](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/indices-split-index.html), [shrink](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/indices-shrink-index.html) or reindex.

A replica is only a copy. No document moves to another shard when you add or remove one, so the count can change at any time.

The lab allows 1–9 primaries and 0–5 replicas, default 3 and 0 ([indexer.py:21-23](../server/app/indexer.py#L21-L23)).

### Health colours

| Colour | [Meaning](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/cluster-health.html) |
|---|---|
| green | every shard, primary and replica, is placed on a node |
| yellow | every primary is placed, at least one replica is not |
| red | at least one primary is not placed: some data cannot be reached |

Elasticsearch [never puts a replica on the same node as its primary](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/red-yellow-cluster-status.html): a copy that dies with the original protects nothing. With one node there is only one place, so a replica has nowhere to go. Yellow is not an error in your data. It says the redundancy you asked for does not exist.

> **In one line:** primaries decide where data lives; replicas are spare copies, and a spare needs a second node.

**Checkpoint:** why does adding a replica help search throughput on three nodes but not on one?

---

## 9. Indexing 200,000 documents

### Before a run

The generator writes the file with a fixed *seed*, so every run has the same data. A record with no usable `id` or `name` is skipped, and so is a repeated `id`; other fields are converted, not rejected ([`validate`](../server/app/dataset.py#L96), [`normalize`](../server/app/dataset.py#L125)). The file is read as a stream, one record at a time ([`iter_valid`](../server/app/dataset.py#L199)).

### The loop

**Start** goes through [`_run`](../server/app/indexer.py#L171):

1. Count the records.
2. **Delete and recreate** the index, with `refresh_interval: -1` ([indexer.py:179](../server/app/indexer.py#L179)).
3. Read the next batch and send it as one [`_bulk`](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/docs-bulk.html) request, with `_id` set to the product id ([elastic.py:100-103](../server/app/elastic.py#L100-L103)).
4. Add the successes to `indexed` and the per-document errors to `failed`. One bad document does not fail the batch.
5. Repeat until the file ends.
6. Set the chosen refresh interval back and call refresh once ([indexer.py:209-210](../server/app/indexer.py#L209-L210)).

If a bulk request raises, the run ends with status `error`.

### Batch size

One request per document would spend most of its time on round trips. A huge request costs memory on both sides. There is [no single right number](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/tune-for-indexing-speed.html): measure by growing the size until the rate stops rising. The lab offers 500, 1000, 2000, 5000 and 10000 ([indexer.py:20](../server/app/indexer.py#L20)).

Measured on this lab's stack with batch 5000: 200,000 documents at about 26,000 docs/sec, 7.7 s of indexing ([HANDOFF.md](../HANDOFF.md#what-works)).

### Refresh

New documents first sit in a memory buffer. A [refresh](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/near-real-time.html) writes them into a new *segment* and opens it for search. Until then they are stored but not searchable. That is why Elasticsearch is called *near real-time*.

A refresh costs work, and many small segments must be merged later. During a bulk load nobody needs each batch to be searchable, so the [tuning guide](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/tune-for-indexing-speed.html) suggests a longer interval or `-1`, which turns the periodic refresh off. The lab does that for the run and sets your value afterwards.

### Pause and resume

**Pause** does not stop a request that is in flight. It sets a flag, and the loop looks at the flag between batches ([indexer.py:197-207](../server/app/indexer.py#L197-L207)). The loop then waits. The file stays open at the same position, so **Resume** reads on from there: nothing is scanned again and nothing is sent twice. The loop reads the next batch before it looks at the flag, so a pause during the last batch just finishes the run.

This position lives in the app's memory. Restarting the app loses it.

### What the numbers mean

- `percent` counts indexed **plus** failed, so a run with failures still reaches 100 % ([progress.py:22](../server/app/progress.py#L22)).
- `docs_per_second` divides by running time only; paused time is left out ([progress.py:15](../server/app/progress.py#L15)).
- Snapshots reach the page over a *WebSocket*, at most one per 0.35 s, and at once on a status change ([indexer.py:99-102](../server/app/indexer.py#L99-L102)).

> **In one line:** send in batches, refresh once at the end, and pause only between batches.

**Checkpoint:** why does setting `_id` to the product id matter if a batch is ever sent twice?

---

## 10. Paging: the 10,000-result window

Page `p` of size `n` is sent as `from = (p − 1) × n`, `size = n`. To return it, each shard must produce its top `from + size` hits, and the merge must sort them all. Deep pages cost memory and time on every shard.

So Elasticsearch refuses [`from + size` above 10,000](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/paginate-search-results.html) by default (`index.max_result_window`). The lab checks it first and answers 400 with a plain message ([query.py:57-58](../server/app/query.py#L57-L58)). The total count can still be larger, because the lab sets `track_total_hits` ([query.py:120](../server/app/query.py#L120)).

To go further, use `search_after`: "give me the next hits after this one". It needs a sort with a tie-breaker, and a *point in time* if the data changes underneath.

> **In one line:** page numbers are for the first few thousand results; to walk further, continue from the last hit.

---

## 11. Aggregations

The Analytics tab asks questions about **all** documents, not the best ones ([`aggregate`](../server/app/elastic.py#L171-L174)). `size: 0` means "no hits, only the summary".

| Chart | Aggregation | Field |
|---|---|---|
| Products by category | `terms` | `category` |
| Top brands | `terms` (25 asked, 10 drawn) | `brand` |
| Avg price by category | `terms` with a nested `avg` | `category`, `price` |
| Rating distribution | `histogram`, width 1 | `rating` |

They work on `keyword` and number fields, which Elasticsearch stores a second way: column by column (*doc values*), which suits counting and averaging.

Across several shards, `terms` counts [can be approximate](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/search-aggregations-bucket-terms-aggregation.html), because each shard sends only its top buckets. With 5 categories and a few dozen brands, asking for 25 leaves little room for that here (rule of thumb, not checked).

The two "session" charts are not aggregations. The app keeps them in memory ([metrics.py](../server/app/metrics.py#L7)), and they reset when it restarts.

---

## 12. The options, and what each one trades

### How to search text at all

| Option | Good | Bad |
|---|---|---|
| SQL [`LIKE '%word%'`](https://www.postgresql.org/docs/current/functions-matching.html) | Nothing new to run | [No language support and no ranking](https://www.postgresql.org/docs/current/textsearch-intro.html); without a suitable index it reads every row. [`pg_trgm`](https://www.postgresql.org/docs/current/pgtrgm.html) can index it. |
| [PostgreSQL full-text search](https://www.postgresql.org/docs/current/textsearch-intro.html) | One database, transactions, no copy to keep in sync. Has an [inverted index (GIN)](https://www.postgresql.org/docs/current/textsearch-indexes.html), word forms and ranking. `pg_trgm` adds similarity for typos. | Scaling search means scaling the database. Fuzziness and relevance need more assembly. |
| **Elasticsearch** (this lab) | Relevance, typos, aggregations and sharding built in | A second system to run; the data is a copy that can lag or drift from the source; JVM memory |
| [OpenSearch](https://opensearch.org/faq/) | Fork of Elasticsearch 7.10.2 under the Apache 2.0 licence | The two have moved apart since the fork, so check each feature |
| [Apache Solr](https://solr.apache.org/features.html) | Also built on Lucene, mature | A different API and way of operating |

A common design keeps the *source of truth* in a database and feeds the search index from it.

### More or fewer primary shards

| | Fewer | More |
|---|---|---|
| Each search | asks fewer shards, less to merge | runs in parallel, but more requests to merge |
| Overhead | low | each shard costs memory and cluster bookkeeping |
| Growth | a shard can outgrow its node | can spread over more nodes |
| Scoring | statistics cover more documents | statistics are split further (matters most with little data) |

Elastic's [sizing guide](https://www.elastic.co/guide/en/elasticsearch/reference/8.15/size-your-shards.html) suggests shards of roughly 10–50 GB and under 200 million documents. This lab's data is far below that, so three shards are there to be seen, not because they are needed.

### Other knobs

| Knob | Lower | Higher |
|---|---|---|
| Replicas | less disk, faster writes, no spare | survives node loss, more copies to search, each write done again per copy |
| Refresh interval | new documents visible sooner | less indexing work, staler search |
| Batch size | more round trips | more memory per request |
| Fuzziness | fewer false matches | more typos forgiven, more noise, more work |

> **In one line:** every setting trades write cost, read cost, freshness or safety.

---

## 13. Where you'd see this for real

- **Wikipedia's software**, MediaWiki, searches through [CirrusSearch](https://www.mediawiki.org/wiki/Extension:CirrusSearch), which runs on Elasticsearch or OpenSearch.
- **Product search** and **log search** are the usual other examples (rule of thumb).

### In a design interview

1. **Say where the truth lives**, and how changes reach the index.
2. **Say what is searched and what is filtered:** `text` against `keyword`.
3. **Say how results are ranked**, and what breaks ties.
4. **Say how it is split:** primaries for size, replicas for safety and reads.
5. **Say how stale it may be:** the refresh interval plus the delay of your pipeline.
6. **Name the deep-paging limit** and how you would get past it.

---

## 14. Limits of this lab (good talking points)

- **One node.** No replica can be placed, nothing survives its loss, and all shards share one CPU and one disk. Extra shards add no machines here.
- **Security is off** ([compose.yaml:7](../compose.yaml#L7)). The ports are bound to 127.0.0.1. Local use only.
- **One bulk request at a time.** Real loaders use several workers and back off when the cluster says it is busy.
- **The index is rebuilt from nothing** on every Start. A real system usually builds a new index and moves an *alias* to it, so search keeps working.
- **No updates or deletes** of single products, and no source database to stay in step with.
- **Run state is in memory.** An app restart forgets progress.
- **One analyzer.** No synonyms and no language-specific settings.
- **Paging is `from`/`size` only**, with no tie-breaker field.

---

## 15. API cheat sheet

All at `http://localhost:8006`. The full contract is in [PLAN.md](../PLAN.md#api-contract-httplocalhost8006).

| Method | Path | Notes |
|---|---|---|
| POST | `/api/index/start` `pause` `resume` `reset` | the run |
| GET | `/api/index/progress` `stats` `settings` `mapping` | what the run and index look like |
| PUT | `/api/index/settings` | `replicas`, `refresh_interval` |
| GET | `/api/shards`, `/api/cluster/health` `stats` | the cluster |
| POST | `/api/search` | `{q, mode, page, size, category, brand, price_min, price_max, rating_min, sort}` |
| POST | `/api/analyze` | `{"text": ...}` |
| GET | `/api/analytics/{categories,brands,prices,ratings,session}` | the charts |
| WS | `/ws/indexing` | progress snapshots |

```bash
curl -s localhost:9060/_cat/shards/products?v          # ask Elasticsearch directly
curl -s localhost:9060/products/_settings?pretty
curl -s localhost:8006/api/analyze -H 'content-type: application/json' -d '{"text":"prestige pan"}'
```

### Make commands

| Command | Does |
|---|---|
| `make up` | Build and start Elasticsearch and the app; the first start writes the dataset |
| `make down` | Stop and remove everything, **including both volumes** |
| `make test` | Fast tests on fakes |
| `make test-int` | Tests on a real Elasticsearch (run with the stack down) |
| `make data N=...` | Rewrite the dataset |
| `make scan` | gitleaks |

---

## 16. What next

- Answer the questions in [WALKTHROUGH.md](../WALKTHROUGH.md).
- Write your predictions in the PLAN.md "Failure modes to inject" table **before** you run each one.
- Then write "Core rule in my own words" in PLAN.md.

---

## Glossary

### Text and search

- **Analyzer**: the steps that turn text into tokens.
- **Token / term**: one piece of analyzed text; the unit the index stores and compares.
- **Stop word**: a very common word an analyzer may drop.
- **Inverted index**: a map from term to the documents that contain it.
- **Posting list**: the documents for one term.
- **`text` / `keyword`**: analyzed field / whole-value field.
- **Multi-field**: one value indexed in two ways.
- **Edit distance**: how many one-character changes separate two terms.
- **Score / BM25**: how well a document fits the query, and the default formula for it.
- **Filter context**: yes or no matching, with no score.
- **Doc values**: column storage used for sorting and aggregations.
- **Aggregation**: a summary over many documents.

### Cluster and writes

- **Node**: one running Elasticsearch.
- **Index**: a named collection of documents, here `products`.
- **Shard**: a part of an index; itself a Lucene index.
- **Primary / replica**: the shard that takes writes / a copy of it.
- **Routing**: choosing the shard for a document.
- **Bulk request**: many writes in one request.
- **Segment**: an immutable piece of a Lucene index.
- **Refresh**: making recent writes searchable.
- **Near real-time**: searchable shortly after writing, not at once.
- **Result window**: the limit on `from + size`.
- **Point in time**: a frozen view of an index for paging.
- **Alias**: a second name for an index that can be moved.

### Code and runtime

- **Heap**: the memory a Java program uses for its objects.
- **Seam**: an interface where a real dependency can be swapped for a fake in tests.
- **Seed**: a starting number that makes random data repeat.
- **WebSocket**: one connection on which the server can push messages to the page.
