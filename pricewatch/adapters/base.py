"""Every platform adapter implements the same interface.

Adding a new platform (Croma, JioMart, ...) = one new file with a class that
implements `search()`. Nothing else in the system changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from urllib.parse import quote

from ..browser import JsonSniffer, click_first, enter_pincode, human_scroll
from ..config import ClientConfig, Location
from ..models import Blocked, SearchResult
from ..profiles import get_profile
from .extract import CARD_JS, products_from_cards, products_from_json


class Adapter(ABC):
    name: str = "base"
    #: quick-commerce prices/stock depend on the dark store -> fetch per location
    needs_location: bool = False

    def __init__(self, cfg: ClientConfig):
        self.cfg = cfg
        self.options = cfg.options_for(self.name)
        self.profile = get_profile(cfg.profile)

    @property
    def limit(self) -> int:
        return self.cfg.scrape.max_results_per_search

    @property
    def price_divisor(self):
        """'auto' paise detection only where the category profile allows it (grocery)."""
        opt = self.options.get("price_divisor", 1)
        if opt == "auto" and not self.profile.paise_auto:
            return 1
        return opt

    @abstractmethod
    def search(self, ctx, keyword: str, location: Location) -> SearchResult:
        """Open the platform's search page for `keyword` at `location` and return products."""


class QuickCommerceAdapter(Adapter):
    """Shared flow for Blinkit, Zepto, Instamart, BigBasket:

      1. open home page with the browser reporting the city's GPS position
      2. try the site's "use my location" buttons; else type the pincode
      3. open the search page, scroll to load more
      4. read products from the site's JSON responses; fall back to visible cards

    Subclasses only set URLs and the button texts. If a site changes its location
    popup, edit these lists - the extraction does not depend on exact fields.
    """

    needs_location = True
    home_url: str = ""
    search_url: str = ""            # with {q}
    base_url: str = ""
    location_openers: list[str] = []
    location_buttons: list[str] = ["Detect my location", "Use current location", "Use my current location"]
    confirm_buttons: list[str] = []
    pincode_placeholders: list[str] = []   # fallback: type the pincode into an input with this placeholder
    blocked_markers: tuple[str, ...] = ("access denied", "are you a robot", "captcha")

    def prepare(self, ctx, location: Location):
        """Hook for cookies etc. before the first page load."""

    def set_location(self, page, location: Location):
        page.goto(self.home_url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(3000)
        if not click_first(page, self.location_buttons):
            if self.location_openers:
                click_first(page, self.location_openers)
                page.wait_for_timeout(1500)
            if not click_first(page, self.location_buttons) and self.pincode_placeholders and location.pincode:
                enter_pincode(page, location.pincode, self.pincode_placeholders)
        page.wait_for_timeout(2500)
        if self.confirm_buttons:
            click_first(page, self.confirm_buttons)
            page.wait_for_timeout(2000)

    def search(self, ctx, keyword: str, location: Location) -> SearchResult:
        self.prepare(ctx, location)
        page = ctx.new_page()
        sniffer = JsonSniffer(page)
        try:
            self.set_location(page, location)
            page.goto(self.search_url.format(q=quote(keyword)), wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(4000)
            human_scroll(page, self.cfg.scrape.scrolls)
            html = page.content()
            head = html[:6000].lower()
            if any(m in head for m in self.blocked_markers) and len(sniffer.docs) < 2:
                raise Blocked(f"{self.name}: bot wall")

            search_docs = [d for d in sniffer.docs if "search" in d["url"].lower()]
            items = products_from_json(search_docs or sniffer.docs, self.name, keyword, location.name,
                                       price_divisor=self.price_divisor, base_url=self.base_url, limit=self.limit)
            method = "json"
            if not items:
                items = products_from_cards(page.evaluate(CARD_JS), self.name, keyword, location.name, self.limit)
                method = "dom"
            return SearchResult(items=items, raw_html=html, raw_json=sniffer.docs, method=method)
        finally:
            page.close()
