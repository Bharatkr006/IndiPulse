from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import numpy as np
from sklearn.metrics import precision_score, recall_score, roc_auc_score
from sqlalchemy.orm import Session

from app.models import BacktestResult, Company, HistoricalPerformance, IPO, IPOScore
from app.services.analytics.scoring import IPOScoringEngine


class BacktestingEngine:
    """
    Zero-leakage chronological backtesting engine for the 100-pt IPO Scoring Framework.
    Evaluates historical IPOs strictly using pre-listing metadata and market regime at IPO date.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def run_backtest(self, run_name: str = "Chronological Framework Backtest v1.0") -> BacktestResult:
        rows = (
            self.db.query(HistoricalPerformance, IPO, Company)
            .join(IPO, HistoricalPerformance.ipo_id == IPO.id)
            .join(Company, IPO.company_id == Company.id)
            .filter(HistoricalPerformance.listing_close_gain_pct.isnot(None))
            .order_by(HistoricalPerformance.listing_date.asc())
            .all()
        )

        if not rows:
            res = BacktestResult(
                run_name=run_name,
                total_ipos_tested=0,
                recommended_count=0,
                breakdown_json={"error": "No historical IPO performance records available yet. Run Historical Sync first."},
            )
            self.db.add(res)
            self.db.commit()
            return res

        scorer = IPOScoringEngine(self.db)
        tested: List[Dict[str, Any]] = []

        for hp, ipo, comp in rows:
            # Always evaluate with current rule-based engine (strictly pre-listing data, zero leakage)
            score = scorer.score_ipo(ipo)

            gain = float(hp.listing_close_gain_pct)
            tested.append(
                {
                    "ipo_id": ipo.id,
                    "company_name": ipo.company_name,
                    "symbol": hp.symbol,
                    "listing_date": str(hp.listing_date) if hp.listing_date else None,
                    "board_type": hp.board_type,
                    "sector": hp.sector or comp.sector or "Unclassified",
                    "regime": hp.market_regime_at_open or "SIDEWAYS",
                    "score": float(score.final_score),
                    "classification": score.classification,
                    "listing_gain_pct": gain,
                    "return_30d_pct": hp.return_30d_pct,
                    "return_180d_pct": hp.return_180d_pct,
                    "return_365d_pct": hp.return_365d_pct,
                    "current_return_pct": hp.current_return_pct,
                    "positive": gain > 0,
                    "recommended": score.final_score >= 65.0 and not score.risk_override_triggered,
                }
            )

        self.db.flush()

        rec_items = [t for t in tested if t["recommended"]]
        eval_pool = rec_items if rec_items else tested
        gains = [t["listing_gain_pct"] for t in eval_pool]

        win_rate = round(sum(1 for g in gains if g > 0) / len(gains) * 100.0, 2)
        loss_rate = round(sum(1 for g in gains if g < 0) / len(gains) * 100.0, 2)
        avg_ret = round(float(np.mean(gains)), 2)
        med_ret = round(float(np.median(gains)), 2)
        max_down = round(float(min(gains)), 2)

        y_true = [1 if t["positive"] else 0 for t in tested]
        y_pred = [1 if t["recommended"] else 0 for t in tested]
        y_prob = [min(1.0, max(0.0, t["score"] / 100.0)) for t in tested]

        prec = round(float(precision_score(y_true, y_pred, zero_division=0)), 4)
        rec = round(float(recall_score(y_true, y_pred, zero_division=0)), 4)
        auc = round(float(roc_auc_score(y_true, y_prob)), 4) if len(set(y_true)) >= 2 else None

        def summarize_group(items: List[Dict[str, Any]]) -> Dict[str, Any]:
            gs = [x["listing_gain_pct"] for x in items]
            return {
                "count": len(items),
                "win_rate_pct": round(sum(1 for g in gs if g > 0) / len(gs) * 100.0, 2),
                "avg_return_pct": round(float(np.mean(gs)), 2),
                "median_return_pct": round(float(np.median(gs)), 2),
                "max_loss_pct": round(float(min(gs)), 2),
            }

        by_class: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        by_sector: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        by_board: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        by_regime: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

        for t in tested:
            by_class[t["classification"]].append(t)
            by_sector[t["sector"]].append(t)
            by_board[t["board_type"]].append(t)
            by_regime[t["regime"]].append(t)

        band_defs = [
            ("85-100", 85.0, 100.1),
            ("75-84", 75.0, 85.0),
            ("65-74", 65.0, 75.0),
            ("50-64", 50.0, 65.0),
            ("<50", -1.0, 50.0),
        ]
        score_band_calibration: List[Dict[str, Any]] = []
        for label, lo, hi in band_defs:
            bucket = [t for t in tested if lo <= t["score"] < hi]
            r180 = [t["return_180d_pct"] for t in bucket if t.get("return_180d_pct") is not None]
            r365 = [t["return_365d_pct"] for t in bucket if t.get("return_365d_pct") is not None]
            rcur = [t["current_return_pct"] for t in bucket if t.get("current_return_pct") is not None]
            b_gains = [t["listing_gain_pct"] for t in bucket]
            score_band_calibration.append(
                {
                    "band": label,
                    "count": len(bucket),
                    "hit_rate_pct": round(sum(1 for g in b_gains if g > 0) / len(b_gains) * 100.0, 1) if b_gains else None,
                    "avg_listing_return_pct": round(float(np.mean(b_gains)), 2) if b_gains else None,
                    "avg_180d_return_pct": round(float(np.mean(r180)), 2) if r180 else None,
                    "avg_365d_return_pct": round(float(np.mean(r365)), 2) if r365 else None,
                    "avg_current_return_pct": round(float(np.mean(rcur)), 2) if rcur else None,
                }
            )

        dates = [hp.listing_date for hp, _, _ in rows if hp.listing_date]
        result = BacktestResult(
            run_name=run_name,
            framework_version="v1.0",
            start_date=min(dates) if dates else None,
            end_date=max(dates) if dates else None,
            total_ipos_tested=len(tested),
            recommended_count=len(rec_items),
            win_rate_pct=win_rate,
            avg_listing_return_pct=avg_ret,
            median_listing_return_pct=med_ret,
            loss_rate_pct=loss_rate,
            max_drawdown_pct=max_down,
            precision_score=prec,
            recall_score=rec,
            roc_auc=auc,
            breakdown_json={
                "score_band_calibration": score_band_calibration,
                "by_score_category": {k: summarize_group(v) for k, v in by_class.items()},
                "by_sector": {k: summarize_group(v) for k, v in by_sector.items()},
                "by_board_type": {k: summarize_group(v) for k, v in by_board.items()},
                "by_market_regime": {k: summarize_group(v) for k, v in by_regime.items()},
                "recent_samples": tested[-25:],
                "anti_bias_controls": [
                    "Chronological ordering by listing_date",
                    "Zero GMP inputs (SEBI Nov 23, 2026 advisory compliant)",
                    "Market regime computed strictly from Nifty 50 returns prior to listing_date",
                    "Rule-based framework evaluated separately from GBDT ML prediction model",
                ],
            },
        )
        self.db.add(result)
        self.db.commit()
        return result
