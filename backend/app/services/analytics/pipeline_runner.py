from __future__ import annotations

from datetime import datetime, timedelta, timezone
import gc
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.core.logging import logger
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
    MarketIndicator,
    OfferDocument,
    Promoter,
    ScoreChangelog,
    SubscriptionHistory,
    User,
    ValuationMetric,
)
from app.services.analytics.allotment import compute_allotment_analysis
from app.services.analytics.financials import FinancialAnalysisEngine
from app.services.analytics.reconciliation import derive_ipo_status, run_consistency_checks
from app.services.analytics.scoring import HORIZON_PROFILES, IPOScoringEngine, analyze_subscription_trend
from app.services.analytics.valuation import ValuationEngine
from app.services.ml.predictor import ListingPredictor
from app.services.notifications.alert_service import AlertService
from app.services.prospectus.downloader import ProspectusDownloader
from app.services.prospectus.gemini_analyzer import GeminiAnalyzer
from app.services.prospectus.pdf_extractor import ProspectusExtractor, normalize_to_crores


class AnalysisPipelineRunner:
    """Connects prospectus download -> PDF/OCR extraction -> Gemini -> financials -> valuation -> score -> prediction -> 15-section report."""

    def __init__(
        self,
        db: Session,
        weights: Optional[Dict[str, float]] = None,
        horizon_profile: Optional[str] = None,
    ) -> None:
        self.db = db
        if horizon_profile is None and weights is None:
            u = db.query(User).order_by(User.id.asc()).first()
            prefs = (u.preferences_json or {}) if u else {}
            horizon_profile = prefs.get("horizon_profile", "BALANCED")
            if horizon_profile == "CUSTOM" and prefs.get("scoring_weights"):
                weights = prefs["scoring_weights"]
        self.horizon_profile = (horizon_profile or "BALANCED").upper()
        self.weights = weights or HORIZON_PROFILES.get(self.horizon_profile, HORIZON_PROFILES["BALANCED"])
        self.downloader = ProspectusDownloader()
        self.extractor = ProspectusExtractor()
        self.gemini = GeminiAnalyzer()
        self.fin_engine = FinancialAnalysisEngine(db)
        self.val_engine = ValuationEngine(db)
        self.score_engine = IPOScoringEngine(db, custom_weights=weights, horizon_profile=self.horizon_profile)
        self.predictor = ListingPredictor(db)
        self.alerts = AlertService(db)

    def run_for_ipo(
        self, ipo: IPO, download_docs: bool = True, force_ai: bool = False, ai_synthesis: bool = True
    ) -> Dict[str, Any]:
        company = self.db.query(Company).filter(Company.id == ipo.company_id).first()
        docs: List[OfferDocument] = (
            self.db.query(OfferDocument).filter(OfferDocument.ipo_id == ipo.id).all()
        )

        extracted_sections: Dict[str, str] = {}
        extracted_tables: List[Dict[str, Any]] = []
        primary_doc_label = "Exchange Disclosure"
        newly_extracted = False

        # 1. Download & Extract Offer Documents (extract ONE primary prospectus cleanly; avoid duplicate RHP parsing)
        priority = {"RHP": 0, "FINAL_PROSPECTUS": 1, "DRHP": 2, "RATIOS_BASIS": 3, "ANCHOR": 4, "ADDENDUM": 5}
        docs_sorted = sorted(docs, key=lambda d: priority.get(d.doc_type, 9))
        primary_types = {"RHP", "FINAL_PROSPECTUS", "DRHP"}
        primary_extracted = any(
            d.doc_type in primary_types and d.extraction_status in {"EXTRACTED", "OCR_EXTRACTED"}
            for d in docs_sorted
        )

        for doc in docs_sorted:
            is_primary = doc.doc_type in primary_types
            has_fin_now = self.db.query(FinancialStatement).filter(FinancialStatement.ipo_id == ipo.id).count() > 0

            # Skip redundant duplicate RHP/DRHP copies once a primary prospectus is extracted
            if is_primary and primary_extracted and doc.extraction_status == "PENDING":
                doc.extraction_status = "SKIPPED_DUPLICATE"
                doc.extraction_log = "Redundant prospectus copy skipped after primary extraction"
                continue

            # Only fetch small RATIOS_BASIS when primary failed/missing or financials still missing; skip ANCHOR/ADDENDUM PDFs
            if not is_primary and not (doc.doc_type == "RATIOS_BASIS" and (not primary_extracted or not has_fin_now)):
                continue

            file_exists = bool(doc.local_path and Path(doc.local_path).exists())
            need_download = download_docs and doc.source_url and (
                doc.extraction_status == "PENDING" or (not file_exists and is_primary and not has_fin_now)
            )
            if need_download:
                try:
                    local_path, size_b, sha = self.downloader.download_document(ipo.slug, doc.doc_type, doc.source_url)
                    doc.file_size_bytes = size_b
                    doc.sha256_hash = sha
                    if local_path:
                        doc.local_path = str(local_path)
                        doc.extraction_status = "DOWNLOADED"
                        file_exists = True
                    else:
                        doc.extraction_status = "FAILED"
                        doc.extraction_log = "URL did not resolve to a direct PDF/ZIP archive"
                except Exception as exc:
                    doc.extraction_status = "FAILED"
                    doc.extraction_log = str(exc)[:500]
                    logger.warning(f"Document download failed for {ipo.company_name} ({doc.doc_type}): {exc}")

            # Extract when newly DOWNLOADED, or re-extract RHP/DRHP if no financial statements were saved yet
            should_extract = file_exists and (
                doc.extraction_status == "DOWNLOADED"
                or (force_ai and not has_fin_now and is_primary)
                or (not has_fin_now and is_primary and doc.extraction_status == "EXTRACTED")
            )
            if should_extract:
                try:
                    res = self.extractor.extract_pdf_isolated(Path(doc.local_path), max_pages_scan=65)
                    doc.page_count = res.get("page_count")
                    doc.extraction_method = res.get("extraction_method")
                    doc.extraction_status = "OCR_EXTRACTED" if res.get("ocr_pages_used", 0) > 0 else "EXTRACTED"
                    doc.extracted_sections_json = res.get("deterministic_facts")
                    primary_doc_label = f"{doc.doc_type} ({doc.source_name})"
                    newly_extracted = True
                    if is_primary:
                        primary_extracted = True

                    for k, v in (res.get("sections") or {}).items():
                        if v:
                            extracted_sections[k] = (extracted_sections.get(k, "") + "\n" + v)[:25000]
                    extracted_tables.extend(res.get("tables") or [])

                    # Apply deterministic prospectus facts if missing
                    det = res.get("deterministic_facts") or {}
                    if det.get("fresh_issue_cr") and ipo.fresh_issue_cr is None:
                        ipo.fresh_issue_cr = det["fresh_issue_cr"]
                    if det.get("ofs_cr") and ipo.ofs_cr is None:
                        ipo.ofs_cr = det["ofs_cr"]
                    if det.get("use_of_proceeds") and not ipo.use_of_proceeds_json:
                        ipo.use_of_proceeds_json = det["use_of_proceeds"]
                    if (det.get("eps_reported") or det.get("nav_reported") or det.get("ronw_reported_pct")) and not self.db.query(FinancialStatement).filter(FinancialStatement.ipo_id == ipo.id).first():
                        self.db.add(
                            FinancialStatement(
                                ipo_id=ipo.id,
                                period_label="Latest Reported",
                                statement_basis="CONSOLIDATED",
                                original_unit=det.get("unit_detected", "INR_CRORE"),
                                normalized_unit="INR_CRORE",
                                eps_diluted=det.get("eps_reported"),
                                nav_per_share=det.get("nav_reported"),
                                ronw_reported_pct=det.get("ronw_reported_pct"),
                                is_reported=True,
                                source_doc=doc.title,
                                page_ref="Basis for Issue Price / OCR",
                            )
                        )
                except Exception as exc:
                    doc.extraction_log = f"Extraction error: {exc}"
                    logger.warning(f"PDF extraction failed for {doc.local_path}: {exc}")

            if primary_extracted and is_primary and extracted_sections:
                # Mark any remaining pending duplicates in same pass and stop double-parsing
                for rem in docs_sorted:
                    if rem is not doc and rem.doc_type in primary_types and rem.extraction_status == "PENDING":
                        rem.extraction_status = "SKIPPED_DUPLICATE"
                        rem.extraction_log = "Redundant prospectus copy skipped after primary extraction"
                break

        gc.collect()

        if ipo.fresh_issue_cr is not None and ipo.ofs_cr is not None and (ipo.fresh_issue_cr + ipo.ofs_cr) > 0:
            ipo.ofs_pct = round(ipo.ofs_cr / (ipo.fresh_issue_cr + ipo.ofs_cr) * 100.0, 2)
        elif ipo.issue_type:
            it = ipo.issue_type.lower()
            if "offer for sale" in it and "fresh" not in it:
                ipo.ofs_pct = 100.0
            elif "fresh" in it and "offer for sale" not in it:
                ipo.ofs_pct = 0.0

        # 2. Gemini Deep Prospectus Extraction (if API key is configured & text exists)
        if extracted_sections and self.gemini.is_configured:
            gem_res = self.gemini.extract_prospectus_intelligence(
                ipo.company_name, extracted_sections, extracted_tables, primary_doc_label
            )
            gdata = gem_res.get("data")
            if isinstance(gdata, dict):
                self._apply_gemini_extraction(ipo, company, gdata, primary_doc_label)

        self.db.flush()

        # 3. Financial Analysis
        latest_ratio = self.fin_engine.analyze_ipo_financials(ipo)

        # 4. Valuation Analysis
        val = self.val_engine.evaluate_ipo_valuation(ipo, company.sector if company else None)

        # 5. Transparent Scoring
        score = self.score_engine.score_ipo(ipo)

        # 6. Statistical Listing Prediction
        pred = self.predictor.predict_for_ipo(ipo)

        # 7. Reconciliation & Completeness Checks + Deterministic Verdict
        stmts_all = self.db.query(FinancialStatement).filter(FinancialStatement.ipo_id == ipo.id).all()
        subs_all = (
            self.db.query(SubscriptionHistory)
            .filter(SubscriptionHistory.ipo_id == ipo.id)
            .order_by(SubscriptionHistory.recorded_at.asc())
            .all()
        )
        recon = run_consistency_checks(ipo, stmts_all, val, subs_all[-1] if subs_all else None, docs)
        sub_trend_note, sub_trend_flags = analyze_subscription_trend(subs_all, ipo)

        if score.risk_override_triggered or score.final_score < 50:
            det_verdict = "Avoid (Screen Band)"
        elif recon["verdict_suppressed"]:
            det_verdict = "Watchlist (Data Incomplete)"
        elif score.final_score >= 85 and val.verdict in {"Attractive", "Fairly Valued"}:
            det_verdict = "High Priority (Screen Band)"
        elif score.final_score >= 75 and val.verdict in {"Attractive", "Fairly Valued"}:
            det_verdict = "Strong Candidate (Screen Band)"
        elif score.final_score >= 65:
            det_verdict = "Watchlist (Screen Band)"
        else:
            det_verdict = "Weak (Screen Band)"

        # 8. 15-Section AI Research Report (LLM strictly explains structured data; deterministic score & verdict)
        mkt = (
            self.db.query(MarketIndicator)
            .filter(MarketIndicator.index_symbol == "^NSEI")
            .order_by(MarketIndicator.trade_date.desc())
            .first()
        )
        risks = self.db.query(GovernanceRisk).filter(GovernanceRisk.ipo_id == ipo.id).all()
        promoters = (
            self.db.query(Promoter).filter(Promoter.company_id == ipo.company_id).all()
            if ipo.company_id
            else []
        )
        ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
        data_version_id = f"ipo-{ipo.id}-v{int(ist_now.timestamp())}"
        as_of_ist = ist_now.strftime("%Y-%m-%d %H:%M:%S IST")

        raw_factors = (score.breakdown_json or {}).get("factors", {})
        sub_scores_map = {
            fk: {
                "score": fv.get("score"),
                "max": fv.get("max"),
                "status": fv.get("status"),
                "reasons": fv.get("notes") or [],
            }
            for fk, fv in raw_factors.items()
        }
        latest_sub_row = subs_all[-1] if subs_all else None

        context_payload = {
            "data_version": data_version_id,
            "as_of": as_of_ist,
            "active_profile": score.horizon_profile or self.horizon_profile,
            "weights": self.weights,
            "issue_details": {
                "company_name": ipo.company_name,
                "symbol_nse": ipo.symbol_nse,
                "board_type": ipo.board_type,
                "status": derive_ipo_status(ipo),
                "issue_type": ipo.issue_type,
                "price_band_low": ipo.price_band_low,
                "price_band_high": ipo.price_band_high,
                "issue_price": ipo.issue_price,
                "lot_size": ipo.lot_size,
                "min_investment": ipo.min_investment,
                "total_issue_size_cr": ipo.total_issue_size_cr,
                "fresh_issue_cr": ipo.fresh_issue_cr,
                "ofs_cr": ipo.ofs_cr,
                "ofs_pct": ipo.ofs_pct,
                "use_of_proceeds": ipo.use_of_proceeds_json,
                "sector": company.sector if company else None,
                "industry": company.industry if company else None,
                "primary_source": ipo.primary_source,
            },
            "business_summary": company.business_summary if company else None,
            "business_profile": company.business_profile_json if company else None,
            "financial_tables": [
                {
                    "period_label": st.period_label,
                    "period_months": st.period_months,
                    "statement_basis": st.statement_basis,
                    "revenue_ops_cr": st.revenue_ops,
                    "other_income_cr": st.other_income,
                    "ebitda_cr": st.ebitda,
                    "pat_cr": st.pat,
                    "net_worth_cr": st.net_worth,
                    "total_debt_cr": st.total_debt,
                    "operating_cash_flow_cr": st.operating_cash_flow,
                    "eps_diluted": st.eps_diluted,
                    "nav_per_share": st.nav_per_share,
                    "page_ref": st.page_ref,
                }
                for st in stmts_all
            ],
            "latest_ratios": {
                "roe_pct": latest_ratio.roe_pct if latest_ratio else None,
                "roce_pct": latest_ratio.roce_pct if latest_ratio else None,
                "pat_margin_pct": latest_ratio.pat_margin_pct if latest_ratio else None,
                "ebitda_margin_pct": latest_ratio.ebitda_margin_pct if latest_ratio else None,
                "debt_to_equity": latest_ratio.debt_to_equity if latest_ratio else None,
                "revenue_growth_yoy_pct": latest_ratio.revenue_growth_yoy_pct if latest_ratio else None,
                "revenue_cagr_3y_pct": latest_ratio.revenue_cagr_3y_pct if latest_ratio else None,
                "ocf_to_pat_ratio": latest_ratio.ocf_to_pat_ratio if latest_ratio else None,
            } if latest_ratio else None,
            "peer_table": {
                "basis_price": val.basis_price,
                "pe_ratio": val.pe_ratio,
                "pb_ratio": val.pb_ratio,
                "ev_ebitda": val.ev_ebitda,
                "price_to_sales": val.price_to_sales,
                "peer_median_pe": val.peer_median_pe,
                "peer_median_pb": val.peer_median_pb,
                "peer_match_quality": (val.calculations_json or {}).get("peer_match_quality"),
                "primary_metric": (val.calculations_json or {}).get("primary_metric"),
                "verdict": val.verdict,
                "reasoning": val.reasoning,
                "peers": val.peers_json or [],
            },
            "sub_scores": sub_scores_map,
            "score": {
                "horizon_profile": score.horizon_profile,
                "weights_used": self.weights,
                "final_score": score.final_score,
                "max_total_score": 100,
                "classification": score.classification,
                "financial_score": score.financial_score,
                "business_score": score.business_score,
                "valuation_score": score.valuation_score,
                "structure_score": score.structure_score,
                "governance_score": score.governance_score,
                "market_subscription_score": score.market_subscription_score,
                "risk_override_triggered": score.risk_override_triggered,
                "risk_override_reason": score.risk_override_reason,
            },
            "verdict_band": score.classification,
            "verdict": det_verdict,
            "category_subscription": {
                "latest": {
                    "qib_x": ipo.latest_sub_qib,
                    "nii_x": ipo.latest_sub_nii,
                    "retail_x": ipo.latest_sub_retail,
                    "total_x": ipo.latest_sub_total,
                },
                "quotas": latest_sub_row.raw_categories_json if latest_sub_row else [],
                "snapshots_count": len(subs_all),
                "trend_note": f"{sub_trend_note} {'; '.join(sub_trend_flags)}".strip(),
            },
            "governance_flags": {
                "promoters": [
                    {
                        "name": pr.name,
                        "pre_ipo_holding_pct": pr.pre_ipo_holding_pct,
                        "post_ipo_holding_pct": pr.post_ipo_holding_pct,
                        "pledged_pct": pr.pledged_pct,
                        "page_ref": pr.page_ref,
                    }
                    for pr in promoters
                ],
                "risks": [
                    {
                        "category": r.category,
                        "severity": r.severity,
                        "title": r.title,
                        "description": r.description,
                        "triggers_override": r.triggers_override,
                        "page_ref": r.page_ref,
                    }
                    for r in risks
                ],
            },
            "document_status": [
                {
                    "doc_type": d.doc_type,
                    "source_name": d.source_name,
                    "title": d.title,
                    "extraction_status": d.extraction_status,
                    "page_count": d.page_count,
                }
                for d in docs
            ],
            "completeness": recon,
            "prediction": (
                {
                    "is_available": True,
                    "status_message": pred.status_message,
                    "prob_above_issue_pct": pred.prob_above_issue,
                    "expected_return_pct": pred.expected_return_pct,
                    "bear_return_pct": pred.bear_return_pct,
                    "bull_return_pct": pred.bull_return_pct,
                }
                if pred.is_available
                else None
            ),
            "market": {
                "regime": mkt.regime if mkt else "SIDEWAYS",
                "nifty50_20d_ret_pct": mkt.return_20d_pct if mkt else None,
            },
        }

        fingerprint_basis = {
            "active_profile": context_payload["active_profile"],
            "issue_details": context_payload["issue_details"],
            "sub_scores": context_payload["sub_scores"],
            "score": context_payload["score"],
            "verdict": det_verdict,
            "category_subscription": context_payload["category_subscription"],
            "financial_tables": context_payload["financial_tables"],
            "peer_table": context_payload["peer_table"],
            "governance_flags": context_payload["governance_flags"],
            "document_status": context_payload["document_status"],
            "completeness_pct": recon.get("completeness_pct"),
            "prediction": context_payload["prediction"],
        }
        data_fingerprint = hashlib.sha256(
            json.dumps(fingerprint_basis, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        data_version_id = f"ipo-{ipo.id}-{data_fingerprint[:10]}"
        context_payload["data_version"] = data_version_id

        existing_rep = (
            self.db.query(AIResearchReport)
            .filter(AIResearchReport.ipo_id == ipo.id)
            .order_by(AIResearchReport.id.desc())
            .first()
        )
        same_snapshot = bool(existing_rep and existing_rep.data_fingerprint == data_fingerprint)
        if existing_rep and same_snapshot and not newly_extracted and not force_ai and (
            existing_rep.gemini_status == "GENERATED_GEMINI" or not ai_synthesis
        ):
            self.alerts.evaluate_ipo_alerts(ipo, score)
            ipo.last_analyzed_at = datetime.now(timezone.utc)
            self.db.commit()
            return {
                "ipo_id": ipo.id,
                "company_name": ipo.company_name,
                "score": score.final_score,
                "classification": score.classification,
                "verdict": existing_rep.verdict,
                "gemini_status": existing_rep.gemini_status,
                "data_version": existing_rep.data_version,
            }

        if not ai_synthesis:
            rep_data = self.gemini._deterministic_report(
                context_payload,
                deterministic_verdict=det_verdict,
                gemini_status="DETERMINISTIC_FAST_SYNC (AI enrichment queued in background)",
            )
        else:
            rep_data = self.gemini.generate_15_section_report(context_payload, deterministic_verdict=det_verdict)
        self.db.query(AIResearchReport).filter(AIResearchReport.ipo_id == ipo.id).delete()
        sections_dict = rep_data.get("sections") or {}
        md_lines = [
            f"# {ipo.company_name} — IPO Research Report\n",
            f"**Profile:** {rep_data.get('profile', self.horizon_profile)} | **Score:** {score.final_score}/100 ({score.classification}) | **Verdict:** {rep_data.get('verdict', 'WATCH')}\n",
        ]
        if rep_data.get("data_limitations"):
            md_lines.append(f"**Data limitations:** {'; '.join(rep_data['data_limitations'])}\n")
        for k, v in sections_dict.items():
            head = k.split("_", 1)[-1] if k.split("_", 1)[0].isdigit() else k
            title = head.replace("_", " ").title()
            md_lines.append(f"## {title}\n{v}\n")

        self.db.add(
            AIResearchReport(
                ipo_id=ipo.id,
                model_used=rep_data.get("model_used", "deterministic-rule-engine"),
                gemini_status=rep_data.get("gemini_status", "DETERMINISTIC_FALLBACK"),
                data_version=rep_data.get("data_version") or data_version_id,
                data_fingerprint=data_fingerprint,
                verdict=rep_data.get("verdict", "Watchlist (Screen Band)"),
                long_term_view=rep_data.get("long_term_view"),
                listing_gain_view=rep_data.get("listing_gain_view"),
                sections_json=sections_dict,
                citations_json=rep_data.get("citations"),
                executive_summary=rep_data.get("executive_summary"),
                markdown_body="\n".join(md_lines),
            )
        )

        # 8. Alerts
        self.alerts.evaluate_ipo_alerts(ipo, score)
        ipo.last_analyzed_at = datetime.now(timezone.utc)
        self.db.commit()

        return {
            "ipo_id": ipo.id,
            "company_name": ipo.company_name,
            "score": score.final_score,
            "classification": score.classification,
            "verdict": rep_data.get("verdict"),
            "gemini_status": rep_data.get("gemini_status"),
            "data_version": data_version_id,
        }

    @staticmethod
    def build_ipo_chat_payload(db: Session, ipo: IPO) -> Dict[str, Any]:
        """Builds the complete single-source <DATA> JSON payload for IPO interactive Q&A."""
        company = db.query(Company).filter(Company.id == ipo.company_id).first()
        promoters = (
            db.query(Promoter).filter(Promoter.company_id == ipo.company_id).all()
            if ipo.company_id
            else []
        )
        docs = db.query(OfferDocument).filter(OfferDocument.ipo_id == ipo.id).all()
        stmts = db.query(FinancialStatement).filter(FinancialStatement.ipo_id == ipo.id).all()
        latest_ratio = db.query(FinancialRatio).filter(FinancialRatio.ipo_id == ipo.id).order_by(FinancialRatio.id.desc()).first()
        val = db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).order_by(ValuationMetric.id.desc()).first()
        risks = db.query(GovernanceRisk).filter(GovernanceRisk.ipo_id == ipo.id).all()
        subs = db.query(SubscriptionHistory).filter(SubscriptionHistory.ipo_id == ipo.id).order_by(SubscriptionHistory.recorded_at.asc()).all()
        score = db.query(IPOScore).filter(IPOScore.ipo_id == ipo.id).order_by(IPOScore.id.desc()).first()
        rep = db.query(AIResearchReport).filter(AIResearchReport.ipo_id == ipo.id).order_by(AIResearchReport.id.desc()).first()
        pred = db.query(ListingPrediction).filter(ListingPrediction.ipo_id == ipo.id).order_by(ListingPrediction.id.desc()).first()
        hp = db.query(HistoricalPerformance).filter(HistoricalPerformance.ipo_id == ipo.id).first()
        changelogs = db.query(ScoreChangelog).filter(ScoreChangelog.ipo_id == ipo.id).order_by(ScoreChangelog.id.desc()).limit(5).all()
        mkt = db.query(MarketIndicator).filter(MarketIndicator.index_symbol == "^NSEI").order_by(MarketIndicator.trade_date.desc()).first()

        recon = run_consistency_checks(ipo, stmts, val, subs[-1] if subs else None, docs)
        sub_note, sub_flags = analyze_subscription_trend(subs, ipo)
        allotment = compute_allotment_analysis(ipo, pred)
        ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
        as_of_ist = ist_now.strftime("%Y-%m-%d %H:%M:%S IST")

        active_profile = (score.horizon_profile if score else None) or "BALANCED"
        weights_used = (score.breakdown_json or {}).get("weights_used") if score else HORIZON_PROFILES.get(active_profile)
        raw_factors = (score.breakdown_json or {}).get("factors", {}) if score else {}
        sub_scores_map = {
            fk: {
                "score": fv.get("score"),
                "max": fv.get("max"),
                "status": fv.get("data_status") or fv.get("status"),
                "reasons": fv.get("notes") or [],
            }
            for fk, fv in raw_factors.items()
        }
        verdict_label = (rep.verdict if rep else None) or (score.classification if score else "Watchlist (Screen Band)")
        data_ver = (rep.data_version if rep and rep.data_version else None) or f"ipo-{ipo.id}-live"

        return {
            "data_version": data_ver,
            "as_of": as_of_ist,
            "active_profile": active_profile,
            "weights": weights_used,
            "issue_details": {
                "company_name": ipo.company_name,
                "symbol_nse": ipo.symbol_nse,
                "board_type": ipo.board_type,
                "status": derive_ipo_status(ipo),
                "issue_type": ipo.issue_type,
                "open_date": str(ipo.open_date) if ipo.open_date else None,
                "close_date": str(ipo.close_date) if ipo.close_date else None,
                "listing_date": str(ipo.listing_date) if ipo.listing_date else None,
                "price_band_low": ipo.price_band_low,
                "price_band_high": ipo.price_band_high,
                "issue_price": ipo.issue_price,
                "lot_size": ipo.lot_size,
                "min_investment": ipo.min_investment,
                "total_issue_size_cr": ipo.total_issue_size_cr,
                "fresh_issue_cr": ipo.fresh_issue_cr,
                "ofs_cr": ipo.ofs_cr,
                "ofs_pct": ipo.ofs_pct,
                "use_of_proceeds": ipo.use_of_proceeds_json,
                "sector": company.sector if company else None,
                "industry": company.industry if company else None,
                "registrar_name": ipo.registrar_name,
                "lead_managers": ipo.lead_managers_json or [],
                "primary_source": ipo.primary_source,
            },
            "business_summary": company.business_summary if company else None,
            "business_profile": company.business_profile_json if company else None,
            "financial_tables": [
                {
                    "period_label": st.period_label,
                    "period_months": st.period_months,
                    "statement_basis": st.statement_basis,
                    "revenue_ops_cr": st.revenue_ops,
                    "other_income_cr": st.other_income,
                    "ebitda_cr": st.ebitda,
                    "pat_cr": st.pat,
                    "net_worth_cr": st.net_worth,
                    "total_debt_cr": st.total_debt,
                    "operating_cash_flow_cr": st.operating_cash_flow,
                    "eps_diluted": st.eps_diluted,
                    "nav_per_share": st.nav_per_share,
                    "page_ref": st.page_ref,
                }
                for st in stmts
            ],
            "latest_ratios": {
                "roe_pct": latest_ratio.roe_pct if latest_ratio else None,
                "roce_pct": latest_ratio.roce_pct if latest_ratio else None,
                "pat_margin_pct": latest_ratio.pat_margin_pct if latest_ratio else None,
                "ebitda_margin_pct": latest_ratio.ebitda_margin_pct if latest_ratio else None,
                "debt_to_equity": latest_ratio.debt_to_equity if latest_ratio else None,
                "revenue_growth_yoy_pct": latest_ratio.revenue_growth_yoy_pct if latest_ratio else None,
                "revenue_cagr_3y_pct": latest_ratio.revenue_cagr_3y_pct if latest_ratio else None,
                "ocf_to_pat_ratio": latest_ratio.ocf_to_pat_ratio if latest_ratio else None,
            } if latest_ratio else None,
            "peer_table": {
                "basis_price": val.basis_price if val else None,
                "pe_ratio": val.pe_ratio if val else None,
                "pb_ratio": val.pb_ratio if val else None,
                "ev_ebitda": val.ev_ebitda if val else None,
                "price_to_sales": val.price_to_sales if val else None,
                "peer_median_pe": val.peer_median_pe if val else None,
                "peer_median_pb": val.peer_median_pb if val else None,
                "peer_match_quality": (val.calculations_json or {}).get("peer_match_quality") if val else None,
                "primary_metric": (val.calculations_json or {}).get("primary_metric") if val else None,
                "peer_median_check": (val.calculations_json or {}).get("peer_median_check") if val else None,
                "verdict": val.verdict if val else "UNAVAILABLE",
                "reasoning": val.reasoning if val else None,
                "peers": (val.peers_json or []) if val else [],
            },
            "sub_scores": sub_scores_map,
            "score": {
                "horizon_profile": active_profile,
                "weights_used": weights_used,
                "final_score": score.final_score if score else None,
                "max_total_score": 100,
                "classification": score.classification if score else None,
                "financial_score": score.financial_score if score else None,
                "business_score": score.business_score if score else None,
                "valuation_score": score.valuation_score if score else None,
                "structure_score": score.structure_score if score else None,
                "governance_score": score.governance_score if score else None,
                "market_subscription_score": score.market_subscription_score if score else None,
                "risk_override_triggered": score.risk_override_triggered if score else False,
                "risk_override_reason": score.risk_override_reason if score else None,
            },
            "score_changelog": [
                {
                    "previous_final_score": c.previous_final_score,
                    "new_final_score": c.new_final_score,
                    "deltas": c.deltas_json,
                    "trigger_reason": c.trigger_reason,
                }
                for c in changelogs
            ],
            "verdict_band": score.classification if score else "Unscored",
            "verdict": verdict_label,
            "category_subscription": {
                "latest": {
                    "qib_x": ipo.latest_sub_qib,
                    "nii_x": ipo.latest_sub_nii,
                    "retail_x": ipo.latest_sub_retail,
                    "total_x": ipo.latest_sub_total,
                },
                "quotas": subs[-1].raw_categories_json if subs else [],
                "snapshots_count": len(subs),
                "trend_note": f"{sub_note} {'; '.join(sub_flags)}".strip(),
            },
            "allotment_analysis": {
                "min_investment": allotment.get("min_investment"),
                "estimated_retail_allotment_prob_pct": allotment.get("estimated_retail_allotment_prob_pct"),
                "allotment_probability_note": allotment.get("allotment_probability_note"),
                "conditional_outcomes": allotment.get("conditional_outcomes"),
            },
            "governance_flags": {
                "promoters": [
                    {
                        "name": pr.name,
                        "pre_ipo_holding_pct": pr.pre_ipo_holding_pct,
                        "post_ipo_holding_pct": pr.post_ipo_holding_pct,
                        "pledged_pct": pr.pledged_pct,
                        "page_ref": pr.page_ref,
                    }
                    for pr in promoters
                ],
                "risks": [
                    {
                        "category": r.category,
                        "severity": r.severity,
                        "title": r.title,
                        "description": r.description,
                        "triggers_override": r.triggers_override,
                        "page_ref": r.page_ref,
                    }
                    for r in risks
                ],
            },
            "document_status": [
                {
                    "doc_type": d.doc_type,
                    "source_name": d.source_name,
                    "title": d.title,
                    "extraction_status": d.extraction_status,
                    "page_count": d.page_count,
                }
                for d in docs
            ],
            "completeness": recon,
            "prediction": (
                {
                    "is_available": True,
                    "status_message": pred.status_message,
                    "prob_above_issue_pct": pred.prob_above_issue,
                    "prob_gain_5pct": pred.prob_gain_5pct,
                    "prob_gain_10pct": pred.prob_gain_10pct,
                    "prob_below_issue_pct": pred.prob_below_issue,
                    "expected_return_pct": pred.expected_return_pct,
                    "bear_return_pct": pred.bear_return_pct,
                    "bull_return_pct": pred.bull_return_pct,
                    "confidence_score": pred.confidence_score,
                    "confidence_definition": (pred.validation_metrics_json or {}).get("confidence_definition"),
                }
                if pred and pred.is_available
                else None
            ),
            "historical_performance": {
                "listing_date": str(hp.listing_date) if hp.listing_date else None,
                "listing_open_gain_pct": hp.listing_open_gain_pct,
                "listing_close_gain_pct": hp.listing_close_gain_pct,
                "return_30d_pct": hp.return_30d_pct,
                "current_return_pct": hp.current_return_pct,
            } if hp else None,
            "market": {
                "regime": mkt.regime if mkt else "SIDEWAYS",
                "nifty50_20d_ret_pct": mkt.return_20d_pct if mkt else None,
            },
            "report_summary": rep.executive_summary if rep else None,
        }

    def _apply_gemini_extraction(
        self, ipo: IPO, company: Optional[Company], gdata: Dict[str, Any], doc_label: str
    ) -> None:
        biz = gdata.get("business") or {}
        if company and biz:
            if biz.get("what_company_does"):
                company.business_summary = biz["what_company_does"]
            if biz.get("sector") and not company.sector:
                company.sector = biz["sector"]
            if biz.get("industry") and not company.industry:
                company.industry = biz["industry"]
            company.business_profile_json = biz

        for f in gdata.get("financials") or []:
            pl = f.get("period_label")
            if not pl:
                continue
            pl_u = pl.upper()
            p_months = 6 if ("6M" in pl_u or "H1" in pl_u or "H2" in pl_u) else (9 if "9M" in pl_u else (3 if ("3M" in pl_u or "Q" in pl_u) else 12))
            basis = f.get("statement_basis") or "CONSOLIDATED"
            exists = (
                self.db.query(FinancialStatement)
                .filter(
                    FinancialStatement.ipo_id == ipo.id,
                    FinancialStatement.period_label == pl,
                    FinancialStatement.statement_basis == basis,
                )
                .first()
            )
            if not exists:
                exists = FinancialStatement(
                    ipo_id=ipo.id,
                    period_label=pl,
                    period_months=p_months,
                    statement_basis=basis,
                    original_unit=f.get("original_unit") or "INR_CRORE",
                    normalized_unit="INR_CRORE",
                    source_doc=doc_label,
                    page_ref=f.get("page_ref"),
                )
                self.db.add(exists)
            exists.period_months = p_months
            if f.get("revenue_ops_cr") is not None:
                exists.revenue_ops = f.get("revenue_ops_cr")
            if f.get("other_income_cr") is not None:
                exists.other_income = f.get("other_income_cr")
            if f.get("ebitda_cr") is not None:
                exists.ebitda = f.get("ebitda_cr")
            if f.get("pat_cr") is not None:
                exists.pat = f.get("pat_cr")
            if f.get("net_worth_cr") is not None:
                exists.net_worth = f.get("net_worth_cr")
            if f.get("total_debt_cr") is not None:
                exists.total_debt = f.get("total_debt_cr")
            if f.get("operating_cash_flow_cr") is not None:
                exists.operating_cash_flow = f.get("operating_cash_flow_cr")
            if f.get("eps_diluted") is not None:
                exists.eps_diluted = f.get("eps_diluted")
            if f.get("nav_per_share") is not None:
                exists.nav_per_share = f.get("nav_per_share")

        gov = gdata.get("promoters_and_governance") or {}
        if company:
            for p in gov.get("promoters") or []:
                if not p.get("name"):
                    continue
                exists_p = (
                    self.db.query(Promoter)
                    .filter(Promoter.company_id == company.id, Promoter.name == p["name"])
                    .first()
                )
                if not exists_p:
                    self.db.add(
                        Promoter(
                            company_id=company.id,
                            name=p["name"],
                            designation=p.get("designation"),
                            background=p.get("background"),
                            pre_ipo_holding_pct=p.get("pre_ipo_holding_pct"),
                            post_ipo_holding_pct=p.get("post_ipo_holding_pct"),
                            pledged_pct=p.get("pledged_pct"),
                            source=doc_label,
                            page_ref=p.get("page_ref"),
                        )
                    )
        for rf in gov.get("red_flags") or []:
            if not rf.get("title"):
                continue
            exists_rf = (
                self.db.query(GovernanceRisk)
                .filter(GovernanceRisk.ipo_id == ipo.id, GovernanceRisk.title == rf["title"])
                .first()
            )
            if not exists_rf:
                self.db.add(
                    GovernanceRisk(
                        ipo_id=ipo.id,
                        category=rf.get("category") or "REGULATORY",
                        severity=rf.get("severity") or "MEDIUM",
                        title=rf["title"][:300],
                        description=rf.get("description") or rf["title"],
                        triggers_override=bool(rf.get("triggers_override", False)),
                        source_doc=doc_label,
                        page_ref=rf.get("page_ref"),
                    )
                )

        struct = gdata.get("ipo_structure") or {}
        if struct.get("fresh_issue_cr") is not None:
            ipo.fresh_issue_cr = struct["fresh_issue_cr"]
        if struct.get("ofs_cr") is not None:
            ipo.ofs_cr = struct["ofs_cr"]
        if struct.get("use_of_proceeds"):
            ipo.use_of_proceeds_json = struct["use_of_proceeds"]
