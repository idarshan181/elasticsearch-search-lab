from app.metrics import Metrics


def test_search_stats():
    m = Metrics()
    assert m.search_stats() == {"latency": [], "total_searches": 0, "avg_latency_ms": 0.0}
    m.record_search(10)
    m.record_search(20)
    assert m.search_stats() == {"latency": [{"n": 1, "ms": 10}, {"n": 2, "ms": 20}],
                                "total_searches": 2, "avg_latency_ms": 15.0}


def test_only_the_last_120_points_are_kept():
    m = Metrics()
    for i in range(130):
        m.record_search(i)
        m.record_throughput({"t": i, "dps": 1.0})
    stats = m.search_stats()
    assert len(stats["latency"]) == 120 and stats["latency"][0]["n"] == 11 and stats["total_searches"] == 130
    assert len(m.indexing_stats()["throughput"]) == 120


def test_indexing_totals():
    m = Metrics()
    m.record_bulk(990, 10)
    m.record_bulk(1000, 0)
    assert m.indexing_stats() == {"throughput": [], "total_indexed": 1990, "total_failed": 10}
