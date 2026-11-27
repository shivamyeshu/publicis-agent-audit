"""Flipkart (flipkart.com) - search results page.

Flipkart's CSS class names are auto-generated and change often, so we do not
use them. Instead we find every product link (href contains "pid=") and parse
the visible text of its card. This survives most redesigns.

Free alternative: the Flipkart Affiliate API (affiliate.flipkart.com) gives
product feeds and keyword search once you register as an affiliate.
"""

from __future__ import annotations

from urllib.parse import parse_qs, quote, urljoin, urlparse

from bs4 import BeautifulSoup

from ..browser import click_first, human_scroll
from ..config import Location
from ..models import Blocked, RawItem, SearchResult
from .base import Adapter
from .extract import parse_card_text

BASE = "https://www.flipkart.com"


def _pid(href: str) -> str | None:
    q = parse_qs(urlparse(href).query)
    return q.get("pid", [None])[0]


def parse_flipkart_search(html: str, keyword: str, location: str = "national", limit: int = 60) -> list[RawItem]:
    if "are you a human" in html.lower() or "recaptcha" in html.lower()[:5000]:
        raise Blocked("flipkart captcha")
    soup = BeautifulSoup(html, "html.parser")
    items: list[RawItem] = []
    seen: set[str] = set()
    for a in soup.select('a[href*="pid="]'):
        href = a.get("href", "")
        pid = _pid(href)
        if not pid or pid in seen:
            continue
        # climb up until the container holds a price
        card = a
        for _ in range(6):
            if "₹" in card.get_text():
                break
            if card.parent is None:
                break
            card = card.parent
        text = card.get_text("\n", strip=True)
        if "₹" not in text:
            continue
        p = parse_card_text(text)
        if not p["title"] or p["price"] is None:
            continue
        seen.add(pid)
        img = card.select_one("img")
        items.append(
            RawItem(
                platform="flipkart",
                keyword=keyword,
                location=location,
                rank=len(items) + 1,
                title=p["title"],
                platform_product_id=pid,
                pack_text=p["pack_text"],
                price=p["price"],
                mrp=p["mrp"],
                in_stock=p["in_stock"],
                sponsored=p["sponsored"],
                rating=p["rating"],
                rating_count=p["rating_count"],
                url=urljoin(BASE, href),
                image_url=img.get("src") if img else None,
            )
        )
        if len(items) >= limit:
            break
    return items


class FlipkartAdapter(Adapter):
    name = "flipkart"
    needs_location = False

    def search(self, ctx, keyword: str, location: Location) -> SearchResult:
        page = ctx.new_page()
        try:
            page.goto(f"{BASE}/search?q={quote(keyword)}", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2500)
            page.keyboard.press("Escape")       # close the login popup if shown
            click_first(page, ["✕"], timeout_ms=1000)
            human_scroll(page, 2)
            html = page.content()
            items = parse_flipkart_search(html, keyword, location.name, self.limit)
            return SearchResult(items=items, raw_html=html, method="html")
        finally:
            page.close()
