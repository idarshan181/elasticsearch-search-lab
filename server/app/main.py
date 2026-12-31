"""HTTP API, WebSocket and static files. Everything real sits behind `engine` and `clock`."""
import asyncio
import contextlib
import logging
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, Request, UploadFile, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, create_model
from starlette.exceptions import HTTPException

from app import dataset, inverted
from app.dataset import CHUNK, ChunkValidator, DatasetError
from app.engine import UNREACHABLE, EngineUnavailable, IndexMissing, SearchEngine
from app.indexer import (DEFAULT_BATCH_SIZE, DEFAULT_REFRESH, DEFAULT_REPLICAS, DEFAULT_SHARDS, Indexer,
                         StateError, validate_settings)
from app.metrics import Metrics
from app.query import BadRequest, build_search, explain

log = logging.getLogger(__name__)
SEND_TIMEOUT = 1.0  # seconds a WebSocket client gets to take a frame before it is dropped
BUSY = ("preparing", "running", "paused")  # statuses where the run still owns the dataset and the index


class StartBody(BaseModel):
    batch_size: int = DEFAULT_BATCH_SIZE
    shards: int = DEFAULT_SHARDS
    replicas: int = DEFAULT_REPLICAS
    refresh_interval: str = DEFAULT_REFRESH


class SettingsBody(BaseModel):
    replicas: int | None = None
    refresh_interval: str | None = None


# Every search field is optional: app.query applies the defaults and the limits. Grouped by JSON type.
_SEARCH_FIELDS = {str: ("q", "mode", "sort", "category", "brand"), int: ("page", "size"),
                  float: ("price_min", "price_max", "rating_min")}
SearchBody = create_model("SearchBody", **{name: (kind | None, None)
                                           for kind, names in _SEARCH_FIELDS.items() for name in names})


class AnalyzeBody(BaseModel):
    text: str = ""


class Hub:
    """The WebSocket clients. The lock keeps one send at a time and makes connect atomic."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, snapshot: Callable[[], dict]) -> None:
        await ws.accept()
        async with self._lock:
            # the snapshot is taken under the lock, so a publish cannot fall between it and the registration
            await ws.send_json(snapshot())
            self._clients.add(ws)

    def drop(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def publish(self, snapshot: dict) -> None:
        async with self._lock:
            for ws in list(self._clients):
                try:
                    # a client with a full buffer must not stall the others or the indexer loop
                    await asyncio.wait_for(ws.send_json(snapshot), SEND_TIMEOUT)
                except Exception:  # a client that cannot be written to is gone
                    self._clients.discard(ws)


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def create_app(engine: SearchEngine, data_dir: str | Path, clock: Callable[[], float] = time.monotonic,
               *, viz_dir: str | Path) -> FastAPI:
    data_path = Path(data_dir) / "products.json"
    metrics, hub = Metrics(), Hub()
    indexer = Indexer(engine, data_path, clock, publish=hub.publish, metrics=metrics)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        if not data_path.exists():
            # In a thread so the event loop stays free; serving starts only after this finishes,
            # which is what the compose healthcheck waits for.
            await asyncio.to_thread(dataset.generate, int(os.getenv("DATASET_SIZE", "200000")), data_path)
        yield
        await indexer.shutdown()
        await asyncio.to_thread(engine.close)

    app = FastAPI(title="Elasticsearch search lab", lifespan=lifespan)
    app.state.indexer = indexer

    for exc_type, status in [(BadRequest, 400), (DatasetError, 400), (IndexMissing, 404),
                             (StateError, 409), (EngineUnavailable, 503)]:
        app.add_exception_handler(exc_type, lambda _, exc, status=status: _error(status, str(exc)))

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception):
        log.exception("unhandled error", exc_info=exc)
        return _error(500, "Internal error")

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError):
        first = exc.errors()[0]
        return _error(400, f"{'.'.join(map(str, first['loc'][1:]))}: {first['msg']}".lstrip(": "))

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException):
        return _error(exc.status_code, str(exc.detail))

    # Routes that call the engine are plain `def`: FastAPI runs them in its thread pool.

    @app.get("/api/health")
    def health() -> dict:
        try:
            return {"connected": True, **engine.health()}
        except Exception:  # the Docker healthcheck calls this; it must answer whatever went wrong
            log.exception("health check failed")
            return {"connected": False, "error": UNREACHABLE}

    def dataset_info() -> dict:
        if not data_path.exists():
            return {"exists": False, "size_bytes": 0, "total_records": 0, "valid_unique": 0, "errors_sample": []}
        try:
            stats = dataset.get_stats(data_path)
        except DatasetError as exc:
            return {"exists": True, "size_bytes": data_path.stat().st_size, "total_records": 0,
                    "valid_unique": 0, "errors_sample": [str(exc)]}
        return {"exists": True, "size_bytes": data_path.stat().st_size, "total_records": stats.total_records,
                "valid_unique": stats.valid_unique, "errors_sample": stats.errors}

    app.get("/api/dataset/info")(dataset_info)

    @app.post("/api/dataset/upload")
    async def upload(file: UploadFile) -> dict:
        if indexer.status in BUSY:
            raise StateError("Indexing is running; the dataset file is in use")
        # a unique temp file: two uploads (or an upload and `make data`) must not share one
        fd, tmp = tempfile.mkstemp(dir=data_path.parent, prefix="upload-", suffix=".part")
        validator = ChunkValidator()
        try:
            with os.fdopen(fd, "wb") as out:
                # one chunk in memory at a time: the app container is limited to 512 MB
                while chunk := await file.read(CHUNK):
                    await asyncio.to_thread(_ingest, out, validator, chunk)
            stats = validator.finish()
            if not stats.valid_unique:
                raise BadRequest("No valid records in the uploaded file")
            if indexer.status in BUSY:  # a run may have started while the upload was streaming in
                raise StateError("Indexing is running; the dataset file is in use")
            os.chmod(tmp, 0o644)
            os.replace(tmp, data_path)  # atomic swap
        except BaseException:
            Path(tmp).unlink(missing_ok=True)  # the old file stays
            raise
        dataset.remember(data_path, stats)
        return dataset_info()

    @app.post("/api/index/start")
    async def start(body: StartBody = StartBody()) -> dict:
        return await indexer.start(**body.model_dump())

    @app.post("/api/index/pause")
    async def pause() -> dict:
        return await indexer.pause()

    @app.post("/api/index/resume")
    async def resume() -> dict:
        return await indexer.resume()

    @app.post("/api/index/reset")
    async def reset() -> dict:
        return await indexer.reset()

    @app.get("/api/index/progress")
    async def progress() -> dict:
        return indexer.snapshot()

    @app.get("/api/index/stats")
    def index_stats() -> dict:
        return engine.index_stats()

    @app.get("/api/index/settings")
    def get_settings() -> dict:
        return engine.get_settings()

    @app.put("/api/index/settings")
    def put_settings(body: SettingsBody) -> dict:
        if body.replicas is None and body.refresh_interval is None:
            raise BadRequest("Give replicas, refresh_interval or both")
        validate_settings(replicas=body.replicas, refresh_interval=body.refresh_interval)
        if body.refresh_interval is not None and indexer.status in BUSY:
            # the run holds it at -1 and restores the chosen value at the end
            raise StateError("refresh_interval cannot change during a run")
        engine.put_settings(replicas=body.replicas, refresh_interval=body.refresh_interval)
        return engine.get_settings()

    @app.get("/api/index/mapping")
    def mapping() -> dict:
        return engine.get_mapping()

    @app.get("/api/shards")
    def shards() -> dict:
        return {"shards": engine.shards()}

    @app.get("/api/cluster/health")
    def cluster_health() -> dict:
        return engine.cluster_health()

    @app.get("/api/cluster/stats")
    def cluster_stats() -> dict:
        return engine.cluster_stats()

    def analytics(name: str, key: str) -> Callable[[], dict]:
        def route() -> dict:  # no parameters, so nothing leaks into the query string
            return {key: engine.aggregate(name)}
        return route

    for name, key in [("categories", "categories"), ("brands", "brands"),
                      ("prices", "avg_price_by_category"), ("ratings", "rating_distribution")]:
        app.get(f"/api/analytics/{name}")(analytics(name, key))

    @app.get("/api/analytics/session")
    async def session() -> dict:
        return {"search": metrics.search_stats(), "indexing": metrics.indexing_stats()}

    @app.post("/api/search")
    def search(body: SearchBody) -> dict:
        request = body.model_dump(exclude_none=True)
        es_body = build_search(request)
        explanation = explain(request)
        found = engine.search(es_body)
        metrics.record_search(found["took_ms"])
        results = [{"id": h["source"]["id"], "name": h["source"]["name"], "brand": h["source"]["brand"],
                    "category": h["source"]["category"], "price": h["source"]["price"],
                    "rating": h["source"]["rating"], "quantity": h["source"]["quantity"],
                    "score": h["score"], "shard": h["shard"]} for h in found["hits"]]
        return {"results": results, "total": found["total"], "took_ms": found["took_ms"],
                "page": es_body["from"] // es_body["size"] + 1, "size": es_body["size"],
                "shards": found["shards"], "query": es_body, "explanation": explanation}

    @app.post("/api/analyze")
    def analyze(body: AnalyzeBody) -> dict:
        if not body.text.strip():
            raise BadRequest("text must not be blank")
        tokens = engine.analyze(body.text)
        index = inverted.postings({i: engine.analyze(t) for i, t in inverted.SAMPLE_DOCS.items()})
        return {"tokens": tokens, "postings": index, "matching_ids": inverted.intersect(index, tokens),
                "sample_docs": [{"id": i, "name": t} for i, t in inverted.SAMPLE_DOCS.items()]}

    @app.websocket("/ws/indexing")
    async def indexing_socket(ws: WebSocket) -> None:
        await hub.connect(ws, indexer.snapshot)
        try:
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass  # client frames (text or binary) are ignored; reading detects the disconnect
        finally:
            hub.drop(ws)

    # mounted last so it does not shadow /api and /ws
    app.mount("/", StaticFiles(directory=viz_dir, html=True), name="viz")
    return app


def _ingest(out, validator: ChunkValidator, chunk: bytes) -> None:
    out.write(chunk)
    validator.feed(chunk)


def build() -> FastAPI:
    """The uvicorn app factory: reads the environment, so importing this module builds nothing."""
    from app.elastic import ElasticEngine  # only the running service needs the elasticsearch package

    return create_app(ElasticEngine(os.getenv("ELASTICSEARCH_URL", "http://localhost:9060")),
                      os.getenv("DATA_DIR", "./data"),
                      viz_dir=os.getenv("VIZ_DIR", str(Path(__file__).resolve().parents[2] / "viz")))
