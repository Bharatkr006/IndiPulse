from __future__ import annotations

from typing import Optional
import numpy as np
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import AIResearchReport, BacktestResult, HistoricalPerformance, IPO, IPOScore
from app.services.analytics.reconciliation import utc_iso
from app.services.ml.backtester import BacktestingEngine
from app.services.ml.predictor import ListingPredictor

router = APIRouter(tags=["Historical & Backtesting"])


@router.get("/historical")
def list_historical_performances(
    board_type: Optional[str] = Query(default=None),
    regime: Optional[str] = Query(default=None),
    sector: Optional[str] = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
    db: Session = Depends(get_db),
):
    q = db.query(HistoricalPerformance, IPO).join(IPO, HistoricalPerformance.ipo_id == IPO.id)
    if board_type:
        q = q.filter(HistoricalPerformance.board_type == board_type.upper())
    if regime:
        q = q.filter(HistoricalPerformance.market_regime_at_open == regime.upper())
    if sector:
        q = q.filter(HistoricalPerformance.sector.ilike(f"%{sector}%"))

    rows = q.order_by(HistoricalPerformance.listing_date.desc().nullslast()).limit(limit).all()
    items = []
    gains = []
    for hp, ipo in rows:
        score = db.query(IPOScore).filter(IPOScore.ipo_id == ipo.id).order_by(IPOScore.id.desc()).first()
        if hp.listing_close_gain_pct is not None:
            gains.append(hp.listing_close_gain_pct)
        items.append(
            {
                "ipo_id": ipo.id,
                "company_name": ipo.company_name,
                "symbol": hp.symbol,
                "board_type": hp.board_type,
                "sector": hp.sector,
                "listing_date": hp.listing_date,
                "issue_price": hp.issue_price,
                "listing_open_price": hp.listing_open_price,
                "listing_close_price": hp.listing_close_price,
                "listing_open_gain_pct": hp.listing_open_gain_pct,
                "listing_close_gain_pct": hp.listing_close_gain_pct,
                "return_5d_pct": hp.return_5d_pct,
                "return_30d_pct": hp.return_30d_pct,
                "return_90d_pct": hp.return_90d_pct,
                "return_180d_pct": hp.return_180d_pct,
                "return_365d_pct": hp.return_365d_pct,
                "current_price": hp.current_price,
                "current_return_pct": hp.current_return_pct,
                "market_regime_at_open": hp.market_regime_at_open,
                "score": score.final_score if score else None,
                "source": hp.source,
            }
        )

    summary = {
        "total": len(items),
        "positive_listing_rate_pct": round(sum(1 for g in gains if g > 0) / len(gains) * 100.0, 1) if gains else None,
        "avg_listing_gain_pct": round(float(np.mean(gains)), 2) if gains else None,
        "median_listing_gain_pct": round(float(np.median(gains)), 2) if gains else None,
    }
    return {"items": items, "summary": summary}


@router.get("/backtesting")
def get_backtest_results(db: Session = Depends(get_db)):
    runs = db.query(BacktestResult).order_by(BacktestResult.created_at.desc()).limit(10).all()
    return {
        "runs": [
            {
                "id": r.id,
                "run_name": r.run_name,
                "framework_version": r.framework_version,
                "start_date": r.start_date,
                "end_date": r.end_date,
                "total_ipos_tested": r.total_ipos_tested,
                "recommended_count": r.recommended_count,
                "win_rate_pct": r.win_rate_pct,
                "avg_listing_return_pct": r.avg_listing_return_pct,
                "median_listing_return_pct": r.median_listing_return_pct,
                "loss_rate_pct": r.loss_rate_pct,
                "max_drawdown_pct": r.max_drawdown_pct,
                "precision_score": r.precision_score,
                "recall_score": r.recall_score,
                "roc_auc": r.roc_auc,
                "breakdown": r.breakdown_json,
                "created_at": utc_iso(r.created_at),
            }
            for r in runs
        ]
    }


@router.get("/backtesting/feedback-loop")
def get_feedback_loop(limit: int = Query(default=60, ge=1, le=200), db: Session = Depends(get_db)):
    """Compares framework verdict & score against verified post-listing outcomes (listing, 6M, 12M, current)."""
    rows = (
        db.query(HistoricalPerformance, IPO)
        .join(IPO, HistoricalPerformance.ipo_id == IPO.id)
        .filter(HistoricalPerformance.listing_close_gain_pct.isnot(None))
        .order_by(HistoricalPerformance.listing_date.desc().nullslast())
        .limit(limit)
        .all()
    )
    items = []
    aligned = 0
    evaluated = 0
    for hp, ipo in rows:
        score = db.query(IPOScore).filter(IPOScore.ipo_id == ipo.id).order_by(IPOScore.id.desc()).first()
        report = db.query(AIResearchReport).filter(AIResearchReport.ipo_id == ipo.id).order_by(AIResearchReport.id.desc()).first()
        verdict = report.verdict if report else (
            "APPLY" if (score and score.final_score >= 75) else
            "APPLY WITH CAUTION" if (score and score.final_score >= 65) else
            "WATCH" if (score and score.final_score >= 55) else "AVOID"
        )
        gain = hp.listing_close_gain_pct
        is_positive_verdict = any(
            tok in (verdict or "")
            for tok in ("APPLY", "High Priority", "Strong Candidate")
        )
        is_positive_outcome = gain > 0 if gain is not None else None
        outcome_aligned = (is_positive_verdict == is_positive_outcome) if is_positive_outcome is not None else None
        if outcome_aligned is not None:
            evaluated += 1
            if outcome_aligned:
                aligned += 1
        items.append(
            {
                "ipo_id": ipo.id,
                "company_name": ipo.company_name,
                "symbol": hp.symbol,
                "board_type": hp.board_type,
                "listing_date": hp.listing_date,
                "score": score.final_score if score else None,
                "horizon_profile": score.horizon_profile if score else "BALANCED",
                "verdict": verdict,
                "listing_gain_pct": gain,
                "return_180d_pct": hp.return_180d_pct,
                "return_365d_pct": hp.return_365d_pct,
                "current_return_pct": hp.current_return_pct,
                "outcome_aligned": outcome_aligned,
            }
        )
    return {
        "evaluated_count": evaluated,
        "aligned_count": aligned,
        "alignment_rate_pct": round((aligned / evaluated) * 100.0, 1) if evaluated else None,
        "items": items,
    }


@router.get("/backtesting/holdout-verification")
def get_holdout_verification(train_ratio: float = Query(default=0.70, ge=0.5, le=0.85), db: Session = Depends(get_db)):
    """Trains strictly on earlier historical IPOs and verifies blind predictions against published listing gains."""
    return ListingPredictor(db).run_blind_holdout_verification(train_ratio=train_ratio)


@router.post("/backtesting/run")
def trigger_backtest(db: Session = Depends(get_db)):
    res = BacktestingEngine(db).run_backtest()
    return {"id": res.id, "total_ipos_tested": res.total_ipos_tested, "win_rate_pct": res.win_rate_pct}
