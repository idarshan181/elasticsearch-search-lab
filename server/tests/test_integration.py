"""Real Elasticsearch 8.15.0 in a container. Run with `make test-int` (needs Docker, about 1 GB free)."""
import time

import pytest
from fastapi.testclient import TestClient
from testcontainers.core.container import DockerContainer

from app import dataset
from app.elastic import ElasticEngine
from app.engine import EngineUnavailable, IndexMissing
from app.main import create_app
from tests.helpers import run_to_the_end, wait_status

pytestmark = pytest.mark.integration

IMAGE = "docker.elastic.co/elasticsearch/elasticsearch:8.15.0"


@pytest.fixture(scope="session")
def es_url():
    container = (DockerContainer(IMAGE).with_exposed_ports(9200)
                 .with_env("discovery.type", "single-node").with_env("xpack.security.enabled", "false")
                 .with_env("ES_JAVA_OPTS", "-Xms512m -Xmx512m"))
    with container:
        url = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(9200)}"
        engine = ElasticEngine(url)
        deadline = time.monotonic() + 180
        while True:
            try:
                engine.health()
                break
            except EngineUnavailable:
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)
        engine.close()
        yield url


@pytest.fixture
def engine(es_url):
    """For direct assertions. The app under test gets its own engine, because shutting the app down closes it."""
    engine = ElasticEngine(es_url)
    yield engine
    engine.close()


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory):
    path = tmp_path_factory.mktemp("data")
    dataset.generate(1000, path / "products.json")
    return path


@pytest.fixture(scope="session")
def big_data_dir(tmp_path_factory):
    path = tmp_path_factory.mktemp("big")
    dataset.generate(5000, path / "products.json")
    return path


def make_client(engine, es_url, data_dir, tmp_path):
    engine.delete_index()
    viz = tmp_path / "viz"
    viz.mkdir()
    with TestClient(create_app(ElasticEngine(es_url), data_dir, viz_dir=viz)) as c:
        yield c
    engine.delete_index()


@pytest.fixture
def client(engine, es_url, data_dir, tmp_path):
    yield from make_client(engine, es_url, data_dir, tmp_path)


@pytest.fixture
def client_5k(engine, es_url, big_data_dir, tmp_path):
    yield from make_client(engine, es_url, big_data_dir, tmp_path)


def versions(engine):
    return engine.document_versions()


# 45
def test_index_a_thousand_products(client, engine):
    frame = run_to_the_end(client)
    assert frame["status"] == "completed" and frame["indexed"] == 1000
    assert client.get("/api/index/stats").json()["doc_count"] == 1000
    assert versions(engine) == [1] * 1000
    # rule 4: the run held the refresh interval at -1 and gave the chosen value back
    assert client.get("/api/index/settings").json()["refresh_interval"] == "1s"


# 46
def test_fuzzy_finds_the_typo_and_exact_does_not(client):
    run_to_the_end(client)
    fuzzy = client.post("/api/search", json={"q": "Samsng", "mode": "fuzzy"}).json()
    assert fuzzy["total"] >= 1
    assert all("Samsung" in r["name"] or r["brand"] == "Samsung" for r in fuzzy["results"])
    assert client.post("/api/search", json={"q": "Samsng", "mode": "exact"}).json()["total"] == 0


# 47
def test_every_mode_and_sort_runs_and_reports_a_shard(client):
    run_to_the_end(client)
    for mode in ("fulltext", "fuzzy", "prefix", "exact"):
        r = client.post("/api/search", json={"q": "sam", "mode": mode, "category": "Electronics",
                                             "price_min": 1, "rating_min": 1})
        assert r.status_code == 200, (mode, r.text)
        assert all(0 <= hit["shard"] <= 2 for hit in r.json()["results"])
    r = client.post("/api/search", json={"q": "Samsung"})
    assert set(r.json()["shards"]) == {"total", "successful", "failed"}  # not Elasticsearch's extra `skipped`
    assert set(r.json()["results"][0]) == {"id", "name", "brand", "category", "price", "rating", "quantity",
                                           "score", "shard"}
    for sort in ("relevance", "price_asc", "price_desc", "rating_desc"):
        r = client.post("/api/search", json={"sort": sort})
        assert r.status_code == 200 and r.json()["results"]
        assert all(0 <= hit["shard"] <= 2 for hit in r.json()["results"])
        assert (r.json()["results"][0]["score"] is None) == (sort != "relevance")


def test_prefix_mode_matches_brand_and_category(client):
    run_to_the_end(client)
    assert client.post("/api/search", json={"q": "sams", "mode": "prefix"}).json()["total"] > 0
    assert client.post("/api/search", json={"q": "kitch", "mode": "prefix"}).json()["total"] > 0


# 48
def test_analyze_uses_the_real_analyzer(client):
    assert client.post("/api/analyze", json={"text": "prestige pan"}).json()["matching_ids"] == [1, 2]
    assert client.post("/api/analyze", json={"text": "samsung phone"}).json()["matching_ids"] == [3]


# 49
def test_start_twice_does_not_double_the_documents(client, engine):
    run_to_the_end(client)
    run_to_the_end(client)
    assert client.get("/api/index/stats").json()["doc_count"] == 1000
    assert versions(engine) == [1] * 1000  # re-sending the same _id would make these 2


# 50
def test_pause_and_resume_send_each_document_once(client_5k, engine):
    client = client_5k
    client.post("/api/index/start", json={"batch_size": 500})  # 10 batches
    wait_status(client, "running")
    assert client.post("/api/index/pause").status_code == 200
    paused = wait_status(client, "paused")
    assert paused["indexed"] < 5000 and paused["indexed"] % 500 == 0
    time.sleep(0.5)
    assert client.get("/api/index/progress").json()["indexed"] == paused["indexed"]  # nothing moves while paused
    assert client.post("/api/index/resume").status_code == 200
    assert wait_status(client, "completed")["indexed"] == 5000
    assert client.get("/api/index/stats").json()["doc_count"] == 5000
    assert versions(engine) == [1] * 5000


# 51
def test_replicas_on_one_node_are_unassigned(client):
    run_to_the_end(client)
    assert client.get("/api/cluster/health").json()["status"] == "green"
    assert client.put("/api/index/settings", json={"replicas": 1}).json()["number_of_replicas"] == 1
    for _ in range(50):  # the replicas go unassigned within about a second
        if client.get("/api/cluster/health").json()["status"] == "yellow":
            break
        time.sleep(0.2)
    assert client.get("/api/cluster/health").json()["status"] == "yellow"
    shards = client.get("/api/shards").json()["shards"]
    assert [s["state"] for s in shards if not s["primary"]] == ["UNASSIGNED"] * 3
    assert all(s["docs"] is None and s["node"] is None for s in shards if not s["primary"])
    assert sum(s["docs"] for s in shards if s["primary"]) == 1000
    client.put("/api/index/settings", json={"replicas": 0})
    for _ in range(50):
        if client.get("/api/cluster/health").json()["status"] == "green":
            break
        time.sleep(0.2)
    assert client.get("/api/cluster/health").json()["status"] == "green"


# 52
def test_analytics(client):
    run_to_the_end(client)
    categories = client.get("/api/analytics/categories").json()["categories"]
    assert sum(c["count"] for c in categories) == 1000
    assert [r["rating"] for r in client.get("/api/analytics/ratings").json()["rating_distribution"]] == [1, 2, 3, 4, 5]
    assert len(client.get("/api/analytics/prices").json()["avg_price_by_category"]) == 5
    assert client.get("/api/analytics/brands").json()["brands"]


def test_missing_index_and_unreachable_node(engine):
    engine.delete_index()
    assert engine.get_settings() == {"exists": False}
    assert engine.shards() == [] and engine.index_stats()["exists"] is False
    with pytest.raises(IndexMissing):
        engine.get_mapping()
    with pytest.raises(EngineUnavailable):
        ElasticEngine("http://127.0.0.1:1").health()
