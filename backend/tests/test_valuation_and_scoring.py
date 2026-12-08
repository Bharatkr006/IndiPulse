import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.models import Company, FinancialRatio, FinancialStatement, GovernanceRisk, IPO, ValuationMetric
from app.services.analytics.scoring import IPOScoringEngine
from app.services.analytics.valuation import ValuationEngine


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def test_valuation_verdict_and_scoring_override():
    db = _make_memory_db()
    comp = Company(name="Apex Bio Ltd", normalized_name="apex bio", sector="Healthcare")
    db.add(comp)
    db.flush()
    ipo = IPO(
        company_id=comp.id,
        slug="apex-bio",
        company_name="Apex Bio Ltd",
        board_type="MAINBOARD",
        issue_type="Fresh Issue",
        price_band_low=190.0,
        price_band_high=200.0,
        total_issue_size_cr=400.0,
        latest_sub_qib=35.0,
        latest_sub_retail=12.0,
        latest_sub_total=24.0,
        primary_source="TEST",
    )
    db.add(ipo)
    db.flush()

    stmt = FinancialStatement(
        ipo_id=ipo.id, period_label="FY25", statement_basis="CONSOLIDATED",
        revenue_ops=400.0, ebitda=80.0, pat=50.0, net_worth=220.0,
        total_debt=20.0, cash_and_equivalents=30.0, eps_diluted=11.0, nav_per_share=40.0,
    )
    db.add(stmt)
    db.add(FinancialRatio(
        ipo_id=ipo.id, period_label="FY25", statement_basis="CONSOLIDATED",
        revenue_growth_yoy_pct=25.0, ebitda_margin_pct=20.0, pat_margin_pct=12.5,
        roe_pct=22.7, debt_to_equity=0.09, ocf_to_pat_ratio=0.95,
    ))
    db.commit()

    # Deterministic valuation check without external network dependency
    v_str, _ = ValuationEngine._determine_verdict(18.18, 5.0, 12.0, 2.5, 32.0, 6.0, None, stmt)
    assert v_str == "Attractive"

    db.add(ValuationMetric(
        ipo_id=ipo.id, basis_price=200.0, pe_ratio=18.18, peer_median_pe=32.0, verdict="Attractive", reasoning="Discount to peers"
    ))
    db.commit()

    score1 = IPOScoringEngine(db).score_ipo(ipo)
    assert score1.final_score >= 75.0
    assert score1.classification in {"High Priority", "Strong Candidate"}
    assert score1.risk_override_triggered is False

    # Now add a critical fraud/governance override risk
    db.add(GovernanceRisk(
        ipo_id=ipo.id, category="AUDITOR", severity="CRITICAL",
        title="Qualified audit opinion on revenue recognition",
        description="Statutory auditor issued qualified opinion.",
        triggers_override=True,
    ))
    db.commit()

    score2 = IPOScoringEngine(db).score_ipo(ipo)
    assert score2.risk_override_triggered is True
    assert score2.classification == "Avoid"
    assert score2.final_score <= 48.0


def test_sme_conservatism_applied():
    db = _make_memory_db()
    comp = Company(name="Small Gear SME Ltd", normalized_name="small gear sme")
    db.add(comp)
    db.flush()
    sme_ipo = IPO(
        company_id=comp.id, slug="small-gear", company_name="Small Gear SME Ltd",
        board_type="SME", total_issue_size_cr=18.0, min_investment=140000.0, primary_source="TEST",
    )
    db.add(sme_ipo)
    db.commit()

    score = IPOScoringEngine(db).score_ipo(sme_ipo)
    assert score.board_config == "SME"
    gov_notes = " ".join(score.breakdown_json["factors"]["governance_and_risk"]["notes"])
    assert "SME" in gov_notes
