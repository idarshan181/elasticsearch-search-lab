"""The indexing loop: start, pause, resume, reset, throttled publishing.

All state changes happen on the event loop; only the blocking work (reading a batch,
calling the engine) runs in worker threads."""
import asyncio
import contextlib
import inspect
import itertools
import logging
import re
from collections.abc import Callable
from pathlib import Path

from app import dataset, progress
from app.metrics import Metrics
from app.query import BadRequest

log = logging.getLogger(__name__)

BATCH_SIZES = (500, 1000, 2000, 5000, 10000)
SHARDS_RANGE = (1, 9)
REPLICAS_RANGE = (0, 5)
DEFAULT_BATCH_SIZE, DEFAULT_SHARDS, DEFAULT_REPLICAS, DEFAULT_REFRESH = 1000, 3, 0, "1s"
PUBLISH_EVERY = 0.35  # seconds between non-forced snapshots
REFRESH_RE = re.compile(r"^(-1|\d+(ms|s|m))$")


def validate_settings(*, batch_size: int | None = None, shards: int | None = None,
                      replicas: int | None = None, refresh_interval: str | None = None) -> None:
    """Range-check whichever values are given. Used by Start and by PUT /api/index/settings."""
    if batch_size is not None and batch_size not in BATCH_SIZES:
        raise BadRequest(f"batch_size must be one of {', '.join(map(str, BATCH_SIZES))}")
    if shards is not None and not SHARDS_RANGE[0] <= shards <= SHARDS_RANGE[1]:
        raise BadRequest(f"shards must be between {SHARDS_RANGE[0]} and {SHARDS_RANGE[1]}")
    if replicas is not None and not REPLICAS_RANGE[0] <= replicas <= REPLICAS_RANGE[1]:
        raise BadRequest(f"replicas must be between {REPLICAS_RANGE[0]} and {REPLICAS_RANGE[1]}")
    if refresh_interval is not None and not REFRESH_RE.match(refresh_interval):
        raise BadRequest("refresh_interval must be -1 or digits followed by ms, s or m")


class StateError(Exception):
    """The action is not allowed in the current status (the API answers 409)."""


class Indexer:
    def __init__(self, engine, dataset_path: Path, clock: Callable[[], float],
                 publish: Callable | None = None, metrics: Metrics | None = None) -> None:
        self._engine, self._path, self._clock = engine, Path(dataset_path), clock
        self._publish, self._metrics = publish, metrics
        self._task: asyncio.Task | None = None
        # Replaced on every status change: waiters hold the old event, which has been set
        self._changed = asyncio.Event()
        # Held across all of start() and reset(), status check included, so two callers cannot
        # both pass the check and both launch a run
        self._lock = asyncio.Lock()
        self._zero()
        self.status = "idle"
        self._last_published = -1e9  # far in the past: the first emit is never throttled

    def _zero(self) -> None:
        self.indexed = self.failed = self.current_batch = 0
        self.total_detected = self.total_valid = 0
        self.batch_size = DEFAULT_BATCH_SIZE
        self.last_error: str | None = None
        self.history: list[dict] = []
        self._active = 0.0  # seconds of finished `running` stretches
        self._since: float | None = None  # clock stamp when the current stretch began
        self._pause_pending = self._stopping = False
        self._resume = asyncio.Event()
        # (indexed, active_seconds) at the last history point: the next point is the rate since then
        self._point = (0, 0.0)

    def active_seconds(self) -> float:
        return round(self._active + (self._clock() - self._since if self._since is not None else 0.0), 3)

    def snapshot(self) -> dict:
        return progress.snapshot(
            status=self.status, total_detected=self.total_detected, total_valid=self.total_valid,
            indexed=self.indexed, failed=self.failed, active_seconds=self.active_seconds(),
            batch_size=self.batch_size, current_batch=self.current_batch,
            history=self.history, last_error=self.last_error)

    async def wait_status(self, *wanted: str) -> None:
        while self.status not in wanted:
            await self._changed.wait()

    async def _set_status(self, status: str) -> None:
        now = self._clock()
        if status == "running" and self._since is None:
            self._since = now
        elif status != "running" and self._since is not None:
            self._active += now - self._since
            self._since = None
        self.status = status
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()
        await self._emit(force=True)

    async def _emit(self, force: bool = False) -> None:
        now = self._clock()
        if not force and now - self._last_published < PUBLISH_EVERY:
            return
        self._last_published = now
        if not force and self.status == "running":  # forced emits (status changes) are not rate samples
            point = progress.throughput_point(*self._point, self.indexed, self.active_seconds())
            self._point = (self.indexed, point["t"])
            self.history.append(point)
            self.history = self.history[-progress.HISTORY_POINTS:]
            if self._metrics:
                self._metrics.record_throughput(point)
        if self._publish:
            try:
                result = self._publish(self.snapshot())
                if inspect.isawaitable(result):
                    await result
            except Exception:  # a broken subscriber must not turn a finished batch into an error
                log.exception("publish failed")

    async def start(self, batch_size: int = DEFAULT_BATCH_SIZE, shards: int = DEFAULT_SHARDS,
                    replicas: int = DEFAULT_REPLICAS, refresh_interval: str = DEFAULT_REFRESH) -> dict:
        async with self._lock:
            if self.status in ("preparing", "running"):
                raise StateError("Indexing already running")
            validate_settings(batch_size=batch_size, shards=shards, replicas=replicas,
                              refresh_interval=refresh_interval)
            if not self._path.is_file():
                raise BadRequest("No dataset file")
            await self._stop_run()  # a paused run is dropped: Start always recreates the index
            self._zero()
            self.batch_size = batch_size
            await self._set_status("preparing")
            self._task = asyncio.create_task(self._run(shards, replicas, refresh_interval))
            return self.snapshot()

    async def pause(self) -> dict:
        if self.status != "running":
            raise StateError("Indexing is not running")
        self._pause_pending = True
        return self.snapshot()

    async def resume(self) -> dict:
        if self.status != "paused" and not (self.status == "running" and self._pause_pending):
            raise StateError("Indexing is not paused")
        self._pause_pending = False
        self._resume.set()
        return self.snapshot()

    async def reset(self) -> dict:
        async with self._lock:
            try:
                await self._stop_run()
                await asyncio.to_thread(self._engine.delete_index)
            finally:  # whatever happened (engine down), the indexer ends idle with zero counters
                self._zero()
                await self._set_status("idle")
            return self.snapshot()

    async def shutdown(self) -> None:
        """Stop the run (the batch in flight finishes) without touching the index."""
        async with self._lock:
            await self._stop_run()

    async def _stop_run(self) -> None:
        """Let the batch in flight finish, then end the loop without touching the counters."""
        if self._task and not self._task.done():
            self._stopping = True
            self._resume.set()
            await self._task
        self._task = None

    async def _run(self, shards: int, replicas: int, refresh_interval: str) -> None:
        try:
            stats = await asyncio.to_thread(dataset.get_stats, self._path)
            if self._stopping:
                return
            self.total_detected, self.total_valid = stats.total_records, stats.valid_unique
            if not stats.valid_unique:
                raise RuntimeError("No valid records in dataset")
            await asyncio.to_thread(self._engine.recreate_index, shards, replicas, "-1")
            if self._stopping:
                return
            # One generator for the whole run: pause and resume continue from the same file position.
            # Each batch is read in a worker thread because parsing JSON would block the event loop.
            read = lambda: list(itertools.islice(stream, self.batch_size))
            with contextlib.closing(dataset.iter_valid(self._path)) as stream:
                await self._set_status("running")
                batch = await asyncio.to_thread(read)
                while batch:
                    ok, bad = await asyncio.to_thread(self._engine.bulk, batch)
                    if self._stopping:
                        return
                    self.indexed += ok
                    self.failed += bad
                    self.current_batch += 1
                    if self._metrics:
                        self._metrics.record_bulk(ok, bad)
                    await self._emit()
                    # Read ahead before looking at the pause flag, so a pause that arrives during the
                    # last batch finishes the run instead of parking it with refresh still at -1.
                    batch = await asyncio.to_thread(read)
                    if batch and self._pause_pending:  # between batches: the one in flight has finished
                        self._resume.clear()
                        await self._set_status("paused")
                        await self._resume.wait()
                        if self._stopping:
                            return
                        await self._set_status("running")
            # shortcut: after an error the index keeps refresh_interval -1; the next Start recreates it
            await asyncio.to_thread(self._engine.put_settings, refresh_interval=refresh_interval)
            await asyncio.to_thread(self._engine.refresh)
            await self._set_status("completed")
        except Exception as exc:
            if not self._stopping:
                self.last_error = str(exc)
                await self._set_status("error")
