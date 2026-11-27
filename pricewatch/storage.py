"""Save scraped items: normalise -> match to a canonical product -> write observations."""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import DATA_DIR, ClientConfig
from .db import Client, Listing, Observation, Product, ScrapeRun, utcnow
from .classify import label_relevance, match_tracked
from .matching import Candidate, best_match
from .models import RawItem, SearchResult
from .normalize import Pack, detect_brand, discount_pct, norm_title, parse_pack, price_per_100
from .profiles import get_profile
from .quality import check


def ensure_client(session: Session, cfg: ClientConfig) -> Client:
    client = session.get(Client, cfg.client_id)
    if client is None:
        client = Client(id=cfg.client_id, name=cfg.display_name, category=cfg.category)
        session.add(client)
        session.flush()
    return client


def save_raw(result: SearchResult, cfg: ClientConfig, platform: str, location: str, keyword: str) -> str:
    """Keep the original page / JSON so we can re-parse history if a parser had a bug."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_kw = "".join(c if c.isalnum() else "_" for c in keyword)[:40]
    folder = DATA_DIR / "raw" / cfg.client_id / platform / datetime.now(timezone.utc).strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{ts}_{location}_{safe_kw}.json.gz"
    payload = {"method": result.method, "html": result.raw_html, "json": result.raw_json}
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return str(path)


def _listing_key(item: RawItem, pack_qty, pack_unit) -> str:
    if item.platform_product_id:
        return str(item.platform_product_id)[:200]
    basis = f"{norm_title(item.title)}|{pack_qty}|{pack_unit}"
    return "h:" + hashlib.sha1(basis.encode()).hexdigest()[:20]


def _candidates(session: Session, client_id: str, brand: str | None) -> list[Candidate]:
    rows = session.scalars(select(Product).where(Product.client_id == client_id, Product.brand == brand)).all()
    return [Candidate(p.id, p.brand, p.norm_name, p.pack_qty, p.pack_unit, (p.attributes or {}).get("variant", {}))
            for p in rows]


def _history(session: Session, product_id: int, n: int = 30) -> tuple[list[float], list[float]]:
    rows = session.execute(
        select(Observation.price_per_100, Observation.price)
        .where(Observation.product_id == product_id)
        .order_by(Observation.id.desc())
        .limit(n)
    ).all()
    return [r[0] for r in rows if r[0]], [r[1] for r in rows if r[1]]


def persist_items(session: Session, cfg: ClientConfig, run: ScrapeRun, items: list[RawItem]) -> int:
    profile = get_profile(cfg.profile)
    now = utcnow()
    saved = 0
    for item in items:
        if not item.title:
            continue
        pack = parse_pack(item.title, item.pack_text)
        if profile.variant_parser:          # electronics: "8GB" etc. are variants, not pack sizes
            pack = Pack(1, 1, "pc", 1.0)
        variant = profile.variant_parser(item.title) if profile.variant_parser else {}
        brand, sub_brand = detect_brand(item.title, cfg.brands, item.brand)
        # Drop the parent brand word from the matching name: "cadbury dairy milk" == "dairy milk"
        nname = norm_title(item.title, set(brand.split()) if brand else None)
        key = _listing_key(item, pack.total, pack.unit)

        listing = session.scalar(
            select(Listing).where(
                Listing.client_id == cfg.client_id, Listing.platform == item.platform, Listing.listing_key == key
            )
        )
        if listing is None:
            match = best_match(brand, nname, pack.total, pack.unit, _candidates(session, cfg.client_id, brand),
                               variant=variant, identity_keys=profile.identity_keys)
            if match.product_id is None:
                attrs: dict = {}
                if sub_brand:
                    attrs["sub_brand"] = sub_brand
                if variant:
                    attrs["variant"] = variant
                product = Product(
                    client_id=cfg.client_id,
                    brand=brand,
                    name=item.title,
                    norm_name=nname,
                    pack_qty=pack.total,
                    pack_unit=pack.unit,
                    unit_count=pack.unit_count,
                    is_own=bool(brand and brand in cfg.own_brands),
                    tracked_name=match_tracked(item.title, brand, cfg),
                    attributes=attrs,
                )
                session.add(product)
                session.flush()
                product_id, score, review = product.id, 100.0, False
            else:
                product_id, score, review = match.product_id, match.score, match.needs_review
            listing = Listing(
                client_id=cfg.client_id,
                platform=item.platform,
                listing_key=key,
                platform_product_id=item.platform_product_id,
                title=item.title,
                brand=brand,
                pack_text=item.pack_text,
                url=item.url,
                image_url=item.image_url,
                product_id=product_id,
                match_score=score,
                needs_review=review,
                first_seen=now,
            )
            session.add(listing)
            session.flush()
        listing.last_seen = now
        if item.url:
            listing.url = item.url

        product = session.get(Product, listing.product_id)
        if not pack.total and product is not None and product.pack_qty:
            # pack size learnt earlier (e.g. from the product page's "Net Quantity")
            pack = Pack(product.unit_count or 1, None, product.pack_unit, product.pack_qty)
        per_100 = price_per_100(item.price, pack)
        hist_100, hist_price = _history(session, listing.product_id)
        flags = check(item.price, item.mrp, pack.total, per_100, profile.needs_pack, hist_100, hist_price)

        session.add(
            Observation(
                client_id=cfg.client_id,
                run_id=run.id,
                listing_id=listing.id,
                product_id=listing.product_id,
                platform=item.platform,
                location=item.location,
                keyword=item.keyword,
                observed_at=now,
                rank=item.rank,
                price=item.price,
                mrp=item.mrp,
                discount_pct=discount_pct(item.price, item.mrp),
                price_per_100=per_100,
                in_stock=item.in_stock,
                sponsored=item.sponsored,
                rating=item.rating,
                rating_count=item.rating_count,
                eta_text=item.eta_text,
                relevance=label_relevance(item.keyword, item.title, brand, cfg),
                quality=",".join(flags) or None,
                extra=item.extra or {},
            )
        )
        saved += 1
    return saved
