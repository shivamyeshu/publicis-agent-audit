"""Browser helpers and every adapter's search flow, using fake Playwright objects."""

import sys
import types
from pathlib import Path

import pytest

import pricewatch.browser as browser
from pricewatch.adapters import REGISTRY, get_adapter
from pricewatch.adapters.base import QuickCommerceAdapter
from pricewatch.browser import JsonSniffer, click_first, enter_pincode, human_scroll, polite_sleep
from pricewatch.config import Location, load_client
from pricewatch.models import Blocked

from .fakes import FakeContext, FakePage, FakeResponse

FIX = Path(__file__).parent / "fixtures"
CAD = load_client("cadbury")
DELHI = Location("delhi", 28.6, 77.2, "110001")

QC_BODY = {"widgets": [{"items": [
    {"product": {"id": "x1", "name": "Cadbury Dairy Milk Chocolate Bar", "unit": "50 g"},
     "mrp": 4500, "sellingPrice": 4000, "outOfStock": False},
    {"product": {"id": "x2", "name": "Amul Milk Chocolate", "unit": "150 g"},
     "mrp": 11000, "sellingPrice": 9900, "outOfStock": True},
]}]}


# ------------------------------------------------------------------ browser helpers
def test_json_sniffer_filters_and_survives_errors():
    page = FakePage()
    sniffer = JsonSniffer(page, url_filter=("search",))
    for r in [FakeResponse("https://x/search?q=a", {"a": 1}),
              FakeResponse("https://x/other", {"b": 2}),                    # filtered by url
              FakeResponse("https://x/search.css", "x", ctype="text/css"),   # not json
              FakeResponse("https://x/search/broken", None, fail=True)]:     # unreadable body
        page.handlers[0](r)
    assert sniffer.docs == [{"url": "https://x/search?q=a", "body": {"a": 1}}]
    assert '"a": 1' in sniffer.dump()


def test_click_first():
    page = FakePage(clickable={"Use current location"})
    assert click_first(page, ["Detect my location", "Use current location"]) is True
    assert page.clicked == ["Use current location"]
    assert click_first(page, ["Nope"]) is False


def test_enter_pincode():
    page = FakePage(clickable={"pincode", "110001"})
    assert enter_pincode(page, "110001", ["search area", "pincode"]) is True
    assert page.filled == [("pincode", "110001")] and page.clicked[-1] == "110001"
    # suggestion not clickable -> keyboard fallback
    page2 = FakePage(clickable={"pincode"})
    assert enter_pincode(page2, "560038", ["pincode"]) is True
    assert page2.keys == ["ArrowDown", "Enter"]
    assert enter_pincode(FakePage(), "1", ["none"]) is False


def test_scroll_and_sleep(monkeypatch):
    page = FakePage()
    human_scroll(page, 3)
    assert page.scrolls == 3
    slept = []
    monkeypatch.setattr(browser.time, "sleep", slept.append)
    polite_sleep((1, 2))
    assert 1 <= slept[0] <= 2


def test_browser_context_with_fake_playwright(monkeypatch):
    calls = {}

    class Browser:
        def new_context(self, **kw):
            calls["ctx"] = kw
            return FakeContext(FakePage())

        def close(self):
            calls["browser_closed"] = True

    class Chromium:
        def launch(self, **kw):
            calls["launch"] = kw
            return Browser()

    class PW:
        chromium = Chromium()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake_mod = types.ModuleType("playwright.sync_api")
    fake_mod.sync_playwright = lambda: PW()
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

    with browser.browser_context(headless=True, location=DELHI) as ctx:
        assert ctx.scripts and "webdriver" in ctx.scripts[0]
    assert calls["launch"]["headless"] is True
    assert calls["ctx"]["geolocation"] == {"latitude": 28.6, "longitude": 77.2}
    assert calls["ctx"]["locale"] == "en-IN" and calls["browser_closed"]

    with browser.browser_context(headless=False, location=None):
        pass
    assert "geolocation" not in calls["ctx"]


# ------------------------------------------------------------------ registry
def test_registry_and_unknown_platform():
    assert set(REGISTRY) == {"blinkit", "zepto", "instamart", "bigbasket", "amazon", "flipkart"}
    with pytest.raises(ValueError, match="Unknown platform"):
        get_adapter("myntra", CAD)


# ------------------------------------------------------------------ quick-commerce flow
@pytest.mark.parametrize("name", ["blinkit", "zepto", "instamart", "bigbasket"])
def test_quick_commerce_json_path(name):
    adapter = get_adapter(name, CAD)
    assert isinstance(adapter, QuickCommerceAdapter) and adapter.needs_location
    search_prefix = adapter.search_url.split("{q}")[0]          # fire the API response on the search page
    page = FakePage(html="<html>ok</html>", responses={search_prefix: [FakeResponse(
        adapter.search_url.format(q="dairy%20milk"), QC_BODY)]}, clickable=set(adapter.location_buttons[:1]))
    ctx = FakeContext(page)
    res = adapter.search(ctx, "dairy milk", DELHI)
    assert res.method == "json" and len(res.items) == 2
    dm = res.items[0]
    assert dm.platform == name and dm.location == "delhi" and dm.keyword == "dairy milk"
    # Zepto / Instamart: paise auto-converted (config: price_divisor auto); others: taken as rupees
    expected = (40.0, 45.0) if adapter.price_divisor == "auto" else (4000.0, 4500.0)
    assert (dm.price, dm.mrp) == expected
    assert page.visited[0] == adapter.home_url and "dairy" in page.visited[-1]
    assert page.closed
    if name == "blinkit":
        assert {c["name"] for c in ctx.cookies} == {"gr_1_lat", "gr_1_lon"}


def test_quick_commerce_dom_fallback_and_pincode():
    adapter = get_adapter("bigbasket", CAD)
    cards = [{"text": "Cadbury Dairy Milk\n50 g\n₹40\n₹45\nAdd", "href": "https://bb/p/1", "img": None},
             {"text": "Amul Dark\n150 g\n₹125\nOut of stock", "href": "https://bb/p/2", "img": None}]
    # no location button exists -> opener clicked, then pincode typed
    page = FakePage(cards=cards, clickable={"Select Location", "enter pincode", "Continue"})
    res = adapter.search(FakeContext(page), "chocolate", DELHI)
    assert res.method == "dom" and [i.price for i in res.items] == [40, 125]
    assert ("enter pincode", "110001") in page.filled and "Continue" in page.clicked
    assert res.items[1].in_stock is False


def test_quick_commerce_blocked():
    adapter = get_adapter("zepto", CAD)
    page = FakePage(html="<html><h1>Access Denied</h1></html>")
    with pytest.raises(Blocked):
        adapter.search(FakeContext(page), "chocolate", DELHI)
    assert page.closed  # page closed even on failure


def test_quick_commerce_prefers_search_responses():
    adapter = get_adapter("blinkit", CAD)
    other = FakeResponse("https://blinkit.com/v1/home", {"items": [{"name": "Banner Product", "price": 10}]})
    search = FakeResponse("https://blinkit.com/v1/search", {"items": [{"name": "Dairy Milk 50 g", "price": 40}]})
    page = FakePage(responses={"blinkit.com": [other, search]})
    res = adapter.search(FakeContext(page), "dairy milk", DELHI)
    assert [i.title for i in res.items] == ["Dairy Milk 50 g"]


# ------------------------------------------------------------------ amazon / flipkart flow
def test_amazon_adapter_search():
    adapter = get_adapter("amazon", CAD)
    page = FakePage(html=(FIX / "amazon_search.html").read_text())
    res = adapter.search(FakeContext(page), "chocolate", Location("national", 0, 0))
    assert res.method == "html" and len(res.items) == 3 and page.visited[0].endswith("k=chocolate")


def test_amazon_adapter_captcha():
    page = FakePage(html="<html>Enter the characters you see below</html>")
    with pytest.raises(Blocked):
        get_adapter("amazon", CAD).search(FakeContext(page), "x", Location("national", 0, 0))


def test_flipkart_adapter_search():
    adapter = get_adapter("flipkart", CAD)
    page = FakePage(html=(FIX / "flipkart_search.html").read_text())
    res = adapter.search(FakeContext(page), "chocolate", Location("national", 0, 0))
    assert len(res.items) == 2 and "Escape" in page.keys


def test_flipkart_captcha():
    from pricewatch.adapters.flipkart import parse_flipkart_search

    with pytest.raises(Blocked):
        parse_flipkart_search("<html>Are you a human?</html>", "x")
