import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    Company,
    FinancialRatio,
    FinancialStatement,
    GovernanceRisk,
    IPO,
    OfferDocument,
    Promoter,
    ScoreChangelog,
    SubscriptionHistory,
    ValuationMetric,
)
from app.services.analytics.pipeline_runner import AnalysisPipelineRunner
from app.services.analytics.reconciliation import derive_ipo_status, run_consistency_checks
from app.services.analytics.scoring import IPOScoringEngine
from app.services.prospectus.gemini_analyzer import (
    GeminiAnalyzer,
    NULL_PREDICTION_LINE,
    REQUIRED_SECTION_KEYS,
    verify_chat_answer_compliance,
    verify_llm_narrative_numbers,
    verify_llm_report_compliance,
)


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def _seed_golden_compounder(db, *, slug="golden-compounder"):
    comp = Company(
        name="Golden Compounder Ltd",
        normalized_name="golden compounder",
        sector="Healthcare",
        industry="Pharmaceuticals",
        business_summary="Specialty API and sterile formulations manufacturer exporting to regulated markets.",
    )
    db.add(comp)
    db.flush()

    today = date.today()
    ipo = IPO(
        company_id=comp.id,
        slug=slug,
        company_name="Golden Compounder Ltd",
        board_type="MAINBOARD",
        issue_type="Book Built",
        price_band_low=480.0,
        price_band_high=500.0,
        issue_price=500.0,
        lot_size=30,
        min_investment=15000.0,
        total_issue_size_cr=800.0,
        fresh_issue_cr=650.0,
        ofs_cr=150.0,
        ofs_pct=18.75,
        latest_sub_qib=62.0,
        latest_sub_nii=40.0,
        latest_sub_retail=18.0,
        latest_sub_total=43.3,
        open_date=today - timedelta(days=2),
        close_date=today,
        primary_source="NSE",
    )
    db.add(ipo)
    db.flush()

    db.add_all([
        FinancialStatement(
            ipo_id=ipo.id, period_label="FY23", period_months=12, statement_basis="CONSOLIDATED",
            revenue_ops=600.0, ebitda=120.0, pat=72.0, net_worth=320.0,
            total_debt=40.0, cash_and_equivalents=55.0, operating_cash_flow=68.0, eps_diluted=14.0,
        ),
        FinancialStatement(
            ipo_id=ipo.id, period_label="FY24", period_months=12, statement_basis="CONSOLIDATED",
            revenue_ops=760.0, ebitda=160.0, pat=98.0, net_worth=410.0,
            total_debt=35.0, cash_and_equivalents=70.0, operating_cash_flow=92.0, eps_diluted=19.0,
        ),
        FinancialStatement(
            ipo_id=ipo.id, period_label="FY25", period_months=12, statement_basis="CONSOLIDATED",
            revenue_ops=980.0, ebitda=220.0, pat=140.0, net_worth=540.0,
            total_debt=25.0, cash_and_equivalents=95.0, operating_cash_flow=135.0, eps_diluted=25.0,
        ),
    ])
    db.add(FinancialRatio(
        ipo_id=ipo.id, period_label="FY25", statement_basis="CONSOLIDATED",
        revenue_growth_yoy_pct=28.9, revenue_cagr_3y_pct=27.8,
        ebitda_margin_pct=22.4, pat_margin_pct=14.3,
        roe_pct=25.9, roce_pct=28.0, debt_to_equity=0.05, ocf_to_pat_ratio=0.96,
    ))
    db.add(Promoter(
        company_id=comp.id, name="Founder Promoter", pre_ipo_holding_pct=74.0,
        post_ipo_holding_pct=58.0, pledged_pct=0.0,
    ))
    db.add(ValuationMetric(
        ipo_id=ipo.id, basis_price=500.0, pe_ratio=20.0, pb_ratio=4.6,
        ev_ebitda=12.5, peer_median_pe=34.0, verdict="Attractive", reasoning="Trading at discount to peers",
    ))
    db.add(OfferDocument(
        ipo_id=ipo.id, doc_type="RHP", title="Golden Compounder RHP",
        source_name="SEBI", source_url="https://example.com/rhp.pdf", extraction_status="EXTRACTED",
    ))
    db.commit()
    return ipo


def test_golden_strong_compounder_and_horizon_profiles():
    db = _make_memory_db()
    ipo = _seed_golden_compounder(db)

    balanced = IPOScoringEngine(db, horizon_profile="BALANCED").score_ipo(ipo)
    long_term = IPOScoringEngine(db, horizon_profile="LONG_TERM").score_ipo(ipo)
    listing_gain = IPOScoringEngine(db, horizon_profile="LISTING_GAIN").score_ipo(ipo)

    assert balanced.final_score >= 75.0
    assert balanced.risk_override_triggered is False
    assert long_term.horizon_profile == "LONG_TERM"
    assert listing_gain.horizon_profile == "LISTING_GAIN"

    lt_w = (long_term.breakdown_json or {}).get("weights_used", {})
    lg_w = (listing_gain.breakdown_json or {}).get("weights_used", {})
    assert lt_w.get("financial", 0) > lg_w.get("financial", 0)
    assert lg_w.get("market_subscription", 0) > lt_w.get("market_subscription", 0)


def test_hard_governance_override_promoter_pledge():
    db = _make_memory_db()
    ipo = _seed_golden_compounder(db, slug="pledged-ipo")
    promoter = db.query(Promoter).filter(Promoter.company_id == ipo.company_id).first()
    promoter.pledged_pct = 38.0
    db.commit()

    score = IPOScoringEngine(db).score_ipo(ipo)
    assert score.risk_override_triggered is True
    assert score.classification == "Avoid"
    assert score.final_score <= 45.0


def test_hard_governance_override_critical_risk():
    db = _make_memory_db()
    ipo = _seed_golden_compounder(db, slug="litigation-ipo")
    db.add(GovernanceRisk(
        ipo_id=ipo.id, category="LITIGATION", severity="CRITICAL",
        title="Material FEMA / SEBI adjudication",
        description="Pending criminal prosecution affecting business continuity.",
        triggers_override=True,
    ))
    db.commit()

    score = IPOScoringEngine(db).score_ipo(ipo)
    assert score.risk_override_triggered is True
    assert score.classification == "Avoid"
    assert score.final_score <= 45.0


def test_reconciliation_failures_and_status_derivation():
    db = _make_memory_db()
    comp = Company(name="Mismatch Corp", normalized_name="mismatch corp", sector="IT")
    db.add(comp)
    db.flush()

    today = date.today()
    ipo = IPO(
        company_id=comp.id,
        slug="mismatch-corp",
        company_name="Mismatch Corp",
        board_type="MAINBOARD",
        price_band_low=90.0,
        price_band_high=100.0,
        lot_size=150,
        min_investment=15000.0,
        total_issue_size_cr=500.0,
        fresh_issue_cr=300.0,
        ofs_cr=200.0,
        latest_sub_qib=10.0,
        latest_sub_nii=5.0,
        latest_sub_retail=2.0,
        latest_sub_total=17.0,
        open_date=today + timedelta(days=3),
        close_date=today + timedelta(days=5),
        listing_date=today + timedelta(days=10),
        status="OPEN",  # Stale stored label; timestamp says UPCOMING
        primary_source="NSE",
    )
    db.add(ipo)
    db.flush()

    sub = SubscriptionHistory(
        ipo_id=ipo.id,
        qib_x=10.0,
        nii_x=5.0,
        retail_x=2.0,
        total_x=17.0,
        source="NSE",
        raw_categories_json=[
            {"srNo": "1", "category": "QIB", "noOfSharesOffered": "600000", "noOfTime": "10.0"},
            {"srNo": "2", "category": "NII", "noOfSharesOffered": "200000", "noOfTime": "5.0"},
            {"srNo": "3", "category": "Retail", "noOfSharesOffered": "400000", "noOfTime": "2.0"},
            {"srNo": "", "category": "Total", "noOfSharesOffered": "1000000", "noOfTime": "17.0"},  # 120% quota sum!
        ],
    )
    stmt = FinancialStatement(
        ipo_id=ipo.id, period_label="FY25", period_months=12, eps_diluted=10.0, revenue_ops=100.0, pat=10.0
    )
    val = ValuationMetric(ipo_id=ipo.id, basis_price=100.0, pe_ratio=25.0, verdict="Expensive")
    db.add_all([sub, stmt, val])
    db.commit()

    # Dynamic timestamp status derivation
    assert derive_ipo_status(ipo) == "UPCOMING"
    ipo.open_date = today - timedelta(days=1)
    ipo.close_date = today + timedelta(days=1)
    assert derive_ipo_status(ipo) == "OPEN"
    ipo.close_date = today - timedelta(days=1)
    ipo.listing_date = today + timedelta(days=3)
    assert derive_ipo_status(ipo) in {"CLOSED", "ALLOTTED"}
    ipo.listing_date = today - timedelta(days=1)
    assert derive_ipo_status(ipo) == "LISTED"

    # Consistency check failures (quota sum 120%, weighted sub mismatch, EPS*P/E != Price)
    rec = run_consistency_checks(ipo, [stmt], val, sub, [])
    assert rec["passed"] is False
    checks_by_name = {c["name"]: c["passed"] for c in rec["checks"]}
    assert checks_by_name["Category Quotas Sum to 100%"] is False
    assert checks_by_name["EPS x P/E = Issue Price"] is False
    assert rec["verdict_suppressed"] is True


def test_verify_llm_narrative_numbers_guardrail():
    payload = {
        "company_name": "Golden Compounder Ltd",
        "price_band": [480.0, 500.0],
        "fy25": {"revenue_cr": 980.0, "pat_cr": 140.0, "roe_pct": 25.9},
        "score": 82.5,
    }
    grounded_report = {
        "executive_summary": (
            "Golden Compounder Ltd offers shares at Rs 480 to Rs 500 with FY25 revenue of 980 Cr, "
            "PAT of 140 Cr, and ROE of 25.9%. Framework score is 82.5."
        ),
        "long_term_view": "Consistent profitability with 140 Cr PAT.",
        "listing_gain_view": "Priced at 500 cap price.",
    }
    ok, bad_ok = verify_llm_narrative_numbers(grounded_report, payload)
    assert ok is True
    assert bad_ok == []

    hallucinated_report = {
        "executive_summary": (
            "Golden Compounder Ltd is likely to list at a 73.4% premium with projected FY27 revenue of 4920 Cr."
        ),
        "long_term_view": "",
        "listing_gain_view": "",
    }
    passed, bad_nums = verify_llm_narrative_numbers(hallucinated_report, payload)
    assert passed is False
    assert "73.4" in bad_nums or "4920" in bad_nums


def test_strict_writer_prompt_compliance_and_null_prediction_guard():
    raw_data = {
        "data_version": "ipo-1-v100",
        "as_of": "2026-12-07 22:30:00 IST",
        "active_profile": "BALANCED",
        "weights": {"financial": 25, "business": 20, "valuation": 15, "structure": 10, "governance": 15, "market_subscription": 15},
        "issue_details": {"company_name": "Golden Compounder Ltd", "board_type": "MAINBOARD", "primary_source": "NSE", "sector": "Healthcare"},
        "sub_scores": {
            "financial_strength": {"score": 20.0, "max": 25, "status": "VERIFIED", "reasons": []},
            "business_quality": {"score": 15.0, "max": 20, "status": "VERIFIED", "reasons": []},
            "valuation": {"score": 10.0, "max": 15, "status": "VERIFIED", "reasons": []},
            "ipo_structure": {"score": 7.0, "max": 10, "status": "VERIFIED", "reasons": []},
            "governance_and_risk": {"score": 12.0, "max": 15, "status": "VERIFIED", "reasons": []},
            "market_and_subscription": {"score": 8.0, "max": 15, "status": "VERIFIED", "reasons": []},
        },
        "score": {"final_score": 72.0, "classification": "Watchlist", "horizon_profile": "BALANCED"},
        "completeness": {"completeness_pct": 85, "completeness_badge": "HIGH", "flagged_issues": []},
        "document_status": [{"doc_type": "RHP", "title": "RHP", "source_name": "SEBI", "extraction_status": "EXTRACTED"}],
        "prediction": None,
    }

    # Deterministic report matches exact 15 keys, Data limitations opening, zero raw field names, and Rule 4 null-prediction line
    det = GeminiAnalyzer._deterministic_report(raw_data, deterministic_verdict="Watchlist (Screen Band)")
    assert len(det["sections"]) == 15
    for k in REQUIRED_SECTION_KEYS:
        assert k in det["sections"] and det["sections"][k]
    assert det["executive_summary"].startswith("Data limitations:")
    assert NULL_PREDICTION_LINE in det["sections"]["horizon_outlook"]
    assert "20.0 / 25" in det["sections"]["horizon_outlook"]
    ok_det, det_failures = verify_llm_report_compliance(
        det, raw_data, "ipo-1-v100", "2026-12-07 22:30:00 IST", "BALANCED", 72.0, "Watchlist (Screen Band)", "Watchlist"
    )
    assert ok_det is True, f"Deterministic report failed schema/compliance check: {det_failures}"

    # Compliance checker catches fabricated prediction, Watchlist tone mismatch, raw field names & fake page numbers
    bad_llm = {
        "data_version": "ipo-1-v100",
        "as_of": "2026-12-07 22:30:00 IST",
        "profile": "BALANCED",
        "score": "72.0",
        "verdict": "Watchlist (Screen Band)",
        "data_limitations": ["Completeness is 85%."],
        "sections": {
            **det["sections"],
            "company_overview": "This is a strong candidate per ocf_to_pat_ratio on Page 999.",
            "horizon_outlook": "Expected listing return is 34.5% on day one.",
        },
        "numbers_used": [],
    }
    ok_bad, failures = verify_llm_report_compliance(
        bad_llm, raw_data, "ipo-1-v100", "2026-12-07 22:30:00 IST", "BALANCED", 72.0, "Watchlist (Screen Band)", "Watchlist"
    )
    assert ok_bad is False
    joined_fail = " | ".join(failures)
    assert "Raw field name" in joined_fail
    assert "page citation" in joined_fail.lower()
    assert len(failures) >= 3


def test_ocf_decline_penalty_completeness_cap_and_score_changelog():
    db = _make_memory_db()
    ipo = _seed_golden_compounder(db, slug="ocf-decline-ipo")

    # Add multi-year ratios with declining OCF/PAT (1.2x -> 0.55x)
    ratios = [
        FinancialRatio(ipo_id=ipo.id, period_label="FY23", statement_basis="CONSOLIDATED", roe_pct=22.0, pat_margin_pct=13.0, debt_to_equity=0.1, revenue_growth_yoy_pct=20.0, ocf_to_pat_ratio=1.20),
        FinancialRatio(ipo_id=ipo.id, period_label="FY24", statement_basis="CONSOLIDATED", roe_pct=22.0, pat_margin_pct=13.0, debt_to_equity=0.1, revenue_growth_yoy_pct=20.0, ocf_to_pat_ratio=0.85),
        FinancialRatio(ipo_id=ipo.id, period_label="FY25", statement_basis="CONSOLIDATED", roe_pct=22.0, pat_margin_pct=13.0, debt_to_equity=0.1, revenue_growth_yoy_pct=20.0, ocf_to_pat_ratio=0.55),
    ]
    pts, notes, _ = IPOScoringEngine._score_financials_trend(ratios, 25.0, False)
    assert pts < 25.0
    notes_txt = " ".join(notes).lower()
    assert "declined" in notes_txt
    assert "consistent" not in notes_txt

    # Pending filing must cap completeness strictly below 100%
    pending_doc = OfferDocument(
        ipo_id=ipo.id, doc_type="ANCHOR", title="Anchor Allocation",
        source_name="NSE", source_url="https://example.com/anchor.pdf", extraction_status="PENDING",
    )
    db.add(pending_doc)
    db.commit()
    stmts = db.query(FinancialStatement).filter(FinancialStatement.ipo_id == ipo.id).all()
    val = db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).first()
    docs = db.query(OfferDocument).filter(OfferDocument.ipo_id == ipo.id).all()
    recon = run_consistency_checks(ipo, stmts, val, None, docs)
    assert recon["completeness_pct"] < 100

    # Score changelog recorded when profile or sub-score changes
    IPOScoringEngine(db, horizon_profile="BALANCED").score_ipo(ipo)
    db.commit()
    IPOScoringEngine(db, horizon_profile="LISTING_GAIN").score_ipo(ipo)
    db.commit()
    logs = db.query(ScoreChangelog).filter(ScoreChangelog.ipo_id == ipo.id).all()
    assert len(logs) >= 1
    assert "final_score" in logs[-1].deltas_json or logs[-1].horizon_profile == "LISTING_GAIN"


def test_ipo_chat_master_rules_and_fallback():
    db = _make_memory_db()
    ipo = _seed_golden_compounder(db, slug="chat-ipo")
    IPOScoringEngine(db, horizon_profile="BALANCED").score_ipo(ipo)
    db.commit()

    payload = AnalysisPipelineRunner.build_ipo_chat_payload(db, ipo)
    assert payload["issue_details"]["company_name"] == "Golden Compounder Ltd"
    assert payload["prediction"] is None

    fb = GeminiAnalyzer._deterministic_chat_answer(
        payload, "Should I apply for long-term or listing gains and what are the risks?"
    )
    assert fb["guardrail_passed"] is True
    assert NULL_PREDICTION_LINE in fb["answer"]
    ok_fb, fail_fb = verify_chat_answer_compliance(fb["answer"], payload)
    assert ok_fb is True, f"Deterministic chat answer failed rules: {fail_fb}"

    # Verify chat compliance blocks ungrounded numbers, raw field names, buy orders, and GMP
    ok_bad1, f1 = verify_chat_answer_compliance("You should buy now due to grey market buzz of 850!", payload)
    assert ok_bad1 is False and len(f1) >= 2
    ok_bad2, f2 = verify_chat_answer_compliance("Check ocf_to_pat_ratio on Page 999.", payload)
    assert ok_bad2 is False and len(f2) >= 2
