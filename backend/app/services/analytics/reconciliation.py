from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.models import (
    FinancialStatement,
    GovernanceRisk,
    IPO,
    OfferDocument,
    SubscriptionHistory,
    ValuationMetric,
)


def utc_iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def derive_ipo_status(ipo: IPO, now_utc: Optional[datetime] = None) -> str:
    """
    Derives lifecycle status dynamically from IST timestamps rather than relying on stale stored labels:
    UPCOMING -> OPEN -> CLOSED -> ALLOTTED -> LISTED (or WITHDRAWN).
    """
    if (ipo.status or "").upper() == "WITHDRAWN":
        return "WITHDRAWN"

    now_ist = (now_utc or datetime.now(timezone.utc)) + timedelta(hours=5, minutes=30)
    today_ist = now_ist.date()

    if ipo.historical_performance and ipo.historical_performance.listing_close_price is not None:
        return "LISTED"
    if ipo.listing_date and today_ist >= ipo.listing_date:
        return "LISTED"

    if ipo.open_date and today_ist < ipo.open_date:
        return "UPCOMING"

    if ipo.open_date and ipo.close_date:
        if ipo.open_date <= today_ist < ipo.close_date:
            return "OPEN"
        if today_ist == ipo.close_date:
            # NSE/BSE IPO bidding closes at 17:00 IST on close_date
            return "OPEN" if now_ist.hour < 17 else "CLOSED"
        if today_ist > ipo.close_date:
            # Allotment typically finalized T+1 / T+2 calendar days after close
            if (today_ist - ipo.close_date).days >= 2 and (not ipo.listing_date or today_ist < ipo.listing_date):
                return "ALLOTTED"
            return "CLOSED"

    return ipo.status or "UPCOMING"


def run_consistency_checks(
    ipo: IPO,
    stmts: List[FinancialStatement],
    val: Optional[ValuationMetric],
    sub_latest: Optional[SubscriptionHistory],
    docs: List[OfferDocument],
) -> Dict[str, Any]:
    """
    Reconciles parts to totals and validates mathematical consistency & data completeness.
    If consistency checks fail or key docs fail, flags the report and suppresses directional verdicts.
    """
    checks: List[Dict[str, Any]] = []
    flagged_issues: List[str] = []

    # 1. Price Band & Lot Size / Min Investment Check
    if ipo.price_band_low and ipo.price_band_high:
        ok_band = ipo.price_band_low <= ipo.price_band_high
        checks.append({
            "name": "Price Band Ordering",
            "passed": ok_band,
            "detail": f"₹{ipo.price_band_low} <= ₹{ipo.price_band_high}",
        })
        if not ok_band:
            flagged_issues.append("Price band low exceeds price band high.")

    if ipo.lot_size and ipo.price_band_high and ipo.min_investment:
        expected_min = ipo.lot_size * ipo.price_band_high
        diff_pct = abs(expected_min - ipo.min_investment) / max(1.0, expected_min) * 100.0
        ok_lot = diff_pct <= 2.0
        checks.append({
            "name": "Lot Size x Cap Price = Min Investment",
            "passed": ok_lot,
            "detail": f"{ipo.lot_size} x ₹{ipo.price_band_high} = ₹{expected_min:,.0f} vs ₹{ipo.min_investment:,.0f}",
        })
        if not ok_lot:
            flagged_issues.append(f"Minimum investment mismatch ({diff_pct:.1f}% delta).")

    # 2. Fresh + OFS = Total Issue Size Check
    if ipo.fresh_issue_cr is not None and ipo.ofs_cr is not None and ipo.total_issue_size_cr:
        part_sum = ipo.fresh_issue_cr + ipo.ofs_cr
        diff_pct = abs(part_sum - ipo.total_issue_size_cr) / max(1.0, ipo.total_issue_size_cr) * 100.0
        ok_struct = diff_pct <= 8.0
        checks.append({
            "name": "Fresh + OFS = Total Issue Size",
            "passed": ok_struct,
            "detail": f"₹{ipo.fresh_issue_cr} + ₹{ipo.ofs_cr} = ₹{part_sum:.2f} Cr vs Total ₹{ipo.total_issue_size_cr} Cr",
        })
        if not ok_struct:
            flagged_issues.append(f"Fresh issue + OFS (₹{part_sum:.1f} Cr) does not reconcile with Total Issue Size (₹{ipo.total_issue_size_cr} Cr).")

    # 3. Subscription Category Quota Sum (~100%) & Weighted Multiple Reconciliation
    if sub_latest and sub_latest.raw_categories_json:
        raw = sub_latest.raw_categories_json
        cat_rows = [
            r for r in raw
            if str(r.get("srNo") or "").strip() in {"1", "2", "3", "4", "5"}
            and r.get("noOfSharesOffered")
            and str(r.get("noOfSharesOffered")).strip() not in {"", "0", "0.0"}
        ]
        tot_row = next((r for r in raw if str(r.get("category") or "").strip().lower() == "total"), None)
        if cat_rows and tot_row and tot_row.get("noOfSharesOffered"):
            try:
                tot_offered = float(tot_row["noOfSharesOffered"])
                tot_mult = float(tot_row.get("noOfTime") or 0)
                if tot_offered > 0:
                    sum_cat_offered = sum(float(r["noOfSharesOffered"]) for r in cat_rows)
                    quota_sum_pct = (sum_cat_offered / tot_offered) * 100.0
                    ok_quota = 95.0 <= quota_sum_pct <= 105.0
                    checks.append({
                        "name": "Category Quotas Sum to 100%",
                        "passed": ok_quota,
                        "detail": f"Category shares sum to {quota_sum_pct:.1f}% of total offered",
                    })
                    if not ok_quota:
                        flagged_issues.append(f"IPO quota shares sum to {quota_sum_pct:.1f}% instead of ~100%.")

                    weighted_mult = sum(
                        (float(r.get("noOfTime") or 0) * (float(r["noOfSharesOffered"]) / tot_offered))
                        for r in cat_rows
                    )
                    if tot_mult > 0:
                        rel_err = abs(weighted_mult - tot_mult) / max(0.1, tot_mult)
                        ok_mult = rel_err <= 0.12 or abs(weighted_mult - tot_mult) <= 0.5
                        checks.append({
                            "name": "Sigma(Category Multiple x Quota) = Total Multiple",
                            "passed": ok_mult,
                            "detail": f"Weighted {weighted_mult:.2f}x vs Reported {tot_mult:.2f}x",
                        })
                        if not ok_mult:
                            flagged_issues.append(f"Category-weighted subscription ({weighted_mult:.2f}x) diverges from total ({tot_mult:.2f}x).")
            except (ValueError, TypeError):
                pass

    # 4. EPS x P/E = Basis Price Check
    annual_stmts = [s for s in stmts if s.period_months >= 12]
    latest_ann = annual_stmts[-1] if annual_stmts else None
    if val and val.pe_ratio and val.basis_price and latest_ann and latest_ann.eps_diluted and latest_ann.eps_diluted > 0:
        implied_p = val.pe_ratio * latest_ann.eps_diluted
        diff_pct = abs(implied_p - val.basis_price) / max(1.0, val.basis_price) * 100.0
        ok_pe = diff_pct <= 2.5
        checks.append({
            "name": "EPS x P/E = Issue Price",
            "passed": ok_pe,
            "detail": f"₹{latest_ann.eps_diluted} x {val.pe_ratio}x = ₹{implied_p:.2f} vs ₹{val.basis_price}",
        })
        if not ok_pe:
            flagged_issues.append(f"Valuation P/E x EPS (₹{implied_p:.2f}) does not reconcile with issue price ₹{val.basis_price}.")

    # 5. Completeness & Document Availability Check
    comp_points = 0
    if ipo.price_band_high or ipo.issue_price:
        comp_points += 20
    if ipo.lot_size and ipo.total_issue_size_cr:
        comp_points += 15
    if len(annual_stmts) >= 3:
        comp_points += 30
    elif len(stmts) >= 1:
        comp_points += 15
    if val and val.verdict != "UNAVAILABLE":
        comp_points += 20

    pending_or_failed = [
        d for d in docs if str(d.extraction_status or "").upper() in {"PENDING", "FAILED"}
    ]
    extracted_docs = [
        d for d in docs if str(d.extraction_status or "").upper() in {"EXTRACTED", "OCR_EXTRACTED"}
    ]
    if extracted_docs and not pending_or_failed:
        comp_points += 15
    elif extracted_docs:
        comp_points += max(5, 15 - 5 * min(2, len(pending_or_failed)))

    # Cap completeness strictly below 100% whenever any filing is PENDING, FAILED, or missing
    if pending_or_failed or not docs:
        comp_points = min(comp_points, 90)

    if comp_points >= 75:
        badge = "HIGH"
    elif comp_points >= 40:
        badge = "PARTIAL"
    else:
        badge = "LOW"

    failed_core = [d for d in docs if d.doc_type in {"RHP", "DRHP", "FINAL_PROSPECTUS"} and d.extraction_status == "FAILED"]
    has_extracted_rhp = any(d.doc_type in {"RHP", "DRHP", "FINAL_PROSPECTUS"} and d.extraction_status in {"EXTRACTED", "OCR_EXTRACTED"} for d in docs)
    if failed_core and not has_extracted_rhp:
        flagged_issues.append("Primary offer document (RHP/DRHP) failed to download or parse.")
    elif pending_or_failed:
        checks.append({
            "name": "All Linked Filings Extracted",
            "passed": False,
            "detail": f"{len(pending_or_failed)} filing(s) PENDING/FAILED ({', '.join(d.doc_type for d in pending_or_failed[:3])})",
        })

    passed_all = len(flagged_issues) == 0
    verdict_suppressed = (not passed_all and any("reconcile" in f.lower() or "mismatch" in f.lower() for f in flagged_issues)) or badge == "LOW"

    return {
        "passed": passed_all,
        "checks": checks,
        "flagged_issues": flagged_issues,
        "completeness_pct": comp_points,
        "completeness_badge": badge,
        "verdict_suppressed": verdict_suppressed,
        "checked_at": utc_iso(datetime.now(timezone.utc)),
    }
