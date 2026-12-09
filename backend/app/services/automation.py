from __future__ import annotations

import gc
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List

from app.core.database import SessionLocal
from app.core.logging import logger
from app.models import AIResearchReport, DataSourceLog, FinancialStatement, IPO, OfferDocument
from app.services.analytics.pipeline_runner import AnalysisPipelineRunner
from app.services.db_backup import create_database_backup
from app.services.discovery.discovery_service import DiscoveryService
from app.services.ml.backtester import BacktestingEngine
from app.services.ml.historical_builder import HistoricalBuilder
from app.services.ml.predictor import ListingPredictor

_sync_lock = threading.Lock()
_enrich_lock = threading.Lock()
_db_exec_lock = threading.RLock()
_sync_state: Dict[str, Any] = {
    "running": False,
    "phase": "IDLE",
    "progress_pct": 0,
    "current_item": None,
    "started_at": None,
    "completed_at": None,
    "last_result": None,
    "enriching": False,
    "enrich_current_item": None,
    "enrich_done": 0,
    "enrich_total": 0,
    "gemini_last_error": None,
}


def get_sync_status() -> Dict[str, Any]:
    return dict(_sync_state)


def _update_sync_state(**kwargs: Any) -> None:
    _sync_state.update(kwargs)


def trigger_sync_async(download_docs: bool = True, analyze_limit: int = 40) -> Dict[str, Any]:
    """Starts the fast-first sync cycle in a background thread and returns immediately."""
    if _sync_state["running"]:
        return {"status": "ALREADY_RUNNING", "sync_state": get_sync_status()}

    t = threading.Thread(
        target=run_full_sync_cycle,
        kwargs={"download_docs": download_docs, "analyze_limit": analyze_limit},
        name="indipulse-manual-sync",
        daemon=True,
    )
    t.start()
    return {"status": "STARTED", "sync_state": get_sync_status()}


def _collect_enrichment_targets(db, limit: int = 12) -> List[int]:
    need_enrich: List[int] = []
    candidates = (
        db.query(IPO)
        .filter(IPO.status.in_(["OPEN", "UPCOMING"]))
        .order_by(IPO.status.asc(), IPO.open_date.asc().nullslast(), IPO.id.asc())
        .all()
    )
    for c in candidates:
        has_fin = db.query(FinancialStatement).filter(FinancialStatement.ipo_id == c.id).count() > 0
        has_gem = (
            db.query(AIResearchReport)
            .filter(AIResearchReport.ipo_id == c.id, AIResearchReport.gemini_status == "GENERATED_GEMINI")
            .count()
            > 0
        )
        has_doc = (
            db.query(OfferDocument)
            .filter(
                OfferDocument.ipo_id == c.id,
                OfferDocument.doc_type.in_(["RHP", "DRHP", "FINAL_PROSPECTUS", "RATIOS_BASIS"]),
                OfferDocument.extraction_status.notin_(["FAILED", "SKIPPED_DUPLICATE"]),
            )
            .count()
            > 0
        )
        if has_doc and (not has_fin or not has_gem):
            need_enrich.append(c.id)
        if len(need_enrich) >= limit:
            break
    return need_enrich


def _start_enrichment_thread(ipo_ids: List[int]) -> None:
    if not ipo_ids:
        return
    threading.Thread(
        target=_enrich_docs_and_ai_background,
        args=(ipo_ids,),
        name="indipulse-ai-enrich",
        daemon=True,
    ).start()


def run_full_sync_cycle(download_docs: bool = True, analyze_limit: int = 40) -> Dict[str, Any]:
    """
    Two-stage self-operating cycle:
    Stage 1 (Fast, ~5-15s): Discover NSE/BSE/SEBI/Market indices & score active IPOs without blocking on PDFs.
    Stage 2 (Background): Stream & extract pending DRHP/RHP PDFs and run Gemini synthesis sequentially with GC.
    """
    if not _sync_lock.acquire(blocking=False):
        return {"status": "ALREADY_RUNNING", "message": "A synchronization cycle is already in progress."}

    started = datetime.now(timezone.utc)
    _update_sync_state(
        running=True,
        phase="Discovering NSE, BSE, SEBI & market feeds...",
        progress_pct=15,
        current_item=None,
        started_at=started.isoformat(),
        completed_at=None,
    )

    db = SessionLocal()
    try:
        with _db_exec_lock:
            disc = DiscoveryService(db).discover_all(past_limit=25)
            _update_sync_state(
                phase="Updating scores & valuations for active IPOs...",
                progress_pct=45,
            )

            runner = AnalysisPipelineRunner(db)
            recent_cut = date.today() - timedelta(days=14)
            open_or_closed_ipos = (
                db.query(IPO)
                .filter(
                    (IPO.status == "OPEN")
                    | ((IPO.status == "CLOSED") & ((IPO.close_date >= recent_cut) | (IPO.close_date.is_(None))))
                )
                .all()
            )
            upcoming_ipos = (
                db.query(IPO)
                .filter(IPO.status == "UPCOMING")
                .order_by(IPO.open_date.asc().nullslast())
                .limit(max(10, analyze_limit - len(open_or_closed_ipos)))
                .all()
            )
            targets = open_or_closed_ipos + upcoming_ipos

            # Fast stage: score & update reports without blocking on PDFs/Gemini
            analyzed = []
            for idx, ipo in enumerate(targets):
                _update_sync_state(
                    current_item=ipo.company_name,
                    progress_pct=55 + int(((idx + 1) / max(1, len(targets))) * 40),
                )
                try:
                    analyzed.append(runner.run_for_ipo(ipo, download_docs=False, ai_synthesis=False))
                except Exception as exc:
                    db.rollback()
                    logger.warning(f"Fast analysis error for {ipo.company_name}: {exc}")

            db.add(
                DataSourceLog(
                    source_name="IndiPulse Pipeline",
                    task_name="full_sync_cycle",
                    status="SUCCESS" if not disc.get("errors") else "PARTIAL",
                    records_fetched=disc.get("nse_upserted", 0) + disc.get("bse_upserted", 0) + disc.get("sebi_docs", 0),
                    records_upserted=len(analyzed),
                    duration_ms=int((datetime.now(timezone.utc) - started).total_seconds() * 1000),
                    error_message="; ".join(disc.get("errors") or []) or None,
                    details_json={"discovery": disc, "analyzed_count": len(analyzed)},
                    started_at=started,
                    completed_at=datetime.now(timezone.utc),
                )
            )
            db.commit()

            result = {"status": "SUCCESS", "discovery": disc, "analyzed_count": len(analyzed)}
            _update_sync_state(
                running=False,
                phase="COMPLETE",
                progress_pct=100,
                current_item=None,
                completed_at=datetime.now(timezone.utc).isoformat(),
                last_result=result,
            )

            # Stage 2: Enrich OPEN & UPCOMING IPOs that still need RHP/DRHP extraction or Gemini reports
            if download_docs:
                need_enrich = _collect_enrichment_targets(db, limit=12)
                _start_enrichment_thread(need_enrich)

            return result
    except Exception as exc:
        db.rollback()
        logger.exception(f"Full sync cycle failed: {exc}")
        err_res = {"status": "FAILED", "error": str(exc)}
        _update_sync_state(
            running=False,
            phase="FAILED",
            progress_pct=0,
            current_item=None,
            completed_at=datetime.now(timezone.utc).isoformat(),
            last_result=err_res,
        )
        return err_res
    finally:
        db.close()
        _sync_lock.release()


def _enrich_docs_and_ai_background(ipo_ids: List[int]) -> None:
    if not _enrich_lock.acquire(blocking=False):
        return
    _update_sync_state(
        enriching=True,
        enrich_done=0,
        enrich_total=len(ipo_ids),
        enrich_current_item=None,
        gemini_last_error=None,
    )
    db = SessionLocal()
    try:
        runner = AnalysisPipelineRunner(db)
        for idx, ipo_id in enumerate(ipo_ids):
            with _db_exec_lock:
                ipo = db.query(IPO).filter(IPO.id == ipo_id).first()
                if ipo:
                    _update_sync_state(enrich_current_item=ipo.company_name, enrich_done=idx)
                    try:
                        res = runner.run_for_ipo(ipo, download_docs=True, ai_synthesis=True)
                        gstat = str((res or {}).get("gemini_status") or "")
                        if "API_ERROR" in gstat or "UNAUTHENTICATED" in gstat:
                            _update_sync_state(gemini_last_error=gstat[:240])
                    except Exception as exc:
                        db.rollback()
                        logger.warning(f"Background AI enrichment failed for {ipo.company_name}: {exc}")
                    finally:
                        gc.collect()
        _update_sync_state(enrich_done=len(ipo_ids))
    finally:
        db.close()
        _update_sync_state(enriching=False, enrich_current_item=None)
        _enrich_lock.release()


def run_historical_and_model_cycle(limit: int = 220) -> Dict[str, Any]:
    """Updates listing outcomes from NSE + Yahoo Finance, retrains chronological ML model, and runs backtest."""
    db = SessionLocal()
    try:
        with _db_exec_lock:
            hist = HistoricalBuilder(db).sync_historical_ipos(limit=limit)
            model_res = ListingPredictor(db).train_and_validate()
            bt = BacktestingEngine(db).run_backtest()
            return {
                "status": "SUCCESS",
                "historical": hist,
                "model": model_res,
                "backtest": {"id": bt.id, "tested": bt.total_ipos_tested, "win_rate_pct": bt.win_rate_pct},
            }
    except Exception as exc:
        db.rollback()
        logger.exception(f"Historical/ML cycle failed: {exc}")
        return {"status": "FAILED", "error": str(exc)}
    finally:
        db.close()
        gc.collect()


def run_database_backup_job() -> Dict[str, Any]:
    return create_database_backup()


def bootstrap_if_empty_async() -> None:
    """If the SQLite/SQL database has zero IPOs on startup, auto-runs discovery, historical ML, and background prospectus+AI enrichment."""
    db = SessionLocal()
    try:
        count = db.query(IPO).count()
    finally:
        db.close()

    if count > 0:
        return

    def _worker():
        logger.info("Empty database detected — running zero-config self-bootstrap pipeline...")
        run_full_sync_cycle(download_docs=False, analyze_limit=40)
        run_historical_and_model_cycle(limit=35)
        run_database_backup_job()
        db2 = SessionLocal()
        try:
            need_enrich = _collect_enrichment_targets(db2, limit=12)
        finally:
            db2.close()
        _start_enrichment_thread(need_enrich)
        logger.info("Zero-config self-bootstrap completed; background prospectus & Gemini enrichment active.")

    t = threading.Thread(target=_worker, name="indipulse-bootstrap", daemon=True)
    t.start()
