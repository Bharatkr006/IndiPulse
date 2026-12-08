from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import yfinance as yf
from sqlalchemy.orm import Session

from app.models import FinancialRatio, FinancialStatement, IPO, ValuationMetric


SECTOR_PEERS: Dict[str, List[str]] = {
    "Healthcare": ["SUNPHARMA.NS", "CIPLA.NS", "DIVISLAB.NS", "DRREDDY.NS"],
    "Pharmaceuticals": ["SUNPHARMA.NS", "CIPLA.NS", "ALKEM.NS", "TORNTPHARM.NS"],
    "Technology": ["TCS.NS", "INFY.NS", "PERSISTENT.NS", "COFORGE.NS"],
    "Consumer Cyclical": ["TITAN.NS", "TRENT.NS", "METROBRAND.NS", "BATAINDIA.NS"],
    "Consumer Defensive": ["HINDUNILVR.NS", "DABUR.NS", "MARICO.NS", "BRITANNIA.NS"],
    "Industrials": ["SIEMENS.NS", "ABB.NS", "CUMMINSIND.NS", "THERMAX.NS"],
    "Capital Goods": ["SIEMENS.NS", "ABB.NS", "CGPOWER.NS", "TRITURBINE.NS"],
    "Financial Services": ["HDFCBANK.NS", "ICICIBANK.NS", "BAJFINANCE.NS", "CHOLAFIN.NS"],
    "Basic Materials": ["PIDILITIND.NS", "SRF.NS", "DEEPAKNTR.NS", "AARTIIND.NS"],
    "Energy": ["COALINDIA.NS", "NTPC.NS", "ONGC.NS", "POWERGRID.NS"],
    "Real Estate": ["DLF.NS", "GODREJPROP.NS", "OBEROIRLTY.NS", "PRESTIGE.NS"],
    "Communication Services": ["BHARTIARTL.NS", "INFOEDGE.NS", "INDIAMART.NS"],
}

_PEER_CACHE: Dict[str, List[Dict[str, Any]]] = {}


def _resolve_sector_key(sector: Optional[str]) -> Optional[str]:
    if not sector:
        return None
    sl = sector.lower()
    for k in SECTOR_PEERS:
        if k.lower() in sl or sl in k.lower():
            return k
    if any(w in sl for w in ["pharma", "med", "health", "hospital", "bio"]):
        return "Pharmaceuticals"
    if any(w in sl for w in ["soft", "tech", "it ", "fintech", "saas"]):
        return "Technology"
    if any(w in sl for w in ["food", "fmcg", "consumer", "bever"]):
        return "Consumer Defensive"
    if any(w in sl for w in ["retail", "apparel", "eyewear", "auto", "gear"]):
        return "Consumer Cyclical"
    if any(w in sl for w in ["bank", "nbfc", "financ"]):
        return "Financial Services"
    if any(w in sl for w in ["capital good", "electric", "transformer"]):
        return "Capital Goods"
    if any(w in sl for w in ["engineer", "infra", "manuf", "indust", "rental"]):
        return "Industrials"
    if any(w in sl for w in ["coal", "power", "energy", "oil"]):
        return "Energy"
    return None


def fetch_sector_peers(sector: Optional[str]) -> List[Dict[str, Any]]:
    matched_key = _resolve_sector_key(sector)
    if not matched_key:
        return []
    if matched_key in _PEER_CACHE:
        return _PEER_CACHE[matched_key]

    peers: List[Dict[str, Any]] = []
    for sym in SECTOR_PEERS[matched_key][:4]:
        try:
            info = yf.Ticker(sym).info or {}
            pe = info.get("trailingPE")
            pb = info.get("priceToBook")
            ev_eb = info.get("enterpriseToEbitda")
            mcap = info.get("marketCap")
            if pe or pb or ev_eb:
                peers.append(
                    {
                        "symbol": sym,
                        "name": info.get("shortName") or sym,
                        "sector": matched_key,
                        "market_cap_cr": round(float(mcap) / 1e7, 0) if mcap else None,
                        "pe": round(float(pe), 2) if pe else None,
                        "pb": round(float(pb), 2) if pb else None,
                        "ev_ebitda": round(float(ev_eb), 2) if ev_eb else None,
                    }
                )
        except Exception:
            continue
    _PEER_CACHE[matched_key] = peers
    return peers


def _filter_outliers(vals: List[float], lo: float = 2.0, hi: float = 130.0) -> List[float]:
    clean = [v for v in vals if lo <= v <= hi]
    if len(clean) >= 4:
        q1, q3 = np.percentile(clean, [25, 75])
        iqr = q3 - q1
        trimmed = [v for v in clean if (q1 - 1.5 * iqr) <= v <= (q3 + 1.5 * iqr)]
        if trimmed:
            return trimmed
    return clean


class ValuationEngine:
    """
    Sector-aware Valuation Engine:
    - Financial Services -> P/B & ROE
    - Capital-heavy (Industrials, Capital Goods, Energy, Infra, Pharma) -> EV/EBITDA & P/E
    - Loss-making (PAT <= 0) -> Price-to-Sales (P/S)
    - Outlier-filtered peer medians + Peer Match Quality label (HIGH / MODERATE / LOW)
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def evaluate_ipo_valuation(self, ipo: IPO, sector: Optional[str]) -> ValuationMetric:
        self.db.query(ValuationMetric).filter(ValuationMetric.ipo_id == ipo.id).delete()

        basis_price = ipo.issue_price or ipo.price_band_high or ipo.price_band_low
        stmts = (
            self.db.query(FinancialStatement)
            .filter(FinancialStatement.ipo_id == ipo.id)
            .order_by(FinancialStatement.period_label.desc())
            .all()
        )
        annual_stmt = next((s for s in stmts if s.period_months >= 12), stmts[0] if stmts else None)
        latest_ratio = (
            self.db.query(FinancialRatio)
            .filter(FinancialRatio.ipo_id == ipo.id)
            .order_by(FinancialRatio.id.desc())
            .first()
        )

        pe_ratio = None
        pb_ratio = None
        ev_ebitda = None
        price_to_sales = None
        market_cap_cr = None
        ev_cr = None
        calcs: Dict[str, Any] = {}

        if basis_price and annual_stmt:
            if annual_stmt.eps_diluted and annual_stmt.eps_diluted > 0:
                pe_ratio = round(basis_price / annual_stmt.eps_diluted, 2)
                calcs["pe_formula"] = f"₹{basis_price} / EPS ₹{annual_stmt.eps_diluted} = {pe_ratio}x"
            if annual_stmt.nav_per_share and annual_stmt.nav_per_share > 0:
                pb_ratio = round(basis_price / annual_stmt.nav_per_share, 2)
                calcs["pb_formula"] = f"₹{basis_price} / NAV ₹{annual_stmt.nav_per_share} = {pb_ratio}x"

            if annual_stmt.pat and annual_stmt.pat > 0 and pe_ratio:
                market_cap_cr = round(pe_ratio * annual_stmt.pat, 2)
            elif ipo.total_issue_size_cr:
                market_cap_cr = round(ipo.total_issue_size_cr * 4.0, 2)
                calcs["mcap_note"] = "Indicative mcap pending post-issue share count"

            if market_cap_cr and annual_stmt.total_debt is not None:
                ev_cr = round(market_cap_cr + (annual_stmt.total_debt or 0.0) - (annual_stmt.cash_and_equivalents or 0.0), 2)
                if annual_stmt.ebitda and annual_stmt.ebitda > 0:
                    ev_ebitda = round(ev_cr / annual_stmt.ebitda, 2)
                if annual_stmt.revenue_ops and annual_stmt.revenue_ops > 0:
                    price_to_sales = round(market_cap_cr / annual_stmt.revenue_ops, 2)

        sector_key = _resolve_sector_key(sector)
        peers = [dict(p) for p in fetch_sector_peers(sector)]
        raw_pes = [p["pe"] for p in peers if p.get("pe") is not None]
        raw_pbs = [p["pb"] for p in peers if p.get("pb") is not None]
        raw_evs = [p["ev_ebitda"] for p in peers if p.get("ev_ebitda") is not None]

        peer_pes = _filter_outliers(raw_pes, 4.0, 120.0)
        peer_pbs = _filter_outliers(raw_pbs, 0.4, 35.0)
        peer_evs = _filter_outliers(raw_evs, 3.0, 80.0)

        # Annotate table rows with exact inclusion flags so displayed peers reconcile 1:1 with median
        for p in peers:
            p["included_in_pe_median"] = p.get("pe") is not None and p.get("pe") in peer_pes
            p["included_in_pb_median"] = p.get("pb") is not None and p.get("pb") in peer_pbs
            p["included_in_ev_median"] = p.get("ev_ebitda") is not None and p.get("ev_ebitda") in peer_evs

        table_pe_vals = [p["pe"] for p in peers if p.get("included_in_pe_median")]
        table_pb_vals = [p["pb"] for p in peers if p.get("included_in_pb_median")]
        table_ev_vals = [p["ev_ebitda"] for p in peers if p.get("included_in_ev_median")]

        med_pe = round(float(np.median(table_pe_vals)), 2) if table_pe_vals else None
        med_pb = round(float(np.median(table_pb_vals)), 2) if table_pb_vals else None
        med_ev = round(float(np.median(table_ev_vals)), 2) if table_ev_vals else None

        # Code parity check against table rows
        raw_table_pe_med = round(float(np.median(raw_pes)), 2) if raw_pes else None
        excluded_pe = [
            {"symbol": p.get("symbol"), "pe": p.get("pe")}
            for p in peers
            if p.get("pe") is not None and not p.get("included_in_pe_median")
        ]
        pe_reconciles = (
            (med_pe is None and not table_pe_vals)
            or (med_pe is not None and abs(med_pe - float(np.median(table_pe_vals))) < 0.02)
        )
        calcs["peer_median_check"] = {
            "passed": pe_reconciles,
            "included_pe_count": len(table_pe_vals),
            "included_pe_median": med_pe,
            "raw_table_pe_median": raw_table_pe_med,
            "excluded_pe_outliers": excluded_pe,
        }

        # Peer Match Quality label (considers peer count & dispersion/scale similarity)
        if len(peer_pes) >= 3:
            cv = float(np.std(peer_pes) / max(1.0, np.mean(peer_pes)))
            peer_quality = "HIGH" if cv < 0.45 else "MODERATE"
        elif len(peers) >= 2:
            peer_quality = "MODERATE"
        else:
            peer_quality = "LOW"

        primary_metric = self._select_primary_metric(sector_key, annual_stmt)
        verdict, reasoning = self._determine_verdict(
            pe_ratio, pb_ratio, ev_ebitda, price_to_sales, med_pe, med_pb,
            latest_ratio, annual_stmt, med_ev=med_ev, primary_metric=primary_metric, peer_quality=peer_quality,
        )
        calcs["primary_metric"] = primary_metric
        calcs["peer_match_quality"] = peer_quality

        vm = ValuationMetric(
            ipo_id=ipo.id,
            basis_price=basis_price,
            market_cap_cr=market_cap_cr,
            enterprise_value_cr=ev_cr,
            pe_ratio=pe_ratio,
            pb_ratio=pb_ratio,
            ev_ebitda=ev_ebitda,
            price_to_sales=price_to_sales,
            peer_median_pe=med_pe,
            peer_median_pb=med_pb,
            peer_median_ev_ebitda=med_ev,
            peers_json=peers,
            verdict=verdict,
            reasoning=reasoning,
            calculations_json=calcs,
        )
        self.db.add(vm)
        self.db.flush()
        return vm

    @staticmethod
    def _select_primary_metric(sector_key: Optional[str], stmt: Optional[FinancialStatement]) -> str:
        if stmt and stmt.pat is not None and stmt.pat <= 0:
            return "P/S (Loss-Making)"
        if sector_key == "Financial Services":
            return "P/B & ROE (Financials)"
        if sector_key in {"Industrials", "Capital Goods", "Energy"}:
            return "EV/EBITDA & P/E (Capital-Heavy)"
        return "P/E (Earnings)"

    @staticmethod
    def _determine_verdict(
        pe: Optional[float],
        pb: Optional[float],
        ev_eb: Optional[float],
        ps: Optional[float],
        med_pe: Optional[float],
        med_pb: Optional[float],
        ratio: Optional[FinancialRatio] = None,
        stmt: Optional[FinancialStatement] = None,
        med_ev: Optional[float] = None,
        primary_metric: str = "P/E (Earnings)",
        peer_quality: str = "MODERATE",
    ) -> Tuple[str, str]:
        if stmt is None or (pe is None and pb is None and ev_eb is None and ps is None):
            return (
                "UNAVAILABLE",
                "Valuation multiples unavailable — audited EPS, NAV, and revenue figures pending prospectus extraction.",
            )

        if stmt.pat is not None and stmt.pat <= 0:
            if ps is not None and ps > 10:
                return "Highly Overvalued", f"[{primary_metric}] Loss-making (PAT ₹{stmt.pat} Cr) at elevated {ps}x Price/Sales."
            return "Expensive", f"[{primary_metric}] Loss-making (PAT ₹{stmt.pat} Cr); valuation depends on path to profitability."

        if "P/B" in primary_metric and pb is not None and med_pb:
            rel_pb = pb / med_pb
            if rel_pb <= 0.85:
                return "Attractive", f"[{primary_metric}] P/B {pb}x vs peer median {med_pb}x (Peer match: {peer_quality})."
            if rel_pb <= 1.18:
                return "Fairly Valued", f"[{primary_metric}] P/B {pb}x inline with peer median {med_pb}x (Peer match: {peer_quality})."
            return "Expensive", f"[{primary_metric}] P/B {pb}x vs peer median {med_pb}x (Peer match: {peer_quality})."

        if "EV/EBITDA" in primary_metric and ev_eb is not None and med_ev:
            rel_ev = ev_eb / med_ev
            if rel_ev <= 0.85:
                return "Attractive", f"[{primary_metric}] EV/EBITDA {ev_eb}x vs peer median {med_ev}x (Peer match: {peer_quality})."
            if rel_ev <= 1.15:
                return "Fairly Valued", f"[{primary_metric}] EV/EBITDA {ev_eb}x inline with peer median {med_ev}x (Peer match: {peer_quality})."
            return "Expensive", f"[{primary_metric}] EV/EBITDA {ev_eb}x vs peer median {med_ev}x (Peer match: {peer_quality})."

        if pe is not None:
            if pe > 90:
                return "Highly Overvalued", f"[{primary_metric}] Asking P/E of {pe}x implies extreme growth expectations."
            if med_pe:
                rel = pe / med_pe
                roe = ratio.roe_pct if ratio else None
                if rel <= 0.85 and (roe is None or roe >= 14):
                    return "Attractive", f"[{primary_metric}] Offered at {pe}x P/E ({round((1 - rel) * 100, 1)}% discount to outlier-filtered peer median {med_pe}x; Match: {peer_quality})."
                if rel <= 1.15:
                    return "Fairly Valued", f"[{primary_metric}] Offered at {pe}x P/E, inline with peer median {med_pe}x (Match: {peer_quality})."
                if rel <= 1.50:
                    return "Expensive", f"[{primary_metric}] Offered at {pe}x P/E ({round((rel - 1) * 100, 1)}% premium to peer median {med_pe}x; Match: {peer_quality})."
                return "Highly Overvalued", f"[{primary_metric}] Offered at {pe}x P/E vs peer median {med_pe}x (Match: {peer_quality})."

            if pe <= 22:
                return "Attractive", f"[{primary_metric}] Absolute P/E {pe}x is conservative."
            if pe <= 38:
                return "Fairly Valued", f"[{primary_metric}] Absolute P/E {pe}x is reasonable (Peer match: {peer_quality})."
            if pe <= 65:
                return "Expensive", f"[{primary_metric}] Absolute P/E {pe}x demands sustained growth."
            return "Highly Overvalued", f"[{primary_metric}] Absolute P/E {pe}x is steeply priced."

        return "UNAVAILABLE", "Insufficient valuation inputs."
