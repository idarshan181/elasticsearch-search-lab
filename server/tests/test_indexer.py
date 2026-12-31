import asyncio
import json
import threading

import pytest

from app import dataset
from app.engine import EngineUnavailable
from app.indexer import PUBLISH_EVERY, Indexer, StateError
from app.query import BadRequest
from tests.fakes import FakeClock, FakeEngine

GOOD = [{"id": i, "name": f"product {i}", "price": 1.5, "rating": 3.0, "category": "Kitchen", "brand": "B"}
        for i in range(1, 2501)]
# 2,500 valid, 3 invalid, 2 duplicates: 2,505 detected
DATASET = GOOD + [{"name": "no id"}, {"id": 9000}, "text"] + [GOOD[0], GOOD[1]]


class Rig:
    def __init__(self, tmp_path, records=DATASET):
        self.path = tmp_path / "products.json"
        self.path.write_text(json.dumps(records))
        self.engine, self.clock, self.published = FakeEngine(), FakeClock(), []
        self.engine.clock = self.clock
        self.indexer = Indexer(self.engine, self.path, self.clock, publish=self.published.append)

    async def start(self, **kw):
        return await self.indexer.start(**{"batch_size": 1000, **kw})

    async def finish(self, *statuses):
        await self.indexer.wait_status(*(statuses or ("completed",)))

    def ungate(self):
        """Stop gating and free the bulk call that is waiting."""
        gate, self.engine.gate = self.engine.gate, None
        gate.release()

    async def batch_in_flight(self):
        """Block (in a thread, no polling) until a gated bulk call is running."""
        await asyncio.to_thread(self.engine.bulk_entered.get, True, 5)


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


# 26
async def test_full_run(rig):
    await rig.start()
    await rig.finish()
    snap = rig.indexer.snapshot()
    assert rig.engine.bulk_sizes == [1000, 1000, 500]
    assert (snap["total_batches"], snap["current_batch"], snap["status"]) == (3, 3, "completed")
    assert (snap["indexed"], snap["failed"], snap["percent"]) == (2500, 0, 100.0)
    assert (snap["total_detected"], snap["total_valid"]) == (2505, 2500)
    assert len(rig.engine.docs) == 2500
    assert set(rig.engine.intervals_seen) == {"-1"} and rig.engine.refresh_interval == "1s"
    assert rig.engine.refresh_calls == 1


async def test_start_returns_a_preparing_snapshot_with_zero_counters(rig):
    snap = await rig.start()
    assert snap["status"] == "preparing" and snap["indexed"] == 0
    await rig.finish()


async def test_chosen_settings_reach_the_index(rig):
    await rig.start(shards=5, replicas=1, refresh_interval="5s")
    await rig.finish()
    assert rig.engine.get_settings() == {"exists": True, "number_of_shards": 5, "number_of_replicas": 1,
                                         "refresh_interval": "5s"}


@pytest.mark.parametrize("bad", [{"batch_size": 3}, {"shards": 10}, {"shards": 0}, {"replicas": 6},
                                 {"refresh_interval": "soon"}, {"refresh_interval": "1h"}])
async def test_bad_start_parameters(rig, bad):
    with pytest.raises(BadRequest):
        await rig.start(**bad)
    assert rig.indexer.snapshot()["status"] == "idle"


@pytest.mark.parametrize("ok", ["-1", "250ms", "1s", "5m"])
async def test_good_refresh_intervals(rig, ok):
    await rig.start(refresh_interval=ok)
    await rig.finish()


async def test_start_without_a_dataset_file(rig):
    rig.path.unlink()
    with pytest.raises(BadRequest):
        await rig.start()


# 27
async def test_pause_waits_for_the_batch_then_resume_continues(rig, monkeypatch):
    opened = []
    real = dataset.iter_valid
    monkeypatch.setattr(dataset, "iter_valid", lambda p: opened.append(p) or real(p))
    rig.engine.gate = threading.Semaphore(0)
    await rig.start()
    await rig.batch_in_flight()
    await rig.indexer.pause()
    rig.engine.gate.release()
    await rig.finish("paused")
    rig.engine.gate = None
    assert len(rig.engine.docs) == 1000 and rig.indexer.snapshot()["indexed"] == 1000
    assert rig.indexer.snapshot()["status"] == "paused"
    await rig.indexer.resume()
    await rig.finish()
    assert len(rig.engine.docs) == 2500
    assert sorted(rig.engine.sent_ids) == list(range(1, 2501))
    assert len(opened) == 1


async def test_resume_while_pause_is_pending_cancels_the_pause(rig):
    rig.engine.gate = threading.Semaphore(0)
    await rig.start()
    await rig.batch_in_flight()
    await rig.indexer.pause()
    await rig.indexer.resume()
    rig.ungate()
    await rig.finish()
    assert len(rig.engine.docs) == 2500


# 28
async def test_start_twice_recreates_the_index(rig):
    for _ in range(2):
        await rig.start()
        await rig.finish()
    assert len(rig.engine.docs) == 2500
    assert rig.engine.recreate_calls == 2
    assert set(rig.engine.versions.values()) == {1}  # a missing recreate would leave versions at 2


# 29
async def test_start_while_running_is_refused(rig):
    rig.engine.gate = threading.Semaphore(0)
    await rig.start()
    await rig.batch_in_flight()
    with pytest.raises(StateError, match="Indexing already running"):
        await rig.start()
    rig.ungate()
    await rig.finish()
    assert len(rig.engine.docs) == 2500


# 30
async def test_start_from_paused_is_a_fresh_run(rig):
    rig.engine.gate = threading.Semaphore(0)
    await rig.start()
    await rig.batch_in_flight()
    await rig.indexer.pause()
    rig.ungate()
    await rig.finish("paused")
    snap = await rig.start()
    assert (snap["status"], snap["indexed"], snap["current_batch"]) == ("preparing", 0, 0)
    await rig.finish()
    assert len(rig.engine.docs) == 2500 and rig.indexer.snapshot()["indexed"] == 2500
    assert rig.engine.recreate_calls == 2 and set(rig.engine.versions.values()) == {1}


# 31
async def test_bulk_exception_ends_in_error(rig):
    rig.engine.bulk_error = RuntimeError("boom")
    await rig.start()
    await rig.finish("error")
    assert "boom" in rig.indexer.snapshot()["last_error"]


# 32
async def test_per_document_failures_are_counted(rig):
    rig.engine.fail_if = lambda i: i % 100 == 0
    await rig.start()
    await rig.finish()
    snap = rig.indexer.snapshot()
    assert (snap["failed"], snap["indexed"], snap["percent"]) == (25, 2475, 100.0)


# 33
async def test_pause_and_resume_in_the_wrong_state(rig):
    with pytest.raises(StateError):
        await rig.indexer.pause()
    with pytest.raises(StateError):
        await rig.indexer.resume()
    rig.engine.gate = threading.Semaphore(0)
    await rig.start()
    await rig.batch_in_flight()
    with pytest.raises(StateError):
        await rig.indexer.resume()
    rig.ungate()
    await rig.finish()


# 34
async def test_reset_during_a_run(rig):
    rig.engine.gate = threading.Semaphore(0)
    await rig.start()
    await rig.batch_in_flight()
    reset = asyncio.create_task(rig.indexer.reset())
    rig.engine.gate.release()
    snap = await reset
    assert (snap["status"], snap["indexed"], snap["failed"], snap["current_batch"]) == ("idle", 0, 0, 0)
    assert not rig.engine.has_index


async def test_reset_when_idle_and_when_paused(rig):
    assert (await rig.indexer.reset())["status"] == "idle"
    await rig.start()
    await rig.finish()
    assert (await rig.indexer.reset())["status"] == "idle" and not rig.engine.has_index


# 35
async def test_publishing_is_throttled_but_status_changes_are_not(rig):
    rig.engine.bulk_seconds = 0.1
    stamped = []
    rig.indexer._publish = lambda snap: stamped.append((rig.clock(), snap["status"]))
    await rig.start(batch_size=500)
    await rig.finish()
    running = [t for t, status in stamped if status == "running"]
    # the first running snapshot is the forced one at the status change; the rest are throttled
    gaps = [b - a for a, b in zip(running, running[1:])]
    assert len(running) > 1 and all(g >= PUBLISH_EVERY - 1e-9 for g in gaps)
    statuses = [s for _, s in stamped]
    assert [s for i, s in enumerate(statuses) if i == 0 or s != statuses[i - 1]] == \
        ["preparing", "running", "completed"]


# 36
async def test_paused_time_is_not_elapsed_time(rig):
    rig.engine.gate = threading.Semaphore(0)
    rig.engine.bulk_seconds = 2.0
    await rig.start()
    await rig.batch_in_flight()
    await rig.indexer.pause()
    rig.engine.gate.release()
    await rig.finish("paused")
    before = rig.indexer.snapshot()["elapsed_seconds"]
    rig.clock.advance(100)
    assert rig.indexer.snapshot()["elapsed_seconds"] == before == 2.0


# 37
async def test_no_valid_record_is_an_error(tmp_path):
    rig = Rig(tmp_path, [{"name": "x"}, "y"])
    await rig.start()
    await rig.finish("error")
    assert rig.indexer.snapshot()["last_error"] == "No valid records in dataset"


async def test_unreachable_engine_at_start_is_an_error(rig):
    rig.engine.down = True
    await rig.start()
    await rig.finish("error")
    assert rig.indexer.snapshot()["last_error"]


async def test_session_metrics_are_fed(tmp_path):
    from app.metrics import Metrics
    rig = Rig(tmp_path)
    rig.indexer._metrics = metrics = Metrics()
    rig.engine.bulk_seconds = 0.5
    await rig.start()
    await rig.finish()
    stats = metrics.indexing_stats()
    assert stats["total_indexed"] == 2500 and stats["throughput"]


async def pause_the_run(rig):
    rig.engine.gate = threading.Semaphore(0)
    await rig.start()
    await rig.batch_in_flight()
    await rig.indexer.pause()
    rig.engine.gate.release()
    await rig.finish("paused")
    rig.engine.gate = None


# review: concurrent callers
async def test_two_starts_from_paused_launch_one_run(rig):
    await pause_the_run(rig)
    results = await asyncio.gather(rig.start(), rig.start(), return_exceptions=True)
    assert sorted(type(r).__name__ for r in results) == ["StateError", "dict"]
    await rig.finish()
    assert len(rig.engine.docs) == 2500 and rig.engine.recreate_calls == 2
    assert len(rig.engine.sent_ids) == 1000 + 2500  # the dropped run's batch plus one fresh run
    assert set(rig.engine.versions.values()) == {1}


async def test_start_then_reset_together_end_idle(rig):
    await asyncio.gather(rig.start(), rig.indexer.reset())
    snap = rig.indexer.snapshot()
    assert (snap["status"], snap["indexed"]) == ("idle", 0) and not rig.engine.has_index


async def test_reset_then_start_together_end_completed(rig):
    await asyncio.gather(rig.indexer.reset(), rig.start())
    await rig.finish()
    assert len(rig.engine.docs) == 2500 and rig.engine.recreate_calls == 1


async def test_reset_with_the_engine_down_still_ends_idle(rig):
    rig.engine.gate = threading.Semaphore(0)
    await rig.start()
    await rig.batch_in_flight()
    rig.engine.down = True
    reset = asyncio.create_task(rig.indexer.reset())
    rig.engine.gate.release()
    with pytest.raises(EngineUnavailable):
        await reset
    snap = rig.indexer.snapshot()
    assert (snap["status"], snap["indexed"], snap["current_batch"]) == ("idle", 0, 0)
    rig.engine.down = False
    rig.engine.gate = None
    await rig.start()  # not stuck behind a 409
    await rig.finish()


# review: pause during the last batch
async def test_pause_during_the_last_batch_completes_the_run(rig):
    rig.engine.gate = threading.Semaphore(2)  # batches 1 and 2 pass, batch 3 waits
    await rig.start()
    for _ in range(3):
        await rig.batch_in_flight()
    await rig.indexer.pause()
    rig.engine.gate.release()
    await rig.finish("completed", "paused")
    assert rig.indexer.snapshot()["status"] == "completed"
    assert rig.engine.refresh_calls == 1 and rig.engine.refresh_interval == "1s"
    assert len(rig.engine.docs) == 2500


async def test_the_dataset_stream_is_closed_on_every_exit(rig, monkeypatch):
    closed = []
    real = dataset.iter_valid

    def spy(path):
        try:
            yield from real(path)
        finally:
            closed.append(1)

    monkeypatch.setattr(dataset, "iter_valid", spy)
    await rig.start()
    await rig.finish()
    rig.engine.bulk_error = RuntimeError("boom")
    await rig.start()
    await rig.finish("error")
    rig.engine.bulk_error = None
    await pause_the_run(rig)  # a third run, dropped while paused
    await rig.indexer.reset()
    assert len(closed) == 3


async def test_a_failing_publish_callback_does_not_fail_the_run(rig):
    def broken(snapshot):
        raise RuntimeError("subscriber bug")

    rig.indexer._publish = broken
    await rig.start()
    await rig.finish()
    assert rig.indexer.snapshot()["indexed"] == 2500


async def test_history_holds_only_rate_samples(rig):
    rig.engine.gate = threading.Semaphore(0)
    rig.engine.bulk_seconds = 0.5
    await rig.start()
    await rig.batch_in_flight()
    await rig.indexer.pause()
    rig.engine.gate.release()
    await rig.finish("paused")
    rig.engine.gate = None
    rig.clock.advance(100)
    await rig.indexer.resume()
    await rig.finish()
    history = rig.indexer.snapshot()["throughput_history"]
    assert history and all(p["dps"] > 0 and p["t"] > 0 for p in history)
    assert [p["t"] for p in history] == sorted(p["t"] for p in history)
