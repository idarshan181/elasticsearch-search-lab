from app.progress import HISTORY_POINTS, snapshot, throughput_point


def snap(**over):
    args = dict(status="running", total_detected=200_000, total_valid=200_000, indexed=0, failed=0,
                active_seconds=0, batch_size=5000)
    return snapshot(**{**args, **over})


# 10
def test_quarter_done():
    s = snap(indexed=50_000, active_seconds=10)
    assert (s["percent"], s["docs_per_second"], s["eta_seconds"], s["total_batches"]) == (25.0, 5000.0, 30.0, 40)


def test_snapshot_has_the_contract_keys():
    s = snap(indexed=50_000, active_seconds=10, current_batch=10)
    assert list(s) == ["status", "total_detected", "total_valid", "indexed", "failed", "percent",
                       "docs_per_second", "eta_seconds", "current_batch", "total_batches",
                       "batch_size", "elapsed_seconds", "throughput_history", "last_error"]
    assert s["elapsed_seconds"] == 10 and s["last_error"] is None and s["throughput_history"] == []


# 11
def test_nothing_indexed_yet():
    s = snap()
    assert (s["percent"], s["docs_per_second"], s["eta_seconds"]) == (0, 0, None)


# 12
def test_no_valid_records():
    s = snap(total_valid=0)
    assert (s["percent"], s["total_batches"], s["eta_seconds"]) == (0, 0, None)


# 13
def test_failures_count_towards_percent():
    s = snap(indexed=199_000, failed=1_000, active_seconds=40)
    assert (s["percent"], s["eta_seconds"]) == (100.0, 0)


# 14
def test_batch_count_rounds_up():
    assert snap(total_valid=1000, batch_size=500)["total_batches"] == 2
    assert snap(total_valid=1001, batch_size=500)["total_batches"] == 3
    assert snap(total_valid=200_000, batch_size=10_000)["total_batches"] == 20


# 15
def test_history_keeps_the_last_60():
    history = [{"t": i, "dps": float(i)} for i in range(75)]
    out = snap(history=history)["throughput_history"]
    assert len(out) == HISTORY_POINTS == 60 and out[0]["t"] == 15 and out[-1]["t"] == 74


def test_throughput_point_is_the_rate_since_the_previous_point():
    assert throughput_point(1000, 2.0, 4000, 3.5) == {"t": 3.5, "dps": 2000.0}
    assert throughput_point(0, 0, 10, 0)["dps"] == 0


def test_eta_uses_the_unrounded_rate():
    # 3 docs in 0.7 s is 4.2857.. docs/s (shown 4.29); 10 left / 4.2857 = 2.3, not 10 / 4.29 = 2.33
    s = snap(total_valid=13, indexed=3, active_seconds=0.7, batch_size=500)
    assert (s["docs_per_second"], s["eta_seconds"]) == (4.29, 2.3)


def test_percent_never_exceeds_100():
    assert snap(indexed=200_005)["percent"] == 100.0


def test_zero_values_are_floats():
    s = snap()
    assert type(s["percent"]) is float and type(s["docs_per_second"]) is float
