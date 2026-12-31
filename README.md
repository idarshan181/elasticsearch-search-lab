# Elasticsearch search lab

Brief 06 from my System Design Build Plan ([docs/BRIEF.md](docs/BRIEF.md)). Python 3.12, FastAPI, Elasticsearch 8.15.

There is a short video of this lab at [idarshan18.com/work](https://www.idarshan18.com/work).

## Learn

[docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md): how the inverted index, the search modes, shards and bulk indexing work, with this lab's code map and a glossary.

## What this shows

A search engine is an inverted index plus a pipeline that fills it. The page streams a 200,000-product JSON file into Elasticsearch in batches (with pause, resume and reset, and live docs/sec and ETA), then lets you search it in four modes: full-text, fuzzy (a typo like `Samsng` still matches), prefix and exact. Each result shows the shard it came from, a small panel shows the postings behind a phrase query, and the cluster, shard and analytics panels show what a single node does with primaries, replicas (replicas set to 1 make the cluster yellow: there is no second node to hold them) and `refresh_interval` (documents are invisible to search until the refresh). To break it: stop Elasticsearch in the middle of a run, upload a file with duplicate ids, or ask for page 700.

## Run

    make up          # Elasticsearch and the app; the first start writes 200,000 products
    make down        # stop and remove everything, including the volumes

Open http://localhost:8006.

| What | Port |
|---|---|
| Page and API | 8006 |
| Elasticsearch | 9060 (host) |
| Mock server for page development | 5106 |

## Test and data

    make test              # fast tests on in-memory fakes, no Docker
    make test-int          # the same behaviour on a real Elasticsearch (testcontainers; about 1 GB of free memory, run with the stack down)
    make data N=1000000    # rewrite the dataset in the running app (1 to 1,000,000 records);
                           # only while no indexing run is active: the run is reading that file

## The page without the backend

    node tests/mock/server.mjs                           # the page and a mock API on http://127.0.0.1:5106
    node tests/clickflow.mjs http://127.0.0.1:8006       # drives the page in headless Chromium (1280 px and 390 px)

The click flow needs Playwright; set `PLAYWRIGHT_PATH` to its `index.mjs` if Node cannot find the package. Point it at 5106 to run it against the mock.

## What I learned by breaking it

Not written yet. I fill this in after step 5 of [WALKTHROUGH.md](WALKTHROUGH.md).

## How this was built

I made this lab to learn the topic. I chose it and directed the work. Claude, an AI assistant, wrote the code and the docs. It is inspired by [elastic-search](https://github.com/DarshanGupta17/elastic-search).

The study notes are for me to write, not Claude: "Core rule in my own words" and the predictions in [PLAN.md](PLAN.md), and "What I learned by breaking it" above. Blank ones are still to do.

## Licence

[MIT](LICENSE). The bundled fonts and libraries in `viz/` keep their own licences, next to their files.
