import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import IPO, ListingPrediction
from app.services.analytics.allotment import compute_allotment_analysis


def test_allotment_never_guarantees_and_computes_odds():
    ipo = IPO(
        id=1,
        company_id=1,
        slug="sample-ipo",
        company_name="Sample IPO Ltd",
        board_type="MAINBOARD",
        price_band_low=480.0,
        price_band_high=500.0,
        lot_size=30,
        latest_sub_retail=10.0,
        latest_sub_qib=40.0,
        latest_sub_nii=20.0,
        latest_sub_total=22.0,
        registrar_name="KFintech Limited",
        primary_source="NSE",
    )
    pred = ListingPrediction(
        ipo_id=1,
        is_available=True,
        status_message="Validated",
        model_version="gbdt-chrono-v1.0",
        bear_return_pct=-5.0,
        base_return_pct=15.0,
        bull_return_pct=35.0,
    )
    res = compute_allotment_analysis(ipo, pred)
    assert res["min_investment"] == 15000.0
    assert res["estimated_retail_allotment_prob_pct"] == 10.0
    assert res["conditional_outcomes"]["potential_profit_base"] == 2250.0
    assert res["conditional_outcomes"]["expected_value_inr"] == 225.0
    assert "kosmic.kfintech.com" in res["registrar_status_url"]
    assert "never guaranteed" in " ".join(res["conditional_outcomes"]["assumptions"]).lower()


def test_strict_no_gmp_policy_in_backend():
    backend_app = Path(__file__).resolve().parents[1] / "app"
    for py_file in backend_app.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8", errors="ignore")
        # Only allowed in policy/documentation notices stating GMP is disabled/never used
        for line in text.splitlines():
            low = line.lower()
            if "grey market" in low or "gmp" in low:
                assert any(w in low for w in ["never", "disabled", "no ", "zero", "excluding", "advisory", "policy", "not "]), (
                    f"Unexpected GMP reference in {py_file}: {line}"
                )
