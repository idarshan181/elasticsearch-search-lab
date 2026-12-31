"""The search-engine seam: what the app needs from Elasticsearch, and nothing else.

The real adapter is in app/elastic.py; the in-memory fake is in tests/fakes.py."""
from typing import Protocol

UNREACHABLE = "Elasticsearch is not reachable"


class EngineUnavailable(Exception):
    """Elasticsearch cannot be reached (the API answers 503).

    The message is always the same plain sentence: transport details go to the log, not to clients."""

    def __init__(self, detail: str = "") -> None:
        super().__init__(UNREACHABLE)
        self.detail = detail


class IndexMissing(Exception):
    """The `products` index does not exist (the API answers 404)."""


class SearchEngine(Protocol):
    """Synchronous; callers run it in a worker thread. Methods may raise EngineUnavailable,
    and (except where noted) IndexMissing."""

    def health(self) -> dict:
        """{"cluster_name", "version", "status", "nodes"}"""

    def recreate_index(self, shards: int, replicas: int, refresh_interval: str) -> None:
        """Delete `products` if present, then create it with PRODUCTS_MAPPING."""

    def delete_index(self) -> None:
        """No error when the index is already gone."""

    def bulk(self, docs: list[dict]) -> tuple[int, int]:
        """Index docs with _id = doc["id"]; return (succeeded, failed). Raises on transport failure."""

    def refresh(self) -> None: ...

    def get_settings(self) -> dict:
        """{"exists": False}, or {"exists": True, "number_of_shards", "number_of_replicas", "refresh_interval"}"""

    def put_settings(self, *, replicas: int | None = None, refresh_interval: str | None = None) -> None: ...

    def index_stats(self) -> dict:
        """{"exists", "doc_count", "store_size_bytes"}; no index is not an error."""

    def get_mapping(self) -> dict: ...

    def shards(self) -> list[dict]:
        """[{"shard", "primary", "state", "docs", "store_bytes", "node"}], sorted, primary first; [] without index."""

    def cluster_health(self) -> dict:
        """{"cluster_name", "status", "number_of_nodes", "active_shards", "active_primary_shards", "unassigned_shards"}"""

    def cluster_stats(self) -> dict:
        """{"docs_count", "store_size_bytes", "jvm_heap_used_percent"}"""

    def aggregate(self, name: str) -> list[dict]:
        """name: categories | brands | prices | ratings. Rows as in the API contract."""

    def search(self, body: dict) -> dict:
        """Run the search body. Returns {"hits": [{"source": dict, "score": float | None, "shard": int | None}],
        "total": int, "took_ms": int, "shards": {"total", "successful", "failed"}}."""

    def analyze(self, text: str) -> list[str]:
        """Tokens of the standard analyzer; works without an index."""

    def close(self) -> None:
        """Release the connection."""
