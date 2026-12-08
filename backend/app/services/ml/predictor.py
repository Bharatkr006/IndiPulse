from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    mean_absolute_error,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import logger
from app.models import Company, FinancialRatio, HistoricalPerformance, IPO, ListingPrediction, MarketIndicator, ValuationMetric


MODEL_ARTIFACT_NAME = "listing_predictor_v1.joblib"
MIN_VALIDATED_SAMPLES = 25


class ListingPredictor:
    """
    Statistical/ML Listing Performance Engine.
    - Uses strict chronological train / out-of-time test splits (zero future leakage).
    - NEVER uses Grey Market Premium (GMP) or Gemini-invented probabilities.
    - Refuses with explicit reason if OOT validation fails (AUC < 0.55 or Acc < 0.55) or data is < 25 IPOs.
    """

    def __init__(self, db: Session) -> None:
        self.db = db
        self.settings = get_settings()
        self.model_dir = self.settings.storage_path.parent / "models"
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.model_path = self.model_dir / MODEL_ARTIFACT_NAME

    def _build_feature_row(
        self,
        ipo: IPO,
        company: Optional[Company],
        ratio: Optional[FinancialRatio],
        val: Optional[ValuationMetric],
        nifty_20d: Optional[float],
    ) -> Dict[str, float]:
        issue_type = (ipo.issue_type or "").lower()
        qib = float(ipo.latest_sub_qib) if ipo.latest_sub_qib is not None else 0.0
        nii = float(ipo.latest_sub_nii) if ipo.latest_sub_nii is not None else 0.0
        retail = float(ipo.latest_sub_retail) if ipo.latest_sub_retail is not None else 0.0
        total = float(ipo.latest_sub_total) if ipo.latest_sub_total is not None else 0.0
        qib_to_retail = min(30.0, max(0.0, qib / max(0.5, retail)))
        nii_to_retail = min(30.0, max(0.0, nii / max(0.5, retail)))
        if ipo.fresh_issue_cr is not None and ipo.total_issue_size_cr and ipo.total_issue_size_cr > 0:
            fresh_ratio = min(1.0, max(0.0, float(ipo.fresh_issue_cr) / float(ipo.total_issue_size_cr)))
        elif "fresh" in issue_type and "offer for sale" not in issue_type:
            fresh_ratio = 1.0
        elif "offer for sale" in issue_type and "fresh" not in issue_type:
            fresh_ratio = 0.0
        else:
            fresh_ratio = 0.5
        return {
            "is_sme": 1.0 if ipo.board_type == "SME" else 0.0,
            "log_issue_size_cr": float(np.log1p(max(0.0, ipo.total_issue_size_cr or 100.0))),
            "fresh_ratio": fresh_ratio,
            "log_sub_qib": float(np.log1p(max(0.0, qib))),
            "log_sub_nii": float(np.log1p(max(0.0, nii))),
            "log_sub_retail": float(np.log1p(max(0.0, retail))),
            "log_sub_total": float(np.log1p(max(0.0, total))),
            "qib_to_retail": qib_to_retail,
            "nii_to_retail": nii_to_retail,
            "nifty50_20d_ret_pct": float(nifty_20d if nifty_20d is not None else 0.0),
        }

    def train_and_validate(self) -> Dict[str, Any]:
        rows = (
            self.db.query(HistoricalPerformance, IPO, Company)
            .join(IPO, HistoricalPerformance.ipo_id == IPO.id)
            .join(Company, IPO.company_id == Company.id)
            .filter(
                HistoricalPerformance.listing_close_gain_pct.isnot(None),
                HistoricalPerformance.listing_date.isnot(None),
                IPO.latest_sub_total.isnot(None),
            )
            .order_by(HistoricalPerformance.listing_date.asc())
            .all()
        )

        if len(rows) < MIN_VALIDATED_SAMPLES:
            return {
                "is_valid": False,
                "sample_count": len(rows),
                "message": f"Prediction unavailable — insufficient validated data ({len(rows)}/{MIN_VALIDATED_SAMPLES} historical IPOs).",
            }

        records: List[Dict[str, Any]] = []
        targets: List[float] = []
        dates: List[Any] = []
        for hp, ipo, comp in rows:
            ratio = self.db.query(FinancialRatio).filter(FinancialRatio.ipo_id == ipo.id).first()
            val = self.db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).first()
            feat = self._build_feature_row(ipo, comp, ratio, val, hp.nifty50_20d_ret_pct)
            records.append(feat)
            targets.append(float(hp.listing_close_gain_pct))
            dates.append(hp.listing_date)

        X = pd.DataFrame(records)
        y_ret = np.array(targets)
        y_pos = (y_ret > 0.0).astype(int)
        y_5 = (y_ret >= 5.0).astype(int)
        y_10 = (y_ret >= 10.0).astype(int)

        # Strict chronological split: 70% earliest -> 30% out-of-time test
        n = len(X)
        n_train = max(16, int(n * 0.70))
        if n_train >= n - 4:
            n_train = max(12, n - 5)

        X_train, X_test = X.iloc[:n_train], X.iloc[n_train:]
        y_pos_tr, y_pos_te = y_pos[:n_train], y_pos[n_train:]
        y_ret_tr, y_ret_te = y_ret[:n_train], y_ret[n_train:]

        if len(np.unique(y_pos_tr)) < 2:
            return {
                "is_valid": False,
                "sample_count": n,
                "message": "Prediction unavailable — insufficient class diversity in historical listing outcomes.",
            }

        # Evaluate regularized linear vs regularized shallow GBDT strictly on unseen chronological test window
        candidates = [
            (
                "chrono-logreg-v1.1",
                lambda: make_pipeline(StandardScaler(), LogisticRegression(C=0.35, max_iter=500, random_state=42)),
                lambda: make_pipeline(StandardScaler(), Ridge(alpha=12.0, random_state=42)),
            ),
            (
                "chrono-gbdt-v1.1",
                lambda: GradientBoostingClassifier(
                    n_estimators=40, max_depth=2, min_samples_leaf=5, learning_rate=0.05, random_state=42
                ),
                lambda: GradientBoostingRegressor(
                    n_estimators=40, max_depth=2, min_samples_leaf=5, learning_rate=0.05, random_state=42
                ),
            ),
        ]

        best: Optional[Dict[str, Any]] = None
        for name, make_clf, make_reg in candidates:
            # Walk-forward expanding TimeSeriesSplit CV inside training period for robustness
            wf_aucs: List[float] = []
            if len(X_train) >= 24:
                tscv = TimeSeriesSplit(n_splits=3)
                for tr_idx, va_idx in tscv.split(X_train):
                    y_f_tr, y_f_va = y_pos_tr[tr_idx], y_pos_tr[va_idx]
                    if len(np.unique(y_f_tr)) < 2 or len(np.unique(y_f_va)) < 2:
                        continue
                    cf = make_clf()
                    cf.fit(X_train.iloc[tr_idx], y_f_tr)
                    wf_aucs.append(float(roc_auc_score(y_f_va, cf.predict_proba(X_train.iloc[va_idx])[:, 1])))

            c_pos = make_clf()
            c_pos.fit(X_train, y_pos_tr)
            r_mod = make_reg()
            r_mod.fit(X_train, y_ret_tr)

            prob_te = c_pos.predict_proba(X_test)[:, 1]
            pred_cls_te = (prob_te >= 0.5).astype(int)
            pred_ret_te = r_mod.predict(X_test)
            residuals = y_ret_te - pred_ret_te

            acc = float(accuracy_score(y_pos_te, pred_cls_te))
            prec = float(precision_score(y_pos_te, pred_cls_te, zero_division=0))
            rec = float(recall_score(y_pos_te, pred_cls_te, zero_division=0))
            auc = float(roc_auc_score(y_pos_te, prob_te)) if len(np.unique(y_pos_te)) >= 2 else 0.5
            brier = float(brier_score_loss(y_pos_te, prob_te))
            mae = float(mean_absolute_error(y_ret_te, pred_ret_te))
            wf_auc = round(float(np.mean(wf_aucs)), 4) if wf_aucs else None
            # Composite model selection: reward OOT AUC, OOT Accuracy, and lower Brier probability calibration error
            score_key = 0.55 * auc + 0.30 * acc + 0.15 * (1.0 - min(0.5, brier))

            if best is None or score_key > best["score_key"]:
                best = {
                    "name": name,
                    "make_clf": make_clf,
                    "make_reg": make_reg,
                    "acc": acc,
                    "prec": prec,
                    "rec": rec,
                    "auc": auc,
                    "brier": brier,
                    "wf_auc": wf_auc,
                    "mae": mae,
                    "residuals": residuals,
                    "score_key": score_key,
                }

        assert best is not None
        # Refit winning architecture on full chronological history after OOT check
        clf_pos = best["make_clf"]()
        clf_pos.fit(X, y_pos)

        clf_5 = None
        if len(np.unique(y_5)) >= 2:
            clf_5 = best["make_clf"]()
            clf_5.fit(X, y_5)

        clf_10 = None
        if len(np.unique(y_10)) >= 2:
            clf_10 = best["make_clf"]()
            clf_10.fit(X, y_10)

        reg = best["make_reg"]()
        reg.fit(X, y_ret)

        if hasattr(clf_pos, "feature_importances_"):
            feat_imp = {col: round(float(imp), 4) for col, imp in zip(X.columns, clf_pos.feature_importances_)}
        elif hasattr(clf_pos, "named_steps") and "logisticregression" in clf_pos.named_steps:
            coefs = np.abs(clf_pos.named_steps["logisticregression"].coef_[0])
            tot_c = float(coefs.sum()) or 1.0
            feat_imp = {col: round(float(c / tot_c), 4) for col, c in zip(X.columns, coefs)}
        else:
            feat_imp = {}

        training_period = f"{dates[0]} to {dates[-1]}"
        neg_outcomes = y_ret[y_ret < 0.0]
        neg_outcome_median = round(float(np.median(neg_outcomes)), 2) if len(neg_outcomes) > 0 else -10.0
        metrics = {
            "accuracy": round(best["acc"], 4),
            "precision": round(best["prec"], 4),
            "recall": round(best["rec"], 4),
            "roc_auc": round(best["auc"], 4),
            "brier_score": round(best["brier"], 4),
            "walk_forward_cv_auc": best["wf_auc"],
            "mae_pct": round(best["mae"], 2),
            "residual_p20": round(float(np.percentile(best["residuals"], 20)), 2),
            "residual_p80": round(float(np.percentile(best["residuals"], 80)), 2),
            "neg_outcome_median": neg_outcome_median,
            "train_samples": int(n_train),
            "test_samples": int(len(X_test)),
            "total_samples": int(n),
            "training_period": training_period,
            "feature_importances": feat_imp,
            "confidence_definition": "Out-of-time validation ROC-AUC x 100 on unseen chronological IPOs (ranking discrimination metric, not guaranteed certainty).",
        }

        is_valid = best["auc"] >= 0.55 and best["acc"] >= 0.55 and n >= MIN_VALIDATED_SAMPLES
        artifact = {
            "model_version": best["name"],
            "is_valid": is_valid,
            "feature_columns": list(X.columns),
            "clf_pos": clf_pos,
            "clf_5": clf_5,
            "clf_10": clf_10,
            "reg": reg,
            "metrics": metrics,
            "trained_at": datetime.now(timezone.utc).isoformat(),
        }
        joblib.dump(artifact, self.model_path)
        if not is_valid:
            self.db.query(ListingPrediction).update(
                {
                    "is_available": False,
                    "status_message": "Prediction unavailable — insufficient validated data.",
                    "expected_return_pct": None,
                }
            )
            self.db.commit()
        logger.info(
            f"Trained {best['name']} on {n} sub-verified historical IPOs ({training_period}); "
            f"OOT accuracy={best['acc']:.3f}, AUC={best['auc']:.3f}, valid={is_valid}"
        )
        return {"is_valid": is_valid, "metrics": metrics, "model_version": best["name"]}

    def predict_for_ipo(self, ipo: IPO) -> ListingPrediction:
        self.db.query(ListingPrediction).filter(ListingPrediction.ipo_id == ipo.id).delete()

        if not self.model_path.exists():
            res = self.train_and_validate()
            if not res.get("is_valid"):
                return self._save_unavailable(ipo.id)

        try:
            artifact = joblib.load(self.model_path)
        except Exception:
            return self._save_unavailable(ipo.id)

        if not artifact.get("is_valid"):
            m = artifact.get("metrics") or {}
            msg = (
                f"Prediction withheld — OOT validation below threshold (AUC={m.get('roc_auc')}, Acc={m.get('accuracy')})."
                if m
                else "Prediction unavailable — insufficient validated data."
            )
            return self._save_unavailable(ipo.id, status_message=msg, metrics=m or None)

        if ipo.latest_sub_total is None:
            return self._save_unavailable(
                ipo.id,
                status_message="Prediction pending live NSE/BSE subscription data (no subscription bids recorded yet).",
                metrics=artifact.get("metrics"),
            )

        company = self.db.query(Company).filter(Company.id == ipo.company_id).first()
        ratio = self.db.query(FinancialRatio).filter(FinancialRatio.ipo_id == ipo.id).order_by(FinancialRatio.id.desc()).first()
        val = self.db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).order_by(ValuationMetric.id.desc()).first()
        mkt = self.db.query(MarketIndicator).filter(MarketIndicator.index_symbol == "^NSEI").order_by(MarketIndicator.trade_date.desc()).first()

        feat = self._build_feature_row(ipo, company, ratio, val, mkt.return_20d_pct if mkt else None)
        X_one = pd.DataFrame([feat])[artifact["feature_columns"]]

        p_pos = float(artifact["clf_pos"].predict_proba(X_one)[0, 1])
        p_5 = float(artifact["clf_5"].predict_proba(X_one)[0, 1]) if artifact.get("clf_5") else max(0.0, p_pos * 0.72)
        p_10 = float(artifact["clf_10"].predict_proba(X_one)[0, 1]) if artifact.get("clf_10") else max(0.0, p_pos * 0.50)

        p_pos = min(0.97, max(0.03, p_pos))
        p_5 = min(p_pos, max(0.01, p_5))
        p_10 = min(p_5, max(0.01, p_10))
        p_neg = max(0.0, 1.0 - p_pos)

        exp_ret = round(float(artifact["reg"].predict(X_one)[0]), 2)
        metrics = artifact["metrics"]
        downside_shift = min(-3.0, float(metrics.get("residual_p20", -10.0)))
        upside_shift = max(3.0, float(metrics.get("residual_p80", 15.0)))
        bear_ret = round(exp_ret + downside_shift, 2)
        bull_ret = round(exp_ret + upside_shift, 2)

        # Bear scenario must reflect loss territory whenever P(loss) >= 5%
        if p_neg >= 0.05 and bear_ret >= 0.0:
            neg_med = float(metrics.get("neg_outcome_median", -10.0))
            bear_ret = round(min(neg_med if neg_med < 0 else -5.0, -1.0), 2)

        # Strict invariant: hide prediction unless bear < base < bull and bear is consistent with P(loss)
        if not (bear_ret < exp_ret < bull_ret) or (p_neg >= 0.05 and bear_ret >= 0.0):
            return self._save_unavailable(
                ipo.id,
                status_message="Prediction hidden — scenario ordering (bear < base < bull) or P(loss) parity check failed.",
                metrics=metrics,
            )

        # Validation confidence = OOT validation ROC-AUC * 100
        conf = round(min(95.0, max(35.0, metrics.get("roc_auc", 0.55) * 100.0)), 1)

        pred = ListingPrediction(
            ipo_id=ipo.id,
            is_available=True,
            status_message=f"Validated chronological model ({metrics['total_samples']} sub-verified IPOs, OOT AUC {metrics['roc_auc']})",
            model_version=artifact["model_version"],
            training_period=metrics["training_period"],
            sample_count=metrics["total_samples"],
            prob_above_issue=round(p_pos * 100.0, 1),
            prob_gain_5pct=round(p_5 * 100.0, 1),
            prob_gain_10pct=round(p_10 * 100.0, 1),
            prob_below_issue=round(p_neg * 100.0, 1),
            expected_return_pct=round(exp_ret, 2),
            bear_return_pct=round(bear_ret, 2),
            base_return_pct=round(exp_ret, 2),
            bull_return_pct=round(bull_ret, 2),
            confidence_score=conf,
            validation_metrics_json=metrics,
            features_used_json=feat,
        )
        self.db.add(pred)
        self.db.flush()
        return pred

    def run_blind_holdout_verification(self, train_ratio: float = 0.70) -> Dict[str, Any]:
        """
        Trains strictly on the earliest `train_ratio` historical IPOs and generates blind
        pre-listing predictions on the newest unseen published IPOs, then verifies every prediction
        against actual published NSE/Yahoo listing outcomes.
        """
        rows = (
            self.db.query(HistoricalPerformance, IPO, Company)
            .join(IPO, HistoricalPerformance.ipo_id == IPO.id)
            .join(Company, IPO.company_id == Company.id)
            .filter(
                HistoricalPerformance.listing_close_gain_pct.isnot(None),
                HistoricalPerformance.listing_date.isnot(None),
                IPO.latest_sub_total.isnot(None),
            )
            .order_by(HistoricalPerformance.listing_date.asc())
            .all()
        )
        if len(rows) < MIN_VALIDATED_SAMPLES:
            return {
                "available": False,
                "message": f"Insufficient sub-verified historical IPOs ({len(rows)}/{MIN_VALIDATED_SAMPLES}).",
                "items": [],
            }

        records: List[Dict[str, Any]] = []
        targets: List[float] = []
        meta: List[Tuple[HistoricalPerformance, IPO]] = []
        for hp, ipo, comp in rows:
            ratio = self.db.query(FinancialRatio).filter(FinancialRatio.ipo_id == ipo.id).first()
            val = self.db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).first()
            records.append(self._build_feature_row(ipo, comp, ratio, val, hp.nifty50_20d_ret_pct))
            targets.append(float(hp.listing_close_gain_pct))
            meta.append((hp, ipo))

        X = pd.DataFrame(records)
        y_ret = np.array(targets)
        y_pos = (y_ret > 0.0).astype(int)

        n = len(X)
        n_train = max(16, int(n * train_ratio))
        if n_train >= n - 4:
            n_train = max(12, n - 5)

        X_tr, X_te = X.iloc[:n_train], X.iloc[n_train:]
        y_pos_tr, y_pos_te = y_pos[:n_train], y_pos[n_train:]
        y_ret_tr, y_ret_te = y_ret[:n_train], y_ret[n_train:]
        te_meta = meta[n_train:]

        clf = make_pipeline(StandardScaler(), LogisticRegression(C=0.35, max_iter=500, random_state=42))
        reg = make_pipeline(StandardScaler(), Ridge(alpha=12.0, random_state=42))
        clf.fit(X_tr, y_pos_tr)
        reg.fit(X_tr, y_ret_tr)

        # Compute training residuals & downside tail strictly within train fold (zero holdout leakage)
        tr_res = y_ret_tr - reg.predict(X_tr)
        downside_shift = min(-3.0, float(np.percentile(tr_res, 20)))
        upside_shift = max(3.0, float(np.percentile(tr_res, 80)))
        neg_tr = y_ret_tr[y_ret_tr < 0.0]
        neg_med = float(np.median(neg_tr)) if len(neg_tr) > 0 else -10.0

        probs = clf.predict_proba(X_te)[:, 1]
        preds_ret = reg.predict(X_te)

        acc = float(accuracy_score(y_pos_te, (probs >= 0.5).astype(int)))
        prec = float(precision_score(y_pos_te, (probs >= 0.5).astype(int), zero_division=0))
        rec = float(recall_score(y_pos_te, (probs >= 0.5).astype(int), zero_division=0))
        auc = float(roc_auc_score(y_pos_te, probs)) if len(np.unique(y_pos_te)) >= 2 else None
        brier = float(brier_score_loss(y_pos_te, probs))
        mae = float(mean_absolute_error(y_ret_te, preds_ret))

        items: List[Dict[str, Any]] = []
        in_band = 0
        high_conf_hits: List[bool] = []
        low_conf_hits: List[bool] = []
        for idx, (hp, ipo) in enumerate(te_meta):
            p_pos = float(min(0.97, max(0.03, probs[idx])))
            p_loss = 1.0 - p_pos
            exp_r = round(float(preds_ret[idx]), 2)
            bear_r = round(exp_r + downside_shift, 2)
            bull_r = round(exp_r + upside_shift, 2)
            if p_loss >= 0.05 and bear_r >= 0.0:
                bear_r = round(min(neg_med if neg_med < 0 else -5.0, -1.0), 2)
            actual_r = round(float(hp.listing_close_gain_pct), 2)
            pred_pos = p_pos >= 0.5
            act_pos = actual_r > 0.0
            dir_match = pred_pos == act_pos
            band_hit = bear_r <= actual_r <= bull_r
            if band_hit:
                in_band += 1
            if p_pos >= 0.70:
                high_conf_hits.append(act_pos)
            elif p_pos < 0.50:
                low_conf_hits.append(act_pos)

            items.append(
                {
                    "ipo_id": ipo.id,
                    "company_name": ipo.company_name,
                    "symbol": hp.symbol,
                    "board_type": hp.board_type,
                    "listing_date": str(hp.listing_date),
                    "subscription_x": ipo.latest_sub_total,
                    "prob_above_issue_pct": round(p_pos * 100.0, 1),
                    "expected_return_pct": exp_r,
                    "bear_return_pct": bear_r,
                    "bull_return_pct": bull_r,
                    "actual_open_gain_pct": hp.listing_open_gain_pct,
                    "actual_close_gain_pct": actual_r,
                    "direction_matched": dir_match,
                    "inside_band": band_hit,
                    "abs_error_pct": round(abs(actual_r - exp_r), 2),
                }
            )

        items.reverse()  # newest first
        return {
            "available": True,
            "model_version": "chrono-logreg-v1.1",
            "train_count": int(n_train),
            "train_period": f"{meta[0][0].listing_date} to {meta[n_train - 1][0].listing_date}",
            "holdout_count": int(len(te_meta)),
            "holdout_period": f"{te_meta[0][0].listing_date} to {te_meta[-1][0].listing_date}",
            "directional_accuracy_pct": round(acc * 100.0, 1),
            "precision_pct": round(prec * 100.0, 1),
            "recall_pct": round(rec * 100.0, 1),
            "roc_auc": round(auc, 4) if auc is not None else None,
            "brier_score": round(brier, 4),
            "mae_pct": round(mae, 2),
            "band_coverage_pct": round((in_band / len(te_meta)) * 100.0, 1) if te_meta else None,
            "high_conf_win_rate_pct": round(sum(high_conf_hits) / len(high_conf_hits) * 100.0, 1) if high_conf_hits else None,
            "low_conf_win_rate_pct": round(sum(low_conf_hits) / len(low_conf_hits) * 100.0, 1) if low_conf_hits else None,
            "items": items,
        }

    def _save_unavailable(
        self,
        ipo_id: int,
        status_message: str = "Prediction unavailable — insufficient validated data.",
        metrics: Optional[Dict[str, Any]] = None,
    ) -> ListingPrediction:
        pred = ListingPrediction(
            ipo_id=ipo_id,
            is_available=False,
            status_message=status_message,
            validation_metrics_json=metrics,
        )
        self.db.add(pred)
        self.db.flush()
        return pred
