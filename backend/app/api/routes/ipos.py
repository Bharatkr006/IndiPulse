from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import (
    AIResearchReport,
    Company,
    FinancialRatio,
    FinancialStatement,
    GovernanceRisk,
    HistoricalPerformance,
    IPO,
    IPOScore,
    ListingPrediction,
    OfferDocument,
    Promoter,
    ScoreChangelog,
    SubscriptionHistory,
    ValuationMetric,
)
from app.services.analytics.allotment import compute_allotment_analysis
from app.services.analytics.pipeline_runner import AnalysisPipelineRunner
from app.services.analytics.reconciliation import (
    derive_ipo_status,
    run_consistency_checks,
    utc_iso,
)
from app.services.analytics.scoring import HORIZON_PROFILES, analyze_subscription_trend
from app.services.prospectus.gemini_analyzer import GeminiAnalyzer

router = APIRouter(prefix="/ipos", tags=["IPOs"])


class IPOChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1500)
    history: List[Dict[str, str]] = Field(default_factory=list)


def _serialize_ipo_summary(db: Session, ipo: IPO) -> Dict[str, Any]:
    comp = db.query(Company).filter(Company.id == ipo.company_id).first()
    score = db.query(IPOScore).filter(IPOScore.ipo_id == ipo.id).order_by(IPOScore.id.desc()).first()
    val = db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).order_by(ValuationMetric.id.desc()).first()
    ratio = db.query(FinancialRatio).filter(FinancialRatio.ipo_id == ipo.id).order_by(FinancialRatio.id.desc()).first()
    rep = db.query(AIResearchReport).filter(AIResearchReport.ipo_id == ipo.id).order_by(AIResearchReport.id.desc()).first()
    pred = db.query(ListingPrediction).filter(ListingPrediction.ipo_id == ipo.id).order_by(ListingPrediction.id.desc()).first()
    hp = db.query(HistoricalPerformance).filter(HistoricalPerformance.ipo_id == ipo.id).first()
    risk_cnt = db.query(GovernanceRisk).filter(GovernanceRisk.ipo_id == ipo.id).count()
    derived_status = derive_ipo_status(ipo)

    return {
        "id": ipo.id,
        "slug": ipo.slug,
        "company_name": ipo.company_name,
        "symbol_nse": ipo.symbol_nse,
        "scrip_code_bse": ipo.scrip_code_bse,
        "exchange": ipo.exchange,
        "board_type": ipo.board_type,
        "issue_type": ipo.issue_type,
        "bidding_type": ipo.bidding_type,
        "status": derived_status,
        "stored_status": ipo.status,
        "sector": comp.sector if comp else None,
        "industry": comp.industry if comp else None,
        "open_date": ipo.open_date,
        "close_date": ipo.close_date,
        "listing_date": ipo.listing_date,
        "price_band_low": ipo.price_band_low,
        "price_band_high": ipo.price_band_high,
        "issue_price": ipo.issue_price,
        "lot_size": ipo.lot_size,
        "min_investment": ipo.min_investment,
        "total_issue_size_cr": ipo.total_issue_size_cr,
        "fresh_issue_cr": ipo.fresh_issue_cr,
        "ofs_cr": ipo.ofs_cr,
        "ofs_pct": ipo.ofs_pct,
        "latest_sub_qib": ipo.latest_sub_qib,
        "latest_sub_nii": ipo.latest_sub_nii,
        "latest_sub_retail": ipo.latest_sub_retail,
        "latest_sub_total": ipo.latest_sub_total,
        "score": score.final_score if score else None,
        "classification": score.classification if score else None,
        "horizon_profile": score.horizon_profile if score else "BALANCED",
        "risk_override_triggered": score.risk_override_triggered if score else False,
        "financial_score": score.financial_score if score else None,
        "valuation_score": score.valuation_score if score else None,
        "pe_ratio": val.pe_ratio if val else None,
        "valuation_verdict": val.verdict if val else "UNAVAILABLE",
        "roe_pct": ratio.roe_pct if ratio else None,
        "pat_margin_pct": ratio.pat_margin_pct if ratio else None,
        "debt_to_equity": ratio.debt_to_equity if ratio else None,
        "revenue_growth_yoy_pct": ratio.revenue_growth_yoy_pct if ratio else None,
        "ai_verdict": rep.verdict if rep else None,
        "predicted_return_pct": pred.expected_return_pct if (pred and pred.is_available) else None,
        "prob_above_issue": pred.prob_above_issue if (pred and pred.is_available) else None,
        "prediction_status": pred.status_message if pred else "Prediction unavailable — insufficient validated data.",
        "listing_close_gain_pct": hp.listing_close_gain_pct if hp else None,
        "return_30d_pct": hp.return_30d_pct if hp else None,
        "risk_count": risk_cnt,
        "primary_source": ipo.primary_source,
        "sources_json": ipo.sources_json or [],
        "data_quality_flags": ipo.data_quality_flags or [],
        "last_discovered_at": utc_iso(ipo.last_discovered_at),
        "last_analyzed_at": utc_iso(ipo.last_analyzed_at),
    }


@router.get("")
def list_ipos(
    status: Optional[str] = Query(default=None),
    board_type: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
):
    q = db.query(IPO)
    if board_type:
        q = q.filter(IPO.board_type == board_type.upper())
    if search:
        q = q.filter(IPO.company_name.ilike(f"%{search}%"))
    rows = q.order_by(IPO.open_date.desc().nullslast(), IPO.id.desc()).all()
    if status:
        target_status = status.upper()
        rows = [r for r in rows if derive_ipo_status(r) == target_status]
    rows = rows[:limit]
    return {"items": [_serialize_ipo_summary(db, r) for r in rows], "total": len(rows)}


@router.get("/compare")
def compare_ipos(ids: str = Query(..., description="Comma-separated IPO IDs"), db: Session = Depends(get_db)):
    id_list = [int(x.strip()) for x in ids.split(",") if x.strip().isdigit()]
    if not id_list:
        raise HTTPException(status_code=400, detail="Provide valid comma-separated IPO IDs")
    ipos = db.query(IPO).filter(IPO.id.in_(id_list[:5])).all()
    return {"items": [_serialize_ipo_summary(db, i) for i in ipos]}


@router.get("/{ipo_id}")
def get_ipo_detail(ipo_id: int, db: Session = Depends(get_db)):
    ipo = db.query(IPO).filter(IPO.id == ipo_id).first()
    if not ipo:
        raise HTTPException(status_code=404, detail="IPO not found")

    comp = db.query(Company).filter(Company.id == ipo.company_id).first()
    promoters = db.query(Promoter).filter(Promoter.company_id == ipo.company_id).all()
    docs = db.query(OfferDocument).filter(OfferDocument.ipo_id == ipo.id).all()
    stmts = db.query(FinancialStatement).filter(FinancialStatement.ipo_id == ipo.id).all()
    ratios = db.query(FinancialRatio).filter(FinancialRatio.ipo_id == ipo.id).all()
    val = db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).order_by(ValuationMetric.id.desc()).first()
    risks = db.query(GovernanceRisk).filter(GovernanceRisk.ipo_id == ipo.id).all()
    subs = db.query(SubscriptionHistory).filter(SubscriptionHistory.ipo_id == ipo.id).order_by(SubscriptionHistory.recorded_at.asc()).all()
    score = db.query(IPOScore).filter(IPOScore.ipo_id == ipo.id).order_by(IPOScore.id.desc()).first()
    changelogs = (
        db.query(ScoreChangelog)
        .filter(ScoreChangelog.ipo_id == ipo.id)
        .order_by(ScoreChangelog.id.desc())
        .limit(15)
        .all()
    )
    rep = db.query(AIResearchReport).filter(AIResearchReport.ipo_id == ipo.id).order_by(AIResearchReport.id.desc()).first()
    pred = db.query(ListingPrediction).filter(ListingPrediction.ipo_id == ipo.id).order_by(ListingPrediction.id.desc()).first()
    hp = db.query(HistoricalPerformance).filter(HistoricalPerformance.ipo_id == ipo.id).first()

    allotment = compute_allotment_analysis(ipo, pred)
    reconciliation = run_consistency_checks(ipo, stmts, val, subs[-1] if subs else None, docs)
    sub_note, sub_flags = analyze_subscription_trend(subs, ipo)
    sub_trend = {
        "available": bool(subs or ipo.latest_sub_total is not None),
        "summary": sub_note,
        "flags": sub_flags,
        "snapshots_count": len(subs),
    }
    active_profile = (score.horizon_profile if score else None) or "BALANCED"
    weights_used = (score.breakdown_json or {}).get("weights_used") if score else HORIZON_PROFILES.get(active_profile)

    return {
        "summary": _serialize_ipo_summary(db, ipo),
        "reconciliation": reconciliation,
        "subscription_trend": sub_trend,
        "horizon_profile": active_profile,
        "weights_used": weights_used,
        "available_profiles": list(HORIZON_PROFILES.keys()),
        "disclaimer": "Automated quantitative & document screening aid only. Not SEBI-registered investment advice; allotment odds are estimates only.",
        "company": {
            "name": comp.name if comp else ipo.company_name,
            "sector": comp.sector if comp else None,
            "industry": comp.industry if comp else None,
            "business_summary": comp.business_summary if comp else None,
            "business_profile": comp.business_profile_json if comp else None,
            "website": comp.website if comp else None,
        },
        "ipo_details": {
            "lead_managers": ipo.lead_managers_json or [],
            "registrar_name": ipo.registrar_name,
            "face_value": ipo.face_value,
            "total_shares_offered": ipo.total_shares_offered,
            "use_of_proceeds": ipo.use_of_proceeds_json,
        },
        "promoters": [
            {
                "name": p.name,
                "designation": p.designation,
                "background": p.background,
                "pre_ipo_holding_pct": p.pre_ipo_holding_pct,
                "post_ipo_holding_pct": p.post_ipo_holding_pct,
                "pledged_pct": p.pledged_pct,
                "source": p.source,
                "page_ref": p.page_ref,
            }
            for p in promoters
        ],
        "offer_documents": [
            {
                "id": d.id,
                "doc_type": d.doc_type,
                "title": d.title,
                "source_name": d.source_name,
                "source_url": d.source_url,
                "filing_date": d.filing_date,
                "page_count": d.page_count,
                "extraction_status": d.extraction_status,
                "extraction_method": d.extraction_method,
                "retrieved_at": utc_iso(d.retrieved_at),
            }
            for d in docs
        ],
        "financial_statements": [
            {
                "period_label": s.period_label,
                "period_months": s.period_months,
                "statement_basis": s.statement_basis,
                "original_unit": s.original_unit,
                "normalized_unit": s.normalized_unit,
                "revenue_ops": s.revenue_ops,
                "other_income": s.other_income,
                "ebitda": s.ebitda,
                "pat": s.pat,
                "net_worth": s.net_worth,
                "total_debt": s.total_debt,
                "operating_cash_flow": s.operating_cash_flow,
                "eps_diluted": s.eps_diluted,
                "nav_per_share": s.nav_per_share,
                "is_reported": s.is_reported,
                "source_doc": s.source_doc,
                "page_ref": s.page_ref,
            }
            for s in stmts
        ],
        "financial_ratios": [
            {
                "period_label": r.period_label,
                "statement_basis": r.statement_basis,
                "revenue_growth_yoy_pct": r.revenue_growth_yoy_pct,
                "revenue_cagr_3y_pct": r.revenue_cagr_3y_pct,
                "ebitda_margin_pct": r.ebitda_margin_pct,
                "pat_margin_pct": r.pat_margin_pct,
                "roe_pct": r.roe_pct,
                "roce_pct": r.roce_pct,
                "debt_to_equity": r.debt_to_equity,
                "current_ratio": r.current_ratio,
                "ocf_to_pat_ratio": r.ocf_to_pat_ratio,
                "quality_signals": r.quality_signals_json,
                "calculation_notes": r.calculation_notes,
            }
            for r in ratios
        ],
        "valuation": {
            "basis_price": val.basis_price,
            "market_cap_cr": val.market_cap_cr,
            "enterprise_value_cr": val.enterprise_value_cr,
            "pe_ratio": val.pe_ratio,
            "pb_ratio": val.pb_ratio,
            "ev_ebitda": val.ev_ebitda,
            "price_to_sales": val.price_to_sales,
            "peer_median_pe": val.peer_median_pe,
            "peer_median_pb": val.peer_median_pb,
            "peers": val.peers_json or [],
            "peer_match_quality": (val.calculations_json or {}).get("peer_match_quality"),
            "primary_metric": (val.calculations_json or {}).get("primary_metric"),
            "peer_median_check": (val.calculations_json or {}).get("peer_median_check"),
            "verdict": val.verdict,
            "reasoning": val.reasoning,
            "calculations": val.calculations_json,
        }
        if val
        else None,
        "governance_risks": [
            {
                "id": r.id,
                "category": r.category,
                "severity": r.severity,
                "title": r.title,
                "description": r.description,
                "triggers_override": r.triggers_override,
                "source_doc": r.source_doc,
                "page_ref": r.page_ref,
            }
            for r in risks
        ],
        "subscription_history": [
            {
                "recorded_at": utc_iso(s.recorded_at),
                "qib_x": s.qib_x,
                "nii_x": s.nii_x,
                "bnii_x": s.bnii_x,
                "snii_x": s.snii_x,
                "retail_x": s.retail_x,
                "employee_x": s.employee_x,
                "total_x": s.total_x,
                "source": s.source,
            }
            for s in subs
        ],
        "score_breakdown": {
            "final_score": score.final_score,
            "raw_total_score": score.raw_total_score,
            "classification": score.classification,
            "board_config": score.board_config,
            "horizon_profile": score.horizon_profile or "BALANCED",
            "weights_used": (score.breakdown_json or {}).get("weights_used"),
            "financial_score": score.financial_score,
            "business_score": score.business_score,
            "valuation_score": score.valuation_score,
            "structure_score": score.structure_score,
            "governance_score": score.governance_score,
            "market_subscription_score": score.market_subscription_score,
            "risk_override_triggered": score.risk_override_triggered,
            "risk_override_reason": score.risk_override_reason,
            "breakdown": score.breakdown_json,
            "computed_at": utc_iso(score.computed_at),
        }
        if score
        else None,
        "score_changelog": [
            {
                "id": c.id,
                "horizon_profile": c.horizon_profile,
                "previous_final_score": c.previous_final_score,
                "new_final_score": c.new_final_score,
                "previous_classification": c.previous_classification,
                "new_classification": c.new_classification,
                "deltas": c.deltas_json,
                "trigger_reason": c.trigger_reason,
                "changed_at": utc_iso(c.changed_at),
            }
            for c in changelogs
        ],
        "prediction": {
            "is_available": pred.is_available,
            "status_message": pred.status_message,
            "model_version": pred.model_version,
            "training_period": pred.training_period,
            "sample_count": pred.sample_count,
            "prob_above_issue": pred.prob_above_issue,
            "prob_gain_5pct": pred.prob_gain_5pct,
            "prob_gain_10pct": pred.prob_gain_10pct,
            "prob_below_issue": pred.prob_below_issue,
            "expected_return_pct": pred.expected_return_pct,
            "bear_return_pct": pred.bear_return_pct,
            "base_return_pct": pred.base_return_pct,
            "bull_return_pct": pred.bull_return_pct,
            "confidence_score": pred.confidence_score,
            "validation_metrics": pred.validation_metrics_json,
        }
        if pred
        else {"is_available": False, "status_message": "Prediction unavailable — insufficient validated data."},
        "research_report": {
            "verdict": rep.verdict,
            "model_used": rep.model_used,
            "gemini_status": rep.gemini_status,
            "data_version": rep.data_version,
            "executive_summary": rep.executive_summary,
            "long_term_view": rep.long_term_view,
            "listing_gain_view": rep.listing_gain_view,
            "sections": rep.sections_json,
            "citations": rep.citations_json,
            "markdown_body": rep.markdown_body,
            "updated_at": utc_iso(rep.updated_at),
        }
        if rep
        else None,
        "historical_performance": {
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
            "source": hp.source,
        }
        if hp
        else None,
        "allotment_analysis": allotment,
    }


@router.post("/{ipo_id}/analyze")
def analyze_single_ipo(
    ipo_id: int,
    download_docs: bool = True,
    horizon_profile: Optional[str] = Query(default=None),
    force_ai: bool = Query(default=True),
    db: Session = Depends(get_db),
):
    ipo = db.query(IPO).filter(IPO.id == ipo_id).first()
    if not ipo:
        raise HTTPException(status_code=404, detail="IPO not found")
    runner = AnalysisPipelineRunner(db, horizon_profile=horizon_profile)
    return runner.run_for_ipo(ipo, download_docs=download_docs, force_ai=force_ai)


@router.post("/{ipo_id}/chat")
def chat_about_ipo(
    ipo_id: int,
    payload: IPOChatRequest,
    db: Session = Depends(get_db),
):
    """
    Answers user follow-up questions about a specific IPO strictly from its verified <DATA> context
    using Gemini (with deterministic master-rule guardrails and post-generation checks).
    """
    ipo = db.query(IPO).filter(IPO.id == ipo_id).first()
    if not ipo:
        raise HTTPException(status_code=404, detail="IPO not found")

    context_payload = AnalysisPipelineRunner.build_ipo_chat_payload(db, ipo)
    return GeminiAnalyzer().answer_ipo_question(
        context_payload=context_payload,
        question=payload.question,
        history=payload.history,
    )
