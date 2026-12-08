from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse
from bs4 import BeautifulSoup
from curl_cffi import requests as creq

from app.core.logging import logger


def parse_sebi_date(val: str) -> Optional[date]:
    s = val.strip()
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


class SEBIClient:
    """Fetches public issue DRHP, RHP, and Final Offer Documents from SEBI."""

    LISTING_URL = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do"
    CATEGORIES = {
        10: "DRHP",
        11: "RHP",
        12: "FINAL_PROSPECTUS",
    }

    def __init__(self) -> None:
        self._sess = creq.Session(impersonate="chrome")

    def fetch_recent_filings(
        self, resolve_pdf_limit: int = 12, known_titles: Optional[set[str]] = None
    ) -> List[Dict[str, Any]]:
        filings: List[Dict[str, Any]] = []
        resolved_count = 0
        known = known_titles or set()

        for smid, default_type in self.CATEGORIES.items():
            try:
                resp = self._sess.get(
                    f"{self.LISTING_URL}?doListing=yes&sid=3&ssid=15&smid={smid}",
                    timeout=15,
                )
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "html.parser")
                rows = soup.select("table tr")
                for tr in rows[1:22]:
                    tds = tr.select("td")
                    if len(tds) < 2:
                        continue
                    filing_date = parse_sebi_date(tds[0].get_text(strip=True))
                    links = tds[1].select("a")
                    if not links:
                        continue
                    main_a = links[0]
                    raw_title = main_a.get_text(" ", strip=True)
                    detail_href = main_a.get("href") or ""

                    # Clean company name from title like "Atomberg Technologies Limited – RHP"
                    company_part = re.split(r"\s*[–\-]\s*(?:DRHP|RHP|UDRHP|Addendum|Corrigendum|Prospectus|Final|Abridged)", raw_title, maxsplit=1, flags=re.I)[0].strip()
                    doc_type = default_type
                    tl = raw_title.lower()
                    if "addendum" in tl or "corrigendum" in tl:
                        doc_type = "ADDENDUM"
                    elif "udrhp" in tl or "drhp" in tl:
                        doc_type = "DRHP"
                    elif "rhp" in tl:
                        doc_type = "RHP"

                    pdf_url: Optional[str] = None
                    if detail_href.lower().endswith(".pdf"):
                        pdf_url = detail_href
                    elif (
                        raw_title[:400] not in known
                        and detail_href.startswith("http")
                        and resolved_count < resolve_pdf_limit
                    ):
                        pdf_url = self.resolve_pdf_url(detail_href)
                        resolved_count += 1

                    abridged_url: Optional[str] = None
                    for extra_a in links[1:]:
                        href = extra_a.get("href") or ""
                        if href.lower().endswith(".pdf"):
                            abridged_url = href
                            break

                    filings.append(
                        {
                            "company_name": company_part,
                            "title": raw_title,
                            "doc_type": doc_type,
                            "filing_date": filing_date,
                            "detail_url": detail_href,
                            "pdf_url": pdf_url or detail_href,
                            "abridged_url": abridged_url,
                            "source": "SEBI",
                        }
                    )
            except Exception as exc:
                logger.warning(f"SEBI fetch failed for smid={smid}: {exc}")
        return filings

    def resolve_pdf_url(self, detail_url: str) -> Optional[str]:
        try:
            r = self._sess.get(detail_url, timeout=15)
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "html.parser")
            for iframe in soup.select("iframe"):
                src = iframe.get("src") or ""
                if "file=" in src:
                    qs = parse_qs(urlparse(src).query)
                    if qs.get("file"):
                        return qs["file"][0]
            for a in soup.select("a"):
                href = a.get("href") or ""
                if ".pdf" in href.lower():
                    return href
        except Exception as exc:
            logger.debug(f"Could not resolve SEBI PDF for {detail_url}: {exc}")
        return None
