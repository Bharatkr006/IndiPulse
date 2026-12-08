from __future__ import annotations

from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.models import FinancialRatio, FinancialStatement, GovernanceRisk, IPO


def _safe_pct_growth(curr: Optional[float], prev: Optional[float]) -> Optional[float]:
    if curr is None or prev is None or prev <= 0:
        return None
    return round(((curr / prev) - 1.0) * 100.0, 2)


def _safe_ratio(num: Optional[float], den: Optional[float], scale: float = 1.0) -> Optional[float]:
    if num is None or den is None or den <= 0:
        return None
    return round((num / den) * scale, 2)


class FinancialAnalysisEngine:
    """Computes validated financial ratios & detects accounting quality red flags."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def analyze_ipo_financials(self, ipo: IPO) -> Optional[FinancialRatio]:
        stmts: List[FinancialStatement] = (
            self.db.query(FinancialStatement)
            .filter(FinancialStatement.ipo_id == ipo.id)
            .order_by(FinancialStatement.period_label.asc())
            .all()
        )
        if not stmts:
            return None

        # Prefer CONSOLIDATED over STANDALONE when both exist
        consolidated = [s for s in stmts if s.statement_basis == "CONSOLIDATED"]
        active = consolidated if consolidated else stmts

        # Clear prior computed ratios for idempotency
        self.db.query(FinancialRatio).filter(FinancialRatio.ipo_id == ipo.id).delete()

        # Sort FY labels chronologically (FY22, FY23, FY24, FY25, 6MFY26)
        def sort_key(s: FinancialStatement):
            lbl = s.period_label.upper()
            is_interim = 1 if ("M" in lbl or "Q" in lbl or "H" in lbl) else 0
            digits = "".join(c for c in lbl[-2:] if c.isdigit()) or "00"
            return (int(digits), is_interim)

        active_sorted = sorted(active, key=sort_key)
        annual_only = [s for s in active_sorted if s.period_months >= 12] or active_sorted

        latest_ratio: Optional[FinancialRatio] = None
        for idx, stmt in enumerate(active_sorted):
            prev = active_sorted[idx - 1] if idx > 0 and stmt.period_months == active_sorted[idx - 1].period_months else None
            rev_growth = _safe_pct_growth(stmt.revenue_ops, prev.revenue_ops if prev else None)
            ebitda_growth = _safe_pct_growth(stmt.ebitda, prev.ebitda if prev else None)
            pat_growth = _safe_pct_growth(stmt.pat, prev.pat if prev else None)

            # 3Y CAGR if >= 3 annual periods
            cagr_3y = None
            if len(annual_only) >= 3 and stmt == annual_only[-1]:
                first = annual_only[0]
                years = len(annual_only) - 1
                if first.revenue_ops and first.revenue_ops > 0 and stmt.revenue_ops and stmt.revenue_ops > 0:
                    cagr_3y = round((((stmt.revenue_ops / first.revenue_ops) ** (1.0 / years)) - 1.0) * 100.0, 2)

            ebitda_margin = _safe_ratio(stmt.ebitda, stmt.revenue_ops, 100.0)
            pat_margin = _safe_ratio(stmt.pat, stmt.revenue_ops, 100.0)

            # Annualize interim PAT if calculating ROE/ROCE on <12M
            ann_factor = 12.0 / stmt.period_months if stmt.period_months and stmt.period_months < 12 else 1.0
            ann_pat = stmt.pat * ann_factor if stmt.pat is not None else None
            ann_ebitda = stmt.ebitda * ann_factor if stmt.ebitda is not None else None

            roe = stmt.ronw_reported_pct if stmt.ronw_reported_pct is not None else _safe_ratio(ann_pat, stmt.net_worth, 100.0)
            cap_employed = (
                (stmt.net_worth + (stmt.total_debt or 0.0))
                if stmt.net_worth is not None
                else None
            )
            roce = _safe_ratio(ann_ebitda, cap_employed, 100.0)
            de_ratio = _safe_ratio(stmt.total_debt, stmt.net_worth, 1.0)
            curr_ratio = _safe_ratio(stmt.current_assets, stmt.current_liabilities, 1.0)
            ocf_pat = (
                round(stmt.operating_cash_flow / stmt.pat, 2)
                if stmt.operating_cash_flow is not None and stmt.pat is not None and stmt.pat > 0
                else None
            )

            pbt_approx = (stmt.pat / 0.75) if stmt.pat is not None and stmt.pat > 0 else None
            other_inc_pct = _safe_ratio(stmt.other_income, pbt_approx, 100.0) if stmt.other_income is not None else None

            signals = self._evaluate_quality_signals(
                stmt, prev, rev_growth, ebitda_margin, pat_margin, roe, de_ratio, ocf_pat, other_inc_pct
            )

            ratio_row = FinancialRatio(
                ipo_id=ipo.id,
                period_label=stmt.period_label,
                statement_basis=stmt.statement_basis,
                revenue_growth_yoy_pct=rev_growth,
                revenue_cagr_3y_pct=cagr_3y,
                ebitda_growth_yoy_pct=ebitda_growth,
                ebitda_margin_pct=ebitda_margin,
                pat_growth_yoy_pct=pat_growth,
                pat_margin_pct=pat_margin,
                roe_pct=roe,
                roce_pct=roce,
                debt_to_equity=de_ratio,
                current_ratio=curr_ratio,
                ocf_to_pat_ratio=ocf_pat,
                other_income_to_pbt_pct=other_inc_pct,
                quality_signals_json=signals,
                calculation_notes=f"Normalized unit: {stmt.normalized_unit}; Basis: {stmt.statement_basis}; Source: {stmt.source_doc or 'Prospectus'} ({stmt.page_ref or 'N/A'})",
            )
            self.db.add(ratio_row)
            latest_ratio = ratio_row

        self.db.flush()
        return latest_ratio

    def _evaluate_quality_signals(
        self,
        stmt: FinancialStatement,
        prev: Optional[FinancialStatement],
        rev_growth: Optional[float],
        ebitda_margin: Optional[float],
        pat_margin: Optional[float],
        roe: Optional[float],
        de: Optional[float],
        ocf_pat: Optional[float],
        other_inc_pct: Optional[float],
    ) -> Dict[str, Any]:
        positives: List[str] = []
        warnings: List[str] = []

        if rev_growth is not None and rev_growth >= 15:
            positives.append(f"Strong YoY revenue growth ({rev_growth}%)")
        elif rev_growth is not None and rev_growth < 0:
            warnings.append(f"Declining revenue ({rev_growth}% YoY)")

        if pat_margin is not None and pat_margin >= 10:
            positives.append(f"Healthy PAT margin ({pat_margin}%)")
        elif stmt.pat is not None and stmt.pat <= 0:
            warnings.append("Loss-making in latest analyzed period")

        if roe is not None and roe >= 15:
            positives.append(f"Strong ROE ({roe}%)")

        if de is not None and de <= 0.40:
            positives.append(f"Conservative leverage (D/E {de}x)")
        elif de is not None and de > 1.2:
            warnings.append(f"Elevated debt-to-equity ({de}x)")

        if ocf_pat is not None and ocf_pat >= 0.7:
            positives.append(f"Cash-backed earnings (OCF/PAT {ocf_pat}x)")
        elif stmt.operating_cash_flow is not None and stmt.operating_cash_flow < 0 and (stmt.pat or 0) > 0:
            warnings.append("Negative operating cash flow despite positive accounting PAT")

        # Detect sudden Other Income inflation (Lenskart-style pre-IPO profit boost check)
        if other_inc_pct is not None and other_inc_pct > 35:
            warnings.append(f"High dependence on Other Income (~{other_inc_pct}% of estimated PBT)")
            self._record_financial_red_flag(
                stmt.ipo_id,
                "OTHER_INCOME_SPIKE",
                "HIGH",
                f"Elevated Other Income reliance in {stmt.period_label}",
                f"Other income ({stmt.other_income} Cr) accounts for ~{other_inc_pct}% of estimated PBT; verify non-operating/fair-value gains.",
                stmt.source_doc,
                stmt.page_ref,
            )

        if stmt.operating_cash_flow is not None and stmt.operating_cash_flow < 0 and (stmt.pat or 0) > 0:
            self._record_financial_red_flag(
                stmt.ipo_id,
                "CASHFLOW",
                "MEDIUM",
                f"Cash flow divergence in {stmt.period_label}",
                f"Reported PAT is ₹{stmt.pat} Cr while Operating Cash Flow is ₹{stmt.operating_cash_flow} Cr.",
                stmt.source_doc,
                stmt.page_ref,
            )

        return {"positives": positives, "warnings": warnings}

    def _record_financial_red_flag(
        self,
        ipo_id: int,
        category: str,
        severity: str,
        title: str,
        description: str,
        source_doc: Optional[str],
        page_ref: Optional[str],
    ) -> None:
        exists = (
            self.db.query(GovernanceRisk)
            .filter(GovernanceRisk.ipo_id == ipo_id, GovernanceRisk.category == category, GovernanceRisk.title == title)
            .first()
        )
        if not exists:
            self.db.add(
                GovernanceRisk(
                    ipo_id=ipo_id,
                    category=category,
                    severity=severity,
                    title=title,
                    description=description,
                    triggers_override=False,
                    source_doc=source_doc,
                    page_ref=page_ref,
                )
            )
