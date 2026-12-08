from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from curl_cffi import requests as creq

from app.core.logging import logger
from app.services.discovery.nse_client import parse_price_range


def parse_bse_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    s = str(val).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:19], fmt).date()
        except ValueError:
            continue
    return None


class BSEClient:
    BASE_URL = "https://api.bseindia.com/BseIndiaAPI/api/GetPublicIssue/w"
    HEADERS = {
        "Referer": "https://www.bseindia.com/",
        "Origin": "https://www.bseindia.com",
        "Accept": "application/json, text/plain, */*",
    }

    def fetch_issues(self) -> List[Dict[str, Any]]:
        sess = creq.Session(impersonate="chrome")
        seen_ids = set()
        items: List[Dict[str, Any]] = []
        # BSE endpoint returns live/forthcoming/closed entries across Status params
        for st in ("Live", "Forthcoming", "Closed"):
            try:
                resp = sess.get(
                    f"{self.BASE_URL}?IssueType=IPO&Status={st}",
                    headers=self.HEADERS,
                    timeout=20,
                )
                resp.raise_for_status()
                data = resp.json()
                rows = data.get("Table") or []
                for row in rows:
                    if str(row.get("IR_flag") or "").upper() != "IPO":
                        continue
                    key = (row.get("IPO_NO"), row.get("Scrip_cd"), row.get("Scrip_Name"))
                    if key in seen_ids:
                        continue
                    seen_ids.add(key)
                    p_low, p_high = parse_price_range(row.get("Price_Band"))
                    bse_status = str(row.get("Status") or "").upper()
                    status_mapped = {
                        "L": "OPEN",
                        "F": "UPCOMING",
                        "C": "CLOSED",
                    }.get(bse_status, "UPCOMING")
                    items.append(
                        {
                            "company_name": str(row.get("Scrip_Name") or "").strip(),
                            "scrip_code": str(row.get("Scrip_cd") or ""),
                            "ipo_no": row.get("IPO_NO"),
                            "open_date": parse_bse_date(row.get("Start_Dt")),
                            "close_date": parse_bse_date(row.get("End_Dt")),
                            "price_band_low": p_low,
                            "price_band_high": p_high,
                            "face_value": float(row["Face_Val"]) if row.get("Face_Val") is not None else None,
                            "status": status_mapped,
                            "bse_status_code": bse_status,
                        }
                    )
            except Exception as exc:
                logger.warning(f"BSE fetch failed for Status={st}: {exc}")
        return items
