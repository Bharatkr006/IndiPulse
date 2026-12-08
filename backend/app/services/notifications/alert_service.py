from __future__ import annotations

from typing import Optional
from sqlalchemy.orm import Session

from app.models import AlertPreference, GovernanceRisk, IPO, IPOScore, Notification


class AlertService:
    """Evaluates alert rules and emits deduplicated user/system notifications."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _emit_once(
        self,
        ipo_id: Optional[int],
        event_type: str,
        severity: str,
        title: str,
        message: str,
        metadata: Optional[dict] = None,
    ) -> None:
        exists = (
            self.db.query(Notification)
            .filter(Notification.ipo_id == ipo_id, Notification.event_type == event_type, Notification.title == title)
            .first()
        )
        if not exists:
            self.db.add(
                Notification(
                    ipo_id=ipo_id,
                    event_type=event_type,
                    severity=severity,
                    title=title,
                    message=message,
                    metadata_json=metadata,
                )
            )

    def evaluate_ipo_alerts(self, ipo: IPO, score: Optional[IPOScore] = None) -> None:
        prefs = self.db.query(AlertPreference).all()
        score_thresh = min((p.high_score_threshold for p in prefs if p.notify_high_score), default=80.0)
        sub_thresh = min((p.subscription_spike_x for p in prefs if p.notify_subscription_spike), default=10.0)

        if score and score.final_score >= score_thresh and not score.risk_override_triggered:
            self._emit_once(
                ipo.id,
                "HIGH_SCORE_IPO",
                "SUCCESS",
                f"High-Scoring IPO: {ipo.company_name} ({score.final_score}/100)",
                f"{ipo.company_name} ({ipo.board_type}) scored {score.final_score}/100 — {score.classification}.",
                {"score": score.final_score, "classification": score.classification},
            )

        if ipo.latest_sub_total is not None and ipo.latest_sub_total >= sub_thresh:
            self._emit_once(
                ipo.id,
                "SUBSCRIPTION_SPIKE",
                "INFO",
                f"Strong Subscription Demand: {ipo.company_name} ({ipo.latest_sub_total}x)",
                f"Official consolidated demand reached {ipo.latest_sub_total}x (QIB: {ipo.latest_sub_qib or 'N/A'}x, Retail: {ipo.latest_sub_retail or 'N/A'}x).",
                {"total_x": ipo.latest_sub_total},
            )

        critical_risks = (
            self.db.query(GovernanceRisk)
            .filter(GovernanceRisk.ipo_id == ipo.id, GovernanceRisk.severity.in_(["CRITICAL", "HIGH"]))
            .all()
        )
        for r in critical_risks[:2]:
            self._emit_once(
                ipo.id,
                "MAJOR_RISK",
                "CRITICAL" if r.severity == "CRITICAL" else "WARNING",
                f"Risk Alert ({ipo.company_name}): {r.title}",
                r.description,
                {"category": r.category, "severity": r.severity},
            )

        if ipo.status == "LISTED" and ipo.historical_performance:
            hp = ipo.historical_performance
            if hp.listing_close_gain_pct is not None:
                self._emit_once(
                    ipo.id,
                    "LISTING_RESULT",
                    "SUCCESS" if hp.listing_close_gain_pct >= 0 else "WARNING",
                    f"Listing Result: {ipo.company_name} ({hp.listing_close_gain_pct:+.1f}%)",
                    f"Listed at ₹{hp.listing_open_price} and closed Day 1 at ₹{hp.listing_close_price} vs issue ₹{hp.issue_price}.",
                )
