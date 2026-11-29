"""The Streamlit dashboard renders every tab without errors (empty and with data)."""

from pathlib import Path

import pytest

from pricewatch.config import load_client
from pricewatch.db import ScrapeRun, init_db
from pricewatch.models import RawItem
from pricewatch.storage import ensure_client, persist_items

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")


def _run(url, monkeypatch):
    import streamlit as st

    st.cache_data.clear()   # the dashboard caches queries for 5 min; each test uses a fresh database
    monkeypatch.setenv("DATABASE_URL", url)
    return AppTest.from_file(APP, default_timeout=60).run()


def test_dashboard_empty(tmp_path, monkeypatch):
    at = _run(f"sqlite:///{tmp_path / 'e.db'}", monkeypatch)
    assert not at.exception
    assert any("No data yet" in i.value for i in at.info)


def test_dashboard_with_data(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    monkeypatch.setattr("pricewatch.storage.DATA_DIR", tmp_path)
    cfg = load_client("cadbury")
    _, S = init_db(url)
    with S() as s:
        ensure_client(s, cfg)
        for price in (40, 38, 4):
            run = ScrapeRun(client_id="cadbury", platform="blinkit", location="delhi", keyword="dairy milk", status="ok")
            s.add(run)
            s.flush()
            persist_items(s, cfg, run, [
                RawItem("blinkit", "dairy milk", "delhi", 1, "Cadbury Dairy Milk Chocolate Bar", platform_product_id="b1",
                        pack_text="50 g", price=price, mrp=45, in_stock=True),
                RawItem("blinkit", "dairy milk", "delhi", 2, "Amul Milk Chocolate", platform_product_id="b2",
                        pack_text="150 g", price=99, mrp=110, sponsored=True)])
        s.commit()
    at = _run(url, monkeypatch)
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Products"] == "2" and metrics["Tracked"] == "1"
    assert metrics["Flagged observations"].startswith("1 of")
