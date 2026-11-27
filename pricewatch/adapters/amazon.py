"""Amazon India (amazon.in) - search results page.

Amazon's search result cards carry stable attributes
(data-component-type="s-search-result", data-asin), so we parse HTML directly.
"""

from __future__ import annotations

import re
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from ..browser import human_scroll
from ..config import Location
from ..models import Blocked, RawItem, SearchResult
from ..normalize import money
from .base import Adapter

BASE = "https://www.amazon.in"
CAPTCHA_MARKERS = ("enter the characters you see below", "/errors/validatecaptcha", "api-services-support@amazon.com")


def _text(el) -> str:
    return el.get_text(" ", strip=True) if el else ""


def parse_amazon_search(html: str, keyword: str, location: str = "national", limit: int = 60) -> list[RawItem]:
    low = html.lower()
    if any(m in low for m in CAPTCHA_MARKERS):
        raise Blocked("amazon captcha")
    soup = BeautifulSoup(html, "html.parser")
    items: list[RawItem] = []
    for card in soup.select('div[data-component-type="s-search-result"]'):
        asin = card.get("data-asin") or None
        if not asin:
            continue
        h2 = card.select_one("h2")
        title = _text(h2)
        # Some layouts show the brand on its own line above the title.
        brand = None
        for el in card.select("span.a-size-base-plus.a-color-base, span.a-size-medium.a-color-base"):
            t = _text(el)
            if el.find_parent("h2") is None and 1 < len(t) <= 40 and t != title:
                brand = t
                break
        link = card.select_one("h2 a, a.a-link-normal.s-no-outline, a.a-link-normal[href*='/dp/']")
        url = urljoin(BASE, link["href"]) if link and link.get("href") else f"{BASE}/dp/{asin}"

        price = money(_text(card.select_one(".a-price:not(.a-text-price) .a-offscreen")))
        mrp = money(_text(card.select_one(".a-price.a-text-price .a-offscreen")))
        rating_txt = _text(card.select_one("span.a-icon-alt"))
        rating_m = re.search(r"([0-5](?:\.\d)?) out of 5", rating_txt)
        count_el = card.select_one("span.a-size-base.s-underline-text") or card.select_one(
            "a[href*='customerReviews'] span"
        )
        count_txt = _text(count_el).replace(",", "").strip("() ")
        count = None
        if count_txt:
            m = re.match(r"([\d.]+)\s*([kK])?", count_txt)
            if m:
                count = int(float(m.group(1)) * (1000 if m.group(2) else 1))

        card_text = card.get_text(" ", strip=True).lower()
        img = card.select_one("img.s-image")
        items.append(
            RawItem(
                platform="amazon",
                keyword=keyword,
                location=location,
                rank=len(items) + 1,
                title=f"{brand} {title}".strip() if brand and brand.lower() not in title.lower() else title,
                platform_product_id=asin,
                brand=brand,
                price=price,
                mrp=mrp if mrp and price and mrp > price else None,
                in_stock="currently unavailable" not in card_text,
                sponsored="sponsored" in card_text[:400],
                rating=float(rating_m.group(1)) if rating_m else None,
                rating_count=count,
                url=url,
                image_url=img.get("src") if img else None,
            )
        )
        if len(items) >= limit:
            break
    return items


class AmazonAdapter(Adapter):
    name = "amazon"
    needs_location = False

    def search(self, ctx, keyword: str, location: Location) -> SearchResult:
        page = ctx.new_page()
        try:
            page.goto(f"{BASE}/s?k={quote(keyword)}", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2500)
            human_scroll(page, 2)
            html = page.content()
            items = parse_amazon_search(html, keyword, location.name, self.limit)
            return SearchResult(items=items, raw_html=html, method="html")
        finally:
            page.close()
