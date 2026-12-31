"""The inverted-index panel: term -> sorted doc ids, and the intersection that answers a phrase."""

SAMPLE_DOCS = {1: "Prestige Ceramic Pan", 2: "Prestige Steel Pan", 3: "Samsung Mobile Phone"}


def postings(doc_tokens: dict[int, list[str]]) -> dict[str, list[int]]:
    # sets de-duplicate repeated tokens; sorted lists keep the output stable and intersect() simple
    index: dict[str, set[int]] = {}
    for doc_id, tokens in doc_tokens.items():
        for token in tokens:
            index.setdefault(token, set()).add(doc_id)
    return {term: sorted(ids) for term, ids in sorted(index.items())}


def intersect(index: dict[str, list[int]], tokens: list[str]) -> list[int]:
    """Doc ids present in every token's posting list; empty for no tokens or an unknown token."""
    if not tokens:
        return []
    ids = set(index.get(tokens[0], []))
    for token in tokens[1:]:
        ids &= set(index.get(token, []))
    return sorted(ids)
