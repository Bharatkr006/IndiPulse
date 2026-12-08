from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.models import (
    Company,
    FinancialRatio,
    GovernanceRisk,
    IPO,
    IPOScore,
    MarketIndicator,
    OfferDocument,
    Promoter,
    ScoreChangelog,
    SubscriptionHistory,
    ValuationMetric,
)

HORIZON_PROFILES: Dict[str, Dict[str, float]] = {
    "BALANCED": {
        "financial": 25.0,
        "business": 20.0,
        "valuation": 15.0,
        "structure": 10.0,
        "governance": 15.0,
        "market_subscription": 15.0,
    },
    "LONG_TERM": {
        "financial": 30.0,
        "business": 25.0,
        "valuation": 20.0,
        "structure": 5.0,
        "governance": 15.0,
        "market_subscription": 5.0,
    },
    "LISTING_GAIN": {
        "financial": 15.0,
        "business": 10.0,
        "valuation": 20.0,
        "structure": 5.0,
        "governance": 15.0,
        "market_subscription": 35.0,
    },
}

DEFAULT_WEIGHTS = HORIZON_PROFILES["BALANCED"]


def analyze_subscription_trend(subs: List[SubscriptionHistory], ipo: IPO) -> Tuple[str, List[str]]:
    """
    Analyzes QIB, NII, Retail separately and tracks multi-day SubscriptionHistory trend.
    Flags last-day surges or retail-heavy / weak-QIB imbalances.
    """
    flags: List[str] = []
    if not subs:
        if ipo.latest_sub_total is None:
            return "No live subscription snapshots recorded yet", flags
        note = f"Total {ipo.latest_sub_total}x (QIB {ipo.latest_sub_qib or 'N/A'}x, NII {ipo.latest_sub_nii or 'N/A'}x, Retail {ipo.latest_sub_retail or 'N/A'}x)"
    else:
        ordered = sorted(subs, key=lambda s: s.recorded_at)
        latest = ordered[-1]
        note = f"Latest {latest.total_x or ipo.latest_sub_total or 'N/A'}x across {len(ordered)} snapshot(s)"
        if len(ordered) >= 2:
            prev_t = ordered[-2].total_x or 0.0
            curr_t = latest.total_x or 0.0
            if curr_t >= 5.0 and prev_t > 0 and ((curr_t - prev_t) / curr_t) >= 0.70:
                flags.append(f"Last-day surge detected ({prev_t:.1f}x -> {curr_t:.1f}x; treat overall multiple cautiously)")
        qib = latest.qib_x if latest.qib_x is not None else ipo.latest_sub_qib
        ret = latest.retail_x if latest.retail_x is not None else ipo.latest_sub_retail
        if ret is not None and ret >= 15.0 and (qib is not None and qib < 2.0):
            flags.append(f"Retail-heavy demand ({ret:.1f}x) with weak QIB participation ({qib:.1f}x)")
    return note, flags


class IPOScoringEngine:
    """
    Deterministic 100-point IPO Evaluation Framework:
    - Horizon profiles (LONG_TERM, LISTING_GAIN, BALANCED, CUSTOM)
    - Hard Governance Gates (cap & override)
    - 3-year trend scoring with gentle one-period anomaly handling
    - Explicit verified vs inferred provenance per sub-score
    - Zero GMP inputs (SEBI Nov 23, 2026 advisory)
    """

    def __init__(
        self,
        db: Session,
        custom_weights: Optional[Dict[str, float]] = None,
        horizon_profile: str = "BALANCED",
    ) -> None:
        self.db = db
        prof = horizon_profile.upper()
        if custom_weights:
            self.weights = custom_weights
            self.horizon_profile = "CUSTOM" if prof not in HORIZON_PROFILES else prof
        else:
            self.horizon_profile = prof if prof in HORIZON_PROFILES else "BALANCED"
            self.weights = HORIZON_PROFILES[self.horizon_profile].copy()

    @staticmethod
    def classify_score(score: float) -> str:
        if score >= 85:
            return "High Priority"
        if score >= 75:
            return "Strong Candidate"
        if score >= 65:
            return "Watchlist"
        if score >= 50:
            return "Weak"
        return "Avoid"

    def score_ipo(self, ipo: IPO, trigger_reason: Optional[str] = None) -> IPOScore:
        prev_score = (
            self.db.query(IPOScore)
            .filter(IPOScore.ipo_id == ipo.id)
            .order_by(IPOScore.id.desc())
            .first()
        )
        prev_snap = (
            {
                "horizon_profile": prev_score.horizon_profile,
                "classification": prev_score.classification,
                "final_score": prev_score.final_score,
                "financial": prev_score.financial_score,
                "business": prev_score.business_score,
                "valuation": prev_score.valuation_score,
                "structure": prev_score.structure_score,
                "governance": prev_score.governance_score,
                "market_subscription": prev_score.market_subscription_score,
            }
            if prev_score
            else None
        )
        self.db.query(IPOScore).filter(IPOScore.ipo_id == ipo.id).delete()

        company = self.db.query(Company).filter(Company.id == ipo.company_id).first()
        promoters = self.db.query(Promoter).filter(Promoter.company_id == ipo.company_id).all()
        ratios: List[FinancialRatio] = (
            self.db.query(FinancialRatio)
            .filter(FinancialRatio.ipo_id == ipo.id)
            .order_by(FinancialRatio.period_label.asc())
            .all()
        )
        val = (
            self.db.query(ValuationMetric)
            .filter(ValuationMetric.ipo_id == ipo.id)
            .order_by(ValuationMetric.id.desc())
            .first()
        )
        risks: List[GovernanceRisk] = (
            self.db.query(GovernanceRisk).filter(GovernanceRisk.ipo_id == ipo.id).all()
        )
        subs: List[SubscriptionHistory] = (
            self.db.query(SubscriptionHistory)
            .filter(SubscriptionHistory.ipo_id == ipo.id)
            .order_by(SubscriptionHistory.recorded_at.asc())
            .all()
        )
        docs = self.db.query(OfferDocument).filter(OfferDocument.ipo_id == ipo.id).all()
        mkt = (
            self.db.query(MarketIndicator)
            .filter(MarketIndicator.index_symbol == "^NSEI")
            .order_by(MarketIndicator.trade_date.desc())
            .first()
        )

        is_sme = ipo.board_type == "SME"
        breakdown: Dict[str, Any] = {
            "horizon_profile": self.horizon_profile,
            "weights_used": self.weights,
            "board_config": ipo.board_type,
            "factors": {},
        }

        fin_pts, fin_notes, fin_status = self._score_financials_trend(ratios, self.weights["financial"], is_sme)
        breakdown["factors"]["financial_strength"] = {
            "score": fin_pts, "max": self.weights["financial"], "data_status": fin_status, "notes": fin_notes
        }

        bus_pts, bus_notes, bus_status = self._score_business(company, ratios[-1] if ratios else None, self.weights["business"])
        breakdown["factors"]["business_quality"] = {
            "score": bus_pts, "max": self.weights["business"], "data_status": bus_status, "notes": bus_notes
        }

        val_pts, val_notes, val_status = self._score_valuation(val, self.weights["valuation"])
        breakdown["factors"]["valuation"] = {
            "score": val_pts, "max": self.weights["valuation"], "data_status": val_status, "notes": val_notes
        }

        str_pts, str_notes, str_status = self._score_structure(ipo, promoters, docs, self.weights["structure"], is_sme)
        breakdown["factors"]["ipo_structure"] = {
            "score": str_pts, "max": self.weights["structure"], "data_status": str_status, "notes": str_notes
        }

        gov_pts, gov_notes, override_triggered, override_reason, gov_status = self._score_governance(
            ipo, promoters, risks, self.weights["governance"], is_sme
        )
        breakdown["factors"]["governance_and_risk"] = {
            "score": gov_pts, "max": self.weights["governance"], "data_status": gov_status, "notes": gov_notes
        }

        ms_pts, ms_notes, ms_status = self._score_market_and_subscription(
            ipo, subs, mkt, self.weights["market_subscription"]
        )
        breakdown["factors"]["market_and_subscription"] = {
            "score": ms_pts, "max": self.weights["market_subscription"], "data_status": ms_status, "notes": ms_notes
        }

        raw_total = round(fin_pts + bus_pts + val_pts + str_pts + gov_pts + ms_pts, 2)
        final_total = min(raw_total, 45.0) if override_triggered else raw_total
        classification = "Avoid" if override_triggered else self.classify_score(final_total)

        if prev_snap:
            new_vals = {
                "financial": fin_pts,
                "business": bus_pts,
                "valuation": val_pts,
                "structure": str_pts,
                "governance": gov_pts,
                "market_subscription": ms_pts,
                "final_score": final_total,
            }
            deltas: Dict[str, Any] = {}
            for k, new_v in new_vals.items():
                old_v = float(prev_snap.get(k) or 0.0)
                if abs(new_v - old_v) >= 0.01:
                    deltas[k] = {"old": round(old_v, 2), "new": round(new_v, 2), "delta": round(new_v - old_v, 2)}
            if (
                deltas
                or prev_snap["horizon_profile"] != self.horizon_profile
                or prev_snap["classification"] != classification
            ):
                reason = trigger_reason or (
                    f"Profile changed ({prev_snap['horizon_profile']} -> {self.horizon_profile})"
                    if prev_snap["horizon_profile"] != self.horizon_profile
                    else "Inputs/subscription/financials updated"
                )
                self.db.add(
                    ScoreChangelog(
                        ipo_id=ipo.id,
                        horizon_profile=self.horizon_profile,
                        previous_final_score=prev_snap["final_score"],
                        new_final_score=final_total,
                        previous_classification=prev_snap["classification"],
                        new_classification=classification,
                        deltas_json=deltas,
                        trigger_reason=reason,
                    )
                )

        score_obj = IPOScore(
            ipo_id=ipo.id,
            framework_version="v2.0",
            horizon_profile=self.horizon_profile,
            board_config=ipo.board_type,
            financial_score=fin_pts,
            business_score=bus_pts,
            valuation_score=val_pts,
            structure_score=str_pts,
            governance_score=gov_pts,
            market_subscription_score=ms_pts,
            raw_total_score=raw_total,
            final_score=final_total,
            classification=classification,
            risk_override_triggered=override_triggered,
            risk_override_reason=override_reason,
            breakdown_json=breakdown,
        )
        self.db.add(score_obj)
        self.db.flush()
        return score_obj

    @staticmethod
    def _score_financials_trend(
        ratios: List[FinancialRatio], max_pts: float, is_sme: bool
    ) -> Tuple[float, List[str], str]:
        if not ratios:
            return (
                round(max_pts * 0.42, 2),
                ["Financial statements pending extraction (inferred neutral baseline, not fabricated)"],
                "INFERRED",
            )

        annual = [r for r in ratios if "6M" not in r.period_label.upper() and "H1" not in r.period_label.upper()] or ratios
        latest = annual[-1]
        pts = 0.0
        notes: List[str] = []

        # 3-Year ROE trend (5 base pts)
        roes = [r.roe_pct for r in annual if r.roe_pct is not None]
        avg_roe = sum(roes) / len(roes) if roes else None
        if avg_roe is not None:
            if avg_roe >= 20:
                pts += 5.0
                notes.append(f"3-yr avg ROE {avg_roe:.1f}% >= 20% (+5.0)")
            elif avg_roe >= 15:
                pts += 4.0
                notes.append(f"3-yr avg ROE {avg_roe:.1f}% >= 15% (+4.0)")
            elif avg_roe >= 10:
                pts += 2.5
                notes.append(f"3-yr avg ROE {avg_roe:.1f}% moderate (+2.5)")
            else:
                pts += 0.8
                notes.append(f"3-yr avg ROE {avg_roe:.1f}% below benchmark (+0.8)")
        else:
            pts += 2.0

        # PAT Margin trend (5 base pts)
        margins = [r.pat_margin_pct for r in annual if r.pat_margin_pct is not None]
        if margins:
            expanding = len(margins) >= 2 and margins[-1] >= margins[0]
            ref_m = sum(margins[-2:]) / len(margins[-2:])
            if ref_m >= 12:
                pts += 5.0 if expanding else 4.5
                notes.append(f"PAT margin {margins[-1]}% ({'expanding' if expanding else 'healthy'})")
            elif ref_m >= 8:
                pts += 3.5
                notes.append(f"PAT margin {margins[-1]}% solid")
            elif ref_m > 0:
                pts += 2.0
                notes.append(f"Thin PAT margin {margins[-1]}%")
            else:
                notes.append(f"Negative PAT margin {margins[-1]}%")
        else:
            pts += 2.0

        # Debt-to-Equity (5 base pts)
        if latest.debt_to_equity is not None:
            if latest.debt_to_equity <= 0.40:
                pts += 5.0
                notes.append(f"D/E {latest.debt_to_equity}x <= 0.40x")
            elif latest.debt_to_equity <= 0.85:
                pts += 3.5
                notes.append(f"D/E {latest.debt_to_equity}x manageable")
            elif latest.debt_to_equity <= 1.50:
                pts += 1.5
                notes.append(f"D/E {latest.debt_to_equity}x elevated")
            else:
                notes.append(f"High leverage D/E {latest.debt_to_equity}x")
        else:
            pts += 2.0

        # Multi-year Revenue CAGR / Growth (5 base pts)
        growth = latest.revenue_cagr_3y_pct if latest.revenue_cagr_3y_pct is not None else latest.revenue_growth_yoy_pct
        if growth is not None:
            if growth >= 20:
                pts += 5.0
                notes.append(f"Revenue CAGR/YoY {growth}%")
            elif growth >= 10:
                pts += 3.5
                notes.append(f"Revenue CAGR/YoY {growth}%")
            elif growth > 0:
                pts += 2.0
            else:
                notes.append(f"Revenue contraction {growth}%")
        else:
            pts += 2.0

        # Multi-period Cash Flow conversion & OCF/PAT trend check (5 base pts)
        ocfs = [r.ocf_to_pat_ratio for r in annual if r.ocf_to_pat_ratio is not None]
        if ocfs:
            pos_years = sum(1 for o in ocfs if o >= 0.5)
            declining_ocf = len(ocfs) >= 2 and ocfs[-1] < ocfs[0] * 0.75 and (ocfs[0] - ocfs[-1]) >= 0.15
            if pos_years == len(ocfs) and not declining_ocf:
                pts += 5.0
                notes.append(f"Solid operating cash conversion across periods (latest OCF/PAT {ocfs[-1]}x)")
            elif pos_years == len(ocfs) and declining_ocf:
                pts += 3.0
                notes.append(
                    f"Positive cash conversion, but OCF/PAT ratio declined ({ocfs[0]}x -> {ocfs[-1]}x; -2.0 penalty)"
                )
            elif pos_years >= 1 and len(ocfs) >= 2:
                pts += 2.5 if declining_ocf else 3.5
                notes.append(
                    f"One-period cash flow dip flagged (OCF/PAT {ocfs[0]}x -> {ocfs[-1]}x)"
                )
            else:
                pts += 1.0
                notes.append("Weak multi-year OCF/PAT conversion")
        else:
            pts += 2.0

        if is_sme:
            pts *= 0.92
            notes.append("SME disclosure conservatism (-8%)")

        return round(min(max_pts, (pts / 25.0) * max_pts), 2), notes, "VERIFIED"

    @staticmethod
    def _score_business(
        company: Optional[Company], ratio: Optional[FinancialRatio], max_pts: float
    ) -> Tuple[float, List[str], str]:
        pts = max_pts * 0.55
        notes: List[str] = []
        prof = (company.business_profile_json or {}) if company else {}
        status = "VERIFIED" if prof else "INFERRED"

        if prof.get("competitive_advantages"):
            pts += min(max_pts * 0.20, len(prof["competitive_advantages"]) * (max_pts * 0.06))
            notes.append(f"Identified {len(prof['competitive_advantages'])} competitive strengths")
        if prof.get("market_opportunity"):
            pts += max_pts * 0.10
            notes.append("Clear addressable market opportunity disclosed")
        if prof.get("customer_concentration") and "high" in str(prof["customer_concentration"]).lower():
            pts -= max_pts * 0.12
            notes.append("High customer concentration flagged")
        if ratio and ratio.ebitda_margin_pct and ratio.ebitda_margin_pct >= 18:
            pts += max_pts * 0.12
            notes.append(f"Healthy EBITDA margin ({ratio.ebitda_margin_pct}%)")
        if not notes:
            notes.append("Inferred baseline business quality pending full RHP extraction")

        return round(max(0.0, min(max_pts, pts)), 2), notes, status

    @staticmethod
    def _score_valuation(val: Optional[ValuationMetric], max_pts: float) -> Tuple[float, List[str], str]:
        if val is None or val.verdict == "UNAVAILABLE":
            return (
                round(max_pts * 0.45, 2),
                ["Valuation verdict unavailable — pending audited EPS/NAV extraction (inferred baseline)"],
                "INFERRED",
            )
        mapping = {
            "Attractive": max_pts * 0.93,
            "Fairly Valued": max_pts * 0.72,
            "Expensive": max_pts * 0.40,
            "Highly Overvalued": max_pts * 0.15,
        }
        pts = round(mapping.get(val.verdict, max_pts * 0.45), 2)
        return pts, [f"Valuation verdict: {val.verdict}", val.reasoning or ""], "VERIFIED"

    @staticmethod
    def _score_structure(
        ipo: IPO, promoters: List[Promoter], docs: List[OfferDocument], max_pts: float, is_sme: bool
    ) -> Tuple[float, List[str], str]:
        pts = max_pts * 0.60
        notes: List[str] = []
        issue_type = (ipo.issue_type or "").lower()
        status = "VERIFIED" if (ipo.ofs_pct is not None or ipo.use_of_proceeds_json) else "INFERRED"

        if ipo.ofs_pct is not None:
            if ipo.ofs_pct == 0:
                pts = max_pts * 0.90
                notes.append("100% Fresh Issue — proceeds fund company growth")
            elif ipo.ofs_pct <= 40:
                pts = max_pts * 0.78
                notes.append(f"Balanced Fresh + {ipo.ofs_pct}% OFS")
            elif ipo.ofs_pct <= 75:
                pts = max_pts * 0.55
                notes.append(f"High OFS ({ipo.ofs_pct}%) — verify promoter commitment")
            else:
                pts = max_pts * 0.35
                notes.append(f"Predominantly OFS ({ipo.ofs_pct}%)")
        elif "offer for sale" in issue_type and "fresh" not in issue_type:
            pts = max_pts * 0.35
            notes.append("100% Offer for Sale — zero fresh capital raised")

        has_anchor = any(d.doc_type == "ANCHOR" for d in docs)
        if has_anchor:
            pts = min(max_pts, pts + max_pts * 0.08)
            notes.append("Anchor allocation disclosure present (50% 30d / 50% 90d SEBI lock-in)")

        post_holdings = [p.post_ipo_holding_pct for p in promoters if p.post_ipo_holding_pct is not None]
        if post_holdings:
            tot_post = sum(post_holdings)
            notes.append(f"Post-IPO disclosed promoter holding: {tot_post:.1f}% (SEBI lock-in applies)")

        if is_sme and ipo.total_issue_size_cr and ipo.total_issue_size_cr < 25:
            pts = max(0.0, pts - max_pts * 0.15)
            notes.append("SME small issue size (<₹25 Cr) increases exit/liquidity risk")

        return round(min(max_pts, pts), 2), notes, status

    @staticmethod
    def _score_governance(
        ipo: IPO, promoters: List[Promoter], risks: List[GovernanceRisk], max_pts: float, is_sme: bool
    ) -> Tuple[float, List[str], bool, Optional[str], str]:
        pts = max_pts * 0.85
        notes: List[str] = []
        override = False
        override_reason = None

        # Hard Governance Gates
        for p in promoters:
            if p.pledged_pct is not None and p.pledged_pct > 25.0:
                override = True
                override_reason = f"HARD GATE: Promoter {p.name} pledged {p.pledged_pct}% (>25%)"
                notes.append(override_reason)

        for r in risks:
            if r.triggers_override or r.severity == "CRITICAL":
                override = True
                override_reason = f"HARD GATE ({r.category}): {r.title}"
                pts -= max_pts * 0.45
                notes.append(f"CRITICAL: {r.title}")
            elif r.severity == "HIGH":
                pts -= max_pts * 0.23
                notes.append(f"HIGH: {r.title}")
            elif r.severity == "MEDIUM":
                pts -= max_pts * 0.10
                notes.append(f"MEDIUM: {r.title}")

        if is_sme:
            pts -= max_pts * 0.13
            notes.append("SME risk adjustment: lot size, market-maker dependency & liquidity")

        if not notes:
            notes.append("No critical governance or auditor red flags in reviewed filings")

        status = "VERIFIED" if (risks or promoters) else "INFERRED"
        return round(max(0.0, min(max_pts, pts)), 2), notes, override, override_reason, status

    @staticmethod
    def _score_market_and_subscription(
        ipo: IPO, subs: List[SubscriptionHistory], mkt: Optional[MarketIndicator], max_pts: float
    ) -> Tuple[float, List[str], str]:
        pts = 0.0
        notes: List[str] = []
        status = "VERIFIED" if (mkt and ipo.latest_sub_total is not None) else "INFERRED"

        # Market Conditions (40% of this bucket)
        regime = mkt.regime if mkt else "SIDEWAYS"
        if regime == "BULLISH":
            pts += max_pts * 0.40
            notes.append(f"Nifty 50 regime BULLISH (20d: {mkt.return_20d_pct}%)")
        elif regime == "SIDEWAYS":
            pts += max_pts * 0.27
            notes.append("Nifty 50 regime SIDEWAYS")
        else:
            pts += max_pts * 0.10
            notes.append("Nifty 50 regime BEARISH")

        # Separate QIB / NII / Retail evaluation + Multi-day Trend (60% of this bucket)
        qib = ipo.latest_sub_qib
        ret = ipo.latest_sub_retail
        sub = ipo.latest_sub_total
        trend_note, trend_flags = analyze_subscription_trend(subs, ipo)

        if sub is not None:
            # Prioritize institutional QIB conviction over pure retail frenzy
            qib_bonus = 1.0 if (qib is not None and qib >= 20.0) else (0.8 if (qib is not None and qib >= 5.0) else 0.55)
            if sub >= 60:
                pts += max_pts * 0.55 * qib_bonus + max_pts * 0.05
            elif sub >= 20:
                pts += max_pts * 0.45 * qib_bonus + max_pts * 0.05
            elif sub >= 5:
                pts += max_pts * 0.35
            elif sub >= 1:
                pts += max_pts * 0.22
            else:
                pts += max_pts * 0.08
            notes.append(trend_note)
            notes.extend(trend_flags)
            if ret is not None and qib is not None:
                notes.append(f"Category split — QIB: {qib}x, NII: {ipo.latest_sub_nii or 'N/A'}x, Retail: {ret}x")
        else:
            pts += max_pts * 0.24
            notes.append("Bidding not yet open / subscription unavailable")

        return round(min(max_pts, pts), 2), notes, status
