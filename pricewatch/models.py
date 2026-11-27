"""Plain data objects passed between scrapers and the pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RawItem:
    """One product as seen on a platform's search results page."""

    platform: str
    keyword: str
    location: str
    rank: int
    title: str
    platform_product_id: str | None = None
    brand: str | None = None
    pack_text: str | None = None
    price: float | None = None
    mrp: float | None = None
    in_stock: bool | None = None
    sponsored: bool = False
    rating: float | None = None
    rating_count: int | None = None
    url: str | None = None
    image_url: str | None = None
    eta_text: str | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class SearchResult:
    items: list[RawItem]
    raw_html: str | None = None
    raw_json: list[dict] = field(default_factory=list)  # [{"url": ..., "body": ...}]
    method: str = "json"  # json | dom


class Blocked(Exception):
    """The platform showed a captcha / bot wall."""
