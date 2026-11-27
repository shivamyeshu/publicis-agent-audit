"""Data-quality checks on every observation. Flags are stored, never silently "fixed".

A Cadbury team will ask "how accurate is this?" - these flags are the answer:
every suspicious number is marked and listed by `python -m pricewatch quality`.
"""

from __future__ import annotations

import statistics


def check(
    price: float | None,
    mrp: float | None,
    pack_total: float | None,
    price_per_100: float | None,
    needs_pack: bool,
    history_per_100: list[float],
    history_price: list[float],
) -> list[str]:
    flags: list[str] = []
    if price is None:
        flags.append("no_price")
    elif price <= 0:
        flags.append("zero_price")
    if price is not None and mrp and price > mrp * 1.02:
        flags.append("price_above_mrp")
    if price is not None and mrp and mrp > 0 and (mrp - price) / mrp > 0.8:
        flags.append("discount_over_80pct")
    if needs_pack and not pack_total:
        flags.append("no_pack_size")

    # Compare with this product's own recent history (same product, any platform).
    ref = history_per_100 if price_per_100 is not None and len(history_per_100) >= 3 else None
    val = price_per_100
    if ref is None and price is not None and len(history_price) >= 3:
        ref, val = history_price, price
    if ref and val:
        med = statistics.median(ref)
        if med > 0 and (val / med > 2.5 or val / med < 0.4):
            flags.append("price_outlier")
    return flags
