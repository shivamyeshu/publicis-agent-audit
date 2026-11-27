"""Run collection jobs: for each platform x location x keyword -> scrape -> store."""

from __future__ import annotations

import logging
import traceback

from .adapters import get_adapter
from .browser import browser_context, polite_sleep
from .config import NATIONAL, ClientConfig, db_url
from .db import ScrapeRun, init_db, utcnow
from .models import Blocked
from .storage import ensure_client, persist_items, save_raw

log = logging.getLogger("pricewatch")


def run_client(
    cfg: ClientConfig,
    platforms: list[str] | None = None,
    locations: list[str] | None = None,
    keywords: list[str] | None = None,
    database_url: str | None = None,
    retries: int = 1,
) -> list[dict]:
    _, Session = init_db(database_url or db_url())
    with Session() as s:
        ensure_client(s, cfg)
        s.commit()

    summary: list[dict] = []
    for platform in platforms or cfg.platforms:
        adapter = get_adapter(platform, cfg)
        locs = cfg.locations if adapter.needs_location else [NATIONAL]
        if locations:
            locs = [l for l in locs if l.name in locations] or (locs if not adapter.needs_location else [])
        for loc in locs:
            with browser_context(cfg.scrape.headless, loc if adapter.needs_location else None) as ctx:
                for kw in keywords or cfg.keywords:
                    summary.append(_run_one(Session, cfg, adapter, ctx, kw, loc, retries))
                    polite_sleep(cfg.scrape.delay_seconds)
    return summary


def _run_one(Session, cfg, adapter, ctx, keyword, loc, retries) -> dict:
    with Session() as s:
        run = ScrapeRun(client_id=cfg.client_id, platform=adapter.name, location=loc.name, keyword=keyword)
        s.add(run)
        s.commit()

        attempt = 0
        while True:
            try:
                result = adapter.search(ctx, keyword, loc)
                run.raw_path = save_raw(result, cfg, adapter.name, loc.name, keyword)
                run.items_found = persist_items(s, cfg, run, result.items)
                run.status = "ok" if run.items_found else "empty"
                break
            except Blocked as e:
                run.status, run.error = "blocked", str(e)
                break
            except Exception as e:  # network errors, timeouts, layout changes
                if attempt < retries:
                    attempt += 1
                    log.warning("retrying %s/%s/%s after error: %s", adapter.name, loc.name, keyword, e)
                    polite_sleep((8, 15))
                    continue
                run.status, run.error = "error", f"{e}\n{traceback.format_exc()[-1500:]}"
                break
        run.finished_at = utcnow()
        s.commit()
        log.info("%-8s %-10s %-18s -> %s (%d items)", adapter.name, loc.name, keyword, run.status, run.items_found)
        return {"platform": adapter.name, "location": loc.name, "keyword": keyword,
                "status": run.status, "items": run.items_found, "error": (run.error or "")[:200]}
