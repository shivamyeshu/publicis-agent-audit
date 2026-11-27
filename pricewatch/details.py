"""Weekly enrichment: product detail pages + Open Food Facts.

    run_details  open the Amazon page of tracked products and the top-ranked competitors:
                 net quantity (exact grams), ingredients, brand, reviews (text only)
    run_enrich   look up grocery products on Open Food Facts: ingredients, nutrition, barcode
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import func, or_, select

from .adapters.amazon_detail import parse_amazon_detail
from .browser import browser_context, polite_sleep
from .config import ClientConfig, db_url
from .db import Listing, Observation, Product, Review, init_db, utcnow
from .models import Blocked
from .normalize import parse_pack
from . import openfoodfacts as off

log = logging.getLogger("pricewatch")


def pick_listings(session, cfg: ClientConfig, platform: str, limit: int) -> list[Listing]:
    """Tracked products first, then whatever ranked in the top 10 in the last 7 days."""
    since = utcnow() - timedelta(days=7)
    best_rank = (
        select(Observation.listing_id, func.min(Observation.rank).label("r"))
        .where(Observation.client_id == cfg.client_id, Observation.platform == platform,
               Observation.observed_at >= since)
        .group_by(Observation.listing_id)
        .subquery()
    )
    rows = session.execute(
        select(Listing, Product, best_rank.c.r)
        .join(Product, Product.id == Listing.product_id)
        .outerjoin(best_rank, best_rank.c.listing_id == Listing.id)
        .where(Listing.client_id == cfg.client_id, Listing.platform == platform, Listing.url.is_not(None))
        .where(or_(Product.tracked_name.is_not(None), best_rank.c.r <= 10))
    ).all()
    rows.sort(key=lambda r: (r[1].tracked_name is None, r[2] if r[2] is not None else 999))
    return [r[0] for r in rows[:limit]]


def apply_detail(session, cfg: ClientConfig, listing: Listing, detail: dict) -> int:
    product = session.get(Product, listing.product_id)
    attrs = dict(product.attributes or {})
    facts = detail.get("facts", {})
    for k in ("net_quantity", "ingredients", "manufacturer", "country_of_origin", "allergens",
              "diet_type", "model_number", "model_name"):
        if facts.get(k) and not attrs.get(k):
            attrs[k] = facts[k]
    if facts.get("ingredients"):
        attrs["source_ingredients"] = "amazon"
    # Exact grams from "Net Quantity" when the title had none (or disagreed)
    if facts.get("net_quantity"):
        pack = parse_pack(facts["net_quantity"])
        if pack.total and pack.unit in ("g", "ml"):
            if product.pack_qty and abs(product.pack_qty - pack.total) > product.pack_qty * 0.02:
                attrs["pack_conflict"] = f"title {product.pack_qty}{product.pack_unit} vs page {facts['net_quantity']}"
            elif not product.pack_qty:
                product.pack_qty, product.pack_unit, product.unit_count = pack.total, pack.unit, pack.unit_count
    attrs["details_fetched_at"] = utcnow().isoformat()
    product.attributes = attrs

    added = 0
    for r in detail.get("reviews", []):
        exists = session.scalar(select(Review.id).where(
            Review.client_id == cfg.client_id, Review.platform == listing.platform, Review.review_key == r["review_key"]))
        if exists:
            continue
        session.add(Review(client_id=cfg.client_id, platform=listing.platform, listing_id=listing.id,
                           product_id=listing.product_id, **r))
        added += 1
    return added


def run_details(cfg: ClientConfig, limit: int | None = None, database_url: str | None = None) -> dict:
    _, Session = init_db(database_url or db_url())
    limit = limit or int(cfg.details_schedule.get("limit", 40))
    done = reviews = blocked = errors = 0
    if "amazon" not in cfg.platforms:
        return {"pages": 0, "reviews": 0, "blocked": 0, "errors": 0}
    with Session() as s:
        listings = pick_listings(s, cfg, "amazon", limit)
    with browser_context(cfg.scrape.headless) as ctx:
        for listing in listings:
            page = ctx.new_page()
            try:
                page.goto(listing.url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)
                detail = parse_amazon_detail(page.content())
                with Session() as s:
                    reviews += apply_detail(s, cfg, s.get(Listing, listing.id), detail)
                    s.commit()
                done += 1
            except Blocked:
                blocked += 1
                log.warning("amazon blocked on product pages; stopping this run")
                break
            except Exception as e:
                errors += 1
                log.warning("detail page failed for listing %s: %s", listing.id, e)
            finally:
                page.close()
            polite_sleep(cfg.scrape.delay_seconds)
    summary = {"pages": done, "reviews": reviews, "blocked": blocked, "errors": errors}
    log.info("details %s: %s", cfg.client_id, summary)
    return summary


def run_enrich(cfg: ClientConfig, database_url: str | None = None, fetch=None, limit: int = 100) -> dict:
    """Open Food Facts lookups for grocery products without ingredients yet."""
    if cfg.profile != "grocery":
        return {"looked_up": 0, "found": 0}
    _, Session = init_db(database_url or db_url())
    fetch = fetch or off._http_get
    looked = found = 0
    with Session() as s:
        products = s.scalars(select(Product).where(Product.client_id == cfg.client_id)).all()
        todo = [p for p in products if not (p.attributes or {}).get("off_checked")]
        todo.sort(key=lambda p: (p.tracked_name is None, not p.is_own))
        for p in todo[:limit]:
            looked += 1
            attrs = dict(p.attributes or {})
            try:
                hit = off.best_product(p.brand, p.name, off.search(p.brand, p.name, fetch))
            except Exception as e:
                log.warning("open food facts lookup failed for %s: %s", p.name, e)
                continue
            attrs["off_checked"] = utcnow().isoformat()
            if hit:
                found += 1
                for k, v in off.to_attributes(hit).items():
                    if v and not attrs.get(k):
                        attrs[k] = v
            p.attributes = attrs
            polite_sleep((1, 2))
        s.commit()
    return {"looked_up": looked, "found": found}
