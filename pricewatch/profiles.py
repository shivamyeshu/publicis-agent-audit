"""Category profiles: what changes between grocery (Cadbury) and electronics (Apple).

    grocery      pack size in g / ml -> price per 100 g; prices may arrive in paise
    electronics  price per piece; variants (chip, RAM, storage, colour) decide identity
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

_COLOURS = [
    "space grey", "space gray", "midnight", "starlight", "silver", "gold", "rose gold", "sky blue",
    "black", "white", "blue", "green", "pink", "purple", "red", "yellow", "teal", "ultramarine",
    "desert titanium", "natural titanium", "white titanium", "black titanium", "graphite",
]
_CHIP = re.compile(r"\b(m[1-9](?:\s*(?:pro|max|ultra))?|a1[0-9](?:\s*(?:pro|bionic))?|snapdragon\s*[\w+ ]{1,12}?|"
                   r"core\s*i[3579]|ryzen\s*[3579]|intel\s*core\s*ultra\s*[579])\b", re.I)
_GB = re.compile(r"(\d+(?:\.\d+)?)\s*(gb|tb)\b", re.I)
_RAM_CTX = re.compile(r"(\d+)\s*gb\s*(?:ram|unified memory|memory|lpddr\w*|ddr\w*)", re.I)
_SCREEN = re.compile(r"(\d{1,2}(?:\.\d)?)[\s-]*(?:inch|in\b|\"|”|cm)", re.I)


_MODEL = re.compile(
    r"\b(macbook\s+(?:air|pro)|ipad\s+(?:pro|air|mini)|ipad|iphone\s+\d{1,2}(?:\s*(?:pro\s+max|pro|plus|e|mini))?|"
    r"galaxy\s+[szaf]\d{1,2}(?:\s*(?:ultra|plus|fe|\+))?|pixel\s+\d{1,2}(?:\s*(?:pro\s+xl|pro|a))?)\b",
    re.I,
)


def parse_electronics(title: str) -> dict:
    """'Apple MacBook Air M2 (8GB RAM, 256GB SSD) 13.6-inch Midnight' -> model/chip/ram/storage/colour/screen."""
    t = title.lower()
    out: dict = {}
    if m := _MODEL.search(t):
        out["model"] = re.sub(r"\s+", " ", m.group(1)).strip()
    if m := _CHIP.search(t):
        out["chip"] = re.sub(r"\s+", " ", m.group(1)).strip()
    ram = _RAM_CTX.search(t)
    if ram:
        out["ram_gb"] = int(ram.group(1))
    sizes = []
    for m in _GB.finditer(t):
        gb = float(m.group(1)) * (1024 if m.group(2).lower() == "tb" else 1)
        if ram and m.start() == ram.start():
            continue
        sizes.append(gb)
    if sizes:
        storage = max(sizes)
        if not ram and len(sizes) >= 2:
            out["ram_gb"] = int(min(sizes))
        if storage >= 32:
            out["storage_gb"] = int(storage)
    if m := _SCREEN.search(t):
        out["screen"] = m.group(1)
    for c in sorted(_COLOURS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(c)}\b", t):
            out["colour"] = c.replace("gray", "grey")
            break
    return out


@dataclass
class Profile:
    name: str
    #: allow "auto" paise detection (₹40 arriving as 4000). Off for expensive goods.
    paise_auto: bool
    #: extract variant attributes from a title; matching requires them to agree
    variant_parser: Callable[[str], dict] | None
    #: which variant keys must match for two listings to be the same product
    identity_keys: tuple[str, ...] = ()
    #: pack size missing is a data-quality issue for this category
    needs_pack: bool = True


PROFILES: dict[str, Profile] = {
    "grocery": Profile("grocery", paise_auto=True, variant_parser=None, needs_pack=True),
    "electronics": Profile(
        "electronics", paise_auto=False, variant_parser=parse_electronics,
        identity_keys=("model", "chip", "ram_gb", "storage_gb"), needs_pack=False,
    ),
    "general": Profile("general", paise_auto=False, variant_parser=None, needs_pack=False),
}


def get_profile(name: str) -> Profile:
    return PROFILES.get(name, PROFILES["general"])
