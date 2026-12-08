"""Optional Celery adapter for distributed deployments (not required for local SQLite + APScheduler mode)."""
from __future__ import annotations

import os
from celery import Celery
from celery.schedules import crontab

from app.services.automation import run_database_backup_job, run_full_sync_cycle, run_historical_and_model_cycle

celery_app = Celery(
    "indipulse_ipo",
    broker=os.environ.get("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0"),
    backend=os.environ.get("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/1"),
)
celery_app.conf.timezone = "Asia/Kolkata"
celery_app.conf.beat_schedule = {
    "discover-ipos-every-20m": {
        "task": "app.tasks.celery_app.task_discover_and_analyze",
        "schedule": crontab(minute="*/20"),
    },
    "refresh-historical-daily": {
        "task": "app.tasks.celery_app.task_sync_historical_and_retrain",
        "schedule": crontab(hour=18, minute=30),
    },
}


@celery_app.task(name="app.tasks.celery_app.task_discover_and_analyze")
def task_discover_and_analyze() -> dict:
    return run_full_sync_cycle(download_docs=True, analyze_limit=15)


@celery_app.task(name="app.tasks.celery_app.task_sync_historical_and_retrain")
def task_sync_historical_and_retrain() -> dict:
    res = run_historical_and_model_cycle(limit=80)
    run_database_backup_job()
    return res
