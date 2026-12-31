"""The real adapter: SearchEngine on the official synchronous Elasticsearch client."""
import functools
import logging
import re

from elastic_transport import TransportError
from elasticsearch import ApiError, Elasticsearch, NotFoundError, helpers

from app.engine import EngineUnavailable, IndexMissing
from app.mapping import PRODUCTS_MAPPING

log = logging.getLogger(__name__)


INDEX = "products"


def _guard(method):
    """Translate client exceptions into the two engine exceptions the rest of the app knows."""
    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except NotFoundError as exc:
            raise IndexMissing("Index does not exist") from exc
        except TransportError as exc:  # connection refused, timeout, TLS: Elasticsearch is not reachable
            log.warning("Elasticsearch call failed: %s", exc)
            raise EngineUnavailable(str(exc)) from exc
        except ApiError as exc:
            if exc.status_code == 503:
                log.warning("Elasticsearch answered 503: %s", exc)
                raise EngineUnavailable(str(exc)) from exc
            raise
    return wrapper


TOP_VALUES = 25  # enough for every category and brand the generator has


def _count_per(field: str, **per_bucket: dict) -> dict:
    """A terms aggregation: one bucket per value of `field`, with optional figures inside each."""
    spec = {"terms": {"field": field, "size": TOP_VALUES}}
    return {**spec, "aggs": per_bucket} if per_bucket else spec


def _histogram(field: str, width: int) -> dict:
    return {"histogram": {"field": field, "interval": width, "min_doc_count": 1}}


def _count_row(bucket: dict) -> dict:
    return {"key": bucket["key"], "count": bucket["doc_count"]}


def _price_row(bucket: dict) -> dict:
    mean = bucket["avg_price"]["value"] or 0  # null when no document in the bucket has a price
    return {"category": bucket["key"], "avg_price": round(mean, 2), "count": bucket["doc_count"]}


def _rating_row(bucket: dict) -> dict:
    return {"rating": int(bucket["key"]), "count": bucket["doc_count"]}


# analytics name -> (what to ask Elasticsearch, how to turn one bucket into a row of the API contract)
_REPORTS = {
    "categories": (_count_per("category"), _count_row),
    "brands": (_count_per("brand"), _count_row),
    "prices": (_count_per("category", avg_price={"avg": {"field": "price"}}), _price_row),
    "ratings": (_histogram("rating", 1), _rating_row),
}


def _shard_number(hit: dict) -> int | None:
    match = re.search(r"\[(\d+)\]$", hit.get("_shard", ""))  # "[products][2]"
    return int(match.group(1)) if match else None


class ElasticEngine:
    def __init__(self, url: str) -> None:
        # max_retries=1: a down node should fail the health check quickly, not after four tries
        self._es = Elasticsearch(url, request_timeout=60, max_retries=1)

    @_guard
    def health(self) -> dict:
        info = self._es.options(request_timeout=5).info()
        state = self._es.options(request_timeout=5).cluster.health()
        return {"cluster_name": info["cluster_name"], "version": info["version"]["number"],
                "status": state["status"], "nodes": state["number_of_nodes"]}

    @_guard
    def recreate_index(self, shards: int, replicas: int, refresh_interval: str) -> None:
        self._es.indices.delete(index=INDEX, ignore_unavailable=True)
        self._es.indices.create(index=INDEX, mappings=PRODUCTS_MAPPING, settings={
            "number_of_shards": shards, "number_of_replicas": replicas, "refresh_interval": refresh_interval})

    @_guard
    def delete_index(self) -> None:
        self._es.indices.delete(index=INDEX, ignore_unavailable=True)

    @_guard
    def bulk(self, docs: list[dict]) -> tuple[int, int]:
        actions = ({"_index": INDEX, "_id": doc["id"], "_source": doc} for doc in docs)
        ok, errors = helpers.bulk(self._es, actions, chunk_size=len(docs), raise_on_error=False)
        return ok, len(errors)

    @_guard
    def refresh(self) -> None:
        self._es.indices.refresh(index=INDEX)

    @_guard
    def get_settings(self) -> dict:
        try:
            raw = self._es.indices.get_settings(index=INDEX)[INDEX]["settings"]["index"]
        except NotFoundError:
            return {"exists": False}
        # Elasticsearch returns every setting as a string
        return {"exists": True, "number_of_shards": int(raw["number_of_shards"]),
                "number_of_replicas": int(raw["number_of_replicas"]), "refresh_interval": raw.get("refresh_interval", "1s")}

    @_guard
    def put_settings(self, *, replicas: int | None = None, refresh_interval: str | None = None) -> None:
        changes = {}
        if replicas is not None:
            changes["number_of_replicas"] = replicas
        if refresh_interval is not None:
            changes["refresh_interval"] = refresh_interval
        self._es.indices.put_settings(index=INDEX, settings={"index": changes})

    @_guard
    def index_stats(self) -> dict:
        try:
            stats = self._es.indices.stats(index=INDEX)["indices"][INDEX]
        except NotFoundError:
            return {"exists": False, "doc_count": 0, "store_size_bytes": 0}
        # primaries only: replica copies hold the same documents
        return {"exists": True, "doc_count": stats["primaries"]["docs"]["count"],
                "store_size_bytes": stats["total"]["store"]["size_in_bytes"]}

    @_guard
    def get_mapping(self) -> dict:
        return {"exists": True, "mapping": self._es.indices.get_mapping(index=INDEX)[INDEX]["mappings"]}

    @_guard
    def shards(self) -> list[dict]:
        try:
            rows = self._es.cat.shards(index=INDEX, format="json", bytes="b",
                                       h="shard,prirep,state,docs,store,node")
        except NotFoundError:
            return []
        number = lambda v: None if v is None else int(v)  # _cat returns strings, null when unassigned
        out = [{"shard": int(r["shard"]), "primary": r["prirep"] == "p", "state": r["state"],
                "docs": number(r["docs"]), "store_bytes": number(r["store"]), "node": r["node"]}
               for r in rows]
        return sorted(out, key=lambda r: (r["shard"], not r["primary"]))

    @_guard
    def cluster_health(self) -> dict:
        h = self._es.cluster.health()
        return {"cluster_name": h["cluster_name"], "status": h["status"], "number_of_nodes": h["number_of_nodes"],
                "active_shards": h["active_shards"], "active_primary_shards": h["active_primary_shards"],
                "unassigned_shards": h["unassigned_shards"]}

    @_guard
    def cluster_stats(self) -> dict:
        indices = self._es.cluster.stats()["indices"]
        nodes = self._es.nodes.stats(metric="jvm")["nodes"]
        heap = next(iter(nodes.values()))["jvm"]["mem"]["heap_used_percent"]
        return {"docs_count": indices["docs"]["count"], "store_size_bytes": indices["store"]["size_in_bytes"],
                "jvm_heap_used_percent": heap}

    @_guard
    def aggregate(self, name: str) -> list[dict]:
        spec, to_row = _REPORTS[name]
        reply = self._es.search(index=INDEX, size=0, aggs={name: spec})  # size 0: figures only, no hits
        return [to_row(bucket) for bucket in reply["aggregations"][name]["buckets"]]

    @_guard
    def search(self, body: dict) -> dict:
        args = {("from_" if key == "from" else key): value for key, value in body.items()}
        r = self._es.search(index=INDEX, **args)
        # `_shards` also carries `skipped`; the API contract has exactly these three keys
        return {"hits": [{"source": h["_source"], "score": h.get("_score"), "shard": _shard_number(h)}
                         for h in r["hits"]["hits"]],
                "total": r["hits"]["total"]["value"], "took_ms": r["took"],
                "shards": {k: r["_shards"][k] for k in ("total", "successful", "failed")}}

    @_guard
    def analyze(self, text: str) -> list[str]:
        tokens = self._es.indices.analyze(analyzer="standard", text=text)["tokens"]
        return [t["token"] for t in tokens]

    def close(self) -> None:
        self._es.close()

    def document_versions(self) -> list[int]:
        """The `_version` of every document (up to 10,000): 1 means it was written exactly once."""
        hits = self._es.search(index=INDEX, size=10_000, version=True, query={"match_all": {}})["hits"]["hits"]
        return [h["_version"] for h in hits]
