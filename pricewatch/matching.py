"""Decide whether two listings are the same product.

"Cadbury Dairy Milk Chocolate Bar 50 g" (Blinkit) and "Dairy Milk 50g" (Zepto)
must become ONE canonical product, otherwise cross-platform comparison is wrong.

Rules:
  * brand must match
  * pack size must match (within 2%)
  * for electronics: chip / RAM / storage must match when both sides know them
  * title similarity (rapidfuzz) decides:
        >= AUTO_MATCH      -> same product
        >= REVIEW_MATCH    -> same product, but flagged for a human to check
        below              -> a new product
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

AUTO_MATCH = 88.0
REVIEW_MATCH = 75.0


@dataclass
class Candidate:
    product_id: int
    brand: str | None
    norm_name: str
    pack_qty: float | None
    pack_unit: str | None
    variant: dict = field(default_factory=dict)


@dataclass
class MatchResult:
    product_id: int | None
    score: float
    needs_review: bool


def _same_pack(a: float | None, b: float | None, ua: str | None, ub: str | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if ua != ub:
        return False
    return abs(a - b) <= max(a, b) * 0.02


def _same_variant(a: dict, b: dict, keys: tuple[str, ...]) -> bool:
    return all(a.get(k) == b.get(k) for k in keys if a.get(k) is not None and b.get(k) is not None)


def _strip_brand(name: str, brand: str | None) -> str:
    if brand and name.startswith(brand + " "):
        return name[len(brand) + 1 :]
    return name


def best_match(
    brand: str | None,
    norm_name: str,
    pack_qty: float | None,
    pack_unit: str | None,
    candidates: list[Candidate],
    variant: dict | None = None,
    identity_keys: tuple[str, ...] = (),
) -> MatchResult:
    variant = variant or {}
    best: tuple[float, Candidate | None] = (0.0, None)
    for c in candidates:
        if (c.brand or "") != (brand or ""):
            continue
        if not _same_pack(c.pack_qty, pack_qty, c.pack_unit, pack_unit):
            continue
        if identity_keys and not _same_variant(c.variant, variant, identity_keys):
            continue
        a, b = _strip_brand(c.norm_name, brand), _strip_brand(norm_name, brand)
        # token_set alone scores "dairy milk" vs "dairy milk silk" as 100;
        # taking the lower of set/sort ratios penalises extra variant words.
        score = min(fuzz.token_set_ratio(a, b), fuzz.token_sort_ratio(a, b))
        # Electronics titles differ wildly between platforms. When the model plus at least one
        # more identity attribute (chip / RAM / storage) are known on both sides and equal
        # (conflicts were already excluded above), trust that.
        known = [k for k in identity_keys if c.variant.get(k) is not None and variant.get(k) is not None]
        if "model" in known and len(known) >= 2:
            score = max(score, 92.0)
        if score > best[0]:
            best = (score, c)
    score, cand = best
    if cand is None or score < REVIEW_MATCH:
        return MatchResult(None, score, False)
    return MatchResult(cand.product_id, score, score < AUTO_MATCH)
