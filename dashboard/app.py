"""Layer 1 check view.

    streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pricewatch.config import db_url  # noqa: E402
from pricewatch.db import init_db  # noqa: E402

st.set_page_config(page_title="PriceWatch - Layer 1", layout="wide")
engine, _ = init_db(db_url())


@st.cache_data(ttl=300)
def q(sql: str, **params) -> pd.DataFrame:
    with engine.connect() as c:
        return pd.read_sql(text(sql), c, params=params)


clients = q("select id, name from clients order by id")
if clients.empty:
    st.info("No data yet. Run:  python -m pricewatch run --client cadbury")
    st.stop()

client = st.sidebar.selectbox("Client", clients["id"], format_func=lambda c: clients.set_index("id").loc[c, "name"])
obs = q(
    """
    select o.observed_at, o.platform, o.location, o.keyword, o.rank, o.price, o.mrp, o.discount_pct,
           o.price_per_100, o.in_stock, o.sponsored, o.rating, o.rating_count, o.eta_text,
           o.relevance, o.quality,
           p.id as product_id, p.brand, p.name as product, p.pack_qty, p.pack_unit, p.is_own, p.tracked_name,
           l.title as listing_title, l.url
    from observations o
    join products p on p.id = o.product_id
    join listings l on l.id = o.listing_id
    where o.client_id = :c
    """,
    c=client,
)
if obs.empty:
    st.info("No observations yet for this client.")
    st.stop()
obs["observed_at"] = pd.to_datetime(obs["observed_at"], utc=True).dt.tz_convert("Asia/Kolkata")
size = obs["pack_qty"].map(lambda v: f"{v:g}" if pd.notna(v) else "?") + obs["pack_unit"].fillna("")
obs["product_label"] = obs["product"] + "  (" + size + ")"

platforms = st.sidebar.multiselect("Platforms", sorted(obs["platform"].unique()), default=sorted(obs["platform"].unique()))
locations = st.sidebar.multiselect("Locations", sorted(obs["location"].unique()), default=sorted(obs["location"].unique()))
tracked_only = st.sidebar.checkbox("Tracked products only", value=False)
obs = obs[obs["platform"].isin(platforms) & obs["location"].isin(locations)]
if tracked_only:
    obs = obs[obs["tracked_name"].notna()]

st.title("PriceWatch · Layer 1")
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Products", obs["product_id"].nunique())
c2.metric("Tracked", obs.loc[obs["tracked_name"].notna(), "product_id"].nunique())
c3.metric("Brands", obs["brand"].nunique())
c4.metric("Observations", len(obs))
c5.metric("Last update", obs["observed_at"].max().strftime("%d %b %H:%M") if len(obs) else "-")

tabs = st.tabs(["Search results", "Latest prices", "Price history", "Search share", "Product facts", "Data quality"])
ORDER = {"exact": 0, "variant": 1, "own": 2, "competitor": 3, "other": 4}

with tabs[0]:
    kw = st.selectbox("Search term", sorted(obs["keyword"].unique()), key="kw_results")
    r = obs[obs["keyword"] == kw].sort_values("observed_at").groupby(["product_id", "platform", "location"]).tail(1)
    for label in sorted(r["relevance"].fillna("other").unique(), key=lambda g: ORDER.get(g, 9)):
        part = r[r["relevance"].fillna("other") == label]
        st.subheader(f"{label.capitalize()} · {part['product_id'].nunique()} products")
        st.dataframe(part[["product_label", "brand", "platform", "location", "price", "mrp", "price_per_100",
                           "in_stock", "rank", "sponsored"]].sort_values(["product_label", "platform"]),
                     width="stretch", hide_index=True)

with tabs[1]:
    latest = obs.sort_values("observed_at").groupby(["product_id", "platform", "location"]).tail(1)
    view = latest[["tracked_name", "brand", "product_label", "platform", "location", "price", "mrp", "discount_pct",
                   "price_per_100", "in_stock", "rank", "sponsored", "rating", "rating_count", "eta_text", "quality"]]
    st.dataframe(view.sort_values(["tracked_name", "product_label", "platform", "location"], na_position="last"),
                 width="stretch", hide_index=True)

with tabs[2]:
    order = obs.sort_values(["tracked_name", "is_own", "product_label"], ascending=[True, False, True], na_position="last")
    pick = st.selectbox("Product", order["product_label"].unique())
    h = obs[obs["product_label"] == pick].copy()
    h["series"] = h["platform"] + " · " + h["location"]
    metric = st.radio("Show", ["price", "price_per_100", "discount_pct", "rank"], horizontal=True)
    st.line_chart(h.pivot_table(index="observed_at", columns="series", values=metric, aggfunc="min"))
    lo, hi, now = h["price"].min(), h["price"].max(), h.sort_values("observed_at")["price"].iloc[-1]
    st.caption(f"Now ₹{now:.0f} · lowest seen ₹{lo:.0f} · highest ₹{hi:.0f} · "
               f"stock-out rate {100 * (h['in_stock'] == False).mean():.0f}%")

with tabs[3]:
    kw2 = st.selectbox("Search term", sorted(obs["keyword"].unique()), key="kw_share")
    top = obs[(obs["keyword"] == kw2) & (obs["rank"] <= 10)]
    if top.empty:
        st.write("No data")
    else:
        share = (top.groupby(["platform", "location", "brand"]).size()
                 / top.groupby(["platform", "location"]).size()).mul(100).round(1).rename("share_of_top10_%")
        st.dataframe(share.reset_index().sort_values(["platform", "location", "share_of_top10_%"], ascending=[True, True, False]),
                     width="stretch", hide_index=True)
        st.caption("Share of the top-10 search slots by brand, across all runs in the selected period.")

with tabs[4]:
    prods = q("select id, name, brand, pack_qty, pack_unit, tracked_name, attributes from products where client_id = :c", c=client)
    import json as _json
    prods["attributes"] = prods["attributes"].map(lambda a: a if isinstance(a, dict) else _json.loads(a or "{}"))
    prods["ingredients"] = prods["attributes"].map(lambda a: a.get("ingredients"))
    prods["net_quantity"] = prods["attributes"].map(lambda a: a.get("net_quantity"))
    prods["sugar_g_100g"] = prods["attributes"].map(lambda a: (a.get("nutrition_per_100g") or {}).get("sugar_g"))
    prods["barcode"] = prods["attributes"].map(lambda a: a.get("barcode"))
    st.dataframe(prods[["tracked_name", "brand", "name", "pack_qty", "pack_unit", "net_quantity", "sugar_g_100g",
                        "barcode", "ingredients"]].sort_values(["tracked_name", "brand"], na_position="last"),
                 width="stretch", hide_index=True)
    rev = q("select r.rating, r.title, r.body, r.date_text, r.verified, p.name as product from reviews r "
            "join products p on p.id = r.product_id where r.client_id = :c order by r.id desc limit 300", c=client)
    st.subheader(f"Reviews collected: {len(rev)}")
    st.dataframe(rev, width="stretch", hide_index=True)

with tabs[5]:
    flagged = obs[obs["quality"].notna()]
    st.metric("Flagged observations", f"{len(flagged)} of {len(obs)}")
    st.dataframe(flagged[["observed_at", "platform", "location", "listing_title", "price", "mrp", "quality"]]
                 .sort_values("observed_at", ascending=False), width="stretch", hide_index=True)
    runs = q("select platform, location, keyword, started_at, status, items_found, error from scrape_runs "
             "where client_id = :c order by started_at desc limit 300", c=client)
    st.subheader("Scrape health")
    st.dataframe(runs.groupby(["platform", "status"]).size().unstack(fill_value=0), width="stretch")
    st.dataframe(runs, width="stretch", hide_index=True)
