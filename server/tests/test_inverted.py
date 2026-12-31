from app.inverted import SAMPLE_DOCS, intersect, postings

TOKENS = {1: ["prestige", "ceramic", "pan"], 2: ["prestige", "steel", "pan"], 3: ["samsung", "mobile", "phone"]}


def index():
    return postings(TOKENS)


# 24
def test_postings_of_the_sample_documents():
    assert index() == {"ceramic": [1], "mobile": [3], "pan": [1, 2], "phone": [3],
                       "prestige": [1, 2], "samsung": [3], "steel": [2]}


def test_postings_are_sorted_and_deduplicated():
    assert postings({2: ["a", "a"], 1: ["a"]}) == {"a": [1, 2]}


def test_sample_docs():
    assert SAMPLE_DOCS == {1: "Prestige Ceramic Pan", 2: "Prestige Steel Pan", 3: "Samsung Mobile Phone"}


# 25
def test_intersection():
    assert intersect(index(), ["prestige", "pan"]) == [1, 2]
    assert intersect(index(), ["samsung", "phone"]) == [3]
    assert intersect(index(), ["prestige", "phone"]) == []
    assert intersect(index(), ["laptop"]) == []
    assert intersect(index(), []) == []
