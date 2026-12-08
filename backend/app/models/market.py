from datetime import date, datetime, timezone
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class MarketIndicator(Base):
    __tablename__ = "market_indicators"
    __table_args__ = (UniqueConstraint("trade_date", "index_symbol", name="uq_market_date_symbol"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    index_symbol: Mapped[str] = mapped_column(String(40), nullable=False, index=True)  # ^NSEI | ^CRSLDX | ^INDIAVIX
    index_name: Mapped[str] = mapped_column(String(100), nullable=False)
    close_value: Mapped[float] = mapped_column(Float, nullable=False)
    return_1d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_20d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_60d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    volatility_20d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    regime: Mapped[str] = mapped_column(String(30), default="SIDEWAYS", nullable=False)  # BULLISH | BEARISH | SIDEWAYS
    source: Mapped[str] = mapped_column(String(80), default="Yahoo Finance", nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (UniqueConstraint("user_id", "ipo_id", name="uq_user_watchlist_ipo"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_alert_sub_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    ipo_id: Mapped[int | None] = mapped_column(ForeignKey("ipos.id", ondelete="SET NULL"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    # HIGH_SCORE_IPO | ENTERED_SUBSCRIPTION | SUBSCRIPTION_SPIKE | MAJOR_RISK | NEW_PROSPECTUS | LISTING_RESULT | SOURCE_FAILURE
    severity: Mapped[str] = mapped_column(String(20), default="INFO", nullable=False)  # INFO | SUCCESS | WARNING | CRITICAL
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )


class AlertPreference(Base):
    __tablename__ = "alert_preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    notify_high_score: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    high_score_threshold: Mapped[float] = mapped_column(Float, default=80.0, nullable=False)
    notify_subscription_open: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_subscription_spike: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    subscription_spike_x: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)
    notify_major_risk: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_new_prospectus: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_listing_result: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
