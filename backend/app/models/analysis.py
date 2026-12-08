from datetime import date, datetime, timezone
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class IPOScore(Base):
    __tablename__ = "ipo_scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    framework_version: Mapped[str] = mapped_column(String(40), default="v1.0", nullable=False)
    horizon_profile: Mapped[str] = mapped_column(String(40), default="LONG_TERM", nullable=False)
    board_config: Mapped[str] = mapped_column(String(30), default="MAINBOARD", nullable=False)

    # Category scores (out of configured weights: 25, 20, 15, 10, 15, 15)
    financial_score: Mapped[float] = mapped_column(Float, nullable=False)
    business_score: Mapped[float] = mapped_column(Float, nullable=False)
    valuation_score: Mapped[float] = mapped_column(Float, nullable=False)
    structure_score: Mapped[float] = mapped_column(Float, nullable=False)
    governance_score: Mapped[float] = mapped_column(Float, nullable=False)
    market_subscription_score: Mapped[float] = mapped_column(Float, nullable=False)

    raw_total_score: Mapped[float] = mapped_column(Float, nullable=False)
    final_score: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    classification: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    # High Priority | Strong Candidate | Watchlist | Weak | Avoid

    risk_override_triggered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    risk_override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    breakdown_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    ipo: Mapped["IPO"] = relationship(back_populates="scores")


class ScoreChangelog(Base):
    __tablename__ = "score_changelogs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    horizon_profile: Mapped[str] = mapped_column(String(40), nullable=False)
    previous_final_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    new_final_score: Mapped[float] = mapped_column(Float, nullable=False)
    previous_classification: Mapped[str | None] = mapped_column(String(40), nullable=True)
    new_classification: Mapped[str] = mapped_column(String(40), nullable=False)
    deltas_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    trigger_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class AIResearchReport(Base):
    __tablename__ = "ai_research_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    model_used: Mapped[str] = mapped_column(String(100), nullable=False)
    gemini_status: Mapped[str] = mapped_column(String(60), nullable=False)
    data_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    data_fingerprint: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    # GENERATED_GEMINI | DETERMINISTIC_FALLBACK | PARTIAL

    verdict: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    # APPLY | APPLY WITH CAUTION | WATCH | AVOID
    long_term_view: Mapped[str | None] = mapped_column(Text, nullable=True)
    listing_gain_view: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Full 15-section structured report
    sections_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    citations_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    executive_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    markdown_body: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    ipo: Mapped["IPO"] = relationship(back_populates="reports")


class ListingPrediction(Base):
    __tablename__ = "listing_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status_message: Mapped[str] = mapped_column(String(300), nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    training_period: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sample_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    prob_above_issue: Mapped[float | None] = mapped_column(Float, nullable=True)
    prob_gain_5pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    prob_gain_10pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    prob_below_issue: Mapped[float | None] = mapped_column(Float, nullable=True)

    expected_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bear_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    base_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bull_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    validation_metrics_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    features_used_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    ipo: Mapped["IPO"] = relationship(back_populates="predictions")


class HistoricalPerformance(Base):
    __tablename__ = "historical_performances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    sector: Mapped[str | None] = mapped_column(String(150), nullable=True, index=True)
    board_type: Mapped[str] = mapped_column(String(30), default="MAINBOARD", nullable=False, index=True)
    listing_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    issue_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    listing_open_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    listing_close_price: Mapped[float | None] = mapped_column(Float, nullable=True)

    listing_open_gain_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    listing_close_gain_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_5d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_30d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_90d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_180d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_365d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    market_regime_at_open: Mapped[str | None] = mapped_column(String(30), nullable=True)  # BULLISH | BEARISH | SIDEWAYS
    nifty50_20d_ret_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(120), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    ipo: Mapped["IPO"] = relationship(back_populates="historical_performance")


class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    run_name: Mapped[str] = mapped_column(String(150), nullable=False)
    framework_version: Mapped[str] = mapped_column(String(40), default="v1.0", nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    total_ipos_tested: Mapped[int] = mapped_column(Integer, nullable=False)
    recommended_count: Mapped[int] = mapped_column(Integer, nullable=False)

    win_rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_listing_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    median_listing_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    loss_rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_drawdown_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    precision_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    recall_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    roc_auc: Mapped[float | None] = mapped_column(Float, nullable=True)

    breakdown_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
