from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List
import numpy as np
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import (
    AIResearchReport,
    BacktestResult,
    Company,
    DataSourceLog,
    HistoricalPerformance,
    IPO,
    IPOScore,
    ListingPrediction,
    MarketIndicator,
    ValuationMetric,
)
from app.services.analytics.reconciliation import derive_ipo_status, utc_iso

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/overview")
def get_dashboard_overview(db: Session = Depends(get_db)) -> Dict[str, Any]:
    # Latest score per IPO
    all_ipos = db.query(IPO).all()
    upcoming_cnt = 0
    open_cnt = 0
    listed_cnt = 0
    passing_cnt = 0
    high_priority_cnt = 0
    top_ranked: List[Dict[str, Any]] = []
    calendar_ipos: List[IPO] = []
    valid_pred_returns: List[float] = []

    for ipo in all_ipos:
        d_status = derive_ipo_status(ipo)
        if d_status == "UPCOMING":
            upcoming_cnt += 1
        elif d_status == "OPEN":
            open_cnt += 1
        elif d_status == "LISTED":
            listed_cnt += 1
        if d_status in {"OPEN", "UPCOMING"}:
            calendar_ipos.append(ipo)

        score = db.query(IPOScore).filter(IPOScore.ipo_id == ipo.id).order_by(IPOScore.id.desc()).first()
        val = db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).order_by(ValuationMetric.id.desc()).first()
        rep = db.query(AIResearchReport).filter(AIResearchReport.ipo_id == ipo.id).order_by(AIResearchReport.id.desc()).first()
        pred = db.query(ListingPrediction).filter(ListingPrediction.ipo_id == ipo.id).order_by(ListingPrediction.id.desc()).first()
        comp = db.query(Company).filter(Company.id == ipo.company_id).first()

        if score:
            if score.final_score >= 65 and not score.risk_override_triggered:
                passing_cnt += 1
            if score.final_score >= 85 and not score.risk_override_triggered:
                high_priority_cnt += 1

        if d_status in {"OPEN", "UPCOMING"} and pred and pred.is_available and pred.expected_return_pct is not None:
            valid_pred_returns.append(pred.expected_return_pct)

        if d_status in {"OPEN", "UPCOMING", "CLOSED"}:
            top_ranked.append(
                {
                    "id": ipo.id,
                    "slug": ipo.slug,
                    "company_name": ipo.company_name,
                    "symbol_nse": ipo.symbol_nse,
                    "board_type": ipo.board_type,
                    "status": d_status,
                    "sector": comp.sector if comp else None,
                    "open_date": ipo.open_date,
                    "close_date": ipo.close_date,
                    "price_band_low": ipo.price_band_low,
                    "price_band_high": ipo.price_band_high,
                    "total_issue_size_cr": ipo.total_issue_size_cr,
                    "latest_sub_total": ipo.latest_sub_total,
                    "score": score.final_score if score else None,
                    "classification": score.classification if score else None,
                    "risk_override": score.risk_override_triggered if score else False,
                    "valuation_verdict": val.verdict if val else "UNAVAILABLE",
                    "verdict": rep.verdict if rep else None,
                    "predicted_return_pct": pred.expected_return_pct if (pred and pred.is_available) else None,
                    "prediction_status": pred.status_message if pred else "Prediction unavailable — insufficient validated data.",
                }
            )

    top_ranked.sort(key=lambda x: (x["score"] or -1.0), reverse=True)

    # Upcoming / Open calendar
    calendar_ipos.sort(key=lambda x: (str(x.open_date) if x.open_date else "9999-99-99", x.id))
    calendar = [
        {
            "id": i.id,
            "company_name": i.company_name,
            "board_type": i.board_type,
            "status": derive_ipo_status(i),
            "open_date": i.open_date,
            "close_date": i.close_date,
            "price_band": f"₹{i.price_band_low}–₹{i.price_band_high}" if i.price_band_low and i.price_band_high else "TBD",
            "issue_size_cr": i.total_issue_size_cr,
        }
        for i in calendar_ipos[:12]
    ]

    # Market Sentiment
    indicators = (
        db.query(MarketIndicator)
        .order_by(MarketIndicator.trade_date.desc())
        .limit(6)
        .all()
    )
    seen_sym = set()
    mkt_list = []
    primary_regime = "SIDEWAYS"
    for ind in indicators:
        if ind.index_symbol in seen_sym:
            continue
        seen_sym.add(ind.index_symbol)
        if ind.index_symbol == "^NSEI":
            primary_regime = ind.regime
        mkt_list.append(
            {
                "symbol": ind.index_symbol,
                "name": ind.index_name,
                "trade_date": ind.trade_date,
                "close_value": ind.close_value,
                "return_1d_pct": ind.return_1d_pct,
                "return_20d_pct": ind.return_20d_pct,
                "volatility_20d_pct": ind.volatility_20d_pct,
                "regime": ind.regime,
            }
        )

    # Historical charts
    hist_rows = (
        db.query(HistoricalPerformance, IPO)
        .join(IPO, HistoricalPerformance.ipo_id == IPO.id)
        .filter(HistoricalPerformance.listing_close_gain_pct.isnot(None))
        .order_by(HistoricalPerformance.listing_date.asc())
        .all()
    )

    perf_over_time = [
        {
            "date": str(hp.listing_date),
            "symbol": hp.symbol,
            "company_name": ipo.company_name,
            "listing_gain_pct": hp.listing_close_gain_pct,
            "return_30d_pct": hp.return_30d_pct,
            "board_type": hp.board_type,
        }
        for hp, ipo in hist_rows[-40:]
    ]

    by_sector_map: Dict[str, List[float]] = defaultdict(list)
    by_board_map: Dict[str, List[float]] = defaultdict(list)
    by_regime_map: Dict[str, List[float]] = defaultdict(list)
    for hp, _ in hist_rows:
        by_sector_map[hp.sector or "Unclassified"].append(float(hp.listing_close_gain_pct))
        by_board_map[hp.board_type].append(float(hp.listing_close_gain_pct))
        by_regime_map[hp.market_regime_at_open or "SIDEWAYS"].append(float(hp.listing_close_gain_pct))

    sector_chart = [
        {
            "sector": sec,
            "count": len(vals),
            "avg_gain_pct": round(float(np.mean(vals)), 2),
            "win_rate_pct": round(sum(1 for v in vals if v > 0) / len(vals) * 100.0, 1),
        }
        for sec, vals in sorted(by_sector_map.items(), key=lambda kv: len(kv[1]), reverse=True)[:10]
    ]

    board_chart = [
        {
            "board_type": b,
            "count": len(vals),
            "avg_gain_pct": round(float(np.mean(vals)), 2),
            "median_gain_pct": round(float(np.median(vals)), 2),
            "win_rate_pct": round(sum(1 for v in vals if v > 0) / len(vals) * 100.0, 1),
        }
        for b, vals in by_board_map.items()
    ]

    regime_chart = [
        {
            "regime": r,
            "count": len(vals),
            "avg_gain_pct": round(float(np.mean(vals)), 2),
            "win_rate_pct": round(sum(1 for v in vals if v > 0) / len(vals) * 100.0, 1),
        }
        for r, vals in by_regime_map.items()
    ]

    # Model Validation & Data Source Status
    latest_pred = (
        db.query(ListingPrediction)
        .filter(ListingPrediction.is_available.is_(True))
        .order_by(ListingPrediction.id.desc())
        .first()
    )
    latest_bt = db.query(BacktestResult).order_by(BacktestResult.id.desc()).first()
    source_logs = db.query(DataSourceLog).order_by(DataSourceLog.started_at.desc()).limit(12).all()

    last_ok = (
        db.query(DataSourceLog)
        .filter(DataSourceLog.status == "SUCCESS")
        .order_by(DataSourceLog.completed_at.desc())
        .first()
    )
    source_health = []
    for src_name in ["NSE", "BSE", "SEBI", "Yahoo Finance"]:
        src_row = (
            db.query(DataSourceLog)
            .filter(DataSourceLog.source_name == src_name)
            .order_by(DataSourceLog.started_at.desc())
            .first()
        )
        source_health.append(
            {
                "source": src_name,
                "status": src_row.status if src_row else "PENDING",
                "last_run_at": utc_iso(src_row.completed_at or src_row.started_at) if src_row else None,
                "error": src_row.error_message if src_row else None,
            }
        )

    return {
        "kpis": {
            "total_upcoming": upcoming_cnt,
            "currently_open": open_cnt,
            "recently_listed": listed_cnt,
            "passing_framework": passing_cnt,
            "high_priority": high_priority_cnt,
            "avg_predicted_listing_return_pct": (
                round(float(np.mean(valid_pred_returns)), 2) if valid_pred_returns else None
            ),
            "prediction_model_validated": bool(valid_pred_returns),
            "market_sentiment": primary_regime,
            "last_successful_sync_at": utc_iso(last_ok.completed_at) if last_ok else None,
        },
        "source_health": source_health,
        "market_indicators": mkt_list,
        "upcoming_calendar": calendar,
        "top_ranked_ipos": top_ranked[:12],
        "charts": {
            "listing_performance_over_time": perf_over_time,
            "performance_by_sector": sector_chart,
            "mainboard_vs_sme": board_chart,
            "performance_by_market_condition": regime_chart,
            "model_accuracy": latest_pred.validation_metrics_json if latest_pred else None,
            "backtest_summary": {
                "win_rate_pct": latest_bt.win_rate_pct,
                "avg_listing_return_pct": latest_bt.avg_listing_return_pct,
                "precision_score": latest_bt.precision_score,
                "recall_score": latest_bt.recall_score,
                "total_ipos_tested": latest_bt.total_ipos_tested,
            }
            if latest_bt
            else None,
        },
        "recent_source_logs": [
            {
                "id": l.id,
                "source_name": l.source_name,
                "task_name": l.task_name,
                "status": l.status,
                "records_fetched": l.records_fetched,
                "records_upserted": l.records_upserted,
                "duration_ms": l.duration_ms,
                "error_message": l.error_message,
                "completed_at": utc_iso(l.completed_at),
            }
            for l in source_logs
        ],
    }
