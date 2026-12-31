import json
import tracemalloc

import pytest

from app import dataset
from app.dataset import ChunkValidator, DatasetError, PRODUCT_DATA


def write(path, records):
    path.write_text(json.dumps(records))
    return path


# 1
@pytest.mark.parametrize("record,reason", [
    ({"name": "x"}, "Missing id"),
    ({"id": 1}, "Missing name"),
    ({"id": "abc", "name": "x"}, "Invalid id"),
    ("a string", "Not an object"),
    ({"id": True, "name": "x"}, "Invalid id"),
    ({"id": 1.5, "name": "x"}, "Invalid id"),
    ({"id": "12.5", "name": "x"}, "Invalid id"),
    ({"id": None, "name": "x"}, "Missing id"),
    ({"id": 2**63, "name": "x"}, "Invalid id"),
    ({"id": -2**63 - 1, "name": "x"}, "Invalid id"),
    ({"id": "9" * 5000, "name": "x"}, "Invalid id"),
    ({"id": "9223372036854775808", "name": "x"}, "Invalid id"),
])
def test_invalid_records_have_a_reason(record, reason):
    assert dataset.validate(record) == reason


def test_ids_at_the_long_limits_are_valid():
    assert dataset.validate({"id": 2**63 - 1, "name": "x"}) is None
    assert dataset.validate({"id": "9223372036854775807", "name": "x"}) is None
    assert dataset.validate({"id": -2**63, "name": "x"}) is None


def test_string_digit_id_is_valid():
    assert dataset.validate({"id": "7", "name": "x"}) is None
    assert dataset.normalize({"id": "7", "name": "x"})["id"] == 7


# 2
def test_duplicate_ids_first_wins(tmp_path):
    path = write(tmp_path / "d.json", [
        {"id": 1, "name": "a"}, {"id": 2, "name": "first"},
        {"id": 2, "name": "second"}, {"id": 3, "name": "c"}])
    stats = dataset.scan(path)
    assert (stats.total_records, stats.valid_unique) == (4, 3)
    assert len(stats.errors) == 1 and "Duplicate id 2" in stats.errors[0]
    assert [d["name"] for d in dataset.iter_valid(path)] == ["a", "first", "c"]


# 3
def test_coercion_defaults():
    doc = dataset.normalize({"id": 1, "name": "x"})
    assert doc == {"id": 1, "name": "x", "description": "", "category": "", "subcategory": "",
                   "brand": "", "price": 0.0, "rating": 0.0, "quantity": 0,
                   "product_url": "", "currency": ""}


def test_coercion_of_numbers():
    doc = dataset.normalize({"id": 1, "name": "x", "price": "12.5", "quantity": "7"})
    assert doc["price"] == 12.5 and type(doc["price"]) is float
    assert doc["quantity"] == 7 and type(doc["quantity"]) is int
    assert dataset.normalize({"id": 1, "name": "x", "price": "abc"})["price"] == 0.0
    assert dataset.normalize({"id": 1, "name": "x", "quantity": "oops"})["quantity"] == 0


@pytest.mark.parametrize("bad", ["inf", "-inf", "nan", float("inf"), float("nan"), 1e999, 10**400, True, False, [1], {}])
def test_non_finite_and_non_numbers_become_zero(bad):
    doc = dataset.normalize({"id": 1, "name": "x", "price": bad, "rating": bad, "quantity": bad})
    assert doc["price"] == 0.0 and type(doc["price"]) is float
    assert doc["rating"] == 0.0
    assert doc["quantity"] == 0 and type(doc["quantity"]) is int


def test_scan_survives_infinite_numbers(tmp_path):
    path = tmp_path / "d.json"
    path.write_text('[{"id": 1, "name": "x", "quantity": "inf", "price": "nan", "rating": "-Infinity"}]')
    assert dataset.scan(path).valid_unique == 1
    assert next(dataset.iter_valid(path))["quantity"] == 0


def test_a_json_number_literal_beyond_float_range_rejects_the_file(tmp_path):
    # ijson's C backend refuses `1e999` itself, so it is Invalid JSON rather than a coerced 0.0
    path = tmp_path / "d.json"
    path.write_text('[{"id": 1, "name": "x", "price": 1e999}]')
    with pytest.raises(DatasetError, match="Invalid JSON"):
        dataset.scan(path)


def test_falsy_text_is_kept():
    assert dataset.normalize({"id": 1, "name": "x", "description": 0})["description"] == "0"
    assert dataset.normalize({"id": 1, "name": "x", "brand": False})["brand"] == "False"
    assert dataset.normalize({"id": 1, "name": "x", "brand": None})["brand"] == ""


def test_iter_valid_gives_floats_not_decimals(tmp_path):
    path = write(tmp_path / "d.json", [{"id": 1, "name": "x", "price": 12.5, "rating": 4.2}])
    doc = next(dataset.iter_valid(path))
    assert type(doc["price"]) is float and type(doc["rating"]) is float
    json.dumps(doc)


# 4
def test_generate_is_deterministic_and_matches_the_table(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    dataset.generate(1000, a, seed=42)
    dataset.generate(1000, b, seed=42)
    assert a.read_bytes() == b.read_bytes()
    docs = json.loads(a.read_text())
    assert [d["id"] for d in docs] == list(range(1, 1001))
    for d in docs:
        table = PRODUCT_DATA[d["category"]]
        types = table["subcategories"][d["subcategory"]]
        assert d["brand"] in table["brands"]
        assert d["name"] in {f"{d['brand']} {f} {m} {t}" for f in table["features"]
                             for m in table["materials"] for t in types}
        assert 1.0 <= d["rating"] <= 5.0 and round(d["rating"], 1) == d["rating"]
        assert 0 <= d["quantity"] <= 1000
        assert d["currency"] == "INR"
        assert d["product_url"] == f"https://example.com/products/{d['id']}"
        assert table["min_price"] <= d["price"] <= table["max_price"]
        assert round(d["price"], 2) == d["price"]
    assert {d["category"] for d in docs} == set(PRODUCT_DATA) and len(PRODUCT_DATA) == 5


def test_generate_does_not_touch_the_global_rng(tmp_path):
    import random
    random.seed(5)
    expected = random.random()
    random.seed(5)
    dataset.generate(10, tmp_path / "a.json")
    assert random.random() == expected


def test_generate_fills_the_stats_cache(tmp_path, monkeypatch):
    path = tmp_path / "a.json"
    dataset.generate(50, path)
    monkeypatch.setattr(dataset, "scan", lambda p: pytest.fail("second pass"))
    stats = dataset.get_stats(path)
    assert (stats.total_records, stats.valid_unique, stats.errors) == (50, 50, [])


def test_failed_generate_removes_the_part_file(tmp_path, monkeypatch):
    calls = []

    def boom(rng, id_):
        calls.append(id_)
        if id_ == 3:
            raise OSError("disk full")
        return {"id": id_}

    monkeypatch.setattr(dataset, "_product", boom)
    with pytest.raises(OSError):
        dataset.generate(10, tmp_path / "a.json")
    assert list(tmp_path.iterdir()) == []


# 5
@pytest.mark.parametrize("n", [0, 1_000_001])
def test_generate_rejects_bad_size(tmp_path, n):
    with pytest.raises(ValueError):
        dataset.generate(n, tmp_path / "a.json")


# 6
RECORDS = [{"id": 1, "name": "a"}, {"name": "no id"}, {"id": 2, "name": "b"},
           {"id": 2, "name": "dup"}, {"id": 3, "name": "c"}]


def test_scan_counts(tmp_path):
    stats = dataset.scan(write(tmp_path / "d.json", RECORDS))
    assert (stats.total_records, stats.valid_unique) == (5, 3)
    assert len(stats.errors) == 2
    assert "Missing id" in stats.errors[0] and "Duplicate id 2" in stats.errors[1]


def test_scan_keeps_only_20_error_lines(tmp_path):
    stats = dataset.scan(write(tmp_path / "d.json", [{"name": "x"}] * 30))
    assert stats.total_records == 30 and stats.valid_unique == 0 and len(stats.errors) == 20


def test_get_stats_rescans_when_file_changes(tmp_path):
    path = write(tmp_path / "d.json", RECORDS)
    assert dataset.get_stats(path).valid_unique == 3
    write(path, [{"id": 1, "name": "only one"}])
    assert dataset.get_stats(path).valid_unique == 1


# 7
def test_root_must_be_array(tmp_path):
    path = tmp_path / "d.json"
    path.write_text("{}")
    with pytest.raises(DatasetError, match="JSON root must be an array"):
        dataset.scan(path)


def test_truncated_file_is_invalid_json(tmp_path):
    path = tmp_path / "d.json"
    path.write_text('[{"id": 1, "name": "a"}, {"id": 2, "na')
    with pytest.raises(DatasetError, match="Invalid JSON"):
        dataset.scan(path)


# 8
def feed(raw: bytes, size: int):
    v = ChunkValidator()
    for i in range(0, len(raw), size):
        v.feed(raw[i:i + size])
    return v.finish()


def test_chunk_validator_matches_scan(tmp_path):
    path = write(tmp_path / "d.json", RECORDS)
    assert feed(path.read_bytes(), 7) == dataset.scan(path)


@pytest.mark.parametrize("raw,message", [
    (b"{}", "JSON root must be an array"),
    (b'  {"a": 1}', "JSON root must be an array"),
    (b'[{"id": 1, "na', "Invalid JSON"),
    (b"not json", "Invalid JSON"),
    (b"", "Invalid JSON"),
])
def test_chunk_validator_errors_match_scan(tmp_path, raw, message):
    path = tmp_path / "d.json"
    path.write_bytes(raw)
    with pytest.raises(DatasetError, match=message) as scan_err:
        dataset.scan(path)
    with pytest.raises(DatasetError, match=message) as chunk_err:
        feed(raw, 3)
    assert str(scan_err.value).split(":")[0] == str(chunk_err.value).split(":")[0]


def test_non_ascii_names_fed_one_byte_at_a_time(tmp_path):
    path = write(tmp_path / "d.json", [{"id": 1, "name": "Crème brûlée 漢字"}, {"id": 2, "name": "ü"}])
    path.write_text(json.dumps([{"id": 1, "name": "Crème brûlée 漢字"}, {"id": 2, "name": "ü"}],
                               ensure_ascii=False), encoding="utf-8")
    assert feed(path.read_bytes(), 1) == dataset.scan(path)
    assert dataset.scan(path).valid_unique == 2


def test_a_bom_file_is_plainly_invalid_json(tmp_path):
    raw = b"\xef\xbb\xbf[]"
    path = tmp_path / "d.json"
    path.write_bytes(raw)
    with pytest.raises(DatasetError, match="Invalid JSON"):
        dataset.scan(path)
    with pytest.raises(DatasetError, match="Invalid JSON"):
        feed(raw, 2)


def test_remember_stores_stats_for_a_file(tmp_path, monkeypatch):
    path = write(tmp_path / "d.json", RECORDS)
    stats = feed(path.read_bytes(), 7)
    dataset.remember(path, stats)
    monkeypatch.setattr(dataset, "scan", lambda p: pytest.fail("second pass"))
    assert dataset.get_stats(path) == stats


# 9
def test_streaming_stays_under_64_mb(tmp_path):
    path = tmp_path / "big.json"
    dataset.generate(100_000, path)
    dataset.clear_cache()
    tracemalloc.start()
    stats = dataset.scan(path)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert stats.valid_unique == 100_000
    assert peak < 64 * 1024 * 1024
