from pricewatch.normalize import detect_brand, discount_pct, money, norm_title, parse_pack, price_per_100

BRANDS = {
    "cadbury": ["cadbury", "dairy milk", "5 star"],
    "nestle": ["nestle", "kitkat", "munch"],
    "amul": ["amul"],
}


def test_single_pack():
    p = parse_pack("Cadbury Dairy Milk Chocolate Bar 50 g")
    assert (p.unit_count, p.total, p.unit) == (1, 50, "g")


def test_multi_pack():
    p = parse_pack("Dairy Milk 4 x 50g")
    assert (p.unit_count, p.unit_size, p.total) == (4, 50, 200)


def test_pack_of():
    p = parse_pack("Dairy Milk Chocolate Bar, 50 g (Pack of 4)")
    assert p.total == 200 and p.unit_count == 4


def test_kg_and_separate_field():
    assert parse_pack("Amul Dark", "1 kg").total == 1000


def test_no_pack():
    assert parse_pack("Some chocolate").total is None


def test_price_per_100():
    assert price_per_100(40, parse_pack("50 g")) == 80.0
    assert price_per_100(None, parse_pack("50 g")) is None


def test_discount():
    assert discount_pct(40, 45) == 11.1
    assert discount_pct(45, 40) is None


def test_money():
    assert money("₹1,299.00") == 1299.0
    assert money({"value": 40}) == 40.0
    assert money(None) is None


def test_brand_aliases():
    assert detect_brand("Dairy Milk Chocolate 50g", BRANDS) == ("cadbury", "dairy milk")
    assert detect_brand("Nestle KitKat 4 Finger", BRANDS)[0] == "nestle"
    assert detect_brand("Mason & Co Dark 70%", BRANDS) == ("mason", None)
    assert detect_brand("anything", BRANDS, given="Amul") == ("amul", None)


def test_norm_title():
    assert norm_title("Cadbury Dairy Milk Chocolate Bar 50 g", {"cadbury"}) == "dairy milk"
