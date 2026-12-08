from __future__ import annotations

from typing import Any, Dict, Optional

from app.models import IPO, ListingPrediction


REGISTRAR_PORTALS = {
    "mufg": "https://in.mpms.mufg.com/Initial_Offer/public-issues.html",
    "link intime": "https://in.mpms.mufg.com/Initial_Offer/public-issues.html",
    "kfintech": "https://kosmic.kfintech.com/ipostatus/",
    "kfin": "https://kosmic.kfintech.com/ipostatus/",
    "bigshare": "https://ipo.bigshareonline.com/IPO_Status.html",
    "cameo": "https://ipo.cameoindia.com/",
    "skyline": "https://www.skylinerta.com/ipo.php",
    "purva": "https://www.purvashare.com/investor-service/ipo-query",
    "maashitla": "https://maashitla.com/allotment-status/public-issues",
}


def resolve_registrar_portal(registrar_name: Optional[str], fallback: Optional[str]) -> str:
    if fallback:
        return fallback
    if registrar_name:
        rl = registrar_name.lower()
        for key, url in REGISTRAR_PORTALS.items():
            if key in rl:
                return url
    return "https://www.nseindia.com/invest/check-trades-bids-verify-ipo-bids"


def compute_allotment_analysis(
    ipo: IPO,
    prediction: Optional[ListingPrediction] = None,
) -> Dict[str, Any]:
    """
    Computes applicable investor categories, capital blocked, conditional profit/loss,
    and allotment odds without ever claiming guaranteed allotment.
    """
    price = ipo.issue_price or ipo.price_band_high or ipo.price_band_low
    lot = ipo.lot_size
    min_inv = round(price * lot, 2) if (price and lot) else ipo.min_investment

    is_sme = ipo.board_type == "SME"
    if is_sme:
        categories = [
            {"category": "Retail Individual (RII)", "min_lots": 2 if (min_inv and min_inv < 120000) else 1, "note": "SME minimum application usually >= ₹2,00,000 (2 lots) or 1 lot >= ₹1,00,000 per SEBI SME rules"},
            {"category": "Non-Institutional (NII)", "min_lots": 3, "note": "Proportionate allotment above retail limit"},
            {"category": "QIB", "min_lots": None, "note": "Proportionate institutional allocation"},
        ]
    else:
        max_retail_lots = int(200000 // min_inv) if (min_inv and min_inv > 0) else None
        categories = [
            {
                "category": "Retail Individual (RII <= ₹2L)",
                "min_lots": 1,
                "max_lots": max_retail_lots,
                "min_amount": min_inv,
                "sub_x": ipo.latest_sub_retail,
                "methodology": "SEBI lottery basis (1 minimum lot per allottee when oversubscribed > 1x; applying for >1 lot does not improve odds)",
            },
            {
                "category": "sNII (₹2L – ₹10L)",
                "min_lots": (max_retail_lots + 1) if max_retail_lots else None,
                "min_amount": round(min_inv * ((max_retail_lots or 14) + 1), 2) if min_inv else None,
                "sub_x": ipo.latest_sub_nii,
                "methodology": "Lottery allotment for minimum ₹2L+ sNII lot block when oversubscribed",
            },
            {
                "category": "bNII (> ₹10L)",
                "min_amount": 1000001,
                "sub_x": ipo.latest_sub_nii,
                "methodology": "Lottery / proportionate allocation in >₹10L bucket",
            },
            {
                "category": "QIB",
                "sub_x": ipo.latest_sub_qib,
                "methodology": "Proportionate institutional allotment (no retail cap)",
            },
        ]

    # Retail allotment probability estimate (strictly conditional on official retail_x; never guaranteed)
    retail_sub = ipo.latest_sub_retail
    allotment_prob_pct: Optional[float] = None
    allotment_prob_note = "Retail subscription data not yet available; allotment odds cannot be estimated."
    if retail_sub is not None:
        if retail_sub <= 1.0:
            allotment_prob_pct = 100.0
            allotment_prob_note = f"Based on current official Retail subscription ({retail_sub}x <= 1x), full allotment is likely if valid bids remain <= 1x at close (not guaranteed)."
        else:
            allotment_prob_pct = round(min(100.0, (1.0 / retail_sub) * 100.0), 2)
            allotment_prob_note = f"Approximate 1-lot lottery odds = 1 / {retail_sub}x = {allotment_prob_pct}% (assumes 1 lot per unique PAN; subject to final valid bids after UPI mandate cut-off)."

    # Conditional outcome analysis if allotted 1 minimum lot
    conditional_outcomes: Dict[str, Any] = {
        "capital_blocked_1_lot": min_inv,
        "potential_profit_base": None,
        "potential_profit_bull": None,
        "potential_loss_bear": None,
        "expected_value_inr": None,
        "assumptions": [],
    }
    has_consistent_pred = (
        prediction is not None
        and prediction.is_available
        and prediction.bear_return_pct is not None
        and prediction.base_return_pct is not None
        and prediction.bull_return_pct is not None
        and (prediction.bear_return_pct < prediction.base_return_pct < prediction.bull_return_pct)
    )
    if min_inv and has_consistent_pred:
        base_ret = prediction.base_return_pct or 0.0
        bull_ret = prediction.bull_return_pct or 0.0
        bear_ret = prediction.bear_return_pct or 0.0
        conditional_outcomes["potential_profit_base"] = round(min_inv * (base_ret / 100.0), 2)
        conditional_outcomes["potential_profit_bull"] = round(min_inv * (bull_ret / 100.0), 2)
        conditional_outcomes["potential_loss_bear"] = round(min_inv * (bear_ret / 100.0), 2)
        if allotment_prob_pct is not None:
            conditional_outcomes["expected_value_inr"] = round(
                (allotment_prob_pct / 100.0) * min_inv * (base_ret / 100.0), 2
            )
        conditional_outcomes["assumptions"] = [
            f"Assumes 1 minimum lot blocked (₹{min_inv:,.0f}) at upper band / issue price ₹{price}.",
            f"Scenarios come from validated statistical model ({prediction.model_version}), NOT GMP.",
            "Allotment is NEVER guaranteed; expected value scales conditional return by estimated 1-lot lottery probability.",
        ]
    elif min_inv:
        # Show transparent illustrative sensitivity when validated ML model is unavailable
        conditional_outcomes["assumptions"] = [
            f"Capital blocked per minimum lot: ₹{min_inv:,.0f}.",
            "Model-based expected return unavailable until historical listing dataset passes validation.",
        ]

    return {
        "board_type": ipo.board_type,
        "lot_size": lot,
        "price_basis": price,
        "min_investment": min_inv,
        "categories": categories,
        "official_subscription": {
            "qib_x": ipo.latest_sub_qib,
            "nii_x": ipo.latest_sub_nii,
            "retail_x": ipo.latest_sub_retail,
            "total_x": ipo.latest_sub_total,
        },
        "estimated_retail_allotment_prob_pct": allotment_prob_pct,
        "allotment_probability_note": allotment_prob_note,
        "conditional_outcomes": conditional_outcomes,
        "registrar_name": ipo.registrar_name,
        "registrar_status_url": resolve_registrar_portal(ipo.registrar_name, ipo.registrar_url),
        "nse_bid_verify_url": "https://www.nseindia.com/invest/check-trades-bids-verify-ipo-bids",
        "bse_allotment_url": "https://www.bseindia.com/investors/appli_check.aspx",
    }
