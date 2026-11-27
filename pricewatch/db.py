"""Database models. Works with SQLite (default, zero setup) or PostgreSQL.

Every table carries client_id, so one database serves many clients (multi-tenant).

    clients        one row per client (cadbury, apple, ...)
    products       canonical products: "Cadbury Dairy Milk 50 g" (one row across all platforms)
    listings       a product as it appears on one platform (Blinkit item id, Amazon ASIN, ...)
    observations   time series: price / MRP / stock / rank each time we fetch
    scrape_runs    one row per fetch job, for monitoring success and failures
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    brand: Mapped[str | None] = mapped_column(String(120), index=True)
    name: Mapped[str] = mapped_column(String(400))
    norm_name: Mapped[str] = mapped_column(String(400))
    pack_qty: Mapped[float | None] = mapped_column(Float)      # total grams / ml / pieces
    pack_unit: Mapped[str | None] = mapped_column(String(10))  # g | ml | pc
    unit_count: Mapped[int | None] = mapped_column(Integer)    # 4 in "4 x 50 g"
    is_own: Mapped[bool] = mapped_column(Boolean, default=False)
    tracked_name: Mapped[str | None] = mapped_column(String(200), index=True)  # e.g. "Dairy Milk"
    # category-specific fields: variant (chip/RAM/...), sub_brand, net_quantity_text,
    # ingredients, nutrition_per_100g, barcode, off_url, ...
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Listing(Base):
    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("client_id", "platform", "listing_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    platform: Mapped[str] = mapped_column(String(40), index=True)
    listing_key: Mapped[str] = mapped_column(String(200))   # platform id, or hash of title+pack
    platform_product_id: Mapped[str | None] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(500))
    brand: Mapped[str | None] = mapped_column(String(120))
    pack_text: Mapped[str | None] = mapped_column(String(120))
    url: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(Text)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), index=True)
    match_score: Mapped[float | None] = mapped_column(Float)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ScrapeRun(Base):
    __tablename__ = "scrape_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    platform: Mapped[str] = mapped_column(String(40))
    location: Mapped[str] = mapped_column(String(80))
    keyword: Mapped[str] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="running")  # ok | empty | blocked | error
    items_found: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    raw_path: Mapped[str | None] = mapped_column(Text)


class Observation(Base):
    __tablename__ = "observations"
    __table_args__ = (
        Index("ix_obs_product_time", "client_id", "product_id", "observed_at"),
        Index("ix_obs_listing_time", "listing_id", "observed_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"))
    run_id: Mapped[int] = mapped_column(ForeignKey("scrape_runs.id"))
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    platform: Mapped[str] = mapped_column(String(40))
    location: Mapped[str] = mapped_column(String(80))
    keyword: Mapped[str] = mapped_column(String(200))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rank: Mapped[int | None] = mapped_column(Integer)
    price: Mapped[float | None] = mapped_column(Float)
    mrp: Mapped[float | None] = mapped_column(Float)
    discount_pct: Mapped[float | None] = mapped_column(Float)
    price_per_100: Mapped[float | None] = mapped_column(Float)  # per 100 g / 100 ml; per piece for pc
    in_stock: Mapped[bool | None] = mapped_column(Boolean)
    sponsored: Mapped[bool] = mapped_column(Boolean, default=False)
    rating: Mapped[float | None] = mapped_column(Float)
    rating_count: Mapped[int | None] = mapped_column(Integer)
    eta_text: Mapped[str | None] = mapped_column(String(60))
    relevance: Mapped[str | None] = mapped_column(String(20))  # exact | variant | own | competitor | other
    quality: Mapped[str | None] = mapped_column(String(200))   # comma-separated data-quality flags
    extra: Mapped[dict] = mapped_column(JSON, default=dict)


class Review(Base):
    """Review text from product pages. No reviewer names or profiles are stored (DPDP)."""

    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("client_id", "platform", "review_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    platform: Mapped[str] = mapped_column(String(40))
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), index=True)
    review_key: Mapped[str] = mapped_column(String(120))
    rating: Mapped[float | None] = mapped_column(Float)
    title: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    date_text: Mapped[str | None] = mapped_column(String(120))
    verified: Mapped[bool | None] = mapped_column(Boolean)
    helpful_votes: Mapped[int | None] = mapped_column(Integer)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def make_engine(url: str):
    if url.startswith("sqlite:///"):
        from pathlib import Path

        Path(url.replace("sqlite:///", "")).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, future=True)


def init_db(url: str):
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False, future=True)
