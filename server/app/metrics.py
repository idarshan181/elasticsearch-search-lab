"""Session-only numbers for the analytics panel: they reset when the app restarts."""
from collections import deque

POINTS = 120


class Metrics:
    def __init__(self) -> None:
        self._latency: deque[int] = deque(maxlen=POINTS)
        self._searches = 0
        self._latency_sum = 0
        self._throughput: deque[dict] = deque(maxlen=POINTS)
        self._indexed = 0
        self._failed = 0

    def record_search(self, took_ms: int) -> None:
        self._searches += 1
        self._latency_sum += took_ms
        self._latency.append(took_ms)

    def record_bulk(self, ok: int, failed: int) -> None:
        self._indexed += ok
        self._failed += failed

    def record_throughput(self, point: dict) -> None:
        self._throughput.append(point)

    def search_stats(self) -> dict:
        n = self._searches
        # "n" is the search's number in the session, so the chart's x axis keeps counting past 120
        first = n - len(self._latency) + 1
        return {"latency": [{"n": first + i, "ms": ms} for i, ms in enumerate(self._latency)],
                "total_searches": n,
                "avg_latency_ms": round(self._latency_sum / n, 1) if n else 0.0}

    def indexing_stats(self) -> dict:
        return {"throughput": list(self._throughput), "total_indexed": self._indexed,
                "total_failed": self._failed}
