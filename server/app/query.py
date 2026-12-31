"""Search request -> Elasticsearch body, and a plain sentence saying what the search does."""

import copy
import math

MAX_WINDOW = 10_000  # Elasticsearch's default index.max_result_window
SORTS = {
    "relevance": ["_score", {"rating": "desc"}],
    "price_asc": [{"price": "asc"}],
    "price_desc": [{"price": "desc"}],
    "rating_desc": [{"rating": "desc"}],
}
SORT_WORDS = {
    "relevance": "relevance (then rating)", "price_asc": "price, lowest first",
    "price_desc": "price, highest first", "rating_desc": "rating, highest first",
}


class BadRequest(ValueError):
    """The request is invalid; the API maps it to 400."""


def _int(req: dict, key: str, default: int) -> int:
    value = req.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise BadRequest(f"{key} must be an integer")
    return value


def _number(req: dict, key: str) -> int | float | None:
    value = req.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BadRequest(f"{key} must be a number")
    return value


def _text(req: dict, key: str) -> str:
    return str(req.get(key) or "").strip()


def _parse(req: dict) -> dict:
    mode = "fulltext" if req.get("mode") is None else req["mode"]
    sort = "relevance" if req.get("sort") is None else req["sort"]
    if not isinstance(mode, str) or mode not in MODES:
        raise BadRequest(f"Unknown mode: {mode}")
    if not isinstance(sort, str) or sort not in SORTS:
        raise BadRequest(f"Unknown sort: {sort}")
    page, size = _int(req, "page", 1), _int(req, "size", 15)
    if page < 1:
        raise BadRequest("page must be at least 1")
    if not 1 <= size <= 100:
        raise BadRequest("size must be between 1 and 100")
    if page * size > MAX_WINDOW:  # Elasticsearch refuses from + size above index.max_result_window
        raise BadRequest(f"page {page} of size {size} goes past the first {MAX_WINDOW:,} results")
    lo, hi = _number(req, "price_min"), _number(req, "price_max")
    if lo is not None and hi is not None and lo > hi:
        raise BadRequest("price_min must not be greater than price_max")
    return {"q": _text(req, "q"), "mode": mode, "sort": sort, "page": page, "size": size,
            "category": _text(req, "category"), "brand": _text(req, "brand"),
            "price_min": lo, "price_max": hi, "rating_min": _number(req, "rating_min")}


def _words_in(q: str, fields: str, **options: str) -> dict:
    """One query over several fields; `fields` is space separated, `^n` multiplies a field's score."""
    return {"multi_match": {"query": q, "fields": fields.split(), **options}}


def _ignoring_case(kind: str, field: str, value: str) -> dict:
    """A `term` (whole value) or `prefix` (starts with) clause on a keyword field."""
    return {kind: {field: {"value": value, "case_insensitive": True}}}


def _fulltext(q: str) -> dict:
    return _words_in(q, "name^3 description brand^2 category", type="best_fields", fuzziness="AUTO")


def _fuzzy(q: str) -> dict:
    return _words_in(q, "name description brand", fuzziness="AUTO")


def _prefix(q: str) -> dict:
    # phrase_prefix fails on keyword fields, so brand and category get a plain prefix query
    either = [_words_in(q, "name description", type="phrase_prefix")]
    either += [_ignoring_case("prefix", field, q) for field in ("brand", "category")]
    return {"bool": {"should": either, "minimum_should_match": 1}}


def _exact(q: str) -> dict:
    return _ignoring_case("term", "name.keyword", q)


_TEXT_CLAUSES = {"fulltext": _fulltext, "fuzzy": _fuzzy, "prefix": _prefix, "exact": _exact}
MODES = tuple(_TEXT_CLAUSES)


def _filters(p: dict) -> list[dict]:
    """Conditions that narrow the hits without changing their score."""
    clauses = [_ignoring_case("term", field, p[field]) for field in ("category", "brand") if p[field]]
    ranges = {"price": {"gte": p["price_min"], "lte": p["price_max"]}, "rating": {"gte": p["rating_min"]}}
    for field, limits in ranges.items():
        given = {op: limit for op, limit in limits.items() if limit is not None}
        if given:
            clauses.append({"range": {field: given}})
    return clauses


def build_search(request: dict) -> dict:
    p = _parse(request)
    conditions = {}
    if p["q"]:
        conditions["must"] = [_TEXT_CLAUSES[p["mode"]](p["q"])]
    if filters := _filters(p):
        conditions["filter"] = filters
    return {
        "from": (p["page"] - 1) * p["size"], "size": p["size"],
        "track_total_hits": True,
        "explain": True,  # only so each hit carries _shard and _node; the trees are dropped later
        "query": {"bool": conditions} if conditions else {"match_all": {}},
        "sort": copy.deepcopy(SORTS[p["sort"]]),
    }


def explain(request: dict) -> str:
    p = _parse(request)
    q = p["q"]
    if not q:
        text = "Matches all documents"
    else:
        text = {
            "fulltext": f'Full-text search for "{q}" on name, description, brand and category '
                        "(name counts triple, brand double; small typos still match)",
            "fuzzy": f'Fuzzy search for "{q}" on name, description and brand '
                     "(terms within 1–2 edits still match)",
            "prefix": f'Prefix search for "{q}" on name and description (phrase prefix), '
                      "and on brand and category (starts with)",
            "exact": f'Exact search for "{q}" on the whole product name (ignoring case)',
        }[p["mode"]]
    parts = []
    if p["category"]:
        parts.append(f'category is {p["category"]}')
    if p["brand"]:
        parts.append(f'brand is {p["brand"]}')
    lo, hi = p["price_min"], p["price_max"]
    if lo is not None and hi is not None:
        parts.append(f"price is between {lo} and {hi}")
    elif lo is not None:
        parts.append(f"price is at least {lo}")
    elif hi is not None:
        parts.append(f"price is at most {hi}")
    if p["rating_min"] is not None:
        parts.append(f'rating is at least {p["rating_min"]}')
    if parts:
        text += ", keeping only documents where " + " and ".join(parts)
    return f'{text}, sorted by {SORT_WORDS[p["sort"]]}.'
