"""Product dataset: seeded generator, record rules, streaming reader, chunk-fed validator."""
import json
import math
import os
import random
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import ijson

MAX_ERRORS = 20
CHUNK = 1 << 20
LONG_MIN, LONG_MAX = -2**63, 2**63 - 1  # Elasticsearch `long`

PRODUCT_DATA = {
    "Electronics": {
        "subcategories": {
            "Mobiles": ["Smartphone", "Android Phone", "5G Phone"],
            "Computers": ["Laptop", "Desktop PC", "Mini PC"],
            "Audio": ["Headphones", "Earbuds", "Bluetooth Speaker"],
            "Accessories": ["Charger", "USB Cable", "Power Bank"],
        },
        "brands": ["Samsung", "Apple", "Sony", "OnePlus", "Dell", "HP"],
        "features": ["Wireless", "Premium", "Smart", "Portable", "Advanced"],
        "materials": ["Aluminium", "Plastic", "Metal"],
        "min_price": 199,
        "max_price": 150000
    },

    "Beauty": {
        "subcategories": {
            "Skincare": ["Face Cream", "Moisturizer", "Face Wash"],
            "Haircare": ["Shampoo", "Hair Oil", "Conditioner"],
            "Makeup": ["Lipstick", "Foundation", "Mascara"],
        },
        "brands": ["Loreal", "Nivea", "Lakme", "Mamaearth", "Maybelline"],
        "features": ["Organic", "Natural", "Hydrating", "Premium", "Refreshing"],
        "materials": ["Herbal", "Natural", "Vitamin Enriched"],
        "min_price": 99,
        "max_price": 10000
    },

    "Kitchen": {
        "subcategories": {
            "Utensils": ["Cooking Spoon", "Knife Set", "Spatula"],
            "Cookware": ["Frying Pan", "Pressure Cooker", "Saucepan"],
            "Appliances": ["Mixer Grinder", "Toaster", "Air Fryer"],
        },
        "brands": ["Prestige", "Pigeon", "Hawkins", "Philips"],
        "features": ["Non-Stick", "Heavy Duty", "Compact", "Premium"],
        "materials": ["Stainless Steel", "Aluminium", "Ceramic"],
        "min_price": 49,
        "max_price": 30000
    },

    "Art & Craft": {
        "subcategories": {
            "Painting": ["Canvas", "Paint Brush", "Acrylic Paint"],
            "Drawing": ["Sketchbook", "Color Pencil", "Marker Set"],
            "Craft": ["Craft Paper", "Glue Gun", "DIY Kit"],
        },
        "brands": ["Faber Castell", "Camlin", "Staedtler", "DOMS"],
        "features": ["Professional", "Creative", "Beginner Friendly"],
        "materials": ["Wood", "Paper", "Canvas", "Acrylic"],
        "min_price": 20,
        "max_price": 15000
    },

    "Home & Living": {
        "subcategories": {
            "Furniture": ["Office Chair", "Study Table", "Bookshelf"],
            "Decor": ["Wall Clock", "Table Lamp", "Flower Vase"],
            "Storage": ["Storage Box", "Organizer", "Cabinet"],
        },
        "brands": ["IKEA", "Home Centre", "Wakefit", "Urban Ladder"],
        "features": ["Modern", "Minimalist", "Luxury", "Compact"],
        "materials": ["Wood", "Metal", "Plastic", "Glass"],
        "min_price": 99,
        "max_price": 100000
    }
}


class DatasetError(ValueError):
    """The whole file is rejected (not one record)."""


@dataclass
class Stats:
    total_records: int = 0
    valid_unique: int = 0
    errors: list[str] = field(default_factory=list)


def validate(record: object) -> str | None:
    """Return why the record is skipped, or None when it is valid."""
    if not isinstance(record, dict):
        return "Not an object"
    if record.get("id") is None:
        return "Missing id"
    if record.get("name") is None:
        return "Missing name"
    id_ = record["id"]
    # bool is an int subclass in Python, but JSON `true` is not an id
    if isinstance(id_, int) and not isinstance(id_, bool):
        return None if LONG_MIN <= id_ <= LONG_MAX else "Invalid id"
    # isascii() first: str.isdigit() also accepts digits like "²" that int() rejects;
    # the length cap keeps int() away from absurdly long digit strings (Python limits int parsing)
    if isinstance(id_, str) and id_.isascii() and id_.isdigit() and len(id_) <= 19:
        return None if int(id_) <= LONG_MAX else "Invalid id"
    return "Invalid id"


def _number(value: object, kind: type) -> float | int:
    if isinstance(value, bool):  # JSON `true` is not a number
        return kind(0)
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return kind(0)
    return kind(number) if math.isfinite(number) else kind(0)


def normalize(record: dict) -> dict:
    """Coerce a valid record into the document we index. Never rejects."""
    text = lambda key: "" if record.get(key) is None else str(record[key])
    return {
        "id": int(record["id"]), "name": str(record["name"]),
        "description": text("description"), "category": text("category"),
        "subcategory": text("subcategory"), "brand": text("brand"),
        "price": _number(record.get("price"), float),
        "rating": _number(record.get("rating"), float),
        "quantity": _number(record.get("quantity"), int),
        "product_url": text("product_url"), "currency": text("currency"),
    }


class ChunkValidator:
    """Push interface: feed() bytes in any chunk size, then finish() for the stats.

    Upload uses it chunk by chunk; scan() uses it too, so both give the same answer."""

    def __init__(self) -> None:
        self._items = ijson.sendable_list()
        # "item" is ijson's prefix for the elements of a root array; use_float avoids Decimal,
        # which json.dumps cannot write
        self._parser = ijson.items_coro(self._items, "item", use_float=True)
        self._stats = Stats()
        self._seen: set[int] = set()  # shortcut: ~70 bytes per record, fine up to a few million records
        self._root_checked = False

    def feed(self, chunk: bytes) -> None:
        try:
            self._parser.send(chunk)
        except StopIteration:
            # the parser ends itself once the root array closes
            # shortcut: bytes after the closing "]" (e.g. `[]xyz`) are ignored, upgrade if trailing junk must be rejected
            pass
        except ijson.JSONError as exc:
            raise DatasetError(f"Invalid JSON: {exc}") from None
        if not self._root_checked:
            first = chunk.lstrip(b" \t\r\n")[:1]
            if first:
                self._root_checked = True
                if first != b"[":
                    raise DatasetError("JSON root must be an array")
        for record in self._items:
            self._count(record)
        self._items.clear()

    def finish(self) -> Stats:
        self.feed(b"")  # an empty send tells ijson the input ended, so a truncated file raises
        return self._stats

    def _count(self, record: object) -> None:
        stats = self._stats
        stats.total_records += 1
        reason = validate(record)
        if reason is None:
            id_ = int(record["id"])
            if id_ in self._seen:
                reason = f"Duplicate id {id_}"
            else:
                self._seen.add(id_)
                stats.valid_unique += 1
        if reason and len(stats.errors) < MAX_ERRORS:
            stats.errors.append(f"Record {stats.total_records}: {reason}")


def scan(path: str | Path) -> Stats:
    validator = ChunkValidator()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            validator.feed(chunk)
    return validator.finish()


def iter_valid(path: str | Path) -> Iterator[dict]:
    """Normalized documents, skipping invalid and duplicate records. One record in memory."""
    seen: set[int] = set()
    with open(path, "rb") as f:
        for record in ijson.items(f, "item", use_float=True):
            if validate(record) is None and (id_ := int(record["id"])) not in seen:
                seen.add(id_)
                yield normalize(record)


_cache: dict[str, tuple[tuple[int, int], Stats]] = {}


def clear_cache() -> None:
    _cache.clear()


def _fingerprint(path: str | Path) -> tuple[int, int]:
    # shortcut: a rewrite of the same size within the filesystem's mtime granularity returns
    # stale stats; upgrade to a content hash if files are ever edited in place
    st = os.stat(path)
    return st.st_mtime_ns, st.st_size


def remember(path: str | Path, stats: Stats) -> None:
    """Store stats for the file as it is now (generator and upload call this: no second pass)."""
    _cache[str(path)] = (_fingerprint(path), stats)


def get_stats(path: str | Path) -> Stats:
    hit = _cache.get(str(path))
    if hit and hit[0] == _fingerprint(path):
        return hit[1]
    stats = scan(path)
    remember(path, stats)
    return stats


def _product(rng: random.Random, id_: int) -> dict:
    category = rng.choice(list(PRODUCT_DATA))
    data = PRODUCT_DATA[category]
    subcategory = rng.choice(list(data["subcategories"]))
    product_type = rng.choice(data["subcategories"][subcategory])
    brand = rng.choice(data["brands"])
    name = f"{brand} {rng.choice(data['features'])} {rng.choice(data['materials'])} {product_type}"
    return {
        "id": id_, "name": name,
        "description": (f"Discover the {name}. A high-quality {product_type.lower()} designed for "
                        f"everyday use. Part of our {subcategory} collection, combining quality, "
                        f"durability and modern design."),
        "category": category, "subcategory": subcategory, "brand": brand,
        "price": round(rng.uniform(data["min_price"], data["max_price"]), 2),
        "rating": round(rng.uniform(1, 5), 1),
        "quantity": rng.randint(0, 1000),
        "product_url": f"https://example.com/products/{id_}", "currency": "INR",
    }


def generate(n: int, path: str | Path, seed: int = 42) -> Stats:
    """Write n products (ids 1..n) one at a time; same seed gives the same bytes."""
    if not 1 <= n <= 1_000_000:
        raise ValueError("n must be between 1 and 1,000,000")
    rng = random.Random(seed)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    try:
        with open(part, "w", encoding="utf-8") as f:
            f.write("[\n")
            for i in range(1, n + 1):
                f.write(json.dumps(_product(rng, i), ensure_ascii=False))
                f.write(",\n" if i < n else "\n")
            f.write("]")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    os.replace(part, path)  # atomic: readers see the old file or the whole new one
    stats = Stats(total_records=n, valid_unique=n)
    remember(path, stats)
    return stats
