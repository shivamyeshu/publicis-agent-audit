"""Generic extractors shared by all platform adapters.

Two strategies, so a scraper keeps working when a site changes its layout:

1. JSON sniffing (preferred). Modern sites (Blinkit, Zepto, ...) load search
   results from their own JSON APIs. We record every JSON response the page
   receives and walk it looking for "product-like" objects (a name + a price).
   No exact endpoint or field paths are hard-coded, so small API changes don't break it.

2. Card-text parsing (fallback). Read the visible text of each product card
   ("Dairy Milk | 50 g | ₹40 ₹45 | ADD") and pull out title, pack, prices.
"""

from __future__ import annotations

import re
import statistics
from typing import Any, Iterable

from ..models import RawItem
from ..normalize import money, prices_in_text

NAME_KEYS = ("name", "product_name", "display_name", "productName", "displayName", "title")
PRICE_KEYS = (
    "price", "selling_price", "sellingPrice", "sp", "offer_price", "offerPrice",
    "discounted_price", "discountedPrice", "discountedSellingPrice", "final_price",
    "finalPrice", "special_price",
)
MRP_KEYS = ("mrp", "MRP", "max_retail_price", "marked_price", "markedPrice", "original_price", "originalPrice")
ID_KEYS = ("product_id", "productId", "prid", "variant_id", "variantId", "pid", "sku", "id")
PACK_KEYS = ("unit", "weight", "pack_size", "packSize", "quantity", "pack_desc", "packDesc",
             "unit_string", "unitString", "net_quantity", "netQuantity", "variant", "size")
BRAND_KEYS = ("brand", "brand_name", "brandName")
IMAGE_KEYS = ("image_url", "imageUrl", "image", "thumbnail", "img")
URL_KEYS = ("url", "product_url", "productUrl", "deeplink", "slug")
RATING_KEYS = ("rating", "average_rating", "avgRating", "averageRating")
RATING_COUNT_KEYS = ("rating_count", "ratingCount", "total_ratings", "totalRatings", "review_count")
SOLD_OUT_KEYS = ("is_sold_out", "sold_out", "soldOut", "out_of_stock", "outOfStock", "isSoldOut")
IN_STOCK_KEYS = ("in_stock", "inStock", "is_available", "isAvailable", "available")
QTY_KEYS = ("inventory", "available_quantity", "availableQuantity", "stock", "max_allowed_quantity")
AD_KEYS = ("is_ad", "isAd", "sponsored", "is_sponsored", "isSponsored", "ad_id", "adId")

_PACK_RE = re.compile(r"\d+(\.\d+)?\s*(kg|g|gm|gms|ml|l|ltr|pcs|pieces|units?)\b|pack of \d+|\d+\s*[x×]\s*\d+", re.I)


def iter_dicts(obj: Any) -> Iterable[dict]:
    """Depth-first walk over all dicts in a JSON document, in document order."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(reversed(list(cur.values())))
        elif isinstance(cur, list):
            stack.extend(reversed(cur))


def _first(d: dict, keys: tuple[str, ...], nested: bool = True):
    for k in keys:
        if k in d and d[k] not in (None, "", []):
            return d[k]
    if nested:  # one level down, e.g. {"pricing": {"mrp": 45, "sp": 40}}
        for v in d.values():
            if isinstance(v, dict):
                got = _first(v, keys, nested=False)
                if got is not None:
                    return got
    return None


def _first_str(d: dict, keys: tuple[str, ...], nested: bool = True) -> str | None:
    v = _first(d, keys, nested=False)
    if v is None and nested:  # e.g. {"product": {"name": ...}, "mrp": 4500}
        for child in d.values():
            if isinstance(child, dict):
                got = _first_str(child, keys, nested=False)
                if got:
                    return got
        return None
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, dict):
        for k in ("name", "text", "url", "value"):
            if isinstance(v.get(k), str):
                return v[k].strip()
    if isinstance(v, list) and v and isinstance(v[0], str):
        return v[0]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    return None


def _stock(d: dict) -> bool | None:
    v = _first(d, SOLD_OUT_KEYS, nested=False)
    if isinstance(v, bool):
        return not v
    v = _first(d, IN_STOCK_KEYS, nested=False)
    if isinstance(v, bool):
        return v
    v = _first(d, QTY_KEYS, nested=False)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v > 0
    return None


def _sponsored(d: dict) -> bool:
    v = _first(d, AD_KEYS, nested=False)
    return bool(v) and v not in ("0", "false", "False")


def looks_like_product(d: dict) -> bool:
    name = _first_str(d, NAME_KEYS)
    if not isinstance(name, str) or not (3 <= len(name) <= 250) or name.startswith("http"):
        return False
    price = money(_first(d, PRICE_KEYS))
    mrp = money(_first(d, MRP_KEYS))
    return (price is not None and price > 0) or (mrp is not None and mrp > 0)


def _divisor(values: list[float], mode: Any) -> float:
    if mode in (1, "1", None):
        return 1.0
    if mode in (100, "100"):
        return 100.0
    # auto: prices that are all whole numbers with a median >= 1000 are almost
    # certainly paise for grocery items (₹40 -> 4000).
    if values and all(float(v).is_integer() for v in values) and statistics.median(values) >= 1000:
        return 100.0
    return 1.0


def products_from_json(
    docs: list[dict],
    platform: str,
    keyword: str,
    location: str,
    price_divisor: Any = 1,
    base_url: str = "",
    limit: int = 60,
) -> list[RawItem]:
    """docs: [{"url": response_url, "body": parsed_json}, ...] in the order received."""
    found: list[tuple[dict, str]] = []
    for doc in docs:
        for d in iter_dicts(doc.get("body")):
            if looks_like_product(d):
                found.append((d, doc.get("url", "")))

    raw_prices = [p for d, _ in found for p in (money(_first(d, PRICE_KEYS)), money(_first(d, MRP_KEYS))) if p]
    div = _divisor(raw_prices, price_divisor)

    items: list[RawItem] = []
    seen: set[str] = set()
    for d, src in found:
        title = _first_str(d, NAME_KEYS) or ""
        pid = _first_str(d, ID_KEYS)
        pack = _first_str(d, PACK_KEYS)
        if pack and not _PACK_RE.search(pack):
            pack = None
        key = pid or f"{title.lower()}|{(pack or '').lower()}"
        if key in seen:
            continue
        seen.add(key)

        price = money(_first(d, PRICE_KEYS))
        mrp = money(_first(d, MRP_KEYS))
        price = round(price / div, 2) if price else None
        mrp = round(mrp / div, 2) if mrp else None
        if price is None:
            price = mrp
        if mrp is not None and price is not None and mrp < price:
            price, mrp = mrp, price

        url = _first_str(d, URL_KEYS)
        if url and url.startswith("/"):
            url = base_url.rstrip("/") + url
        rating = money(_first(d, RATING_KEYS, nested=False))
        rc = money(_first(d, RATING_COUNT_KEYS, nested=False))
        items.append(
            RawItem(
                platform=platform,
                keyword=keyword,
                location=location,
                rank=len(items) + 1,
                title=title,
                platform_product_id=pid,
                brand=_first_str(d, BRAND_KEYS),
                pack_text=pack,
                price=price,
                mrp=mrp,
                in_stock=_stock(d),
                sponsored=_sponsored(d),
                rating=rating if rating is not None and 0 < rating <= 5 else None,
                rating_count=int(rc) if rc else None,
                url=url if url and url.startswith("http") else None,
                image_url=_first_str(d, IMAGE_KEYS),
                extra={"source": src[:300], "price_divisor": div},
            )
        )
        if len(items) >= limit:
            break
    return items


# ---------------------------------------------------------------- card text

_ETA = re.compile(r"\b\d{1,3}\s*(mins?|minutes|hrs?)\b", re.I)
_RATING = re.compile(r"\b([1-5](?:\.\d)?)\s*(?:★|out of 5|stars?)", re.I)
_RATING_COUNT = re.compile(r"\(?\s*([\d,.]+\s*[kK]?)\s*\)?\s*(?:ratings?|reviews?)", re.I)
_SKIP_LINE = re.compile(r"^(add|notify( me)?|ad|sponsored|out of stock|sold out|\d+% off|off|save .*)$", re.I)


def _count(text: str) -> int | None:
    t = text.replace(",", "").strip().lower()
    try:
        return int(float(t[:-1]) * 1000) if t.endswith("k") else int(float(t))
    except ValueError:
        return None


def parse_card_text(text: str) -> dict:
    """Parse the visible text of one product card."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    low = text.lower()
    prices = prices_in_text(text)
    price = mrp = None
    if prices:
        price = prices[0]
        if len(prices) > 1 and max(prices[1:3]) > price:
            mrp = max(prices[1:3])
    pack = next((ln for ln in lines if _PACK_RE.search(ln) and "₹" not in ln and len(ln) <= 40), None)
    title_lines = [
        ln for ln in lines
        if "₹" not in ln and not _SKIP_LINE.match(ln) and not _ETA.fullmatch(ln) and ln != pack
        and not re.fullmatch(r"[\d.,%★()\s]+", ln)
    ]
    title = max(title_lines, key=len) if title_lines else ""
    rating = _RATING.search(text)
    rc = _RATING_COUNT.search(text)
    eta = _ETA.search(text)
    return {
        "title": title,
        "pack_text": pack,
        "price": price,
        "mrp": mrp,
        "in_stock": not any(s in low for s in ("out of stock", "sold out", "notify me", "currently unavailable")),
        "sponsored": any(ln.lower() in ("ad", "sponsored") for ln in lines),
        "rating": float(rating.group(1)) if rating else None,
        "rating_count": _count(rc.group(1)) if rc else None,
        "eta_text": eta.group(0) if eta else None,
    }


def products_from_cards(cards: list[dict], platform: str, keyword: str, location: str, limit: int = 60) -> list[RawItem]:
    """cards: [{"text": ..., "href": ..., "img": ...}] in page order."""
    items: list[RawItem] = []
    seen: set[str] = set()
    for c in cards:
        p = parse_card_text(c.get("text", ""))
        if not p["title"] or p["price"] is None:
            continue
        key = (c.get("href") or "") + "|" + p["title"].lower() + "|" + (p["pack_text"] or "")
        if key in seen:
            continue
        seen.add(key)
        items.append(
            RawItem(
                platform=platform,
                keyword=keyword,
                location=location,
                rank=len(items) + 1,
                title=p["title"],
                platform_product_id=c.get("id"),
                pack_text=p["pack_text"],
                price=p["price"],
                mrp=p["mrp"],
                in_stock=p["in_stock"],
                sponsored=p["sponsored"],
                rating=p["rating"],
                rating_count=p["rating_count"],
                url=c.get("href"),
                image_url=c.get("img"),
                eta_text=p["eta_text"],
                extra={"method": "dom"},
            )
        )
        if len(items) >= limit:
            break
    return items


# JavaScript run in the page: returns the smallest elements that look like product cards.
CARD_JS = r"""
() => {
  const out = []; const seen = new Set();
  const qualifies = (el) => {
    const t = (el.innerText || '').trim();
    return t.length >= 12 && t.length <= 500 && t.includes('₹') && el.querySelector('img');
  };
  document.querySelectorAll('a, div, li, article').forEach(el => {
    if (!qualifies(el)) return;
    for (const c of el.children) { if (qualifies(c)) return; }   // keep the smallest container
    const t = el.innerText.trim();
    if (seen.has(t)) return; seen.add(t);
    const a = el.closest('a') || el.querySelector('a');
    const img = el.querySelector('img');
    out.push({ text: t, href: a ? a.href : null, img: img ? (img.currentSrc || img.src) : null });
  });
  return out;
}
"""
