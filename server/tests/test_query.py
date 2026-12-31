import pytest

from app.query import BadRequest, build_search, explain

def clause_over(q, fields, **options):
    return {"multi_match": {"query": q, "fields": fields.split(), **options}}


def term(field, value, kind="term"):
    return {kind: {field: {"value": value, "case_insensitive": True}}}


FUZZY = clause_over("Samsng", "name description brand", fuzziness="AUTO")
BY_RELEVANCE = ["_score", {"rating": "desc"}]
SORTS = {"relevance": BY_RELEVANCE} | {
    f"{field}_{order}": [{field: order}]
    for field, order in [("price", "asc"), ("price", "desc"), ("rating", "desc")]}


# 16
def test_fuzzy_body_is_exact():
    body = build_search({"q": "Samsng", "mode": "fuzzy"})
    assert body.pop("query") == {"bool": {"must": [FUZZY]}}
    assert body.pop("sort") == BY_RELEVANCE
    assert body == {"from": 0, "size": 15, "track_total_hits": True, "explain": True}


# 17
@pytest.mark.parametrize("mode,expected", [
    ("fulltext", clause_over("pan", "name^3 description brand^2 category", type="best_fields", fuzziness="AUTO")),
    ("prefix", {"bool": {"minimum_should_match": 1, "should": [
        clause_over("pan", "name description", type="phrase_prefix"),
        term("brand", "pan", "prefix"), term("category", "pan", "prefix")]}}),
    ("exact", term("name.keyword", "pan")),
])
def test_other_modes_give_their_clause(mode, expected):
    assert build_search({"q": "pan", "mode": mode})["query"]["bool"]["must"] == [expected]


def test_default_mode_is_fulltext_and_q_is_trimmed():
    must = build_search({"q": "  pan "})["query"]["bool"]["must"][0]
    assert must["multi_match"]["query"] == "pan" and must["multi_match"]["type"] == "best_fields"


# 18
@pytest.mark.parametrize("req", [{}, {"q": "   "}, {"q": None}])
def test_no_text_no_filters_matches_all(req):
    assert build_search(req)["query"] == {"match_all": {}}


# 19
def test_filters_only():
    q = build_search({"category": "Electronics", "price_max": 10000})["query"]
    assert q == {"bool": {"filter": [term("category", "Electronics"), {"range": {"price": {"lte": 10000}}}]}}


# 20
def test_all_filters_with_text_in_order():
    q = build_search({"q": "Samsng", "mode": "fuzzy", "rating_min": 4, "price_min": 10, "price_max": 500,
                      "brand": "Samsung", "category": "Electronics"})["query"]
    assert q == {"bool": {"must": [FUZZY], "filter": [
        term("category", "Electronics"), term("brand", "Samsung"),
        {"range": {"price": {"gte": 10, "lte": 500}}}, {"range": {"rating": {"gte": 4}}}]}}


# 21
@pytest.mark.parametrize("sort", SORTS)
def test_sorts(sort):
    assert build_search({"sort": sort})["sort"] == SORTS[sort]


def test_the_sort_clause_is_a_copy():
    body = build_search({})
    body["sort"].append(1)
    body["sort"][1]["rating"] = "asc"
    assert build_search({})["sort"] == BY_RELEVANCE


def test_paging():
    body = build_search({"page": 3, "size": 15})
    assert (body["from"], body["size"]) == (30, 15)


# 22
@pytest.mark.parametrize("req", [
    {"mode": "nope"}, {"sort": "nope"}, {"page": 0}, {"size": 101}, {"size": 0},
    {"price_min": 10, "price_max": 5}, {"page": 667, "size": 15}, {"page": "x"}, {"price_min": "x"},
    {"mode": ["fuzzy"]}, {"mode": {"a": 1}}, {"sort": ["price_asc"]}, {"sort": {}},
    {"price_min": float("nan")}, {"price_max": float("inf")}, {"rating_min": float("-inf")},
    {"rating_min": float("nan")},
])
def test_bad_requests(req):
    with pytest.raises(BadRequest):
        build_search(req)


def test_last_allowed_page():
    assert build_search({"page": 666, "size": 15})["from"] == 9975


# 23
def test_explain_names_mode_and_filters():
    text = explain({"q": "Samsng", "mode": "fuzzy", "category": "Electronics", "brand": "Samsung",
                    "price_min": 10, "price_max": 500, "rating_min": 4, "sort": "price_asc"})
    for part in ["Fuzzy", '"Samsng"', "name, description and brand", "category is Electronics",
                 "brand is Samsung", "price is between 10 and 500", "rating is at least 4",
                 "price, lowest first"]:
        assert part in text


def test_explain_each_mode_has_its_own_wording():
    assert "Full-text search" in explain({"q": "x", "mode": "fulltext"})
    assert "name, description, brand and category" in explain({"q": "x", "mode": "fulltext"})
    assert "Prefix search" in explain({"q": "x", "mode": "prefix"})
    assert "phrase prefix" in explain({"q": "x", "mode": "prefix"})
    assert "Exact search" in explain({"q": "x", "mode": "exact"})
    assert "whole product name" in explain({"q": "x", "mode": "exact"})
    assert "Fuzzy search" in explain({"q": "x", "mode": "fuzzy"})
    assert len({explain({"sort": s}) for s in SORTS}) == 4


def test_explain_one_sided_price_bounds():
    assert "price is at least 10" in explain({"price_min": 10})
    assert "price is at most 500" in explain({"price_max": 500})


def test_explain_without_text():
    assert "all documents" in explain({})
    assert "all documents" in explain({"q": " ", "category": "Kitchen"})
