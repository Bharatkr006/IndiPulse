from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler

from app.core.logging import logger
from app.services.automation import (
    run_database_backup_job,
    run_full_sync_cycle,
    run_historical_and_model_cycle,
)

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> None:
    """Starts lightweight in-process APScheduler (zero Redis/Celery required)."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return
    _scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
    _scheduler.add_job(
        lambda: run_full_sync_cycle(download_docs=True, analyze_limit=15),
        "interval",
        minutes=20,
        id="discover_extract_analyze_20m",
        replace_existing=True,
    )
    _scheduler.add_job(
        lambda: run_historical_and_model_cycle(limit=65),
        "interval",
        hours=6,
        id="sync_historical_and_backtest_6h",
        replace_existing=True,
    )
    _scheduler.add_job(
        run_database_backup_job,
        "interval",
        hours=12,
        id="sqlite_backup_12h",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info("APScheduler active: discovery/analysis every 20m, historical/ML every 6h, DB backup every 12h.")


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def get_scheduler_status() -> dict:
    if _scheduler is None or not _scheduler.running:
        return {"running": False, "jobs": []}
    return {
        "running": True,
        "jobs": [
            {
                "id": j.id,
                "next_run_time": j.next_run_time.isoformat() if j.next_run_time else None,
            }
            for j in _scheduler.get_jobs()
        ],
    }
