"""Tests for v0.2: profiles, relevance labels, tracked products, quality flags, detail pages, Open Food Facts."""

from pathlib import Path

import pricewatch.pipeline as pipeline
from pricewatch.adapters import get_adapter
from pricewatch.adapters.amazon_detail import parse_amazon_detail
from pricewatch.adapters.extract import products_from_json
from pricewatch.classify import label_relevance, match_tracked
from pricewatch.config import CLIENTS_DIR, load_client
from pricewatch.db import Listing, Observation, Product, Review, ScrapeRun, init_db
from pricewatch.details import apply_detail, run_enrich
from pricewatch.matching import Candidate, best_match
from pricewatch.models import RawItem
from pricewatch.profiles import parse_electronics
from pricewatch.quality import check
from pricewatch.storage import ensure_client, persist_items

FIX = Path(__file__).parent / "fixtures"
CAD = load_client("cadbury")
APPLE = load_client(CLIENTS_DIR / "apple.yaml.example")


# ------------------------------------------------------------------ config
def test_config_decisions():
    assert [l.name for l in CAD.locations] == ["delhi", "mumbai", "bangalore", "hyderabad"]
    assert {"instamart", "bigbasket"} <= set(CAD.platforms)
    assert [t.name for t in CAD.tracked_products][:2] == ["Dairy Milk", "Dairy Milk Fruit & Nut"]
    for p in CAD.platforms:
        get_adapter(p, CAD)  # every configured platform has an adapter


# ------------------------------------------------------------------ relevance
def test_relevance_labels():
    lab = lambda q, t, b: label_relevance(q, t, b, CAD)  # noqa: E731
    assert lab("dairy milk", "Cadbury Dairy Milk Chocolate Bar, 50 g", "cadbury") == "exact"
    assert lab("dairy milk", "Cadbury Dairy Milk Silk Chocolate 60 g", "cadbury") == "variant"
    assert lab("dairy milk fruit and nut", "Cadbury Dairy Milk Fruit & Nut Chocolate Bar 80 g", "cadbury") == "exact"
    assert lab("dairy milk fruit and nut", "Cadbury Dairy Milk Silk Fruit & Nut 55 g", "cadbury") == "variant"
    assert lab("dairy milk fruit and nut", "Amul Fruit N Nut Chocolate 150 g", "amul") == "competitor"
    assert lab("dairy milk", "Amul Butter 100 g", "amul") == "other"
    assert lab("chocolate", "Cadbury 5 Star Chocolate Bar 40 g", "cadbury") == "own"
    assert lab("chocolate", "Nestle KitKat 4 Finger Wafer", "nestle") == "competitor"
    assert lab("5 star chocolate", "Cadbury 5 Star Chocolate Bar 40 g", "cadbury") == "exact"


def test_tracked_products():
    assert match_tracked("Cadbury Dairy Milk Chocolate Bar 50 g", "cadbury", CAD) == "Dairy Milk"
    assert match_tracked("Cadbury Dairy Milk Fruit & Nut 80 g", "cadbury", CAD) == "Dairy Milk Fruit & Nut"
    assert match_tracked("Cadbury Dairy Milk Silk Fruit & Nut", "cadbury", CAD) is None
    assert match_tracked("Cadbury Dairy Milk Silk 60 g", "cadbury", CAD) == "Dairy Milk Silk"
    assert match_tracked("Amul Dairy Milk Chocolate", "amul", CAD) is None


# ------------------------------------------------------------------ electronics profile
def test_parse_electronics():
    a = parse_electronics("Apple MacBook Air Laptop: Apple M2 chip, 13.6-inch Liquid Retina, 8GB RAM, 256GB SSD - Midnight")
    assert a == {"model": "macbook air", "chip": "m2", "ram_gb": 8, "storage_gb": 256, "screen": "13.6", "colour": "midnight"}
    b = parse_electronics("Apple MacBook Air M2 - (8 GB/256 GB SSD/macOS Sequoia) MLY33HN/A (13.6 Inch, Midnight)")
    assert (b["model"], b["chip"], b["ram_gb"], b["storage_gb"]) == ("macbook air", "m2", 8, 256)
    assert parse_electronics("Apple iPhone 16 Pro (256 GB) - Desert Titanium")["model"] == "iphone 16 pro"


def test_electronics_matching():
    v8 = {"model": "macbook air", "chip": "m2", "ram_gb": 8, "storage_gb": 256}
    v16 = {"model": "macbook air", "chip": "m2", "ram_gb": 16, "storage_gb": 512}
    cands = [Candidate(1, "apple", "apple macbook air laptop apple m2 chip 13 6 inch liquid retina 8gb ram 256gb ssd",
                       1, "pc", v8)]
    keys = ("model", "chip", "ram_gb", "storage_gb")
    same = best_match("apple", "apple macbook air m2 8 gb 256 gb ssd macos sequoia mly33hn a", 1, "pc", cands, v8, keys)
    assert same.product_id == 1 and not same.needs_review          # different titles, same machine
    other = best_match("apple", "apple macbook air m2 16 gb 512 gb ssd", 1, "pc", cands, v16, keys)
    assert other.product_id is None                                  # 16GB/512GB is a different product


def test_paise_only_for_grocery():
    docs = [{"url": "x/search", "body": {"items": [{"name": "Apple MacBook Air M2", "sellingPrice": 99900, "mrp": 114900},
                                                    {"name": "Apple MacBook Air M3", "sellingPrice": 109900, "mrp": 124900}]}}]
    apple_zepto = get_adapter("zepto", APPLE)
    items = products_from_json(docs, "zepto", "macbook", "national", price_divisor=apple_zepto.price_divisor)
    assert items[0].price == 99900                                  # electronics: never divided
    assert get_adapter("zepto", CAD).price_divisor == "auto"        # grocery: auto paise detection


# ------------------------------------------------------------------ quality
def test_quality_flags():
    assert check(40, 45, 50, 80, True, [80, 82, 79], [40, 41, 40]) == []
    assert "price_outlier" in check(4, 45, 50, 8, True, [80, 82, 79], [40, 41, 40])
    assert "price_above_mrp" in check(60, 45, 50, 120, True, [], [])
    assert "no_pack_size" in check(40, 45, None, None, True, [], [])
    assert check(None, None, None, None, False, [], []) == ["no_price"]


# ------------------------------------------------------------------ detail page + reviews
def test_amazon_detail_parser():
    d = parse_amazon_detail((FIX / "amazon_detail.html").read_text())
    assert d["title"] == "Cadbury Dairy Milk Chocolate Bar, 50 g"
    assert (d["price"], d["mrp"], d["rating"], d["rating_count"]) == (40, 45, 4.5, 12402)
    f = d["facts"]
    assert f["net_quantity"] == "50.0 gram" and f["country_of_origin"] == "India"
    assert f["manufacturer"].startswith("Mondelez") and f["ingredients"].startswith("Sugar, Milk solids")
    assert f["brand"] == "Cadbury"
    r1, r2 = d["reviews"]
    assert (r1["review_key"], r1["rating"], r1["title"], r1["verified"], r1["helpful_votes"]) == \
        ("R1ABCDEF", 5.0, "Classic taste", True, 12)
    assert "Rahul" not in str(d["reviews"])                         # no reviewer names stored
    assert (r2["rating"], r2["title"], r2["verified"], r2["helpful_votes"]) == (2.0, "Too sweet", False, 1)


def _setup_db(tmp_path, monkeypatch):
    monkeypatch.setattr("pricewatch.storage.DATA_DIR", tmp_path)
    url = f"sqlite:///{tmp_path / 't.db'}"
    _, S = init_db(url)
    return url, S


def test_end_to_end_v02(tmp_path, monkeypatch):
    url, S = _setup_db(tmp_path, monkeypatch)
    with S() as s:
        ensure_client(s, CAD)
        run = ScrapeRun(client_id="cadbury", platform="amazon", location="national", keyword="dairy milk")
        s.add(run)
        s.flush()
        persist_items(s, CAD, run, [
            RawItem("amazon", "dairy milk", "national", 1, "Cadbury Dairy Milk Chocolate Bar", platform_product_id="A1",
                    price=40, mrp=45, url="https://www.amazon.in/dp/A1"),
            RawItem("amazon", "dairy milk", "national", 2, "Cadbury Dairy Milk Silk 60 g", platform_product_id="A2",
                    price=80, mrp=90),
        ])
        s.commit()
        dm = s.query(Product).filter_by(tracked_name="Dairy Milk").one()
        o = s.query(Observation).filter_by(listing_id=s.query(Listing).filter_by(listing_key="A1").one().id).one()
        assert o.relevance == "exact" and "no_pack_size" in o.quality and o.price_per_100 is None
        silk = s.query(Observation).join(Listing, Listing.id == Observation.listing_id).filter(Listing.listing_key == "A2").one()
        assert silk.relevance == "variant"

        # weekly details: the product page gives the exact grams + reviews
        detail = parse_amazon_detail((FIX / "amazon_detail.html").read_text())
        listing = s.query(Listing).filter_by(listing_key="A1").one()
        assert apply_detail(s, CAD, listing, detail) == 2
        assert apply_detail(s, CAD, listing, detail) == 0             # no duplicate reviews
        s.commit()
        assert dm.pack_qty == 50 and dm.attributes["ingredients"].startswith("Sugar")
        assert s.query(Review).count() == 2

        # next search run: grams now known -> price per 100 g filled
        run2 = ScrapeRun(client_id="cadbury", platform="amazon", location="national", keyword="dairy milk")
        s.add(run2)
        s.flush()
        persist_items(s, CAD, run2, [RawItem("amazon", "dairy milk", "national", 1, "Cadbury Dairy Milk Chocolate Bar",
                                             platform_product_id="A1", price=40, mrp=45)])
        s.commit()
        latest = s.query(Observation).filter_by(run_id=run2.id).one()
        assert latest.price_per_100 == 80.0 and latest.quality is None


def test_open_food_facts_enrich(tmp_path, monkeypatch):
    url, S = _setup_db(tmp_path, monkeypatch)
    monkeypatch.setattr("pricewatch.details.polite_sleep", lambda *_: None)
    with S() as s:
        ensure_client(s, CAD)
        run = ScrapeRun(client_id="cadbury", platform="blinkit", location="delhi", keyword="dairy milk")
        s.add(run)
        s.flush()
        persist_items(s, CAD, run, [RawItem("blinkit", "dairy milk", "delhi", 1, "Cadbury Dairy Milk Chocolate Bar",
                                            pack_text="50 g", price=40, mrp=45, platform_product_id="b1")])
        s.commit()

    fake = {"products": [
        {"code": "000111", "product_name": "Bournville Dark", "brands": "Cadbury"},
        {"code": "7622201234567", "product_name": "Dairy Milk Chocolate", "brands": "Cadbury,Mondelez",
         "countries_tags": ["en:india"], "ingredients_text": "Sugar, milk solids, cocoa butter",
         "nutriments": {"sugars_100g": 56.0, "energy-kcal_100g": 534}, "nutriscore_grade": "e"},
    ]}
    res = run_enrich(CAD, database_url=url, fetch=lambda u: fake)
    assert res == {"looked_up": 1, "found": 1}
    with S() as s:
        p = s.query(Product).one()
        a = p.attributes
        assert a["barcode"] == "7622201234567" and a["nutrition_per_100g"]["sugar_g"] == 56.0
        assert a["ingredients"].startswith("Sugar")
    assert run_enrich(CAD, database_url=url, fetch=lambda u: fake)["looked_up"] == 0   # not repeated
