from datetime import date, datetime, timezone
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class IPO(Base):
    __tablename__ = "ipos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    company_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    symbol_nse: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    scrip_code_bse: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    exchange: Mapped[str] = mapped_column(String(50), default="NSE/BSE", nullable=False)
    board_type: Mapped[str] = mapped_column(String(30), default="MAINBOARD", nullable=False, index=True)  # MAINBOARD | SME
    issue_type: Mapped[str | None] = mapped_column(String(120), nullable=True)  # Fresh Issue | Offer for Sale | Fresh + OFS
    bidding_type: Mapped[str | None] = mapped_column(String(64), nullable=True)  # Book Building | Fixed Price
    status: Mapped[str] = mapped_column(String(40), default="UPCOMING", nullable=False, index=True)
    # UPCOMING | OPEN | CLOSED | LISTED | WITHDRAWN

    open_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    close_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    listing_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)

    price_band_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_band_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    issue_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    face_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    lot_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_investment: Mapped[float | None] = mapped_column(Float, nullable=True)

    total_issue_size_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    fresh_issue_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    ofs_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    ofs_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_shares_offered: Mapped[int | None] = mapped_column(Integer, nullable=True)

    registrar_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    registrar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    lead_managers_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    use_of_proceeds_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    allotment_meta_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    sme_risk_meta_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Latest live snapshot fields (synced from SubscriptionHistory & HistoricalPerformance)
    latest_sub_qib: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_sub_nii: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_sub_retail: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_sub_total: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Provenance & reliability metadata
    primary_source: Mapped[str] = mapped_column(String(100), nullable=False)
    sources_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    data_quality_flags: Mapped[list | None] = mapped_column(JSON, nullable=True)
    last_discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    company: Mapped["Company"] = relationship(back_populates="ipos")
    offer_documents: Mapped[list["OfferDocument"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    financial_statements: Mapped[list["FinancialStatement"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    financial_ratios: Mapped[list["FinancialRatio"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    valuation_metrics: Mapped[list["ValuationMetric"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    governance_risks: Mapped[list["GovernanceRisk"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    subscription_history: Mapped[list["SubscriptionHistory"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    scores: Mapped[list["IPOScore"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    reports: Mapped[list["AIResearchReport"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    predictions: Mapped[list["ListingPrediction"]] = relationship(back_populates="ipo", cascade="all, delete-orphan")
    historical_performance: Mapped["HistoricalPerformance | None"] = relationship(
        back_populates="ipo", uselist=False, cascade="all, delete-orphan"
    )


class OfferDocument(Base):
    __tablename__ = "offer_documents"
    __table_args__ = (UniqueConstraint("ipo_id", "doc_type", "source_url", name="uq_offer_doc"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(60), nullable=False)  # DRHP | RHP | FINAL_PROSPECTUS | RATIOS_BASIS | ANCHOR | ADDENDUM
    title: Mapped[str] = mapped_column(String(400), nullable=False)
    source_name: Mapped[str] = mapped_column(String(80), nullable=False)  # SEBI | NSE | BSE
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    filing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    local_path: Mapped[str | None] = mapped_column(String(600), nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extraction_status: Mapped[str] = mapped_column(String(40), default="PENDING", nullable=False)
    # PENDING | DOWNLOADED | EXTRACTED | OCR_EXTRACTED | FAILED
    extraction_method: Mapped[str | None] = mapped_column(String(60), nullable=True)
    extracted_sections_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    extraction_log: Mapped[str | None] = mapped_column(Text, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    ipo: Mapped["IPO"] = relationship(back_populates="offer_documents")


class SubscriptionHistory(Base):
    __tablename__ = "subscription_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )
    qib_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    nii_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    bnii_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    snii_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    retail_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    employee_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    shareholder_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_categories_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(String(80), nullable=False)

    ipo: Mapped["IPO"] = relationship(back_populates="subscription_history")


class GovernanceRisk(Base):
    __tablename__ = "governance_risks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    # PROMOTER_PLEDGE | LITIGATION | AUDITOR | RELATED_PARTY | REGULATORY | DISCLOSURE | OTHER_INCOME_SPIKE | CASHFLOW | SME_RISK
    severity: Mapped[str] = mapped_column(String(20), nullable=False)  # CRITICAL | HIGH | MEDIUM | LOW
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    triggers_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_doc: Mapped[str | None] = mapped_column(String(120), nullable=True)
    page_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    ipo: Mapped["IPO"] = relationship(back_populates="governance_risks")
