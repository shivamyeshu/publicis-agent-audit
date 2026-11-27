"""Label search results so the UI (and MCP) can show the exact product first.

    exact       right brand, every searched word in the title, no extra variant words
    variant     same brand, but a different variant ("Silk Fruit & Nut" when you searched "Fruit & Nut")
    own         one of the client's brands, for a generic search ("chocolate")
    competitor  another brand in the same category
    other       not related to the search or the category
"""

from __future__ import annotations

import re

from .config import ClientConfig, TrackedProduct
from .normalize import STOPWORDS, detect_brand, norm_title

_GENERIC = STOPWORDS | {"buy", "online", "offer", "pack", "combo", "gift"}


def _tokens(text: str) -> set[str]:
    return set(norm_title(text).split())


def _brand_words(cfg: ClientConfig, brand: str | None) -> set[str]:
    """The parent brand's own name words (cadbury). Sub-brand words (dairy milk) stay meaningful."""
    return set(brand.split()) if brand else set()


def label_relevance(query: str, title: str, brand: str | None, cfg: ClientConfig) -> str:
    q_brand, _ = detect_brand(query, cfg.brands)
    if q_brand and not _find_known(query, cfg):
        q_brand = None  # first-word fallback ("chocolate") is not a brand
    q = _tokens(query) - _brand_words(cfg, q_brand) - _GENERIC - set(cfg.category_words)
    t = _tokens(title) - _brand_words(cfg, brand) - _GENERIC
    raw = set(re.findall(r"[a-z0-9]+", title.lower()))  # keeps category words like "chocolate"

    if q_brand:
        if brand != q_brand:
            return "competitor" if _related(raw, q, cfg) else "other"
        if q <= t:
            extra = t - q - set(cfg.category_words)
            return "exact" if not extra else "variant"
        return "variant"
    # generic search: no brand in the query
    if not _related(raw, q, cfg):
        return "other"
    return "own" if brand in cfg.own_brands else "competitor"


def _find_known(query: str, cfg: ClientConfig) -> bool:
    low = f" {query.lower()} "
    return any(re.search(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", low) for al in cfg.brands.values() for a in al)


def _related(title_tokens: set[str], query_tokens: set[str], cfg: ClientConfig) -> bool:
    if title_tokens & query_tokens:
        return True
    return bool(title_tokens & set(cfg.category_words)) or not cfg.category_words


def match_tracked(title: str, brand: str | None, cfg: ClientConfig) -> str | None:
    """Return the tracked product's name if this title is one of the client's tracked products."""
    low = " " + re.sub(r"[^a-z0-9 ]+", " ", title.lower()) + " "
    low = re.sub(r"\s+", " ", low)
    for tp in cfg.tracked_products:
        if brand != tp.brand:
            continue
        if all(_has(low, m) for m in tp.match) and not any(_has(low, x) for x in tp.exclude):
            return tp.name
    return None


def _has(text: str, phrase: str) -> bool:
    p = re.sub(r"[^a-z0-9 ]+", " ", phrase.lower()).strip()
    return f" {p} " in text


__all__ = ["label_relevance", "match_tracked", "TrackedProduct"]
