from pathlib import Path

from pricewatch.adapters.amazon import parse_amazon_search
from pricewatch.adapters.extract import parse_card_text, products_from_json
from pricewatch.adapters.flipkart import parse_flipkart_search
from pricewatch.matching import Candidate, best_match

FIX = Path(__file__).parent / "fixtures"

# Shaped like a typical quick-commerce search API: nested widgets, prices in paise.
QC_JSON = [
    {"url": "https://api.example.com/v1/config", "body": {"theme": "dark", "price": None}},
    {
        "url": "https://api.example.com/api/v3/search?query=chocolate",
        "body": {
            "layout": [
                {"widget": "banner", "data": {"title": "Big savings"}},
                {
                    "widget": "product_grid",
                    "data": {
                        "items": [
                            {"product": {"id": "p1", "name": "Cadbury Dairy Milk Chocolate Bar", "brand": "Cadbury",
                                         "unit": "50 g"}, "mrp": 4500, "sellingPrice": 4000, "outOfStock": False,
                             "images": ["https://cdn/x.jpg"]},
                            {"product": {"id": "p2", "name": "Amul Milk Chocolate", "unit": "150 g"},
                             "mrp": 11000, "sellingPrice": 9900, "outOfStock": True, "isAd": True},
                        ]
                    },
                },
            ]
        },
    },
]

# Same idea, flat structure, rupees
QC_JSON_FLAT = [{"url": "https://x/search", "body": {"products": [
    {"product_id": 11, "name": "Nestle KitKat", "unit": "37.3 g", "price": 25, "mrp": 30, "inventory": 4,
     "rating": 4.3, "rating_count": 210},
    {"product_id": 11, "name": "Nestle KitKat", "unit": "37.3 g", "price": 25, "mrp": 30},  # duplicate
]}}]


def test_json_nested_paise():
    items = products_from_json(QC_JSON, "zepto", "chocolate", "delhi", price_divisor="auto")
    names = [i.title for i in items]
    assert "Big savings" not in names
    dm = next(i for i in items if "Dairy Milk" in i.title)
    assert (dm.price, dm.mrp, dm.pack_text, dm.in_stock) == (40.0, 45.0, "50 g", True)
    amul = next(i for i in items if "Amul" in i.title)
    assert amul.in_stock is False and amul.sponsored is True and amul.price == 99.0
    assert [i.rank for i in items] == list(range(1, len(items) + 1))


def test_json_flat_rupees_dedup():
    items = products_from_json(QC_JSON_FLAT, "blinkit", "kitkat", "bangalore", price_divisor="auto")
    assert len(items) == 1
    k = items[0]
    assert (k.price, k.mrp, k.in_stock, k.rating, k.rating_count) == (25, 30, True, 4.3, 210)


def test_card_text():
    p = parse_card_text("10 MINS\nCadbury Dairy Milk Chocolate Bar\n50 g\n₹40\n₹45\nADD")
    assert p["title"] == "Cadbury Dairy Milk Chocolate Bar"
    assert (p["pack_text"], p["price"], p["mrp"], p["eta_text"], p["in_stock"]) == ("50 g", 40, 45, "10 MINS", True)
    assert parse_card_text("Ad\nAmul Dark\n150 g\n₹125\nOut of Stock")["sponsored"] is True


def test_amazon_parser():
    items = parse_amazon_search((FIX / "amazon_search.html").read_text(), "chocolate")
    assert [i.platform_product_id for i in items] == ["B07ABC1234", "B00DM50G01", "B0KITKAT99"]
    amul, dm, kk = items
    assert amul.sponsored and amul.price == 99 and amul.mrp == 110 and amul.rating == 4.2 and amul.rating_count == 3412
    assert dm.title.startswith("Cadbury Dairy Milk") and dm.rating_count == 12400 and dm.brand == "Cadbury"
    assert kk.in_stock is False and kk.price is None


def test_flipkart_parser():
    items = parse_flipkart_search((FIX / "flipkart_search.html").read_text(), "chocolate")
    assert len(items) == 2
    dm, amul = items
    assert dm.platform_product_id == "CHCGXYZ1" and dm.price == 40 and dm.mrp == 45 and dm.pack_text == "50 g"
    assert amul.in_stock is False and amul.price == 125


def test_matching():
    cands = [Candidate(1, "cadbury", "dairy milk", 50, "g"), Candidate(2, "cadbury", "dairy milk fruit nut", 36, "g")]
    assert best_match("cadbury", "dairy milk", 50, "g", cands).product_id == 1          # same product
    assert best_match("cadbury", "dairy milk", 100, "g", cands).product_id is None      # different size
    assert best_match("amul", "dairy milk", 50, "g", cands).product_id is None          # different brand
    r = best_match("cadbury", "dairy milk fruit nut", 36, "g", cands)
    assert r.product_id == 2 and not r.needs_review
    assert best_match("cadbury", "dairy milk silk", 50, "g", cands).product_id != 1 or \
        best_match("cadbury", "dairy milk silk", 50, "g", cands).needs_review
