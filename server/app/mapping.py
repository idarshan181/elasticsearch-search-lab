"""The `products` index mapping, shared by the real adapter and the fake."""

# Grouped by what each field is for: matched by words, filtered or counted as a whole value, or compared.
_FULL_TEXT = ("name", "description")
_EXACT_VALUE = ("category", "subcategory", "brand", "currency", "product_url")
_NUMERIC = {"id": "long", "price": "double", "rating": "float", "quantity": "integer"}

_properties: dict[str, dict] = {field: {"type": "text"} for field in _FULL_TEXT}
_properties.update({field: {"type": "keyword"} for field in _EXACT_VALUE})
_properties.update({field: {"type": kind} for field, kind in _NUMERIC.items()})
# Exact-name search needs the whole name as one value; very long names are left out of it.
_properties["name"]["fields"] = {"keyword": {"type": "keyword", "ignore_above": 256}}

PRODUCTS_MAPPING = {"properties": _properties}
