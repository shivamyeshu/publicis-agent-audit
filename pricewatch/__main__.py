"""Command line.

    python -m pricewatch init-db
    python -m pricewatch run --client cadbury
    python -m pricewatch run --client cadbury --platform blinkit --location delhi --keyword "dairy milk" --show
    python -m pricewatch search "dairy milk fruit and nut" --client cadbury     (any product, grouped exact/variant/competitor)
    python -m pricewatch details --client cadbury     (product pages: net quantity, ingredients, reviews)
    python -m pricewatch enrich --client cadbury      (Open Food Facts: ingredients, nutrition, barcode)
    python -m pricewatch quality --client cadbury     (suspicious numbers)
    python -m pricewatch schedule
    python -m pricewatch review --client cadbury
    python -m pricewatch export --client cadbury --out cadbury.csv
    python -m pricewatch reparse --client cadbury --platform amazon     (re-run parsers on saved raw pages)
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys

from sqlalchemy import select

from .config import db_url, load_client
from .db import Listing, Observation, Product, init_db


def _setup_logging():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def cmd_init_db(_):
    init_db(db_url())
    print(f"Database ready: {db_url()}")


def cmd_run(args):
    from .pipeline import run_client

    cfg = load_client(args.client)
    if args.visible:
        cfg.scrape.headless = False
    summary = run_client(
        cfg,
        platforms=[args.platform] if args.platform else None,
        locations=[args.location] if args.location else None,
        keywords=[args.keyword] if args.keyword else None,
    )
    print(f"\n{'platform':<10}{'location':<12}{'keyword':<20}{'status':<9}items")
    for r in summary:
        print(f"{r['platform']:<10}{r['location']:<12}{r['keyword'][:19]:<20}{r['status']:<9}{r['items']}")
        if r["error"]:
            print(f"    error: {r['error'].splitlines()[0]}")
    if args.show:
        _show_latest(cfg.client_id, 25)


def _show_latest(client_id: str, n: int):
    _, Session = init_db(db_url())
    with Session() as s:
        rows = s.execute(
            select(Observation, Listing)
            .join(Listing, Listing.id == Observation.listing_id)
            .where(Observation.client_id == client_id)
            .order_by(Observation.id.desc())
            .limit(n)
        ).all()
    print(f"\n{'platform':<10}{'loc':<10}{'#':>3}  {'price':>7} {'mrp':>7} {'/100':>7} {'stock':<6}{'label':<11} title")
    for o, l in reversed(rows):
        print(f"{o.platform:<10}{o.location:<10}{o.rank or 0:>3}  {o.price or 0:>7.1f} {o.mrp or 0:>7.1f} "
              f"{o.price_per_100 or 0:>7.1f} {str(o.in_stock):<6}{(o.relevance or ''):<11}"
              f"{'[AD] ' if o.sponsored else ''}{l.title[:60]}{'  !' + o.quality if o.quality else ''}")


ORDER = {"exact": 0, "variant": 1, "own": 2, "competitor": 3, "other": 4}


def cmd_search(args):
    """Ad-hoc search: collect `query` on every enabled platform now, then show results grouped."""
    from .pipeline import run_client

    cfg = load_client(args.client)
    if args.visible:
        cfg.scrape.headless = False
    summary = run_client(cfg, platforms=[args.platform] if args.platform else None,
                         locations=[args.location] if args.location else None, keywords=[args.query])
    run_ids_ok = sum(1 for r in summary if r["status"] == "ok")
    print(f"\n{run_ids_ok}/{len(summary)} platform/location searches returned products.\n")
    _, Session = init_db(db_url())
    with Session() as s:
        latest_run = s.execute(
            select(Observation, Listing, Product)
            .join(Listing, Listing.id == Observation.listing_id)
            .join(Product, Product.id == Observation.product_id)
            .where(Observation.client_id == cfg.client_id, Observation.keyword == args.query)
            .order_by(Observation.id.desc())
            .limit(500)
        ).all()
    seen, groups = set(), {}
    for o, l, p in latest_run:
        k = (p.id, o.platform, o.location)
        if k in seen:
            continue
        seen.add(k)
        groups.setdefault(o.relevance or "other", []).append((o, l, p))
    for label in sorted(groups, key=lambda g: ORDER.get(g, 9)):
        rows = sorted(groups[label], key=lambda r: (r[2].name, r[0].platform, r[0].location))
        print(f"== {label.upper()} ({len(rows)}) ==")
        for o, l, p in rows[: args.max]:
            size = f"{p.pack_qty:g}{p.pack_unit}" if p.pack_qty else "?"
            print(f"  {p.name[:55]:<56}{size:>8}  {o.platform:<10}{o.location:<10}"
                  f"₹{o.price or 0:>8.1f}  MRP ₹{o.mrp or 0:>8.1f}  {'in stock' if o.in_stock else 'OUT':<9}")
        print()


def cmd_details(args):
    from .details import run_details

    cfg = load_client(args.client)
    if args.visible:
        cfg.scrape.headless = False
    print(run_details(cfg, limit=args.limit))


def cmd_enrich(args):
    from .details import run_enrich

    print(run_enrich(load_client(args.client), limit=args.limit))


def cmd_quality(args):
    _, Session = init_db(db_url())
    with Session() as s:
        rows = s.execute(
            select(Observation, Listing)
            .join(Listing, Listing.id == Observation.listing_id)
            .where(Observation.client_id == args.client, Observation.quality.is_not(None))
            .order_by(Observation.id.desc())
            .limit(args.max)
        ).all()
        total = s.query(Observation).filter(Observation.client_id == args.client).count()
    print(f"{len(rows)} flagged (latest {args.max} shown) out of {total} observations\n")
    for o, l in rows:
        print(f"{o.platform:<10}{o.location:<10}₹{o.price or 0:>8.1f} MRP ₹{o.mrp or 0:>8.1f}  {o.quality:<28} {l.title[:60]}")


def cmd_schedule(args):
    from .scheduler import start

    start([args.client] if args.client else None)


def cmd_review(args):
    _, Session = init_db(db_url())
    with Session() as s:
        rows = s.execute(
            select(Listing, Product)
            .join(Product, Product.id == Listing.product_id)
            .where(Listing.client_id == args.client, Listing.needs_review.is_(True))
        ).all()
    if not rows:
        print("No matches need review.")
    for l, p in rows:
        print(f"[listing {l.id}] {l.platform}: {l.title!r}\n    matched to product {p.id}: {p.name!r} (score {l.match_score:.0f})")


def cmd_export(args):
    _, Session = init_db(db_url())
    with Session() as s:
        rows = s.execute(
            select(Observation, Listing, Product)
            .join(Listing, Listing.id == Observation.listing_id)
            .join(Product, Product.id == Observation.product_id)
            .where(Observation.client_id == args.client)
            .order_by(Observation.observed_at)
        ).all()
    cols = ["observed_at", "platform", "location", "keyword", "rank", "brand", "product", "pack_qty", "pack_unit",
            "listing_title", "price", "mrp", "discount_pct", "price_per_100", "in_stock", "sponsored",
            "rating", "rating_count", "eta", "is_own", "tracked", "relevance", "quality", "url"]
    out = open(args.out, "w", newline="", encoding="utf-8") if args.out else sys.stdout
    w = csv.writer(out)
    w.writerow(cols)
    for o, l, p in rows:
        w.writerow([o.observed_at.isoformat(), o.platform, o.location, o.keyword, o.rank, p.brand, p.name,
                    p.pack_qty, p.pack_unit, l.title, o.price, o.mrp, o.discount_pct, o.price_per_100,
                    o.in_stock, o.sponsored, o.rating, o.rating_count, o.eta_text, p.is_own,
                    p.tracked_name, o.relevance, o.quality, l.url])
    if args.out:
        out.close()
        print(f"Wrote {len(rows)} rows to {args.out}")


def cmd_reparse(args):
    """Re-run the HTML parsers on saved raw pages (Amazon/Flipkart) and print counts."""
    import gzip
    import json

    from .config import DATA_DIR
    from .adapters.amazon import parse_amazon_search
    from .adapters.flipkart import parse_flipkart_search

    parsers = {"amazon": parse_amazon_search, "flipkart": parse_flipkart_search}
    folder = DATA_DIR / "raw" / args.client / args.platform
    for path in sorted(folder.rglob("*.json.gz")):
        payload = json.load(gzip.open(path, "rt", encoding="utf-8"))
        if args.platform in parsers and payload.get("html"):
            items = parsers[args.platform](payload["html"], keyword="(reparse)")
            print(f"{path.name}: {len(items)} items")


def main(argv=None):
    _setup_logging()
    p = argparse.ArgumentParser(prog="pricewatch", description="Layer 1: price & availability collection")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-db").set_defaults(func=cmd_init_db)

    r = sub.add_parser("run", help="collect now")
    r.add_argument("--client", required=True)
    r.add_argument("--platform")
    r.add_argument("--location")
    r.add_argument("--keyword")
    r.add_argument("--visible", action="store_true", help="show the browser window (useful for debugging)")
    r.add_argument("--show", action="store_true", help="print the latest rows after the run")
    r.set_defaults(func=cmd_run)

    se = sub.add_parser("search", help="search any product now and show exact / variant / competitor groups")
    se.add_argument("query")
    se.add_argument("--client", required=True)
    se.add_argument("--platform")
    se.add_argument("--location")
    se.add_argument("--max", type=int, default=15)
    se.add_argument("--visible", action="store_true")
    se.set_defaults(func=cmd_search)

    de = sub.add_parser("details", help="product pages: net quantity, ingredients, review text (weekly)")
    de.add_argument("--client", required=True)
    de.add_argument("--limit", type=int)
    de.add_argument("--visible", action="store_true")
    de.set_defaults(func=cmd_details)

    en = sub.add_parser("enrich", help="Open Food Facts: ingredients, nutrition, barcode (grocery)")
    en.add_argument("--client", required=True)
    en.add_argument("--limit", type=int, default=100)
    en.set_defaults(func=cmd_enrich)

    qu = sub.add_parser("quality", help="list observations with data-quality flags")
    qu.add_argument("--client", required=True)
    qu.add_argument("--max", type=int, default=50)
    qu.set_defaults(func=cmd_quality)

    sc = sub.add_parser("schedule", help="run on the schedule in each client config")
    sc.add_argument("--client")
    sc.set_defaults(func=cmd_schedule)

    rv = sub.add_parser("review", help="list product matches that need a human check")
    rv.add_argument("--client", required=True)
    rv.set_defaults(func=cmd_review)

    ex = sub.add_parser("export", help="export observations to CSV")
    ex.add_argument("--client", required=True)
    ex.add_argument("--out")
    ex.set_defaults(func=cmd_export)

    rp = sub.add_parser("reparse", help="re-run parsers on saved raw pages")
    rp.add_argument("--client", required=True)
    rp.add_argument("--platform", required=True)
    rp.set_defaults(func=cmd_reparse)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
