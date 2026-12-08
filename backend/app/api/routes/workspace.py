from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.routes.ipos import _serialize_ipo_summary
from app.core.config import BASE_DIR, get_settings
from app.core.database import get_db
from app.core.security import get_workspace_user
from app.models import (
    AlertPreference,
    DataSourceLog,
    IPO,
    Notification,
    User,
    WatchlistItem,
)
from app.schemas import AlertPreferenceUpdate, ScoringWeightsUpdate, WatchlistCreate
from app.services.analytics.pipeline_runner import AnalysisPipelineRunner
from app.services.analytics.reconciliation import utc_iso
from app.services.analytics.scoring import DEFAULT_WEIGHTS, HORIZON_PROFILES
from app.services.automation import (
    get_sync_status,
    run_historical_and_model_cycle,
    trigger_sync_async,
)
from app.services.db_backup import create_database_backup, list_database_backups
from app.services.discovery.discovery_service import DiscoveryService
from app.tasks.scheduler import get_scheduler_status

router = APIRouter(tags=["Workspace & Pipeline"])


class GeminiKeyUpdate(BaseModel):
    api_key: str = Field(min_length=10, max_length=300)
    model: Optional[str] = None


class HorizonProfileUpdate(BaseModel):
    horizon_profile: str = Field(min_length=3, max_length=30)


def _persist_env_var(key: str, value: str) -> None:
    env_path = BASE_DIR / ".env"
    lines: List[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    replaced = False
    new_lines: List[str] = []
    for ln in lines:
        if pattern.match(ln):
            new_lines.append(f"{key}={value}")
            replaced = True
        else:
            new_lines.append(ln)
    if not replaced:
        new_lines.append(f"{key}={value}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    os.environ[key] = value
    get_settings.cache_clear()


# ---------------- WATCHLIST ----------------
@router.get("/watchlist")
def get_watchlist(current_user: User = Depends(get_workspace_user), db: Session = Depends(get_db)):
    items = (
        db.query(WatchlistItem)
        .filter(WatchlistItem.user_id == current_user.id)
        .order_by(WatchlistItem.created_at.desc())
        .all()
    )
    res = []
    for w in items:
        ipo = db.query(IPO).filter(IPO.id == w.ipo_id).first()
        if ipo:
            res.append(
                {
                    "watchlist_id": w.id,
                    "notes": w.notes,
                    "target_alert_sub_x": w.target_alert_sub_x,
                    "added_at": w.created_at,
                    "ipo": _serialize_ipo_summary(db, ipo),
                }
            )
    return {"items": res}


@router.post("/watchlist")
def add_to_watchlist(
    payload: WatchlistCreate,
    current_user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
):
    ipo = db.query(IPO).filter(IPO.id == payload.ipo_id).first()
    if not ipo:
        raise HTTPException(status_code=404, detail="IPO not found")
    existing = (
        db.query(WatchlistItem)
        .filter(WatchlistItem.user_id == current_user.id, WatchlistItem.ipo_id == payload.ipo_id)
        .first()
    )
    if existing:
        existing.notes = payload.notes
        existing.target_alert_sub_x = payload.target_alert_sub_x
        db.commit()
        return {"id": existing.id, "status": "updated"}
    item = WatchlistItem(
        user_id=current_user.id,
        ipo_id=payload.ipo_id,
        notes=payload.notes,
        target_alert_sub_x=payload.target_alert_sub_x,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "status": "added"}


@router.delete("/watchlist/{ipo_id}")
def remove_from_watchlist(
    ipo_id: int, current_user: User = Depends(get_workspace_user), db: Session = Depends(get_db)
):
    deleted = (
        db.query(WatchlistItem)
        .filter(WatchlistItem.user_id == current_user.id, WatchlistItem.ipo_id == ipo_id)
        .delete()
    )
    db.commit()
    return {"removed": deleted > 0}


# ---------------- NOTIFICATIONS ----------------
@router.get("/notifications")
def list_notifications(limit: int = Query(default=40, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.query(Notification).order_by(Notification.created_at.desc()).limit(limit).all()
    unread = db.query(Notification).filter(Notification.is_read.is_(False)).count()
    return {
        "unread_count": unread,
        "items": [
            {
                "id": n.id,
                "ipo_id": n.ipo_id,
                "event_type": n.event_type,
                "severity": n.severity,
                "title": n.title,
                "message": n.message,
                "is_read": n.is_read,
                "created_at": n.created_at,
            }
            for n in rows
        ],
    }


@router.post("/notifications/{notif_id}/read")
def mark_notification_read(notif_id: int, db: Session = Depends(get_db)):
    n = db.query(Notification).filter(Notification.id == notif_id).first()
    if n:
        n.is_read = True
        db.commit()
    return {"ok": True}


# ---------------- PIPELINE, HEALTH & BACKUPS ----------------
@router.post("/pipeline/sync-now")
def sync_now_full_pipeline(download_docs: bool = True):
    """Non-blocking Sync Now trigger: runs discovery, extraction, scoring & AI synthesis with live status polling."""
    return trigger_sync_async(download_docs=download_docs, analyze_limit=12)


@router.get("/pipeline/sync-status")
def get_pipeline_sync_status():
    return get_sync_status()


@router.post("/pipeline/discover")
def run_discovery_pipeline(past_limit: int = 30, db: Session = Depends(get_db)):
    return DiscoveryService(db).discover_all(past_limit=past_limit)


@router.post("/pipeline/analyze-active")
def analyze_active_ipos(download_docs: bool = True, limit: int = 15, db: Session = Depends(get_db)):
    ipos = (
        db.query(IPO)
        .filter(IPO.status.in_(["OPEN", "UPCOMING"]))
        .order_by(IPO.open_date.asc().nullslast())
        .limit(limit)
        .all()
    )
    runner = AnalysisPipelineRunner(db)
    results = []
    for ipo in ipos:
        try:
            results.append(runner.run_for_ipo(ipo, download_docs=download_docs))
        except Exception as exc:
            results.append({"ipo_id": ipo.id, "company_name": ipo.company_name, "error": str(exc)})
    return {"analyzed": len(results), "results": results}


@router.post("/pipeline/sync-historical")
def sync_historical_and_train(limit: int = 65):
    return run_historical_and_model_cycle(limit=limit)


@router.post("/pipeline/backup")
def trigger_database_backup():
    return create_database_backup()


@router.get("/pipeline/health")
def get_pipeline_health(db: Session = Depends(get_db)):
    cfg = get_settings()
    sources = ["NSE", "BSE", "SEBI", "Yahoo Finance", "NSE + Yahoo Finance", "IndiPulse Pipeline"]
    health: List[Dict] = []
    for s in sources:
        latest = (
            db.query(DataSourceLog)
            .filter(DataSourceLog.source_name == s)
            .order_by(DataSourceLog.started_at.desc())
            .first()
        )
        health.append(
            {
                "source_name": s,
                "status": latest.status if latest else "PENDING",
                "last_run_at": utc_iso(latest.completed_at or latest.started_at) if latest else None,
                "records_fetched": latest.records_fetched if latest else 0,
                "records_upserted": latest.records_upserted if latest else 0,
                "error_message": latest.error_message if latest else None,
            }
        )

    last_ok = (
        db.query(DataSourceLog)
        .filter(DataSourceLog.status == "SUCCESS")
        .order_by(DataSourceLog.completed_at.desc())
        .first()
    )
    return {
        "database_engine": "SQLite (Local)" if cfg.is_sqlite else "PostgreSQL",
        "database_path": str(cfg.sqlite_file_path) if cfg.sqlite_file_path else "External",
        "scheduler": get_scheduler_status(),
        "gemini_configured": bool(cfg.GEMINI_API_KEY and cfg.GEMINI_API_KEY.strip()),
        "last_successful_sync_at": utc_iso(last_ok.completed_at) if last_ok else None,
        "sources": health,
        "backups": list_database_backups(),
    }


@router.get("/pipeline/logs")
def get_pipeline_logs(limit: int = 40, db: Session = Depends(get_db)):
    rows = db.query(DataSourceLog).order_by(DataSourceLog.started_at.desc()).limit(limit).all()
    return {
        "items": [
            {
                "id": r.id,
                "source_name": r.source_name,
                "task_name": r.task_name,
                "status": r.status,
                "records_fetched": r.records_fetched,
                "records_upserted": r.records_upserted,
                "duration_ms": r.duration_ms,
                "error_message": r.error_message,
                "started_at": utc_iso(r.started_at),
                "completed_at": utc_iso(r.completed_at),
            }
            for r in rows
        ]
    }


# ---------------- SETTINGS ----------------
@router.get("/settings")
def get_system_settings(current_user: User = Depends(get_workspace_user), db: Session = Depends(get_db)):
    cfg = get_settings()
    pref = db.query(AlertPreference).filter(AlertPreference.user_id == current_user.id).first()
    if not pref:
        pref = AlertPreference(user_id=current_user.id)
        db.add(pref)
        db.commit()
        db.refresh(pref)

    user_prefs = current_user.preferences_json or {}
    return {
        "single_user_mode": cfg.SINGLE_USER_MODE,
        "database_engine": "SQLite (Zero-Config Local)" if cfg.is_sqlite else "PostgreSQL",
        "gemini_configured": bool(cfg.GEMINI_API_KEY and cfg.GEMINI_API_KEY.strip()),
        "gemini_model": cfg.GEMINI_MODEL,
        "scheduler": get_scheduler_status(),
        "backups": list_database_backups(),
        "gmp_policy": "DISABLED — Per SEBI Advisory dated Nov 23, 2026, unofficial Grey Market Premium (GMP) is never scraped, displayed, or used.",
        "horizon_profile": user_prefs.get("horizon_profile", "BALANCED"),
        "horizon_profiles": HORIZON_PROFILES,
        "scoring_weights": user_prefs.get("scoring_weights", DEFAULT_WEIGHTS),
        "alert_preferences": {
            "notify_high_score": pref.notify_high_score,
            "high_score_threshold": pref.high_score_threshold,
            "notify_subscription_open": pref.notify_subscription_open,
            "notify_subscription_spike": pref.notify_subscription_spike,
            "subscription_spike_x": pref.subscription_spike_x,
            "notify_major_risk": pref.notify_major_risk,
            "notify_new_prospectus": pref.notify_new_prospectus,
            "notify_listing_result": pref.notify_listing_result,
        },
    }


@router.post("/settings/gemini-key")
def save_and_verify_gemini_key(payload: GeminiKeyUpdate):
    """Write-only endpoint to configure GEMINI_API_KEY in backend .env without exposing it back."""
    key = payload.api_key.strip()
    model = (payload.model or get_settings().GEMINI_MODEL).strip()

    # Verify with Google Gemini API before persisting
    verified = False
    verify_msg = "Saved"
    try:
        from google import genai
        client = genai.Client(api_key=key)
        resp = client.models.generate_content(model=model, contents="Reply with OK.")
        if resp and resp.text:
            verified = True
            verify_msg = f"Verified connection to {model}."
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Gemini API key verification failed: {exc}")

    _persist_env_var("GEMINI_API_KEY", key)
    if payload.model:
        _persist_env_var("GEMINI_MODEL", model)

    return {"gemini_configured": True, "verified": verified, "model": model, "message": verify_msg}


@router.put("/settings/alerts")
def update_alert_settings(
    payload: AlertPreferenceUpdate,
    current_user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
):
    pref = db.query(AlertPreference).filter(AlertPreference.user_id == current_user.id).first()
    if not pref:
        pref = AlertPreference(user_id=current_user.id)
        db.add(pref)
    for k, v in payload.model_dump().items():
        setattr(pref, k, v)
    db.commit()
    return {"status": "updated"}


@router.put("/settings/weights")
def update_scoring_weights(
    payload: ScoringWeightsUpdate,
    current_user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
):
    total = payload.financial + payload.business + payload.valuation + payload.structure + payload.governance + payload.market_subscription
    if abs(total - 100.0) > 0.01:
        raise HTTPException(status_code=400, detail=f"Scoring weights must sum to 100 (currently {total})")
    prefs = dict(current_user.preferences_json or {})
    prefs["horizon_profile"] = "CUSTOM"
    prefs["scoring_weights"] = payload.model_dump()
    current_user.preferences_json = prefs
    db.commit()
    return {"status": "updated", "scoring_weights": prefs["scoring_weights"]}


@router.put("/settings/horizon")
def update_horizon_profile(
    payload: HorizonProfileUpdate,
    current_user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
):
    profile = payload.horizon_profile.strip().upper()
    allowed = list(HORIZON_PROFILES.keys()) + ["CUSTOM"]
    if profile not in allowed:
        raise HTTPException(status_code=400, detail=f"horizon_profile must be one of {allowed}")
    prefs = dict(current_user.preferences_json or {})
    prefs["horizon_profile"] = profile
    if profile in HORIZON_PROFILES:
        prefs["scoring_weights"] = HORIZON_PROFILES[profile]
    current_user.preferences_json = prefs
    db.commit()
    return {
        "status": "updated",
        "horizon_profile": profile,
        "scoring_weights": prefs.get("scoring_weights", DEFAULT_WEIGHTS),
    }
