"""CLI commands, scheduler, weekly details job, pipeline retries, and remaining edge cases."""

import gzip
import json
from pathlib import Path

import pytest

import pricewatch.__main__ as cli
import pricewatch.details as details
import pricewatch.pipeline as pipeline
import pricewatch.scheduler as scheduler
from pricewatch import openfoodfacts as off
from pricewatch.adapters.base import Adapter
from pricewatch.adapters.extract import _divisor, parse_card_text, products_from_cards
from pricewatch.config import CLIENTS_DIR, list_clients, load_client
from pricewatch.db import Listing, Observation, Product, Review, ScrapeRun, init_db
from pricewatch.models import RawItem, SearchResult
from pricewatch.normalize import money, parse_pack, price_per_100
from pricewatch.quality import check
from pricewatch.storage import ensure_client, persist_items

from .fakes import FakeContext, FakePage, fake_browser_context

FIX = Path(__file__).parent / "fixtures"
CAD = load_client("cadbury")


@pytest.fixture
def db(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'cli.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr("pricewatch.storage.DATA_DIR", tmp_path)
    monkeypatch.setattr("pricewatch.config.DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "polite_sleep", lambda *_: None)
    monkeypatch.setattr(details, "polite_sleep", lambda *_: None)
    _, S = init_db(url)
    return url, S, tmp_path


def seed(S, items, platform="amazon", keyword="dairy milk", location="national"):
    with S() as s:
        ensure_client(s, CAD)
        run = ScrapeRun(client_id="cadbury", platform=platform, location=location, keyword=keyword, status="ok")
        s.add(run)
        s.flush()
        persist_items(s, CAD, run, items)
        s.commit()


AMZ = [
    RawItem("amazon", "dairy milk", "national", 1, "Cadbury Dairy Milk Chocolate Bar", platform_product_id="A1",
            pack_text="50 g", price=40, mrp=45, url="https://www.amazon.in/dp/A1"),
    RawItem("amazon", "dairy milk", "national", 2, "Amul Milk Chocolate 150 g", platform_product_id="A2",
            price=99, mrp=110, url="https://www.amazon.in/dp/A2"),
    RawItem("amazon", "dairy milk", "national", 30, "Lindt Excellence 70% 100 g", platform_product_id="A3",
            price=350, mrp=399, url="https://www.amazon.in/dp/A3"),
]


# ------------------------------------------------------------------ config
def test_list_clients_and_example():
    ids = [c.client_id for c in list_clients()]
    assert ids == ["cadbury"]                                   # .example files are not active
    apple = load_client(CLIENTS_DIR / "apple.yaml.example")
    assert apple.profile == "electronics" and apple.tracked_products[0].name == "MacBook Air M2"


# ------------------------------------------------------------------ CLI
def test_cli_init_db(db, capsys):
    cli.main(["init-db"])
    assert "Database ready" in capsys.readouterr().out


def test_cli_run_and_show(db, capsys, monkeypatch):
    url, S, _ = db
    seed(S, AMZ)
    got = {}

    def fake_run(cfg, platforms=None, locations=None, keywords=None):
        got.update(platforms=platforms, locations=locations, keywords=keywords, headless=cfg.scrape.headless)
        return [{"platform": "amazon", "location": "national", "keyword": "dairy milk", "status": "ok",
                 "items": 3, "error": ""},
                {"platform": "zepto", "location": "delhi", "keyword": "dairy milk", "status": "error",
                 "items": 0, "error": "Timeout\nstack"}]

    monkeypatch.setattr(pipeline, "run_client", fake_run)
    cli.main(["run", "--client", "cadbury", "--platform", "amazon", "--location", "delhi",
              "--keyword", "dairy milk", "--visible", "--show"])
    out = capsys.readouterr().out
    assert got == {"platforms": ["amazon"], "locations": ["delhi"], "keywords": ["dairy milk"], "headless": False}
    assert "error: Timeout" in out and "Cadbury Dairy Milk" in out and "exact" in out


def test_cli_search_groups(db, capsys, monkeypatch):
    _, S, _ = db
    seed(S, AMZ)
    monkeypatch.setattr(pipeline, "run_client", lambda cfg, **kw: [
        {"platform": "amazon", "location": "national", "keyword": "dairy milk", "status": "ok", "items": 3, "error": ""}])
    cli.main(["search", "dairy milk", "--client", "cadbury"])
    out = capsys.readouterr().out
    assert out.index("== EXACT") < out.index("== COMPETITOR")
    assert "1/1 platform/location searches" in out


def test_cli_quality_review_export(db, capsys, tmp_path):
    _, S, _ = db
    seed(S, AMZ + [RawItem("amazon", "dairy milk", "national", 4, "Cadbury Dairy Milk Chocolate", platform_product_id="A9",
                           pack_text="50 g", price=4, mrp=45)])
    cli.main(["quality", "--client", "cadbury"])
    assert "discount_over_80pct" in capsys.readouterr().out
    cli.main(["review", "--client", "cadbury"])
    capsys.readouterr()
    out_csv = tmp_path / "x.csv"
    cli.main(["export", "--client", "cadbury", "--out", str(out_csv)])
    rows = out_csv.read_text().splitlines()
    assert rows[0].startswith("observed_at,platform") and len(rows) == 5
    cli.main(["export", "--client", "cadbury"])                     # to stdout
    assert "observed_at,platform" in capsys.readouterr().out


def test_cli_review_lists_flagged(db, capsys):
    _, S, _ = db
    seed(S, AMZ)
    with S() as s:
        s.query(Listing).filter_by(listing_key="A2").one().needs_review = True
        s.commit()
    cli.main(["review", "--client", "cadbury"])
    assert "matched to product" in capsys.readouterr().out


def test_cli_details_enrich_schedule(db, capsys, monkeypatch):
    monkeypatch.setattr(details, "run_details", lambda cfg, limit=None: {"pages": 1, "headless": cfg.scrape.headless})
    monkeypatch.setattr(details, "run_enrich", lambda cfg, limit=100: {"looked_up": 0, "found": 0})
    started = []
    monkeypatch.setattr(scheduler, "start", lambda ids: started.append(ids))
    cli.main(["details", "--client", "cadbury", "--visible"])
    cli.main(["enrich", "--client", "cadbury"])
    cli.main(["schedule", "--client", "cadbury"])
    out = capsys.readouterr().out
    assert "'headless': False" in out and "looked_up" in out and started == [["cadbury"]]


def test_cli_reparse(db, capsys):
    _, _, tmp = db
    folder = tmp / "raw" / "cadbury" / "amazon" / "2026-11-29"
    folder.mkdir(parents=True)
    with gzip.open(folder / "a.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"method": "html", "html": (FIX / "amazon_search.html").read_text(), "json": []}, f)
    cli.main(["reparse", "--client", "cadbury", "--platform", "amazon"])
    assert "a.json.gz: 3 items" in capsys.readouterr().out


# ------------------------------------------------------------------ scheduler
def test_scheduler_registers_jobs(monkeypatch):
    jobs = []

    class FakeSched:
        def __init__(self, timezone):
            self.tz = timezone

        def add_job(self, fn, trigger, args, id, **kw):
            jobs.append((fn.__name__, id, args))

        def start(self):
            jobs.append(("started", None, None))

    monkeypatch.setattr(scheduler, "BlockingScheduler", FakeSched)
    scheduler.start(["cadbury"])
    assert ("_collect", "cadbury-09:00", ["cadbury"]) in jobs
    assert ("_collect", "cadbury-18:00", ["cadbury"]) in jobs
    assert ("_weekly", "cadbury-weekly", ["cadbury"]) in jobs and jobs[-1][0] == "started"


def test_scheduler_job_bodies(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler, "run_client", lambda cfg: calls.append("collect") or [{"status": "ok"}])
    monkeypatch.setattr(scheduler, "run_details", lambda cfg: calls.append("details") or {})
    monkeypatch.setattr(scheduler, "run_enrich", lambda cfg: calls.append("enrich") or {})
    scheduler._collect("cadbury")
    scheduler._weekly("cadbury")
    assert calls == ["collect", "details", "enrich"]


# ------------------------------------------------------------------ pipeline retry / error
class Flaky(Adapter):
    name, needs_location = "amazon", False

    def __init__(self, cfg, fails):
        super().__init__(cfg)
        self.fails, self.calls = fails, 0

    def search(self, ctx, keyword, location):
        self.calls += 1
        if self.calls <= self.fails:
            raise TimeoutError("page timeout")
        return SearchResult(items=[], raw_html="<html/>")


def test_pipeline_retry_then_empty(db, monkeypatch):
    url, _, _ = db
    flaky = Flaky(CAD, fails=1)
    monkeypatch.setattr(pipeline, "get_adapter", lambda n, c: flaky)
    monkeypatch.setattr(pipeline, "browser_context", fake_browser_context(None))
    res = pipeline.run_client(CAD, platforms=["amazon"], keywords=["x"], database_url=url)
    assert res[0]["status"] == "empty" and flaky.calls == 2


def test_pipeline_error_after_retries(db, monkeypatch):
    url, S, _ = db
    flaky = Flaky(CAD, fails=5)
    monkeypatch.setattr(pipeline, "get_adapter", lambda n, c: flaky)
    monkeypatch.setattr(pipeline, "browser_context", fake_browser_context(None))
    res = pipeline.run_client(CAD, platforms=["amazon"], keywords=["x"], database_url=url, retries=1)
    assert res[0]["status"] == "error" and "page timeout" in res[0]["error"]
    with S() as s:
        assert s.query(ScrapeRun).filter_by(status="error").one().finished_at is not None


def test_pipeline_unknown_location_skips_quick_commerce(db, monkeypatch):
    url, _, _ = db
    monkeypatch.setattr(pipeline, "browser_context", fake_browser_context(None))
    assert pipeline.run_client(CAD, platforms=["zepto"], locations=["paris"], keywords=["x"], database_url=url) == []


# ------------------------------------------------------------------ weekly details job
def test_pick_listings_order(db):
    _, S, _ = db
    seed(S, AMZ)
    with S() as s:
        picked = details.pick_listings(s, CAD, "amazon", 10)
    keys = [l.listing_key for l in picked]
    assert keys[0] == "A1"            # tracked product first
    assert "A2" in keys               # top-10 competitor
    assert "A3" not in keys           # rank 30, not tracked


def test_run_details_end_to_end(db, monkeypatch):
    url, S, _ = db
    seed(S, AMZ)
    page = FakePage(html=(FIX / "amazon_detail.html").read_text())
    monkeypatch.setattr(details, "browser_context", fake_browser_context(FakeContext(page)))
    res = details.run_details(CAD, limit=5, database_url=url)
    assert res["pages"] == 2 and res["reviews"] == 2 and res["blocked"] == 0
    with S() as s:
        assert s.query(Review).count() == 2


def test_run_details_blocked_and_errors(db, monkeypatch):
    url, S, _ = db
    seed(S, AMZ)
    blocked = FakePage(html="<html>Enter the characters you see below</html>")
    monkeypatch.setattr(details, "browser_context", fake_browser_context(FakeContext(blocked)))
    assert details.run_details(CAD, limit=5, database_url=url)["blocked"] == 1
    broken = FakePage(goto_error=TimeoutError("slow"))
    monkeypatch.setattr(details, "browser_context", fake_browser_context(FakeContext(broken)))
    assert details.run_details(CAD, limit=5, database_url=url)["errors"] == 2


def test_run_details_needs_amazon(db):
    url, _, _ = db
    cfg = load_client("cadbury")
    cfg.platforms = ["blinkit"]
    assert details.run_details(cfg, database_url=url)["pages"] == 0


def test_pack_conflict_recorded(db):
    _, S, _ = db
    seed(S, [RawItem("amazon", "dairy milk", "national", 1, "Cadbury Dairy Milk Chocolate Bar 100 g",
                     platform_product_id="B1", price=80, mrp=90, url="https://www.amazon.in/dp/B1")])
    detail = {"facts": {"net_quantity": "50.0 gram"}, "reviews": []}
    with S() as s:
        details.apply_detail(s, CAD, s.query(Listing).filter_by(listing_key="B1").one(), detail)
        s.commit()
        p = s.query(Product).one()
        assert p.pack_qty == 100 and "pack_conflict" in p.attributes


def test_enrich_skips_non_grocery_and_handles_errors(db, monkeypatch):
    url, S, _ = db
    apple = load_client(CLIENTS_DIR / "apple.yaml.example")
    assert details.run_enrich(apple, database_url=url) == {"looked_up": 0, "found": 0}
    seed(S, AMZ[:1])

    def boom(u):
        raise OSError("network down")

    assert details.run_enrich(CAD, database_url=url, fetch=boom) == {"looked_up": 1, "found": 0}


# ------------------------------------------------------------------ Open Food Facts helpers
def test_off_search_url_and_http(monkeypatch):
    seen = {}
    off.search("cadbury", "Dairy Milk", fetch=lambda u: seen.setdefault("url", u) and {"products": []})
    assert "search_terms=cadbury+Dairy+Milk" in seen["url"] and "json=1" in seen["url"]

    class Resp:
        def read(self):
            return b'{"products": [{"code": "1"}]}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    captured = {}

    def fake_urlopen(req, timeout):
        captured["ua"] = req.get_header("User-agent")
        return Resp()

    monkeypatch.setattr(off.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("PRICEWATCH_CONTACT", "me@x.com")
    assert off._http_get("https://x")["products"][0]["code"] == "1"
    assert "me@x.com" in captured["ua"]
    assert off.best_product("cadbury", "zzz", [{"product_name": "Something else"}]) is None


# ------------------------------------------------------------------ remaining edge cases
def test_divisor_modes():
    assert _divisor([4000, 4500], 1) == 1 and _divisor([4000], "100") == 100
    assert _divisor([4000, 4500], "auto") == 100 and _divisor([40.5, 45], "auto") == 1


def test_cards_dedupe_limit_and_counts():
    cards = [{"text": "Dairy Milk\n50 g\n₹40", "href": "h1"}] * 2 + [{"text": "no price here", "href": "h2"}] + \
            [{"text": f"Bar {i}\n₹{i + 10}", "href": f"x{i}"} for i in range(5)]
    items = products_from_cards(cards, "zepto", "kw", "delhi", limit=3)
    assert len(items) == 3 and items[0].title == "Dairy Milk"
    p = parse_card_text("Snickers\n4.3 ★\n(1.2k ratings)\n₹50")
    assert p["rating"] == 4.3 and p["rating_count"] == 1200


def test_normalize_edges():
    assert parse_pack("Milk 200 ml x 3").total == 600
    assert parse_pack("Juice 1 l").unit == "ml" and parse_pack("Juice 1 l").total == 1000
    assert parse_pack("Bars pack of 6").unit == "pc" and parse_pack("Bars pack of 6").total == 6
    assert parse_pack("Pack of 4, 200 g net").total == 200
    assert price_per_100(30, parse_pack("pack of 6")) == 5.0
    assert money(True) is None and money("abc") is None and money({"x": 1}) is None


def test_quality_edges():
    assert "zero_price" in check(0, 45, 50, 0, True, [], [])
    assert "price_outlier" in check(4, None, None, None, False, [], [40, 41, 39])
