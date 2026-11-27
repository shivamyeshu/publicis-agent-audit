"""Playwright browser helpers (free, open source: https://playwright.dev/python)."""

from __future__ import annotations

import json
import random
import time
from contextlib import contextmanager

from .config import Location

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@contextmanager
def browser_context(headless: bool = True, location: Location | None = None):
    """A Chromium context that looks like a normal Indian desktop browser.

    If a location is given, the browser reports that GPS position, so
    "Detect my location" buttons on quick-commerce sites pick it up.
    """
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        kwargs = dict(
            user_agent=USER_AGENT,
            locale="en-IN",
            timezone_id="Asia/Kolkata",
            viewport={"width": 1366, "height": 900},
        )
        if location and (location.lat or location.lon):
            kwargs["geolocation"] = {"latitude": location.lat, "longitude": location.lon}
            kwargs["permissions"] = ["geolocation"]
        ctx = browser.new_context(**kwargs)
        ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
        try:
            yield ctx
        finally:
            ctx.close()
            browser.close()


class JsonSniffer:
    """Records every JSON response a page receives."""

    def __init__(self, page, url_filter: tuple[str, ...] = ()):
        self.docs: list[dict] = []
        self.url_filter = url_filter
        page.on("response", self._on_response)

    def _on_response(self, response):
        try:
            ctype = response.headers.get("content-type", "")
            if "json" not in ctype:
                return
            if self.url_filter and not any(f in response.url for f in self.url_filter):
                return
            body = response.json()
            self.docs.append({"url": response.url, "body": body})
        except Exception:
            pass  # bodies of redirects / aborted requests can't be read

    def dump(self) -> str:
        return json.dumps(self.docs, ensure_ascii=False)


def click_first(page, texts: list[str], timeout_ms: int = 2500) -> bool:
    """Click the first visible element whose text matches one of `texts`."""
    for t in texts:
        try:
            loc = page.get_by_text(t, exact=False).first
            loc.click(timeout=timeout_ms)
            return True
        except Exception:
            continue
    return False


def enter_pincode(page, pincode: str, placeholders: list[str]) -> bool:
    """Type a pincode into a location search box and pick the first suggestion."""
    for ph in placeholders:
        try:
            box = page.get_by_placeholder(ph, exact=False).first
            box.click(timeout=2000)
            box.fill(pincode)
            page.wait_for_timeout(2000)
            # first suggestion that mentions the pincode, else the first list item
            try:
                page.get_by_text(pincode, exact=False).nth(1).click(timeout=2500)
            except Exception:
                page.keyboard.press("ArrowDown")
                page.keyboard.press("Enter")
            page.wait_for_timeout(2500)
            return True
        except Exception:
            continue
    return False


def human_scroll(page, times: int = 3):
    for _ in range(times):
        page.mouse.wheel(0, random.randint(1200, 2200))
        page.wait_for_timeout(random.randint(900, 1800))


def polite_sleep(bounds: tuple[float, float]):
    time.sleep(random.uniform(*bounds))
