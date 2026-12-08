from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.models import (
    Company,
    DataSourceLog,
    IPO,
    MarketIndicator,
    Notification,
    OfferDocument,
    SubscriptionHistory,
)
from app.services.analytics.reconciliation import derive_ipo_status
from app.services.discovery.bse_client import BSEClient
from app.services.discovery.market_data import MarketDataClient
from app.services.discovery.nse_client import NSEClient, parse_nse_date, parse_price_range, safe_float
from app.services.discovery.sebi_client import SEBIClient


def normalize_company_name(name: str) -> str:
    s = re.sub(r"\b(limited|ltd\.?|private|pvt\.?|india|\(india\))\b", "", name.lower())
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:200] or "ipo-item"


def _infer_board_type(row: Dict[str, Any]) -> str:
    if row.get("_category_hint") == "SME":
        return "SME"
    sec = str(row.get("securityType") or row.get("series") or "").upper()
    if sec in {"SME", "SM"}:
        return "SME"
    return "MAINBOARD"


class DiscoveryService:
    """Orchestrates live IPO discovery & deduplication across NSE, BSE, SEBI, and market benchmarks."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.nse = NSEClient()
        self.bse = BSEClient()
        self.sebi = SEBIClient()

    def _log_source(
        self,
        source_name: str,
        task_name: str,
        status: str,
        fetched: int,
        upserted: int,
        started: datetime,
        error: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = datetime.now(timezone.utc)
        dur = int((now - started).total_seconds() * 1000)
        self.db.add(
            DataSourceLog(
                source_name=source_name,
                task_name=task_name,
                status=status,
                records_fetched=fetched,
                records_upserted=upserted,
                duration_ms=dur,
                error_message=error,
                details_json=details,
                started_at=started,
                completed_at=now,
            )
        )

    def _get_or_create_company(self, name: str, source: str) -> Company:
        norm = normalize_company_name(name)
        company = self.db.query(Company).filter(Company.normalized_name == norm).first()
        if company:
            return company
        company = Company(
            name=name.strip(),
            normalized_name=norm,
            source=source,
            retrieved_at=datetime.now(timezone.utc),
        )
        self.db.add(company)
        self.db.flush()
        return company

    def _find_matching_ipo(
        self,
        company_name: str,
        symbol_nse: Optional[str] = None,
        scrip_bse: Optional[str] = None,
    ) -> Optional[IPO]:
        if symbol_nse:
            hit = self.db.query(IPO).filter(IPO.symbol_nse == symbol_nse.upper()).first()
            if hit:
                return hit
        if scrip_bse:
            hit = self.db.query(IPO).filter(IPO.scrip_code_bse == str(scrip_bse)).first()
            if hit:
                return hit
        norm = normalize_company_name(company_name)
        comp = self.db.query(Company).filter(Company.normalized_name == norm).first()
        if comp:
            hit = self.db.query(IPO).filter(IPO.company_id == comp.id).order_by(IPO.id.desc()).first()
            if hit:
                return hit
        return None

    def _emit_notification(
        self, ipo_id: Optional[int], event_type: str, severity: str, title: str, message: str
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
                )
            )

    def sync_market_indicators(self) -> Dict[str, Any]:
        started = datetime.now(timezone.utc)
        try:
            snap = MarketDataClient.fetch_market_snapshot()
            upserted = 0
            for idx in snap["indices"]:
                existing = (
                    self.db.query(MarketIndicator)
                    .filter(
                        MarketIndicator.trade_date == idx["trade_date"],
                        MarketIndicator.index_symbol == idx["symbol"],
                    )
                    .first()
                )
                if not existing:
                    existing = MarketIndicator(
                        trade_date=idx["trade_date"],
                        index_symbol=idx["symbol"],
                        index_name=idx["name"],
                        close_value=idx["close_value"],
                    )
                    self.db.add(existing)
                existing.close_value = idx["close_value"]
                existing.return_1d_pct = idx["return_1d_pct"]
                existing.return_20d_pct = idx["return_20d_pct"]
                existing.return_60d_pct = idx["return_60d_pct"]
                existing.volatility_20d_pct = idx["volatility_20d_pct"]
                existing.regime = idx["regime"]
                existing.retrieved_at = datetime.now(timezone.utc)
                upserted += 1
            self._log_source("Yahoo Finance", "sync_market_indicators", "SUCCESS", len(snap["indices"]), upserted, started)
            self.db.commit()
            return snap
        except Exception as exc:
            self._log_source("Yahoo Finance", "sync_market_indicators", "FAILED", 0, 0, started, error=str(exc))
            self.db.commit()
            return {"regime": "SIDEWAYS", "indices": [], "error": str(exc)}

    def discover_all(self, past_limit: int = 30) -> Dict[str, Any]:
        """Runs parallelized official discovery across NSE, BSE, SEBI, and Market Indices."""
        summary = {"nse_upserted": 0, "bse_upserted": 0, "sebi_docs": 0, "errors": []}
        now = datetime.now(timezone.utc)
        today = date.today()

        known_sebi_titles = {
            row[0]
            for row in self.db.query(OfferDocument.title).filter(OfferDocument.source_name == "SEBI").all()
        }

        # Run NSE feeds, BSE feeds, SEBI filings, and Market Indices concurrently
        t_nse = datetime.now(timezone.utc)
        with ThreadPoolExecutor(max_workers=5) as pool:
            f_mkt = pool.submit(MarketDataClient.fetch_market_snapshot)
            f_nse_up = pool.submit(self.nse.fetch_upcoming)
            f_nse_cur = pool.submit(self.nse.fetch_current)
            f_nse_past = pool.submit(self.nse.fetch_past)
            f_bse = pool.submit(self.bse.fetch_issues)
            f_sebi = pool.submit(self.sebi.fetch_recent_filings, 6, known_sebi_titles)

        # 1. Persist Market Benchmarks
        t_mkt = datetime.now(timezone.utc)
        try:
            snap = f_mkt.result()
            upserted_mkt = 0
            for idx in snap.get("indices", []):
                existing = (
                    self.db.query(MarketIndicator)
                    .filter(
                        MarketIndicator.trade_date == idx["trade_date"],
                        MarketIndicator.index_symbol == idx["symbol"],
                    )
                    .first()
                )
                if not existing:
                    existing = MarketIndicator(
                        trade_date=idx["trade_date"],
                        index_symbol=idx["symbol"],
                        index_name=idx["name"],
                        close_value=idx["close_value"],
                    )
                    self.db.add(existing)
                existing.close_value = idx["close_value"]
                existing.return_1d_pct = idx["return_1d_pct"]
                existing.return_20d_pct = idx["return_20d_pct"]
                existing.return_60d_pct = idx["return_60d_pct"]
                existing.volatility_20d_pct = idx["volatility_20d_pct"]
                existing.regime = idx["regime"]
                existing.retrieved_at = datetime.now(timezone.utc)
                upserted_mkt += 1
            self._log_source("Yahoo Finance", "sync_market_indicators", "SUCCESS", len(snap.get("indices", [])), upserted_mkt, t_mkt)
        except Exception as exc:
            self._log_source("Yahoo Finance", "sync_market_indicators", "FAILED", 0, 0, t_mkt, error=str(exc))

        # 2. NSE Upcoming, Current, and Recent Past
        try:
            upcoming = f_nse_up.result()
            current = f_nse_cur.result()
            past = f_nse_past.result()[:past_limit]

            combined: List[Tuple[str, Dict[str, Any]]] = (
                [("OPEN", r) for r in current]
                + [("UPCOMING", r) for r in upcoming]
                + [("PAST", r) for r in past]
            )
            seen_symbols = set()
            detail_targets: List[Tuple[IPO, str]] = []
            for default_status, row in combined:
                comp_name = str(row.get("companyName") or row.get("company") or "").strip()
                symbol = str(row.get("symbol") or "").strip().upper() or None
                if not comp_name:
                    continue
                if symbol and symbol in seen_symbols:
                    continue
                if symbol:
                    seen_symbols.add(symbol)

                open_dt = parse_nse_date(row.get("issueStartDate") or row.get("ipoStartDate"))
                close_dt = parse_nse_date(row.get("issueEndDate") or row.get("ipoEndDate"))
                list_dt = parse_nse_date(row.get("listingDate"))
                p_low, p_high = parse_price_range(row.get("issuePrice") if default_status != "PAST" else row.get("priceRange"))

                # Validate issue_price carefully against NSE's known past-issue column shift
                raw_issue_p = safe_float(row.get("issuePrice")) if default_status == "PAST" else None
                flags: List[str] = []
                validated_issue_p: Optional[float] = None
                if raw_issue_p is not None and p_high is not None:
                    if (p_low or p_high) * 0.90 <= raw_issue_p <= p_high * 1.05:
                        validated_issue_p = raw_issue_p
                    else:
                        flags.append(f"NSE past issuePrice ({raw_issue_p}) outside priceRange ({p_low}-{p_high}); used priceRange cap")
                        validated_issue_p = p_high
                elif raw_issue_p is not None:
                    validated_issue_p = raw_issue_p

                status = default_status
                if default_status == "PAST":
                    status = "LISTED" if list_dt and list_dt <= today else "CLOSED"
                elif open_dt and close_dt:
                    if open_dt <= today <= close_dt:
                        status = "OPEN"
                    elif today < open_dt:
                        status = "UPCOMING"
                    elif list_dt and list_dt <= today:
                        status = "LISTED"
                    else:
                        status = "CLOSED"

                board_type = _infer_board_type(row)
                company = self._get_or_create_company(comp_name, "NSE")
                ipo = self._find_matching_ipo(comp_name, symbol_nse=symbol)
                is_new = ipo is None
                prev_status = ipo.status if ipo else None

                if is_new:
                    base_slug = slugify(f"{comp_name}-{symbol or 'nse'}")
                    if self.db.query(IPO).filter(IPO.slug == base_slug).first():
                        base_slug = f"{base_slug}-{int(time.time())}"
                    ipo = IPO(
                        company_id=company.id,
                        slug=base_slug,
                        company_name=comp_name,
                        symbol_nse=symbol,
                        exchange="NSE",
                        board_type=board_type,
                        primary_source="NSE",
                        sources_json=["NSE"],
                    )
                    self.db.add(ipo)

                ipo.company_name = comp_name
                ipo.symbol_nse = symbol or ipo.symbol_nse
                ipo.board_type = board_type
                ipo.issue_type = row.get("issueType") or ipo.issue_type
                ipo.status = status
                ipo.open_date = open_dt or ipo.open_date
                ipo.close_date = close_dt or ipo.close_date
                ipo.listing_date = list_dt or ipo.listing_date
                if p_low is not None:
                    ipo.price_band_low = p_low
                if p_high is not None:
                    ipo.price_band_high = p_high
                if validated_issue_p is not None:
                    ipo.issue_price = validated_issue_p
                if flags:
                    ipo.data_quality_flags = list(set((ipo.data_quality_flags or []) + flags))

                shares_offered = safe_float(row.get("issueSize") or row.get("noOfSharesOffered"))
                if shares_offered and p_high and shares_offered > 1000:
                    ipo.total_shares_offered = int(shares_offered)
                    ipo.total_issue_size_cr = round((shares_offered * p_high) / 1e7, 2)

                # Consolidated subscription from current feed (authoritative ipo-detail overrides later)
                total_cons = safe_float(row.get("noOfTotalMeantcons") or row.get("noOfTime"))
                if total_cons is not None and ipo.latest_sub_total is None:
                    ipo.latest_sub_total = round(total_cons, 2)

                ipo.last_discovered_at = now
                self.db.flush()

                cur_derived_status = derive_ipo_status(ipo)
                need_final_post_close = (
                    cur_derived_status in {"CLOSED", "ALLOTTED"}
                    or (cur_derived_status == "LISTED" and ipo.close_date and (today - ipo.close_date).days <= 14 and ipo.latest_sub_total is None)
                )
                if symbol and (cur_derived_status in {"OPEN", "UPCOMING"} or need_final_post_close):
                    detail_targets.append((ipo, symbol))

                if prev_status == "UPCOMING" and ipo.status == "OPEN":
                    self._emit_notification(
                        ipo.id,
                        "ENTERED_SUBSCRIPTION",
                        "INFO",
                        f"{ipo.company_name} IPO Now Open",
                        f"Bidding window open ({ipo.open_date} to {ipo.close_date}) at ₹{ipo.price_band_low}-{ipo.price_band_high}.",
                    )

                summary["nse_upserted"] += 1

            # Fetch NSE ipo-detail concurrently for OPEN and UPCOMING symbols
            def _fetch_one(sym: str):
                try:
                    return sym, NSEClient().fetch_ipo_detail(sym)
                except Exception as exc:
                    logger.debug(f"NSE ipo-detail skipped for {sym}: {exc}")
                    return sym, None

            if detail_targets:
                with ThreadPoolExecutor(max_workers=5) as pool:
                    detail_map = dict(pool.map(lambda t: _fetch_one(t[1]), detail_targets))
                for ipo, symbol in detail_targets:
                    det = detail_map.get(symbol)
                    if not det:
                        continue
                    parsed_det = self.nse.parse_detail_payload(det)
                    if parsed_det["bid_lot"]:
                        ipo.lot_size = parsed_det["bid_lot"]
                        ref_p = ipo.price_band_high or ipo.price_band_low
                        if ref_p:
                            ipo.min_investment = round(ipo.lot_size * ref_p, 2)
                    if parsed_det["face_value"] is not None:
                        ipo.face_value = parsed_det["face_value"]
                    if parsed_det["issue_size_cr"]:
                        ipo.total_issue_size_cr = parsed_det["issue_size_cr"]
                    if parsed_det["bidding_type"]:
                        ipo.bidding_type = parsed_det["bidding_type"]
                    if parsed_det["registrar"]:
                        ipo.registrar_name = parsed_det["registrar"]
                    if parsed_det["lead_managers"]:
                        ipo.lead_managers_json = parsed_det["lead_managers"]

                    for doc in parsed_det["documents"]:
                        self._upsert_offer_doc(
                            ipo.id,
                            doc["doc_type"],
                            doc["title"],
                            "NSE",
                            doc["url"],
                            None,
                        )

                    sub = parsed_det["subscription"]
                    tot_x = sub.get("total_x")
                    cur_derived = derive_ipo_status(ipo)
                    has_any_sub = (tot_x is not None and tot_x > 0) or any(
                        sub.get(k) is not None and sub.get(k) > 0 for k in ("qib_x", "nii_x", "retail_x")
                    )
                    if has_any_sub and (cur_derived in {"OPEN", "CLOSED", "ALLOTTED", "LISTED"} or (tot_x and tot_x > 0)):
                        if sub.get("qib_x") is not None:
                            ipo.latest_sub_qib = round(sub["qib_x"], 2)
                        if sub.get("nii_x") is not None:
                            ipo.latest_sub_nii = round(sub["nii_x"], 2)
                        if sub.get("retail_x") is not None:
                            ipo.latest_sub_retail = round(sub["retail_x"], 2)
                        if tot_x is not None:
                            ipo.latest_sub_total = round(tot_x, 2)

                        is_final_snap = cur_derived in {"CLOSED", "ALLOTTED", "LISTED"}
                        src_label = "NSE ipo-detail (final)" if is_final_snap else "NSE ipo-detail"
                        last_sub = (
                            self.db.query(SubscriptionHistory)
                            .filter(SubscriptionHistory.ipo_id == ipo.id)
                            .order_by(SubscriptionHistory.id.desc())
                            .first()
                        )
                        changed = (
                            last_sub is None
                            or abs((last_sub.total_x or 0.0) - (tot_x or 0.0)) > 0.01
                            or abs((last_sub.retail_x or 0.0) - (sub.get("retail_x") or 0.0)) > 0.01
                            or (is_final_snap and last_sub.source != src_label)
                        )
                        if changed:
                            self.db.add(
                                SubscriptionHistory(
                                    ipo_id=ipo.id,
                                    qib_x=sub.get("qib_x"),
                                    nii_x=sub.get("nii_x"),
                                    bnii_x=sub.get("bnii_x"),
                                    snii_x=sub.get("snii_x"),
                                    retail_x=sub.get("retail_x"),
                                    employee_x=sub.get("employee_x"),
                                    shareholder_x=sub.get("shareholder_x"),
                                    total_x=tot_x or ipo.latest_sub_total,
                                    raw_categories_json=sub.get("raw"),
                                    source=src_label,
                                )
                            )

            self._log_source("NSE", "discover_nse_ipos", "SUCCESS", len(combined), summary["nse_upserted"], t_nse)
        except Exception as exc:
            summary["errors"].append(f"NSE: {exc}")
            self._log_source("NSE", "discover_nse_ipos", "FAILED", 0, 0, t_nse, error=str(exc))

        # 3. BSE Public Issues (Deduplicate & Enrich)
        t_bse = datetime.now(timezone.utc)
        try:
            bse_rows = f_bse.result()
            for b in bse_rows:
                cname = b["company_name"]
                if not cname:
                    continue
                ipo = self._find_matching_ipo(cname, scrip_bse=b["scrip_code"])
                if ipo:
                    ipo.scrip_code_bse = b["scrip_code"]
                    if "BSE" not in (ipo.sources_json or []):
                        ipo.sources_json = list(ipo.sources_json or []) + ["BSE"]
                    if "BSE" not in ipo.exchange:
                        ipo.exchange = f"{ipo.exchange}/BSE"
                    if ipo.face_value is None and b["face_value"] is not None:
                        ipo.face_value = b["face_value"]
                    if ipo.price_band_low is None and b["price_band_low"] is not None:
                        ipo.price_band_low = b["price_band_low"]
                    if ipo.price_band_high is None and b["price_band_high"] is not None:
                        ipo.price_band_high = b["price_band_high"]
                else:
                    comp = self._get_or_create_company(cname, "BSE")
                    base_slug = slugify(f"{cname}-bse-{b['scrip_code']}")
                    ipo = IPO(
                        company_id=comp.id,
                        slug=base_slug,
                        company_name=cname,
                        scrip_code_bse=b["scrip_code"],
                        exchange="BSE",
                        board_type="SME" if (b["price_band_high"] and b["face_value"] == 10 and False) else "MAINBOARD",
                        status=b["status"],
                        open_date=b["open_date"],
                        close_date=b["close_date"],
                        price_band_low=b["price_band_low"],
                        price_band_high=b["price_band_high"],
                        face_value=b["face_value"],
                        primary_source="BSE",
                        sources_json=["BSE"],
                        last_discovered_at=now,
                    )
                    self.db.add(ipo)
                summary["bse_upserted"] += 1
            self._log_source("BSE", "discover_bse_ipos", "SUCCESS", len(bse_rows), summary["bse_upserted"], t_bse)
        except Exception as exc:
            summary["errors"].append(f"BSE: {exc}")
            self._log_source("BSE", "discover_bse_ipos", "FAILED", 0, 0, t_bse, error=str(exc))

        # 4. SEBI DRHP / RHP / Final Prospectus Filings
        t_sebi = datetime.now(timezone.utc)
        try:
            filings = f_sebi.result()
            for f in filings:
                cname = f["company_name"]
                if not cname:
                    continue
                ipo = self._find_matching_ipo(cname)
                if not ipo:
                    comp = self._get_or_create_company(cname, "SEBI")
                    base_slug = slugify(f"{cname}-sebi")
                    if self.db.query(IPO).filter(IPO.slug == base_slug).first():
                        base_slug = f"{base_slug}-{int(time.time())}"
                    ipo = IPO(
                        company_id=comp.id,
                        slug=base_slug,
                        company_name=cname,
                        exchange="NSE/BSE (Filed SEBI)",
                        board_type="MAINBOARD",
                        status="UPCOMING",
                        primary_source="SEBI",
                        sources_json=["SEBI"],
                        last_discovered_at=now,
                    )
                    self.db.add(ipo)
                    self.db.flush()
                else:
                    if "SEBI" not in (ipo.sources_json or []):
                        ipo.sources_json = list(ipo.sources_json or []) + ["SEBI"]

                added = self._upsert_offer_doc(
                    ipo.id,
                    f["doc_type"],
                    f["title"],
                    "SEBI",
                    f["pdf_url"],
                    f["filing_date"],
                )
                if added:
                    summary["sebi_docs"] += 1
                    self._emit_notification(
                        ipo.id,
                        "NEW_PROSPECTUS",
                        "INFO",
                        f"New {f['doc_type']} filed: {ipo.company_name}",
                        f"SEBI filing ({f['title']}) dated {f['filing_date']}.",
                    )
            self._log_source("SEBI", "discover_sebi_filings", "SUCCESS", len(filings), summary["sebi_docs"], t_sebi)
        except Exception as exc:
            summary["errors"].append(f"SEBI: {exc}")
            self._log_source("SEBI", "discover_sebi_filings", "FAILED", 0, 0, t_sebi, error=str(exc))

        self.db.commit()
        return summary

    def _upsert_offer_doc(
        self,
        ipo_id: int,
        doc_type: str,
        title: str,
        source_name: str,
        source_url: str,
        filing_date: Optional[date],
    ) -> bool:
        existing = (
            self.db.query(OfferDocument)
            .filter(
                OfferDocument.ipo_id == ipo_id,
                OfferDocument.doc_type == doc_type,
                OfferDocument.source_url == source_url,
            )
            .first()
        )
        if existing:
            return False
        self.db.add(
            OfferDocument(
                ipo_id=ipo_id,
                doc_type=doc_type,
                title=title[:400],
                source_name=source_name,
                source_url=source_url[:1000],
                filing_date=filing_date,
                extraction_status="PENDING",
            )
        )
        return True
