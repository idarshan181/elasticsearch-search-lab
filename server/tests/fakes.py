"""In-memory stand-ins for the two seams: the search engine and the clock."""
import queue
import re
import threading

from app.engine import EngineUnavailable, IndexMissing
from app.mapping import PRODUCTS_MAPPING


class FakeClock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeEngine:
    """Documents in a dict, a word-split analyzer, fixed cluster answers.

    What it does not model (real Elasticsearch is the judge of these, in the integration tests):
    filters, sort order, real fuzzy and prefix matching (search is a substring test on the name),
    real shard routing (a document's shard is id % shards), and the size-25 cap on aggregations.
    It does model: bulk on a missing index creates it, a version per id (bumped on re-index,
    cleared when the index is recreated or deleted), per-document failures.

    Knobs for tests: `down` (every call raises EngineUnavailable), `bulk_error`, `fail_if(id)`,
    `clock` + `bulk_seconds` (each bulk advances the clock), and `gate`: set it to a
    threading.Semaphore(0) and every bulk call puts a marker on `bulk_entered`, then waits for a release."""

    def __init__(self) -> None:
        self.docs: dict[int, dict] = {}
        self.versions: dict[int, int] = {}
        self.recreate_calls = 0
        self.closed = False
        self.has_index = False
        self.shard_count, self.replica_count, self.refresh_interval = 3, 0, "1s"
        self.down = False
        self.bulk_error: Exception | None = None
        self.fail_if = lambda doc_id: False
        self.clock: FakeClock | None = None
        self.bulk_seconds = 0.0
        self.gate: threading.Semaphore | None = None
        self.bulk_entered: queue.Queue = queue.Queue()
        self.bulk_sizes: list[int] = []
        self.sent_ids: list[int] = []
        self.intervals_seen: list[str] = []
        self.refresh_calls = 0

    def _up(self) -> None:
        if self.down:
            raise EngineUnavailable("fake engine is down")

    def _need_index(self) -> None:
        self._up()
        if not self.has_index:
            raise IndexMissing("Index does not exist")

    @property
    def _status(self) -> str:
        return "yellow" if self.replica_count and self.has_index else "green"

    def health(self) -> dict:
        self._up()
        return {"cluster_name": "search-lab", "version": "8.15.0", "status": self._status, "nodes": 1}

    def recreate_index(self, shards: int, replicas: int, refresh_interval: str) -> None:
        self._up()
        self.docs.clear()
        self.versions.clear()
        self.recreate_calls += 1
        self.has_index = True
        self.shard_count, self.replica_count, self.refresh_interval = shards, replicas, refresh_interval

    def delete_index(self) -> None:
        self._up()
        self.docs.clear()
        self.versions.clear()
        self.has_index = False

    def bulk(self, docs: list[dict]) -> tuple[int, int]:
        self._up()
        if self.gate is not None:
            self.bulk_entered.put(len(docs))
            if not self.gate.acquire(timeout=5):  # fail the test instead of hanging pytest
                raise RuntimeError("gate was never released")
        if self.bulk_error:
            raise self.bulk_error
        if not self.has_index:  # like real Elasticsearch, indexing into a missing index creates it
            self.has_index = True
            self.shard_count, self.replica_count, self.refresh_interval = 1, 1, "1s"
        self.bulk_sizes.append(len(docs))
        self.intervals_seen.append(self.refresh_interval)
        ok = failed = 0
        for doc in docs:
            self.sent_ids.append(doc["id"])
            if self.fail_if(doc["id"]):
                failed += 1
            else:
                self.docs[doc["id"]] = doc
                self.versions[doc["id"]] = self.versions.get(doc["id"], 0) + 1
                ok += 1
        if self.clock:
            self.clock.advance(self.bulk_seconds)
        return ok, failed

    def refresh(self) -> None:
        self._need_index()
        self.refresh_calls += 1

    def get_settings(self) -> dict:
        self._up()
        if not self.has_index:
            return {"exists": False}
        return {"exists": True, "number_of_shards": self.shard_count,
                "number_of_replicas": self.replica_count, "refresh_interval": self.refresh_interval}

    def put_settings(self, *, replicas: int | None = None, refresh_interval: str | None = None) -> None:
        self._need_index()
        if replicas is not None:
            self.replica_count = replicas
        if refresh_interval is not None:
            self.refresh_interval = refresh_interval

    def index_stats(self) -> dict:
        self._up()
        return {"exists": self.has_index, "doc_count": len(self.docs),
                "store_size_bytes": len(self.docs) * 300}

    def get_mapping(self) -> dict:
        self._need_index()
        return {"exists": True, "mapping": PRODUCTS_MAPPING}

    def shards(self) -> list[dict]:
        self._up()
        if not self.has_index:
            return []
        rows = []
        for shard in range(self.shard_count):
            docs = sum(1 for i in self.docs if i % self.shard_count == shard)
            rows.append({"shard": shard, "primary": True, "state": "STARTED", "docs": docs,
                         "store_bytes": docs * 300, "node": "node-1"})
            rows += [{"shard": shard, "primary": False, "state": "UNASSIGNED", "docs": None,
                      "store_bytes": None, "node": None} for _ in range(self.replica_count)]
        return rows

    def cluster_health(self) -> dict:
        self._up()
        primaries = self.shard_count if self.has_index else 0
        return {"cluster_name": "search-lab", "status": self._status, "number_of_nodes": 1,
                "active_shards": primaries, "active_primary_shards": primaries,
                "unassigned_shards": primaries * self.replica_count}

    def cluster_stats(self) -> dict:
        self._up()
        return {"docs_count": len(self.docs), "store_size_bytes": len(self.docs) * 300,
                "jvm_heap_used_percent": 41}

    def aggregate(self, name: str) -> list[dict]:
        self._need_index()
        docs = list(self.docs.values())
        if name in ("categories", "brands"):
            field = "category" if name == "categories" else "brand"
            counts: dict = {}
            for d in docs:
                counts[d[field]] = counts.get(d[field], 0) + 1
            return [{"key": k, "count": c} for k, c in sorted(counts.items(), key=lambda kv: -kv[1])]
        if name == "prices":
            groups: dict = {}
            for d in docs:
                groups.setdefault(d["category"], []).append(d["price"])
            return [{"category": k, "avg_price": round(sum(v) / len(v), 2), "count": len(v)}
                    for k, v in groups.items()]
        counts = {}
        for d in docs:
            counts[int(d["rating"])] = counts.get(int(d["rating"]), 0) + 1
        return [{"rating": k, "count": c} for k, c in sorted(counts.items())]

    def search(self, body: dict) -> dict:
        self._need_index()
        text = _first_text(body["query"]).lower()
        hits = [d for d in self.docs.values() if text in d["name"].lower()]
        scored = "_score" in body["sort"]
        page = hits[body["from"]:body["from"] + body["size"]]
        return {"hits": [{"source": d, "score": 1.0 if scored else None, "shard": d["id"] % self.shard_count}
                         for d in page],
                "total": len(hits), "took_ms": 1,
                "shards": {"total": self.shard_count, "successful": self.shard_count, "failed": 0}}

    def analyze(self, text: str) -> list[str]:
        self._up()
        return re.findall(r"\w+", text.lower())

    def close(self) -> None:
        self.closed = True


def _first_text(node) -> str:
    """The first query string or exact-name value in an ES query; '' for match_all and filters."""
    if isinstance(node, dict):
        if isinstance(node.get("query"), str):
            return node["query"]
        if "name.keyword" in node:
            return node["name.keyword"]["value"]
        for value in node.values():
            if found := _first_text(value):
                return found
    elif isinstance(node, list):
        for value in node:
            if found := _first_text(value):
                return found
    return ""
