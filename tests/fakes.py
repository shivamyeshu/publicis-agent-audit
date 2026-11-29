"""Fake Playwright objects so browser flows can be unit-tested without a browser or network."""

from __future__ import annotations

from contextlib import contextmanager


class FakeResponse:
    def __init__(self, url, body, ctype="application/json", fail=False):
        self.url, self._body, self.headers, self._fail = url, body, {"content-type": ctype}, fail

    def json(self):
        if self._fail:
            raise ValueError("body not available")
        return self._body


class FakeLocator:
    def __init__(self, page, key, ok):
        self.page, self.key, self.ok = page, key, ok

    @property
    def first(self):
        return self

    def nth(self, i):
        return self

    def click(self, timeout=None):
        if not self.ok:
            raise TimeoutError(f"no element for {self.key!r}")
        self.page.clicked.append(self.key)

    def fill(self, value):
        self.page.filled.append((self.key, value))


class FakeKeyboard:
    def __init__(self, page):
        self.page = page

    def press(self, key):
        self.page.keys.append(key)


class FakeMouse:
    def __init__(self, page):
        self.page = page

    def wheel(self, dx, dy):
        self.page.scrolls += 1


class FakePage:
    """html: page content; responses: url-substring -> [FakeResponse] fired on goto;
    clickable: texts/placeholders that exist; cards: what CARD_JS returns."""

    def __init__(self, html="<html></html>", responses=None, clickable=(), cards=None, goto_error=None):
        self.html, self.responses, self.clickable, self.cards = html, responses or {}, set(clickable), cards or []
        self.goto_error = goto_error
        self.visited, self.clicked, self.filled, self.keys = [], [], [], []
        self.scrolls, self.closed, self.handlers = 0, False, []
        self.keyboard, self.mouse = FakeKeyboard(self), FakeMouse(self)

    def on(self, event, handler):
        if event == "response":
            self.handlers.append(handler)

    def goto(self, url, **kw):
        if self.goto_error:
            raise self.goto_error
        self.visited.append(url)
        for key, resps in self.responses.items():
            if key in url:
                for r in resps:
                    for h in self.handlers:
                        h(r)

    def wait_for_timeout(self, ms):
        pass

    def content(self):
        return self.html

    def evaluate(self, js):
        return self.cards

    def title(self):
        return "page"

    def get_by_text(self, text, exact=False):
        return FakeLocator(self, text, text in self.clickable)

    def get_by_placeholder(self, text, exact=False):
        return FakeLocator(self, text, text in self.clickable)

    def close(self):
        self.closed = True


class FakeContext:
    def __init__(self, pages):
        self.pages = list(pages) if isinstance(pages, (list, tuple)) else [pages]
        self.cookies, self.scripts, self.opened, self.closed = [], [], [], False

    def new_page(self):
        page = self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]
        self.opened.append(page)
        return page

    def add_cookies(self, cookies):
        self.cookies.extend(cookies)

    def add_init_script(self, script):
        self.scripts.append(script)

    def close(self):
        self.closed = True


def fake_browser_context(ctx):
    @contextmanager
    def _cm(*args, **kwargs):
        yield ctx
    return _cm
