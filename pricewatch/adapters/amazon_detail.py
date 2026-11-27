"""Amazon India product page: net quantity, ingredients, rating, and the review text shown on the page.

Indian packaging rules require online listings to show net quantity, so the
product page is the most reliable source of grams. Reviews: only text, rating,
date and votes are kept - never reviewer names or profiles.
"""

from __future__ import annotations

import hashlib
import re

from bs4 import BeautifulSoup

from ..models import Blocked
from ..normalize import money
from .amazon import CAPTCHA_MARKERS

_LABELS = {
    "net quantity": "net_quantity",
    "net weight": "net_quantity",
    "item weight": "item_weight",
    "ingredients": "ingredients",
    "ingredient type": "diet_type",
    "manufacturer": "manufacturer",
    "brand": "brand",
    "country of origin": "country_of_origin",
    "allergen information": "allergens",
    "speciality": "speciality",
    "specialty": "speciality",
    "model name": "model_name",
    "model number": "model_number",
    "item model number": "model_number",
}


def _clean(s: str) -> str:
    s = s.replace("‎", "").replace("‏", "")
    return re.sub(r"\s+", " ", s).strip(" :‎")


def _key(label: str) -> str | None:
    lab = _clean(label).lower().rstrip(":").strip()
    return _LABELS.get(lab)


def parse_amazon_detail(html: str) -> dict:
    low = html.lower()
    if any(m in low for m in CAPTCHA_MARKERS):
        raise Blocked("amazon captcha")
    soup = BeautifulSoup(html, "html.parser")
    facts: dict = {}

    # 1. "Product details" bullet list:  <span class="a-text-bold">Net Quantity :</span> <span>50.0 gram</span>
    for li in soup.select("#detailBullets_feature_div li, #detailBulletsWrapper_feature_div li"):
        bold = li.select_one(".a-text-bold")
        if not bold:
            continue
        k = _key(bold.get_text())
        if k:
            value = _clean(li.get_text(" ").replace(bold.get_text(" "), "", 1))
            facts.setdefault(k, value)

    # 2. Technical / additional details tables
    for tr in soup.select("table.prodDetTable tr, #productDetails_techSpec_section_1 tr, "
                          "#productDetails_detailBullets_sections1 tr, table.a-keyvalue tr, #productOverview_feature_div tr"):
        th = tr.select_one("th") or (tr.select("td")[0] if len(tr.select("td")) == 2 else None)
        td = tr.select("td")[-1] if tr.select("td") else None
        if th and td and th is not td:
            k = _key(th.get_text())
            if k:
                facts.setdefault(k, _clean(td.get_text(" ")))

    # 3. "Important information" block (ingredients often live here)
    for sec in soup.select("#important-information .a-section.content"):
        h = sec.select_one("h4")
        if h and _key(h.get_text()) == "ingredients":
            facts.setdefault("ingredients", _clean(sec.get_text(" ").replace(h.get_text(" "), "", 1)))

    title = soup.select_one("#productTitle")
    byline = soup.select_one("#bylineInfo")
    price = soup.select_one("#corePrice_feature_div .a-price .a-offscreen, #corePriceDisplay_desktop_feature_div .a-price .a-offscreen")
    mrp = soup.select_one("#corePriceDisplay_desktop_feature_div .a-text-price .a-offscreen, .basisPrice .a-offscreen")
    rating = soup.select_one("#acrPopover")
    count = soup.select_one("#acrCustomerReviewText")
    rating_val = None
    if rating and (m := re.search(r"([0-5](?:\.\d)?)", rating.get("title", "") or rating.get_text())):
        rating_val = float(m.group(1))
    count_val = None
    if count and (m := re.search(r"([\d,]+)", count.get_text())):
        count_val = int(m.group(1).replace(",", ""))

    if byline and "brand" not in facts:
        b = _clean(byline.get_text())
        b = re.sub(r"^(visit the|brand:)\s*", "", b, flags=re.I)
        facts["brand"] = re.sub(r"\s*store$", "", b, flags=re.I)

    return {
        "title": _clean(title.get_text()) if title else None,
        "price": money(price.get_text()) if price else None,
        "mrp": money(mrp.get_text()) if mrp else None,
        "rating": rating_val,
        "rating_count": count_val,
        "facts": facts,
        "reviews": parse_amazon_reviews(soup),
    }


def parse_amazon_reviews(soup: BeautifulSoup) -> list[dict]:
    out = []
    for r in soup.select('[data-hook="review"]'):
        rid = r.get("id")
        star = r.select_one('[data-hook="review-star-rating"], [data-hook="cmps-review-star-rating"]')
        stars = None
        if star and (m := re.search(r"([0-5](?:\.\d)?)", star.get_text())):
            stars = float(m.group(1))
        title_el = r.select_one('[data-hook="review-title"]')
        title = None
        if title_el:
            spans = [s.get_text(" ", strip=True) for s in title_el.select("span") if s.get_text(strip=True)]
            # the title link also contains the "4.0 out of 5 stars" text - keep the last span
            title = spans[-1] if spans else title_el.get_text(" ", strip=True)
        body = r.select_one('[data-hook="review-body"]')
        date = r.select_one('[data-hook="review-date"]')
        helpful = r.select_one('[data-hook="helpful-vote-statement"]')
        votes = None
        if helpful:
            t = helpful.get_text(" ", strip=True).lower()
            m = re.search(r"([\d,]+)\s+people", t)
            votes = int(m.group(1).replace(",", "")) if m else (1 if t.startswith("one person") else None)
        body_text = body.get_text(" ", strip=True) if body else ""
        out.append({
            "review_key": rid or "h" + hashlib.sha1(f"{title}|{body_text}".encode()).hexdigest()[:20],
            "rating": stars,
            "title": title,
            "body": body_text or None,
            "date_text": date.get_text(" ", strip=True) if date else None,
            "verified": bool(r.select_one('[data-hook="avp-badge"], [data-hook="avp-badge-linkless"]')),
            "helpful_votes": votes,
        })
    return out
