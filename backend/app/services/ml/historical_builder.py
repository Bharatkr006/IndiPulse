from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import pandas as pd
import yfinance as yf
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.models import Company, DataSourceLog, HistoricalPerformance, IPO
from app.services.discovery.discovery_service import normalize_company_name, slugify
from app.services.discovery.market_data import MarketDataClient
from app.services.discovery.nse_client import NSEClient, parse_nse_date, parse_price_range, safe_float


class HistoricalBuilder:
    """Builds verified historical Indian IPO listing database from NSE + Yahoo Finance."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.nse = NSEClient()

    def sync_historical_ipos(self, limit: int = 220) -> Dict[str, Any]:
        started = datetime.now(timezone.utc)
        summary = {"processed": 0, "verified_listed": 0, "skipped_no_price": 0, "errors": []}

        try:
            past_rows = self.nse.fetch_past()
        except Exception as exc:
            self.db.add(
                DataSourceLog(
                    source_name="NSE + Yahoo Finance",
                    task_name="sync_historical_ipos",
                    status="FAILED",
                    error_message=str(exc),
                    started_at=started,
                    completed_at=datetime.now(timezone.utc),
                )
            )
            self.db.commit()
            return {"processed": 0, "verified_listed": 0, "error": str(exc)}

        # Pre-fetch Nifty 50 5-year history once for historical regime classification without look-ahead
        nifty_df = pd.DataFrame()
        try:
            nifty_df = yf.Ticker("^NSEI").history(period="5y", auto_adjust=False)
            if not nifty_df.empty:
                nifty_df = nifty_df.reset_index()
                nifty_df["d"] = pd.to_datetime(nifty_df["Date"]).dt.date
        except Exception as exc:
            logger.warning(f"Nifty 50 historical fetch failed: {exc}")

        # Focus on issues with a valid listingDate & Equity/SME securityType
        candidates = [
            r
            for r in past_rows
            if r.get("listingDate")
            and str(r.get("listingDate")).strip() not in {"-", "NA", ""}
            and r.get("symbol")
        ][:limit]

        # Pre-check which symbols need Yahoo Finance historical bars and fetch concurrently
        today_dt = datetime.now(timezone.utc).date()
        to_fetch: List[tuple[str, str, Any, float]] = []
        parsed_rows = []
        for row in candidates:
            sym = str(row.get("symbol")).strip().upper()
            cname = str(row.get("company") or row.get("companyName") or sym).strip()
            sec_type = str(row.get("securityType") or "Equity").upper()
            board_type = "SME" if sec_type == "SME" else "MAINBOARD"
            open_dt = parse_nse_date(row.get("ipoStartDate"))
            close_dt = parse_nse_date(row.get("ipoEndDate"))
            list_dt = parse_nse_date(row.get("listingDate"))
            p_low, p_high = parse_price_range(row.get("priceRange"))

            raw_ip = safe_float(row.get("issuePrice"))
            issue_price: Optional[float] = None
            if raw_ip is not None and p_high is not None:
                if (p_low or p_high) * 0.90 <= raw_ip <= p_high * 1.05:
                    issue_price = raw_ip
                else:
                    issue_price = p_high
            elif p_high is not None:
                issue_price = p_high
            elif raw_ip is not None:
                issue_price = raw_ip

            if not issue_price or issue_price <= 0:
                summary["skipped_no_price"] += 1
                continue

            parsed_rows.append((row, sym, cname, board_type, open_dt, close_dt, list_dt, p_low, p_high, issue_price))
            existing_ipo = self.db.query(IPO).filter(IPO.symbol_nse == sym).first()
            existing_hp = (
                self.db.query(HistoricalPerformance).filter(HistoricalPerformance.ipo_id == existing_ipo.id).first()
                if existing_ipo
                else None
            )
            age_days = (today_dt - list_dt).days if list_dt else 0
            needs_horizon = (
                (age_days >= 180 and existing_hp and existing_hp.return_180d_pct is None)
                or (age_days >= 365 and existing_hp and existing_hp.return_365d_pct is None)
            )
            if not (existing_hp and existing_hp.issue_price == issue_price and existing_hp.listing_close_price is not None and existing_hp.return_30d_pct is not None and not needs_horizon):
                to_fetch.append((sym, board_type, list_dt, issue_price))

        perf_map: Dict[str, Any] = {}
        if to_fetch:
            with ThreadPoolExecutor(max_workers=6) as pool:
                results_p = pool.map(
                    lambda t: (t[0], MarketDataClient.fetch_listed_stock_performance(t[0], t[1], t[2], t[3])),
                    to_fetch,
                )
                perf_map = dict(results_p)

        for row, sym, cname, board_type, open_dt, close_dt, list_dt, p_low, p_high, issue_price in parsed_rows:
            summary["processed"] += 1

            # Ensure Company + IPO record exist
            norm = normalize_company_name(cname)
            comp = self.db.query(Company).filter(Company.normalized_name == norm).first()
            if not comp:
                comp = Company(
                    name=cname,
                    normalized_name=norm,
                    source="NSE Past Issues",
                    retrieved_at=datetime.now(timezone.utc),
                )
                self.db.add(comp)
                self.db.flush()

            ipo = self.db.query(IPO).filter(IPO.symbol_nse == sym).first()
            if not ipo:
                base_slug = slugify(f"{cname}-{sym}")
                if self.db.query(IPO).filter(IPO.slug == base_slug).first():
                    base_slug = f"{base_slug}-{int(time.time())}"
                ipo = IPO(
                    company_id=comp.id,
                    slug=base_slug,
                    company_name=cname,
                    symbol_nse=sym,
                    exchange="NSE",
                    board_type=board_type,
                    issue_type=row.get("issueType"),
                    status="LISTED",
                    open_date=open_dt,
                    close_date=close_dt,
                    listing_date=list_dt,
                    price_band_low=p_low,
                    price_band_high=p_high,
                    issue_price=issue_price,
                    primary_source="NSE Past Issues",
                    sources_json=["NSE"],
                    last_discovered_at=datetime.now(timezone.utc),
                )
                self.db.add(ipo)
                self.db.flush()
            else:
                ipo.status = "LISTED"
                ipo.listing_date = list_dt or ipo.listing_date
                ipo.issue_price = issue_price

            # Re-verify existing records if issue_price changed or listing_close_price/6M/12M needs refresh
            existing_hp = self.db.query(HistoricalPerformance).filter(HistoricalPerformance.ipo_id == ipo.id).first()
            if sym not in perf_map and existing_hp and existing_hp.listing_close_price is not None:
                summary["verified_listed"] += 1
                continue

            perf = perf_map.get(sym)
            if not perf:
                summary["skipped_no_price"] += 1
                continue

            if perf.get("sector") and not comp.sector:
                comp.sector = perf["sector"]
            if perf.get("industry") and not comp.industry:
                comp.industry = perf["industry"]

            # Compute Nifty 50 20d return strictly BEFORE listing_date (zero look-ahead)
            nifty_ret = None
            regime = "SIDEWAYS"
            ref_dt = perf["listing_date"] or list_dt
            if ref_dt and not nifty_df.empty:
                sub_n = nifty_df[nifty_df["d"] < ref_dt]
                if len(sub_n) >= 21:
                    c_end = float(sub_n["Close"].iloc[-1])
                    c_20 = float(sub_n["Close"].iloc[-21])
                    nifty_ret = round(((c_end / c_20) - 1.0) * 100.0, 2)
                    c_60 = float(sub_n["Close"].iloc[-61]) if len(sub_n) >= 61 else c_20
                    ret_60 = ((c_end / c_60) - 1.0) * 100.0
                    regime = MarketDataClient.classify_regime(nifty_ret, ret_60)

            if not existing_hp:
                existing_hp = HistoricalPerformance(
                    ipo_id=ipo.id,
                    symbol=sym,
                    board_type=board_type,
                    source=perf["source"],
                )
                self.db.add(existing_hp)

            existing_hp.sector = comp.sector or perf.get("sector") or "Unclassified"
            existing_hp.board_type = board_type
            existing_hp.listing_date = perf["listing_date"]
            existing_hp.issue_price = issue_price
            existing_hp.listing_open_price = perf["listing_open_price"]
            existing_hp.listing_close_price = perf["listing_close_price"]
            existing_hp.listing_open_gain_pct = perf["listing_open_gain_pct"]
            existing_hp.listing_close_gain_pct = perf["listing_close_gain_pct"]
            existing_hp.return_5d_pct = perf["return_5d_pct"]
            existing_hp.return_30d_pct = perf["return_30d_pct"]
            existing_hp.return_90d_pct = perf["return_90d_pct"]
            existing_hp.return_180d_pct = perf.get("return_180d_pct")
            existing_hp.return_365d_pct = perf.get("return_365d_pct")
            existing_hp.current_price = perf["current_price"]
            existing_hp.current_return_pct = perf["current_return_pct"]
            existing_hp.market_regime_at_open = regime
            existing_hp.nifty50_20d_ret_pct = nifty_ret
            existing_hp.source = perf["source"]
            existing_hp.retrieved_at = datetime.now(timezone.utc)

            summary["verified_listed"] += 1

        # Enrich historical IPOs with official NSE subscription & issue size where retained
        missing_sub_ipos = (
            self.db.query(IPO)
            .join(HistoricalPerformance, HistoricalPerformance.ipo_id == IPO.id)
            .filter(IPO.latest_sub_total.is_(None), IPO.symbol_nse.isnot(None))
            .order_by(HistoricalPerformance.listing_date.desc().nullslast())
            .limit(240)
            .all()
        )
        if missing_sub_ipos:
            def _fetch_hist_sub(sym: str):
                try:
                    det = NSEClient().fetch_ipo_detail(sym)
                    return sym, NSEClient.parse_detail_payload(det)
                except Exception:
                    return sym, None

            with ThreadPoolExecutor(max_workers=5) as pool:
                sub_map = dict(pool.map(lambda i: _fetch_hist_sub(i.symbol_nse), missing_sub_ipos))
            for hist_ipo in missing_sub_ipos:
                parsed = sub_map.get(hist_ipo.symbol_nse)
                if not parsed:
                    continue
                if parsed.get("issue_size_cr") and not hist_ipo.total_issue_size_cr:
                    hist_ipo.total_issue_size_cr = parsed["issue_size_cr"]
                sub = parsed.get("subscription") or {}
                tot_sub = sub.get("total_x")
                # NSE returns 0.0 when noOfSharesOffered is 0 for unarchived SME issues — treat as None
                if tot_sub is not None and tot_sub > 0:
                    if sub.get("qib_x") is not None:
                        hist_ipo.latest_sub_qib = round(sub["qib_x"], 2)
                    if sub.get("nii_x") is not None:
                        hist_ipo.latest_sub_nii = round(sub["nii_x"], 2)
                    if sub.get("retail_x") is not None:
                        hist_ipo.latest_sub_retail = round(sub["retail_x"], 2)
                    hist_ipo.latest_sub_total = round(tot_sub, 2)

        self.db.add(
            DataSourceLog(
                source_name="NSE + Yahoo Finance",
                task_name="sync_historical_ipos",
                status="SUCCESS",
                records_fetched=summary["processed"],
                records_upserted=summary["verified_listed"],
                details_json=summary,
                started_at=started,
                completed_at=datetime.now(timezone.utc),
            )
        )
        self.db.commit()
        return summary
