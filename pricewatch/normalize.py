"""Turn messy platform text into comparable numbers.

    "Cadbury Dairy Milk 4 x 50 g"  -> 4 units, 200 g total
    "Pack of 3, 130 gm each"        -> 3 units, 390 g total
    price 40, 50 g                  -> 80.0 per 100 g
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_UNIT = r"(kg|kgs|g|gm|gms|gram|grams|gr|ml|l|ltr|litre|litres|liter|liters)"
_NUM = r"(\d+(?:\.\d+)?)"

_MULTI = re.compile(rf"(\d+)\s*[x×*]\s*{_NUM}\s*{_UNIT}\b", re.I)
_MULTI_REV = re.compile(rf"{_NUM}\s*{_UNIT}\s*[x×*]\s*(\d+)\b", re.I)
_SINGLE = re.compile(rf"{_NUM}\s*{_UNIT}\b", re.I)
_PACK_OF = re.compile(r"(?:pack|set|combo)\s*of\s*(\d+)|(\d+)\s*(?:pcs|pieces|units|bars|packs)\b", re.I)

_TO_BASE = {
    "kg": (1000, "g"), "kgs": (1000, "g"),
    "g": (1, "g"), "gm": (1, "g"), "gms": (1, "g"), "gram": (1, "g"), "grams": (1, "g"), "gr": (1, "g"),
    "ml": (1, "ml"),
    "l": (1000, "ml"), "ltr": (1000, "ml"), "litre": (1000, "ml"), "litres": (1000, "ml"),
    "liter": (1000, "ml"), "liters": (1000, "ml"),
}


@dataclass
class Pack:
    unit_count: int
    unit_size: float | None
    unit: str | None       # g | ml | pc
    total: float | None    # total grams / ml / pieces


def _base(value: float, unit: str) -> tuple[float, str]:
    factor, base = _TO_BASE[unit.lower()]
    return round(value * factor, 3), base


def parse_pack(*texts: str | None) -> Pack:
    """Find the pack size in a title and/or a separate pack field."""
    text = " ".join(t for t in texts if t)
    if not text:
        return Pack(1, None, None, None)

    m = _MULTI.search(text)
    if m:
        count, size = int(m.group(1)), float(m.group(2))
        size, unit = _base(size, m.group(3))
        return Pack(count, size, unit, round(count * size, 3))

    m = _MULTI_REV.search(text)
    if m:
        size, count = float(m.group(1)), int(m.group(3))
        size, unit = _base(size, m.group(2))
        return Pack(count, size, unit, round(count * size, 3))

    single = _SINGLE.search(text)
    pack_of = _PACK_OF.search(text)
    count = int(next(g for g in pack_of.groups() if g)) if pack_of else 1

    if single:
        size, unit = _base(float(single.group(1)), single.group(2))
        # "50 g (Pack of 4)" usually means 4 x 50 g; "Pack of 4, 200 g" may already be total.
        # If the text says "each", it is per unit; if "total"/"net", it is total.
        lowered = text.lower()
        if count > 1 and "total" not in lowered and "net" not in lowered:
            return Pack(count, size, unit, round(count * size, 3))
        return Pack(count, size if count == 1 else round(size / count, 3), unit, size)

    if count > 1:
        return Pack(count, 1, "pc", float(count))
    return Pack(1, None, None, None)


def price_per_100(price: float | None, pack: Pack) -> float | None:
    """Price per 100 g / 100 ml. For pieces, price per piece."""
    if price is None or not pack.total:
        return None
    if pack.unit == "pc":
        return round(price / pack.total, 2)
    return round(price * 100.0 / pack.total, 2)


def discount_pct(price: float | None, mrp: float | None) -> float | None:
    if price is None or not mrp or mrp <= 0 or price > mrp:
        return None
    return round((mrp - price) * 100.0 / mrp, 1)


def _find_alias(text: str, brands: dict[str, list[str]]) -> tuple[str, str] | None:
    low = f" {text.lower()} "
    best: tuple[str, str] | None = None
    for brand, aliases in brands.items():
        for alias in aliases:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", low):
                if best is None or len(alias) > len(best[1]):
                    best = (brand, alias)
    return best


def detect_brand(
    title: str, brands: dict[str, list[str]], given: str | None = None
) -> tuple[str | None, str | None]:
    """Return (brand, sub_brand).

    Order: the platform's own brand field (mapped through aliases), then aliases
    found in the title (longest wins: "dairy milk" -> cadbury), else the first word.
    """
    if given and given.strip():
        hit = _find_alias(given, brands)
        if hit:
            sub = _find_alias(title, {hit[0]: brands[hit[0]]})
            return hit[0], (sub[1] if sub and sub[1] != hit[0] else None)
        return given.strip().lower(), None
    hit = _find_alias(title, brands)
    if hit:
        return hit[0], (hit[1] if hit[1] != hit[0] else None)
    first = re.findall(r"[A-Za-z][A-Za-z'&]+", title)
    return (first[0].lower() if first else None), None


_NOISE = re.compile(
    r"\b(pack of \d+|\d+\s*[x×*]\s*\d+(\.\d+)?\s*\w+|\d+(\.\d+)?\s*" + _UNIT + r"|bar|bars|chocolate bar)\b",
    re.I,
)


STOPWORDS = {
    "chocolate", "chocolates", "bar", "bars", "pack", "combo", "new", "the", "with",
    "and", "of", "pouch", "box", "for", "in", "a", "pc", "pcs", "pieces",
}


def norm_title(title: str, extra_stopwords: set[str] | None = None) -> str:
    """Lowercase, drop pack sizes, punctuation and generic words - used for matching."""
    stop = STOPWORDS | (extra_stopwords or set())
    t = _NOISE.sub(" ", title.lower())
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return " ".join(w for w in t.split() if w not in stop)


_PRICE = re.compile(r"₹\s*([\d,]+(?:\.\d+)?)")


def money(value) -> float | None:
    """Parse 40, '40', '₹40.00', '₹1,299', {'value': 40} -> float."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        for k in ("value", "amount", "price"):
            if k in value:
                return money(value[k])
        return None
    s = str(value)
    m = _PRICE.search(s) or re.search(r"([\d,]+(?:\.\d+)?)", s)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def prices_in_text(text: str) -> list[float]:
    return [float(x.replace(",", "")) for x in _PRICE.findall(text)]
