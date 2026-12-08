from __future__ import annotations

import re
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from curl_cffi import requests as creq

from app.core.logging import logger


def parse_nse_date(val: Optional[str]) -> Optional[date]:
    if not val or str(val).strip() in {"-", "NA", "null", "None", ""}:
        return None
    s = str(val).strip()
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_price_range(price_str: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
    if not price_str or str(price_str).strip() in {"-", "NA", ""}:
        return None, None
    nums = re.findall(r"(\d+(?:,\d+)*(?:\.\d+)?)", str(price_str))
    parsed = [float(n.replace(",", "")) for n in nums]
    if not parsed:
        return None, None
    if len(parsed) == 1:
        return parsed[0], parsed[0]
    return min(parsed[0], parsed[1]), max(parsed[0], parsed[1])


def safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if s in {"", "-", "NA", "null", "None"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


class NSEClient:
    BASE = "https://www.nseindia.com"
    REFERER = "https://www.nseindia.com/market-data/all-upcoming-issues-ipo"

    def __init__(self) -> None:
        self._session: Optional[creq.Session] = None
        self._warmed_at: float = 0.0

    def _ensure_session(self) -> creq.Session:
        now = time.time()
        if self._session is None or (now - self._warmed_at) > 240:
            self._session = creq.Session(impersonate="chrome")
            self._session.get(self.BASE + "/", timeout=15)
            self._warmed_at = now
        return self._session

    def _get_json(self, path: str, retries: int = 2) -> Any:
        url = f"{self.BASE}{path}"
        headers = {
            "Referer": self.REFERER,
            "Accept": "application/json, text/plain, */*",
        }
        last_err: Optional[Exception] = None
        for attempt in range(retries + 1):
            try:
                sess = self._ensure_session()
                resp = sess.get(url, headers=headers, timeout=20)
                if resp.status_code in (401, 403):
                    self._session = None
                    time.sleep(0.5)
                    continue
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                last_err = exc
                self._session = None
                time.sleep(0.4 * (attempt + 1))
        raise RuntimeError(f"NSE request failed for {path}: {last_err}")

    def fetch_upcoming(self) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for cat in ("ipo", "sme"):
            try:
                data = self._get_json(f"/api/all-upcoming-issues?category={cat}")
                if isinstance(data, list):
                    for row in data:
                        row["_category_hint"] = "SME" if cat == "sme" else None
                        results.append(row)
            except Exception as exc:
                logger.warning(f"NSE upcoming fetch failed for category={cat}: {exc}")
        return results

    def fetch_current(self) -> List[Dict[str, Any]]:
        data = self._get_json("/api/ipo-current-issue")
        return data if isinstance(data, list) else []

    def fetch_past(self) -> List[Dict[str, Any]]:
        data = self._get_json("/api/public-past-issues")
        return data if isinstance(data, list) else []

    def fetch_ipo_detail(self, symbol: str) -> Dict[str, Any]:
        if not symbol:
            return {}
        data = self._get_json(f"/api/ipo-detail?symbol={symbol.upper()}")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def parse_detail_payload(detail: Dict[str, Any]) -> Dict[str, Any]:
        parsed: Dict[str, Any] = {
            "bid_lot": None,
            "face_value": None,
            "issue_size_text": None,
            "issue_size_cr": None,
            "fresh_issue_cr": None,
            "ofs_cr": None,
            "bidding_type": None,
            "registrar": None,
            "lead_managers": [],
            "documents": [],
            "subscription": {},
        }
        info_list = (detail.get("issueInfo") or {}).get("dataList") or []
        for item in info_list:
            title = (item.get("title") or "").strip()
            value = str(item.get("value") or "").strip().strip('"')
            tl = title.lower()
            if tl == "bid lot":
                m = re.search(r"(\d+)", value)
                if m:
                    parsed["bid_lot"] = int(m.group(1))
            elif tl == "face value":
                m = re.search(r"(\d+(?:\.\d+)?)", value)
                if m:
                    parsed["face_value"] = float(m.group(1))
            elif tl == "issue type":
                parsed["bidding_type"] = value
            elif tl == "name of the registrar":
                parsed["registrar"] = value
            elif tl == "book running lead managers":
                parts = re.split(r",|\band\b", value)
                parsed["lead_managers"] = [p.strip() for p in parts if p.strip()]
            elif tl == "issue size":
                parsed["issue_size_text"] = value
                # Extract Rs. X million or Rs. X crore
                m_cr = re.search(r"Rs\.?\s*([\d,]+(?:\.\d+)?)\s*crore", value, re.I)
                m_mn = re.search(r"Rs\.?\s*([\d,]+(?:\.\d+)?)\s*million", value, re.I)
                if m_cr:
                    parsed["issue_size_cr"] = round(float(m_cr.group(1).replace(",", "")), 2)
                elif m_mn:
                    parsed["issue_size_cr"] = round(float(m_mn.group(1).replace(",", "")) / 10.0, 2)
            elif tl in {"red herring prospectus", "draft red herring prospectus", "final prospectus", "prospectus", "ratios / basis of issue price", "anchor allocation report"}:
                if value.startswith("http"):
                    doc_type = "RHP"
                    if "draft" in tl:
                        doc_type = "DRHP"
                    elif "final" in tl or tl == "prospectus":
                        doc_type = "FINAL_PROSPECTUS"
                    elif "ratios" in tl:
                        doc_type = "RATIOS_BASIS"
                    elif "anchor" in tl:
                        doc_type = "ANCHOR"
                    parsed["documents"].append({"doc_type": doc_type, "title": title, "url": value, "source": "NSE"})

        # Parse bidDetails
        bid_details = detail.get("bidDetails") or []
        sub: Dict[str, Any] = {"raw": bid_details}
        for row in bid_details:
            cat = (row.get("category") or "").lower()
            sr = str(row.get("srNo") or "").strip()
            times = safe_float(row.get("noOfTime"))
            if times is None:
                continue
            if sr == "1" or "qualified institutional" in cat:
                sub["qib_x"] = round(times, 4)
            elif sr == "2" or cat.startswith("non institutional investors"):
                if "more than ten lakh" in cat:
                    sub["bnii_x"] = round(times, 4)
                elif "upto ten lakh" in cat:
                    sub["snii_x"] = round(times, 4)
                elif sr == "2":
                    sub["nii_x"] = round(times, 4)
            elif sr == "3" or "retail individual" in cat:
                sub["retail_x"] = round(times, 4)
            elif sr == "4" or "employee" in cat:
                sub["employee_x"] = round(times, 4)
            elif "shareholder" in cat:
                sub["shareholder_x"] = round(times, 4)
            elif cat == "total":
                sub["total_x"] = round(times, 4)
        parsed["subscription"] = sub
        return parsed
