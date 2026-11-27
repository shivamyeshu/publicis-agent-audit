"""Run every client's jobs at the times in its config (India time).

    daily   search collection at each `schedule` time
    weekly  product detail pages + Open Food Facts at `details_schedule`
"""

from __future__ import annotations

import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from .config import list_clients, load_client
from .details import run_details, run_enrich
from .pipeline import run_client

log = logging.getLogger("pricewatch")


def _collect(client_id: str):
    cfg = load_client(client_id)  # re-read config each run, so edits apply without restart
    summary = run_client(cfg)
    ok = sum(1 for r in summary if r["status"] == "ok")
    log.info("[%s] collection finished: %d/%d jobs ok", client_id, ok, len(summary))


def _weekly(client_id: str):
    cfg = load_client(client_id)
    log.info("[%s] details: %s", client_id, run_details(cfg))
    log.info("[%s] open food facts: %s", client_id, run_enrich(cfg))


def start(client_ids: list[str] | None = None):
    sched = BlockingScheduler(timezone="Asia/Kolkata")
    clients = [load_client(c) for c in client_ids] if client_ids else list_clients()
    for cfg in clients:
        for t in cfg.schedule:
            hour, minute = (int(x) for x in t.split(":"))
            sched.add_job(_collect, CronTrigger(hour=hour, minute=minute, timezone="Asia/Kolkata"),
                          args=[cfg.client_id], id=f"{cfg.client_id}-{t}",
                          max_instances=1, coalesce=True, misfire_grace_time=3600)
            log.info("scheduled %s collection at %s IST", cfg.client_id, t)
        ds = cfg.details_schedule
        if ds:
            hour, minute = (int(x) for x in str(ds.get("time", "07:00")).split(":"))
            sched.add_job(_weekly, CronTrigger(day_of_week=ds.get("day", "sun"), hour=hour, minute=minute,
                                               timezone="Asia/Kolkata"),
                          args=[cfg.client_id], id=f"{cfg.client_id}-weekly",
                          max_instances=1, coalesce=True, misfire_grace_time=6 * 3600)
            log.info("scheduled %s weekly details on %s at %s IST", cfg.client_id, ds.get("day", "sun"), ds.get("time"))
    sched.start()
