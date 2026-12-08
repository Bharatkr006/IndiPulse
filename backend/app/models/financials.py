from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class FinancialStatement(Base):
    __tablename__ = "financial_statements"
    __table_args__ = (UniqueConstraint("ipo_id", "period_label", "statement_basis", name="uq_fin_stmt"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    period_label: Mapped[str] = mapped_column(String(40), nullable=False)  # FY23, FY24, FY25, 6MFY26
    period_months: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    statement_basis: Mapped[str] = mapped_column(String(30), default="CONSOLIDATED", nullable=False)  # CONSOLIDATED | STANDALONE
    original_unit: Mapped[str] = mapped_column(String(40), default="INR_CRORE", nullable=False)
    normalized_unit: Mapped[str] = mapped_column(String(40), default="INR_CRORE", nullable=False)

    # All monetary metrics normalized to INR Crores
    revenue_ops: Mapped[float | None] = mapped_column(Float, nullable=True)
    other_income: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_income: Mapped[float | None] = mapped_column(Float, nullable=True)
    ebitda: Mapped[float | None] = mapped_column(Float, nullable=True)
    pat: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_assets: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_worth: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_debt: Mapped[float | None] = mapped_column(Float, nullable=True)
    cash_and_equivalents: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_assets: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_liabilities: Mapped[float | None] = mapped_column(Float, nullable=True)
    operating_cash_flow: Mapped[float | None] = mapped_column(Float, nullable=True)
    capex: Mapped[float | None] = mapped_column(Float, nullable=True)
    free_cash_flow: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps_basic: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps_diluted: Mapped[float | None] = mapped_column(Float, nullable=True)
    nav_per_share: Mapped[float | None] = mapped_column(Float, nullable=True)
    ronw_reported_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    is_reported: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source_doc: Mapped[str | None] = mapped_column(String(200), nullable=True)
    page_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    raw_values_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    ipo: Mapped["IPO"] = relationship(back_populates="financial_statements")


class FinancialRatio(Base):
    __tablename__ = "financial_ratios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    period_label: Mapped[str] = mapped_column(String(40), nullable=False)
    statement_basis: Mapped[str] = mapped_column(String(30), default="CONSOLIDATED", nullable=False)

    revenue_growth_yoy_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue_cagr_3y_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    ebitda_growth_yoy_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    ebitda_margin_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    pat_growth_yoy_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    pat_margin_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    roe_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    roce_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    debt_to_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    ocf_to_pat_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    other_income_to_pbt_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    quality_signals_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    calculation_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    ipo: Mapped["IPO"] = relationship(back_populates="financial_ratios")


class ValuationMetric(Base):
    __tablename__ = "valuation_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    basis_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_cap_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    enterprise_value_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    pe_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    pb_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    ev_ebitda: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_to_sales: Mapped[float | None] = mapped_column(Float, nullable=True)
    peer_median_pe: Mapped[float | None] = mapped_column(Float, nullable=True)
    peer_median_pb: Mapped[float | None] = mapped_column(Float, nullable=True)
    peer_median_ev_ebitda: Mapped[float | None] = mapped_column(Float, nullable=True)
    peers_json: Mapped[list | None] = mapped_column(JSON, nullable=True)

    verdict: Mapped[str] = mapped_column(String(40), default="UNAVAILABLE", nullable=False)
    # Attractive | Fairly Valued | Expensive | Highly Overvalued | UNAVAILABLE
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    calculations_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    ipo: Mapped["IPO"] = relationship(back_populates="valuation_metrics")
