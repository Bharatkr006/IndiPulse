import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.models import Company, FinancialStatement, GovernanceRisk, IPO
from app.services.analytics.financials import FinancialAnalysisEngine
from app.services.prospectus.pdf_extractor import normalize_to_crores


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def test_unit_normalization():
    val_mn, u1 = normalize_to_crores(1250.0, "INR_MILLION")
    assert val_mn == 125.0
    assert u1 == "INR_MILLION"

    val_lk, u2 = normalize_to_crores(4500.0, "INR_LAKH")
    assert val_lk == 45.0
    assert u2 == "INR_LAKH"


def test_financial_ratios_and_other_income_red_flag():
    db = _make_memory_db()
    comp = Company(name="Test Optics Ltd", normalized_name="test optics")
    db.add(comp)
    db.flush()
    ipo = IPO(company_id=comp.id, slug="test-optics", company_name="Test Optics Ltd", primary_source="TEST")
    db.add(ipo)
    db.flush()

    db.add_all([
        FinancialStatement(
            ipo_id=ipo.id, period_label="FY23", statement_basis="CONSOLIDATED",
            revenue_ops=500.0, other_income=10.0, ebitda=75.0, pat=40.0,
            net_worth=200.0, total_debt=40.0, operating_cash_flow=45.0,
        ),
        FinancialStatement(
            ipo_id=ipo.id, period_label="FY24", statement_basis="CONSOLIDATED",
            revenue_ops=625.0, other_income=15.0, ebitda=100.0, pat=55.0,
            net_worth=250.0, total_debt=50.0, operating_cash_flow=60.0,
        ),
        FinancialStatement(
            ipo_id=ipo.id, period_label="FY25", statement_basis="CONSOLIDATED",
            revenue_ops=750.0, other_income=60.0, ebitda=130.0, pat=80.0,
            net_worth=320.0, total_debt=45.0, operating_cash_flow=-15.0,
        ),
    ])
    db.commit()

    ratio = FinancialAnalysisEngine(db).analyze_ipo_financials(ipo)
    assert ratio is not None
    assert ratio.period_label == "FY25"
    assert ratio.revenue_growth_yoy_pct == 20.0
    assert ratio.roe_pct == 25.0
    assert ratio.debt_to_equity == 0.14
    assert ratio.revenue_cagr_3y_pct is not None and ratio.revenue_cagr_3y_pct > 20.0

    # Negative OCF vs positive PAT and Other Income spike must emit governance/financial risk flags
    risks = db.query(GovernanceRisk).filter(GovernanceRisk.ipo_id == ipo.id).all()
    cats = {r.category for r in risks}
    assert "CASHFLOW" in cats
    assert "OTHER_INCOME_SPIKE" in cats
