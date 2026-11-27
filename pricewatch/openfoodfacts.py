"""Open Food Facts (free, open data, ODbL licence): ingredients, nutrition, barcode.

We look up each grocery product by brand + name and keep the best match:
    ingredients_text, nutrition per 100 g (energy, sugar, fat, saturated fat, protein),
    barcode, Nutri-Score, and the product URL (for attribution).
Coverage of Indian products is partial, so missing results are normal.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Callable

from rapidfuzz import fuzz

SEARCH_URL = "https://world.openfoodfacts.org/cgi/search.pl"
USER_AGENT = "PriceWatch/0.2 (market-intelligence MVP; contact: set PRICEWATCH_CONTACT)"
FIELDS = "code,product_name,brands,quantity,ingredients_text,ingredients_text_en,nutriments,nutriscore_grade,url,countries_tags"
NUTRIENTS = {
    "energy-kcal_100g": "energy_kcal",
    "sugars_100g": "sugar_g",
    "fat_100g": "fat_g",
    "saturated-fat_100g": "saturated_fat_g",
    "proteins_100g": "protein_g",
    "carbohydrates_100g": "carbs_g",
}


def _http_get(url: str) -> dict:
    import os

    ua = USER_AGENT.replace("set PRICEWATCH_CONTACT", os.environ.get("PRICEWATCH_CONTACT", "unknown"))
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def search(brand: str | None, name: str, fetch: Callable[[str], dict] = _http_get) -> list[dict]:
    terms = f"{brand or ''} {name}".strip()
    params = {"search_terms": terms, "search_simple": 1, "action": "process", "json": 1,
              "page_size": 10, "fields": FIELDS}
    data = fetch(f"{SEARCH_URL}?{urllib.parse.urlencode(params)}")
    return data.get("products", []) or []


def best_product(brand: str | None, name: str, products: list[dict], min_score: float = 70) -> dict | None:
    def score(p: dict) -> float:
        s = fuzz.token_set_ratio(name.lower(), (p.get("product_name") or "").lower())
        if brand and brand.lower() in (p.get("brands") or "").lower():
            s += 10
        if "en:india" in (p.get("countries_tags") or []):
            s += 5
        return s

    ranked = sorted(products, key=score, reverse=True)
    if ranked and score(ranked[0]) >= min_score:
        return ranked[0]
    return None


def to_attributes(p: dict) -> dict:
    nutr = p.get("nutriments") or {}
    return {
        "barcode": p.get("code"),
        "off_name": p.get("product_name"),
        "off_quantity": p.get("quantity"),
        "ingredients": p.get("ingredients_text_en") or p.get("ingredients_text"),
        "nutrition_per_100g": {v: nutr[k] for k, v in NUTRIENTS.items() if k in nutr},
        "nutriscore": p.get("nutriscore_grade"),
        "off_url": p.get("url") or (f"https://world.openfoodfacts.org/product/{p['code']}" if p.get("code") else None),
        "source_ingredients": "openfoodfacts",
    }
