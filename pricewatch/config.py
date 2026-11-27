"""Load client configuration files (config/clients/*.yaml)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CLIENTS_DIR = Path(os.environ.get("PRICEWATCH_CLIENTS_DIR", ROOT / "config" / "clients"))
DATA_DIR = Path(os.environ.get("PRICEWATCH_DATA_DIR", ROOT / "data"))
DEFAULT_DB_URL = f"sqlite:///{(DATA_DIR / 'pricewatch.db').as_posix()}"


def db_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DB_URL)


@dataclass
class Location:
    name: str
    lat: float
    lon: float
    pincode: str | None = None


NATIONAL = Location(name="national", lat=0.0, lon=0.0, pincode=None)


@dataclass
class ScrapeSettings:
    headless: bool = True
    max_results_per_search: int = 40
    delay_seconds: tuple[float, float] = (4.0, 9.0)
    scrolls: int = 3


@dataclass
class TrackedProduct:
    name: str
    brand: str
    match: list[str]
    exclude: list[str] = field(default_factory=list)


@dataclass
class ClientConfig:
    client_id: str
    display_name: str
    category: str
    unit: str
    keywords: list[str]
    platforms: list[str]
    locations: list[Location]
    own_brands: list[str] = field(default_factory=list)
    brands: dict[str, list[str]] = field(default_factory=dict)  # brand -> aliases / sub-brands
    schedule: list[str] = field(default_factory=list)
    scrape: ScrapeSettings = field(default_factory=ScrapeSettings)
    platform_options: dict = field(default_factory=dict)
    profile: str = "grocery"
    category_words: list[str] = field(default_factory=list)
    tracked_products: list[TrackedProduct] = field(default_factory=list)
    details_schedule: dict = field(default_factory=dict)

    def options_for(self, platform: str) -> dict:
        return self.platform_options.get(platform, {}) or {}


def _parse(data: dict) -> ClientConfig:
    scrape = data.get("scrape", {}) or {}
    delay = scrape.get("delay_seconds", [4, 9])
    return ClientConfig(
        client_id=data["client_id"],
        display_name=data.get("display_name", data["client_id"]),
        category=data.get("category", "general"),
        unit=data.get("unit", "g"),
        keywords=list(data.get("keywords", [])),
        platforms=[p.lower() for p in data.get("platforms", [])],
        locations=[Location(**loc) for loc in data.get("locations", [])] or [NATIONAL],
        own_brands=[b.lower() for b in data.get("own_brands", [])],
        brands={
            str(b).lower(): sorted({str(a).lower() for a in (aliases or [])} | {str(b).lower()})
            for b, aliases in (data.get("brands") or {}).items()
        },
        schedule=list(data.get("schedule", [])),
        scrape=ScrapeSettings(
            headless=bool(scrape.get("headless", True)),
            max_results_per_search=int(scrape.get("max_results_per_search", 40)),
            delay_seconds=(float(delay[0]), float(delay[1])),
            scrolls=int(scrape.get("scrolls", 3)),
        ),
        platform_options=data.get("platform_options", {}) or {},
        profile=str(data.get("profile", "grocery")).lower(),
        category_words=[w.lower() for w in data.get("category_words", [])],
        tracked_products=[
            TrackedProduct(
                name=t["name"],
                brand=str(t["brand"]).lower(),
                match=[m.lower() for m in t.get("match", [])],
                exclude=[x.lower() for x in t.get("exclude", [])],
            )
            for t in data.get("tracked_products", []) or []
        ],
        details_schedule=data.get("details_schedule", {}) or {},
    )


def load_client(client: str | Path) -> ClientConfig:
    path = Path(client)
    if not path.suffix:
        path = CLIENTS_DIR / f"{client}.yaml"
    with open(path, encoding="utf-8") as f:
        return _parse(yaml.safe_load(f))


def list_clients() -> list[ClientConfig]:
    return [load_client(p) for p in sorted(CLIENTS_DIR.glob("*.yaml"))]
