import asyncio
import io
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.engine import UNREACHABLE
from app.main import Hub, create_app
from tests.fakes import FakeClock, FakeEngine
from tests.helpers import run_to_the_end

RECORDS = [{"id": i, "name": f"Prestige Pan {i}", "brand": "Prestige", "category": "Kitchen",
            "price": 10.0 + i, "rating": 1 + i % 5, "quantity": i} for i in range(1, 1201)]


@pytest.fixture
def parts(tmp_path):
    data, viz = tmp_path / "data", tmp_path / "viz"
    data.mkdir()
    viz.mkdir()
    (data / "products.json").write_text(json.dumps(RECORDS))
    (viz / "index.html").write_text("<h1>lab</h1>")
    engine = FakeEngine()
    return engine, data, viz


@pytest.fixture
def client(parts):
    engine, data, viz = parts
    with TestClient(create_app(engine, data, FakeClock(), viz_dir=viz)) as c:
        c.engine, c.data = engine, data
        yield c


def keys(d):
    return set(d)


SNAPSHOT_KEYS = {"status", "total_detected", "total_valid", "indexed", "failed", "percent", "docs_per_second",
                 "eta_seconds", "current_batch", "total_batches", "batch_size", "elapsed_seconds",
                 "throughput_history", "last_error"}


# 38
def test_every_route_answers_with_the_contract_keys(client):
    get = lambda path: client.get(path)
    assert get("/api/health").json() == {"connected": True, "cluster_name": "search-lab",
                                         "version": "8.15.0", "status": "green", "nodes": 1}
    info = get("/api/dataset/info").json()
    assert info == {"exists": True, "size_bytes": (client.data / "products.json").stat().st_size,
                    "total_records": 1200, "valid_unique": 1200, "errors_sample": []}
    assert keys(get("/api/index/progress").json()) == SNAPSHOT_KEYS
    assert get("/api/index/stats").json() == {"exists": False, "doc_count": 0, "store_size_bytes": 0}
    assert get("/api/index/settings").json() == {"exists": False}
    assert get("/api/shards").json() == {"shards": []}
    assert get("/api/analytics/session").json() == {
        "search": {"latency": [], "total_searches": 0, "avg_latency_ms": 0.0},
        "indexing": {"throughput": [], "total_indexed": 0, "total_failed": 0}}

    frame = run_to_the_end(client)
    assert keys(frame) == SNAPSHOT_KEYS and frame["indexed"] == 1200

    assert get("/api/index/stats").json() == {"exists": True, "doc_count": 1200, "store_size_bytes": 360000}
    assert get("/api/index/settings").json() == {"exists": True, "number_of_shards": 3,
                                                 "number_of_replicas": 0, "refresh_interval": "1s"}
    assert "properties" in get("/api/index/mapping").json()["mapping"]
    shards = get("/api/shards").json()["shards"]
    assert keys(shards[0]) == {"shard", "primary", "state", "docs", "store_bytes", "node"} and len(shards) == 3
    assert keys(get("/api/cluster/health").json()) == {
        "cluster_name", "status", "number_of_nodes", "active_shards", "active_primary_shards",
        "unassigned_shards"}
    assert keys(get("/api/cluster/stats").json()) == {"docs_count", "store_size_bytes", "jvm_heap_used_percent"}
    assert get("/api/analytics/categories").json() == {"categories": [{"key": "Kitchen", "count": 1200}]}
    assert get("/api/analytics/brands").json() == {"brands": [{"key": "Prestige", "count": 1200}]}
    assert keys(get("/api/analytics/prices").json()["avg_price_by_category"][0]) == {"category", "avg_price", "count"}
    assert {r["rating"] for r in get("/api/analytics/ratings").json()["rating_distribution"]} == {1, 2, 3, 4, 5}
    for action in ("pause", "resume"):
        assert client.post(f"/api/index/{action}").status_code == 409
    reset = client.post("/api/index/reset").json()
    assert reset["status"] == "idle" and keys(reset) == SNAPSHOT_KEYS


def test_search_result_shape(client):
    run_to_the_end(client)
    r = client.post("/api/search", json={"q": "pan 7", "page": 1, "size": 5})
    body = r.json()
    assert r.status_code == 200
    assert keys(body) == {"results", "total", "took_ms", "page", "size", "shards", "query", "explanation"}
    hit = body["results"][0]
    assert keys(hit) == {"id", "name", "brand", "category", "price", "rating", "quantity", "score", "shard"}
    assert type(hit["shard"]) is int and hit["shard"] == hit["id"] % 3
    assert "_explanation" not in json.dumps(body)
    assert body["total"] == 111 and len(body["results"]) == 5  # "pan 7" matches names containing it
    assert body["shards"] == {"total": 3, "successful": 3, "failed": 0}
    assert body["query"]["query"]["bool"]["must"][0]["multi_match"]["query"] == "pan 7"
    assert "Full-text" in body["explanation"]
    assert client.get("/api/analytics/session").json()["search"]["total_searches"] == 1


def test_score_is_null_under_a_price_sort(client):
    run_to_the_end(client)
    hit = client.post("/api/search", json={"sort": "price_asc"}).json()["results"][0]
    assert hit["score"] is None


# 39
@pytest.mark.parametrize("body", [{"batch_size": 3}, {"shards": 10}, {"replicas": 6},
                                  {"refresh_interval": "soon"}, {"shards": "many"}])
def test_bad_start_is_400(client, body):
    r = client.post("/api/index/start", json=body)
    assert r.status_code == 400 and list(r.json()) == ["error"]


def test_start_twice_is_409(client):
    client.engine.gate = threading.Semaphore(0)
    assert client.post("/api/index/start", json={"batch_size": 500}).status_code == 200
    client.engine.bulk_entered.get(timeout=5)
    r = client.post("/api/index/start", json={})
    assert r.status_code == 409 and r.json() == {"error": "Indexing already running"}
    gate, client.engine.gate = client.engine.gate, None
    gate.release()


def test_search_errors(client):
    r = client.post("/api/search", json={"q": "x"})
    assert (r.status_code, r.json()) == (404, {"error": "Index does not exist"})
    run_to_the_end(client)
    assert client.post("/api/search", json={"mode": "nope"}).status_code == 400
    assert client.post("/api/search", json={"page": "x"}).status_code == 400


def test_no_dataset_file_is_400(client):
    (client.data / "products.json").unlink()
    assert client.post("/api/index/start", json={}).status_code == 400


def test_unknown_api_route_is_json_404(client):
    r = client.get("/api/nope")
    assert r.status_code == 404 and list(r.json()) == ["error"]


@pytest.mark.parametrize("method,path,body", [
    ("get", "/api/index/stats", None), ("get", "/api/index/settings", None),
    ("get", "/api/shards", None), ("get", "/api/cluster/health", None), ("get", "/api/cluster/stats", None),
    ("get", "/api/analytics/categories", None), ("post", "/api/search", {}),
    ("post", "/api/analyze", {"text": "pan"}), ("post", "/api/index/reset", None),
])
def test_engine_down_is_503(client, method, path, body):
    client.engine.down = True
    r = getattr(client, method)(path, **({"json": body} if body is not None else {}))
    assert r.status_code == 503 and r.json() == {"error": UNREACHABLE}


def test_health_with_the_engine_down_is_200(client):
    client.engine.down = True
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"connected": False, "error": UNREACHABLE}


def test_health_survives_any_engine_failure(client):
    client.engine.health = lambda: 1 / 0
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"connected": False, "error": UNREACHABLE}


def test_an_unexpected_error_is_a_json_500(parts):
    engine, data, viz = parts
    engine.shards = lambda: 1 / 0
    with TestClient(create_app(engine, data, FakeClock(), viz_dir=viz), raise_server_exceptions=False) as c:
        r = c.get("/api/shards")
    assert r.status_code == 500 and r.json() == {"error": "Internal error"}


def test_the_unreachable_message_reaches_last_error_without_detail(client):
    client.engine.down = True
    client.post("/api/index/start", json={})
    with client.websocket_connect("/ws/indexing") as ws:
        while (frame := ws.receive_json())["status"] != "error":
            pass
    assert frame["last_error"] == UNREACHABLE


def test_importing_the_app_does_not_load_the_elasticsearch_client():
    code = "import sys, app.main, tests.fakes; assert 'elasticsearch' not in sys.modules, 'elasticsearch'"
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_the_engine_is_closed_on_shutdown(parts):
    engine, data, viz = parts
    with TestClient(create_app(engine, data, FakeClock(), viz_dir=viz)):
        assert not engine.closed
    assert engine.closed


def test_analytics_routes_take_no_query_parameters(client):
    run_to_the_end(client)
    r = client.get("/api/analytics/brands", params={"name": "categories", "key": "categories"})
    assert list(r.json()) == ["brands"] and r.json()["brands"][0]["key"] == "Prestige"


def test_index_missing_is_404(client):
    for path in ("/api/index/mapping", "/api/analytics/categories", "/api/analytics/brands",
                 "/api/analytics/prices", "/api/analytics/ratings"):
        r = client.get(path)
        assert (r.status_code, r.json()) == (404, {"error": "Index does not exist"}), path


# 40
def upload(client, records_or_bytes):
    raw = records_or_bytes if isinstance(records_or_bytes, bytes) else json.dumps(records_or_bytes).encode()
    return client.post("/api/dataset/upload", files={"file": ("p.json", io.BytesIO(raw), "application/json")})


def test_upload_replaces_the_file(client):
    recs = [{"id": i, "name": f"n{i}"} for i in range(1, 6)]
    r = upload(client, recs)
    assert r.status_code == 200 and r.json()["total_records"] == 5 and r.json()["valid_unique"] == 5
    assert json.loads((client.data / "products.json").read_text()) == recs
    assert client.get("/api/dataset/info").json()["total_records"] == 5
    assert [p.name for p in client.data.iterdir()] == ["products.json"]


@pytest.mark.parametrize("raw", [b"{}", b'[{"id": 1, "na', b"[]", b'[{"name": "no id"}]'])
def test_bad_upload_keeps_the_old_file(client, raw):
    before = (client.data / "products.json").read_bytes()
    r = upload(client, raw)
    assert r.status_code == 400 and list(r.json()) == ["error"]
    assert (client.data / "products.json").read_bytes() == before
    assert [p.name for p in client.data.iterdir()] == ["products.json"]


def test_upload_during_a_run_is_409(client):
    client.engine.gate = threading.Semaphore(0)
    client.post("/api/index/start", json={"batch_size": 500})
    client.engine.bulk_entered.get(timeout=5)
    assert upload(client, [{"id": 1, "name": "x"}]).status_code == 409
    gate, client.engine.gate = client.engine.gate, None
    gate.release()


def test_upload_is_read_in_chunks(client, monkeypatch):
    from starlette.datastructures import UploadFile
    monkeypatch.setattr(main, "CHUNK", 64)
    sizes, real = [], UploadFile.read

    async def spy(self, size=-1):
        sizes.append(size)
        return await real(self, size)

    monkeypatch.setattr(UploadFile, "read", spy)
    recs = [{"id": i, "name": "x" * 30} for i in range(1, 40)]
    assert upload(client, recs).json()["valid_unique"] == 39
    assert sizes and set(sizes) == {64}  # every read is bounded: never `read()` of the whole file


def test_the_uploaded_file_is_the_one_that_gets_indexed(client):
    upload(client, [{"id": i, "name": f"n{i}"} for i in range(1, 6)])
    frame = run_to_the_end(client)
    assert (frame["indexed"], frame["total_valid"]) == (5, 5)


def test_upload_while_paused_is_409(client):
    client.engine.gate = threading.Semaphore(0)
    client.post("/api/index/start", json={"batch_size": 500})
    client.engine.bulk_entered.get(timeout=5)
    client.post("/api/index/pause")
    gate, client.engine.gate = client.engine.gate, None
    gate.release()
    with client.websocket_connect("/ws/indexing") as ws:
        while ws.receive_json()["status"] != "paused":
            pass
    assert upload(client, [{"id": 1, "name": "x"}]).status_code == 409


def test_a_run_that_starts_during_the_upload_wins(client, monkeypatch):
    before = (client.data / "products.json").read_bytes()
    real = main._ingest

    def starts_a_run(out, validator, chunk):
        client.app.state.indexer.status = "running"  # as if Start had arrived while the bytes streamed in
        real(out, validator, chunk)

    monkeypatch.setattr(main, "_ingest", starts_a_run)
    r = upload(client, [{"id": 1, "name": "x"}])
    client.app.state.indexer.status = "idle"
    assert r.status_code == 409
    assert (client.data / "products.json").read_bytes() == before
    assert [p.name for p in client.data.iterdir()] == ["products.json"]


# 41
def test_analyze(client):
    r = client.post("/api/analyze", json={"text": "prestige pan"}).json()
    assert r["tokens"] == ["prestige", "pan"] and r["matching_ids"] == [1, 2]
    assert r["postings"]["pan"] == [1, 2]
    assert r["sample_docs"][2] == {"id": 3, "name": "Samsung Mobile Phone"}
    assert client.post("/api/analyze", json={"text": "laptop"}).json()["matching_ids"] == []


@pytest.mark.parametrize("body", [{"text": "   "}, {}, {"text": ""}])
def test_analyze_blank_is_400(client, body):
    assert client.post("/api/analyze", json=body).status_code == 400


# 42
def test_websocket_sends_the_snapshot_then_progress(client):
    with client.websocket_connect("/ws/indexing") as ws:
        first = ws.receive_json()
        assert first["status"] == "idle" and keys(first) == SNAPSHOT_KEYS
        client.post("/api/index/start", json={"batch_size": 500})
        frames = []
        while not frames or frames[-1]["status"] != "completed":
            frames.append(ws.receive_json())
    assert frames[0]["status"] == "preparing" and frames[-1]["indexed"] == 1200


def test_a_binary_frame_does_not_kill_the_socket(client):
    with client.websocket_connect("/ws/indexing") as ws:
        ws.receive_json()
        ws.send_bytes(b"\x00\x01")
        ws.send_text("hello")
        client.post("/api/index/start", json={"batch_size": 500})
        while ws.receive_json()["status"] != "completed":
            pass


class FakeSocket:
    def __init__(self, log, name, hang=False):
        self.log, self.name, self.hang = log, name, hang

    async def accept(self):
        self.log.append(f"{self.name}:accept")

    async def send_json(self, data):
        if self.hang:
            await asyncio.Event().wait()
        self.log.append(f"{self.name}:{data}")


async def test_hub_takes_the_snapshot_after_accepting():
    log, hub = [], Hub()
    await hub.connect(FakeSocket(log, "a"), lambda: log.append("snapshot") or {"s": 1})
    assert log == ["a:accept", "snapshot", "a:{'s': 1}"]


async def test_a_client_that_cannot_take_a_frame_is_dropped_without_stalling_the_others(monkeypatch):
    monkeypatch.setattr(main, "SEND_TIMEOUT", 0.05)
    log, hub = [], Hub()
    stuck = FakeSocket(log, "stuck")
    await hub.connect(stuck, lambda: {})
    stuck.hang = True
    await hub.connect(FakeSocket(log, "ok"), lambda: {})
    await hub.publish({"n": 1})
    await hub.publish({"n": 2})
    assert log.count("ok:{'n': 1}") == 1 and log.count("ok:{'n': 2}") == 1
    assert "stuck:{'n': 1}" not in log and len(hub._clients) == 1


def test_a_dead_websocket_client_is_dropped(client):
    with client.websocket_connect("/ws/indexing") as ws:
        ws.receive_json()
    run_to_the_end(client)  # publishing to the closed client must not break the run


# 43
def test_settings_put(client):
    run_to_the_end(client)
    r = client.put("/api/index/settings", json={"replicas": 1})
    assert r.status_code == 200 and r.json()["number_of_replicas"] == 1
    assert client.put("/api/index/settings", json={"refresh_interval": "5s"}).json()["refresh_interval"] == "5s"
    assert client.put("/api/index/settings", json={}).status_code == 400
    assert client.put("/api/index/settings", json={"replicas": 9}).status_code == 400
    assert client.put("/api/index/settings", json={"refresh_interval": "soon"}).status_code == 400


def test_settings_put_without_an_index_is_404(client):
    assert client.put("/api/index/settings", json={"replicas": 1}).status_code == 404


def test_refresh_interval_during_a_run_is_409_but_replicas_are_fine(client):
    client.engine.gate = threading.Semaphore(0)
    client.post("/api/index/start", json={"batch_size": 500})
    client.engine.bulk_entered.get(timeout=5)
    r = client.put("/api/index/settings", json={"refresh_interval": "5s"})
    assert r.status_code == 409 and list(r.json()) == ["error"]
    assert client.put("/api/index/settings", json={"replicas": 1}).status_code == 200
    gate, client.engine.gate = client.engine.gate, None
    gate.release()


# 44
def test_static_index(client):
    r = client.get("/")
    assert r.status_code == 200 and r.text == "<h1>lab</h1>"


def test_startup_generates_the_dataset(tmp_path, monkeypatch):
    monkeypatch.setenv("DATASET_SIZE", "30")
    data, viz = tmp_path / "data", tmp_path / "viz"
    viz.mkdir()
    with TestClient(create_app(FakeEngine(), data, FakeClock(), viz_dir=viz)) as c:
        assert c.get("/api/dataset/info").json()["total_records"] == 30


def test_startup_keeps_an_existing_dataset(parts):
    engine, data, viz = parts
    before = (data / "products.json").read_bytes()
    with TestClient(create_app(engine, data, FakeClock(), viz_dir=viz)):
        pass
    assert (data / "products.json").read_bytes() == before
