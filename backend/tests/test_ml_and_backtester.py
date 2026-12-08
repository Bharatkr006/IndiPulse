import sys
from pathlib import Path
from datetime import date, timedelta
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.models import Company, HistoricalPerformance, IPO
from app.services.ml.backtester import BacktestingEngine
from app.services.ml.predictor import ListingPredictor


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def test_insufficient_data_refuses_prediction(tmp_path):
    db = _make_memory_db()
    comp = Company(name="Sparse IPO", normalized_name="sparse ipo")
    db.add(comp)
    db.flush()
    ipo = IPO(company_id=comp.id, slug="sparse", company_name="Sparse IPO", primary_source="TEST")
    db.add(ipo)
    db.commit()

    predictor = ListingPredictor(db)
    predictor.model_path = tmp_path / "missing_model.joblib"
    pred = predictor.predict_for_ipo(ipo)
    assert pred.is_available is False
    assert pred.status_message == "Prediction unavailable — insufficient validated data."


def test_chronological_ml_training_and_backtesting(tmp_path):
    db = _make_memory_db()
    rng = np.random.default_rng(7)
    start = date(2024, 1, 1)

    for i in range(40):
        cname = f"HistCo {i} Ltd"
        comp = Company(name=cname, normalized_name=f"histco {i}", sector="Industrials" if i % 2 == 0 else "Technology")
        db.add(comp)
        db.flush()
        sub_tot = float(rng.uniform(0.8, 85.0))
        is_sme = i % 4 == 0
        ipo = IPO(
            company_id=comp.id,
            slug=f"histco-{i}",
            company_name=cname,
            symbol_nse=f"HIST{i}",
            board_type="SME" if is_sme else "MAINBOARD",
            issue_type="Fresh Issue",
            price_band_low=100.0,
            price_band_high=110.0,
            issue_price=110.0,
            total_issue_size_cr=float(rng.uniform(50, 900)),
            latest_sub_qib=sub_tot * 1.2,
            latest_sub_nii=sub_tot * 1.1,
            latest_sub_retail=sub_tot * 0.7,
            latest_sub_total=sub_tot,
            status="LISTED",
            primary_source="TEST",
        )
        db.add(ipo)
        db.flush()
        gain = float(0.4 * sub_tot - 4.0 + rng.normal(0, 6.0))
        db.add(HistoricalPerformance(
            ipo_id=ipo.id,
            symbol=f"HIST{i}",
            sector=comp.sector,
            board_type=ipo.board_type,
            listing_date=start + timedelta(days=i * 10),
            issue_price=110.0,
            listing_open_price=round(110.0 * (1 + gain / 100.0), 2),
            listing_close_price=round(110.0 * (1 + gain / 100.0), 2),
            listing_close_gain_pct=round(gain, 2),
            market_regime_at_open="BULLISH" if i % 3 == 0 else "SIDEWAYS",
            nifty50_20d_ret_pct=3.5 if i % 3 == 0 else 0.4,
            source="TEST",
        ))
    db.commit()

    predictor = ListingPredictor(db)
    predictor.model_path = tmp_path / "test_model.joblib"
    train_res = predictor.train_and_validate()
    assert train_res["is_valid"] is True
    assert train_res["metrics"]["total_samples"] == 40

    target_ipo = db.query(IPO).first()
    pred = predictor.predict_for_ipo(target_ipo)
    if pred.is_available:
        assert pred.prob_gain_10pct <= pred.prob_gain_5pct <= pred.prob_above_issue
        assert pred.bear_return_pct < pred.base_return_pct < pred.bull_return_pct
        if (pred.prob_below_issue or 0.0) >= 5.0:
            assert pred.bear_return_pct < 0.0

    bt = BacktestingEngine(db).run_backtest("Unit Test Backtest")
    assert bt.total_ipos_tested == 40
    assert "by_score_category" in bt.breakdown_json
    assert "by_board_type" in bt.breakdown_json

    hv = predictor.run_blind_holdout_verification(train_ratio=0.70)
    assert hv["available"] is True
    assert hv["train_count"] >= 20
    assert hv["holdout_count"] >= 8
    assert len(hv["items"]) == hv["holdout_count"]
    for item in hv["items"]:
        assert item["bear_return_pct"] < item["expected_return_pct"] < item["bull_return_pct"]
