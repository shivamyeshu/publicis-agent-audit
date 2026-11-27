"""End-to-end test of the pipeline with a fake adapter (no browser, no network)."""

import pricewatch.pipeline as pipeline
from pricewatch.adapters.base import Adapter
from pricewatch.config import load_client
from pricewatch.db import Listing, Observation, Product, ScrapeRun, init_db
from pricewatch.models import Blocked, RawItem, SearchResult


class FakeAdapter(Adapter):
    needs_location = True

    def __init__(self, cfg, name, rows):
        super().__init__(cfg)
        self.name, self.rows = name, rows

    def search(self, ctx, keyword, location):
        if self.rows == "blocked":
            raise Blocked("captcha")
        items = [RawItem(platform=self.name, keyword=keyword, location=location.name, rank=i + 1, **r)
                 for i, r in enumerate(self.rows)]
        return SearchResult(items=items, raw_html="<html/>")


def test_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr("pricewatch.storage.DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "polite_sleep", lambda *_: None)

    class _Ctx:
        def __enter__(self): return None
        def __exit__(self, *a): return False
    monkeypatch.setattr(pipeline, "browser_context", lambda *a, **k: _Ctx())

    fakes = {
        "blinkit": [dict(title="Cadbury Dairy Milk Chocolate Bar", pack_text="50 g", price=40, mrp=45, in_stock=True,
                         platform_product_id="b1"),
                    dict(title="Amul Milk Chocolate", pack_text="150 g", price=99, mrp=110, in_stock=False,
                         platform_product_id="b2", sponsored=True)],
        "zepto": [dict(title="Dairy Milk 50g", price=38, mrp=45, in_stock=True, platform_product_id="z1")],
        "amazon": "blocked",
    }
    monkeypatch.setattr(pipeline, "get_adapter", lambda name, cfg: FakeAdapter(cfg, name, fakes[name]))

    cfg = load_client("cadbury")
    url = f"sqlite:///{tmp_path / 'test.db'}"
    summary = pipeline.run_client(cfg, platforms=["blinkit", "zepto", "amazon"], locations=["delhi"],
                                  keywords=["dairy milk"], database_url=url)
    assert [r["status"] for r in summary] == ["ok", "ok", "blocked"]

    _, Session = init_db(url)
    with Session() as s:
        products = s.query(Product).all()
        assert len(products) == 2                     # Dairy Milk matched across Blinkit + Zepto
        dm = next(p for p in products if p.brand == "cadbury")
        assert dm.is_own and dm.pack_qty == 50
        dm_listings = s.query(Listing).filter_by(product_id=dm.id).all()
        assert {l.platform for l in dm_listings} == {"blinkit", "zepto"}
        z = s.query(Observation).filter_by(platform="zepto").one()
        assert z.price_per_100 == 76.0 and z.discount_pct == 15.6
        assert s.query(ScrapeRun).filter_by(status="blocked").count() == 1

    # Second run adds history rows, not new products
    pipeline.run_client(cfg, platforms=["blinkit"], locations=["delhi"], keywords=["dairy milk"], database_url=url)
    with Session() as s:
        assert s.query(Product).count() == 2
        assert s.query(Observation).filter_by(platform="blinkit").count() == 4
