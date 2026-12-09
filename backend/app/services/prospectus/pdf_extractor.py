from __future__ import annotations

import gc
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.logging import logger

EXTRACT_MARKER = "__INDIPULSE_EXTRACT_JSON__"

_OCR_ENGINE = None


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        try:
            from rapidocr import RapidOCR
            _OCR_ENGINE = RapidOCR()
        except Exception as exc:
            logger.warning(f"RapidOCR initialization failed: {exc}")
            _OCR_ENGINE = False
    return _OCR_ENGINE if _OCR_ENGINE is not False else None


def normalize_to_crores(amount: float, unit_hint: str) -> Tuple[float, str]:
    """Normalizes INR amount from Rupee/Lakh/Million/Crore into INR Crores."""
    u = unit_hint.lower()
    if "crore" in u or "cr" in u:
        return round(amount, 4), "INR_CRORE"
    if "million" in u or "mn" in u:
        return round(amount / 10.0, 4), "INR_MILLION"
    if "lakh" in u or "lac" in u:
        return round(amount / 100.0, 4), "INR_LAKH"
    if "thousand" in u:
        return round(amount / 10000.0, 4), "INR_THOUSAND"
    if abs(amount) > 1e6:
        return round(amount / 1e7, 4), "INR_RUPEES"
    return round(amount, 4), "INR_CRORE"


def detect_unit_from_text(text: str) -> str:
    tl = text.lower()
    if "in million" in tl or "₹ in millions" in tl or "rs. in million" in tl or "₹ million" in tl:
        return "INR_MILLION"
    if "in lakh" in tl or "₹ in lakhs" in tl or "rs. in lacs" in tl or "₹ lakhs" in tl:
        return "INR_LAKH"
    if "in crore" in tl or "₹ in crores" in tl or "rs. in crores" in tl or "₹ crore" in tl:
        return "INR_CRORE"
    return "INR_CRORE"


class ProspectusExtractor:
    """Extracts page-cited text, tables, OCR fallback, and structured disclosures from PDFs."""

    SECTION_KEYWORDS = {
        "cover_and_offer": ["details of the offer", "offer for sale", "fresh issue", "book running lead manager", "objects of the offer", "price band"],
        "risk_factors": ["section ii: risk factors", "internal risks", "external risks", "outstanding litigation"],
        "business_overview": ["our business", "industry overview", "capacity utilization", "competitive strengths", "business model"],
        "management_promoters": ["our management", "our promoters", "promoter group", "related party", "statutory auditor"],
        "financial_statements": [
            "summary of restated",
            "statement of profit and loss",
            "revenue from operations",
            "total equity",
            "cash flows from operating activities",
            "basis for offer price",
            "basis for issue price",
            "comparison of accounting ratios",
            "comparison with listed industry peers",
        ],
    }

    def extract_pdf_isolated(self, pdf_path: Path, max_pages_scan: int = 65) -> Dict[str, Any]:
        """Runs PyMuPDF extraction in a short-lived subprocess so 100% of MuPDF C-heap (~84-160MB) is freed on exit."""
        if not pdf_path.exists() or pdf_path.suffix.lower() != ".pdf":
            return {"error": "Invalid PDF path", "pages": [], "page_count": 0}
        backend_dir = str(Path(__file__).resolve().parents[3])
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "app.services.prospectus.pdf_extractor", str(pdf_path), str(max_pages_scan)],
                cwd=backend_dir,
                capture_output=True,
                text=True,
                timeout=180,
            )
            if proc.returncode == 0 and proc.stdout and EXTRACT_MARKER in proc.stdout:
                payload_str = proc.stdout.split(EXTRACT_MARKER, 1)[1].strip()
                return json.loads(payload_str)
            logger.warning(f"Isolated PDF extractor failed (rc={proc.returncode}): {proc.stderr[:250]}")
        except Exception as exc:
            logger.warning(f"Isolated PDF extractor subprocess error, falling back in-process: {exc}")
        return self.extract_pdf(pdf_path, max_pages_scan=max_pages_scan)

    def extract_pdf(self, pdf_path: Path, max_pages_scan: int = 65) -> Dict[str, Any]:
        if not pdf_path.exists() or pdf_path.suffix.lower() != ".pdf":
            return {"error": "Invalid PDF path", "pages": [], "page_count": 0}

        import pymupdf

        doc = pymupdf.open(str(pdf_path))
        page_count = len(doc)
        toc = doc.get_toc() or []

        extracted_pages: List[Dict[str, Any]] = []
        ocr_pages_used = 0

        if page_count <= max_pages_scan:
            for idx in range(page_count):
                page = doc[idx]
                text = (page.get_text("text") or "").strip()
                method = "PYMUPDF"
                if len(text) < 60 and ocr_pages_used < 2:
                    ocr_text = self._ocr_page(page)
                    if ocr_text and len(ocr_text.strip()) > len(text):
                        text = ocr_text.strip()
                        method = "RAPIDOCR"
                        ocr_pages_used += 1
                if text:
                    extracted_pages.append({"page": idx + 1, "method": method, "text": text})
                if (idx + 1) % 30 == 0:
                    pymupdf.TOOLS.store_shrink(100)
        else:
            # Memory-safe single-pass scoring (~1-2s for 500p without caching all page strings in RAM)
            def _score_page(idx: int, txt: str) -> Dict[str, int]:
                tl = txt.lower()
                is_glossary = ("definitions and abbreviations" in tl or "conventional terms" in tl) and idx < 30
                scores = {sec: 0 for sec in self.SECTION_KEYWORDS}
                if idx < 5:
                    scores["cover_and_offer"] += 5
                if is_glossary:
                    return scores
                for sec, kws in self.SECTION_KEYWORDS.items():
                    for kw in kws:
                        if kw in tl:
                            scores[sec] += 3 if sec == "financial_statements" else 2
                if "revenue from operations" in tl and ("profit before tax" in tl or "total income" in tl):
                    scores["financial_statements"] += 8
                if "assets" in tl and "liabilities" in tl and "total equity" in tl:
                    scores["financial_statements"] += 6
                if "operating activities" in tl and "investing activities" in tl:
                    scores["financial_statements"] += 6
                if "weighted average" in tl or "eps" in tl or "net asset value" in tl or "return on net worth" in tl:
                    scores["financial_statements"] += 8
                if "comparison of accounting ratios" in tl or "listed industry peers" in tl:
                    scores["financial_statements"] += 8
                return scores

            scored: List[Tuple[int, Dict[str, int]]] = []
            for i in range(page_count):
                txt = (doc[i].get_text("text") or "").strip()
                if txt:
                    scored.append((i, _score_page(i, txt)))
                if (i + 1) % 40 == 0:
                    pymupdf.TOOLS.store_shrink(100)

            chosen_indices = set(range(min(5, page_count)))
            for sec in self.SECTION_KEYWORDS:
                top_for_sec = sorted(
                    [(i, sc[sec]) for i, sc in scored if sc[sec] > 0],
                    key=lambda x: (-x[1], x[0]),
                )[:12]
                for i, _ in top_for_sec:
                    chosen_indices.add(i)
                    # Include immediate next page for multi-page P&L/Balance Sheet/Basis tables
                    if sec == "financial_statements" and i + 1 < page_count:
                        chosen_indices.add(i + 1)

            for idx in sorted(chosen_indices)[:max_pages_scan]:
                txt = (doc[idx].get_text("text") or "").strip()
                if txt:
                    extracted_pages.append({"page": idx + 1, "method": "PYMUPDF", "text": txt})

        # Extract tables on top 3 financial / basis pages with PyMuPDF's C-level find_tables()
        tables_summary: List[Dict[str, Any]] = []
        fin_scored = sorted(
            [
                (
                    p,
                    sum(2 for kw in self.SECTION_KEYWORDS["financial_statements"] if kw in p["text"].lower())
                    + (5 if "revenue from operations" in p["text"].lower() else 0)
                    + (5 if "weighted average" in p["text"].lower() else 0),
                )
                for p in extracted_pages
            ],
            key=lambda x: -x[1],
        )
        fin_pages = [p["page"] for p, sc in fin_scored if sc > 0][:3]
        if fin_pages:
            try:
                for pno in fin_pages:
                    if 1 <= pno <= page_count:
                        page_obj = doc[pno - 1]
                        finder = page_obj.find_tables()
                        for tbl in (finder.tables if finder else [])[:3]:
                            raw_rows = tbl.extract() or []
                            clean_rows = [
                                [(str(c) if c is not None else "").replace("\n", " ").strip() for c in row]
                                for row in raw_rows
                                if row
                            ]
                            if len(clean_rows) >= 2:
                                tables_summary.append({"page": pno, "rows": clean_rows[:35]})
                        pymupdf.TOOLS.store_shrink(100)
            except Exception as exc:
                logger.debug(f"PyMuPDF table extraction warning on {pdf_path.name}: {exc}")

        doc.close()
        pymupdf.TOOLS.store_shrink(100)
        gc.collect()

        # Bucket text by section ranked by keyword relevance; ensure financial_statements balances P&L, BS, CF, and Basis/Peers
        sections: Dict[str, str] = {}
        for sec_name, kws in self.SECTION_KEYWORDS.items():
            if sec_name == "financial_statements":
                def _pick_top(cond_fn, limit: int):
                    cand = []
                    for p in extracted_pages:
                        tl = p["text"].lower()
                        if p["page"] <= 25 and "definitions and abbreviations" in tl:
                            continue
                        sc = cond_fn(tl)
                        if sc > 0:
                            cand.append((sc, p["page"], p["text"]))
                    cand.sort(key=lambda x: (-x[0], x[1]))
                    return cand[:limit]

                picks = {}
                for sc, pg, txt in (
                    _pick_top(lambda t: (6 if "summary of restated consolidated" in t else 0) + (5 if "revenue from operations" in t and "profit" in t else 0), 2)
                    + _pick_top(lambda t: (6 if "balance sheet" in t else 0) + (5 if "total equity" in t and ("borrowings" in t or "total assets" in t) else 0), 2)
                    + _pick_top(lambda t: (6 if "cash flow" in t else 0) + (5 if "operating activities" in t else 0), 2)
                    + _pick_top(lambda t: (8 if "basis for offer price" in t or "basis for issue price" in t else 0) + (6 if "net asset value" in t or "basic earnings per" in t or "accounting ratios" in t or "listed industry peers" in t else 0), 4)
                ):
                    picks[pg] = f"[Page {pg}]\n{txt[:4500]}"
                sections[sec_name] = "\n\n---\n\n".join(picks[pg] for pg in sorted(picks))[:26000]
                continue

            ranked_pages = []
            for p in extracted_pages:
                tl = p["text"].lower()
                if p["page"] <= 25 and ("definitions and abbreviations" in tl):
                    continue
                hits = sum(2 for kw in kws if kw in tl)
                if hits > 0:
                    ranked_pages.append((hits, p["page"], p["text"]))
            ranked_pages.sort(key=lambda x: (-x[0], x[1]))
            matched_chunks = [f"[Page {pg}]\n{txt[:3500]}" for _, pg, txt in ranked_pages[:8]]
            if not matched_chunks and sec_name == "cover_and_offer" and extracted_pages:
                matched_chunks = [f"[Page {p['page']}]\n{p['text'][:3500]}" for p in extracted_pages[:4]]
            sections[sec_name] = "\n\n---\n\n".join(matched_chunks)[:24000]

        deterministic_facts = self._extract_deterministic_facts(extracted_pages, pdf_path.name)

        return {
            "page_count": page_count,
            "pages_scanned": len(extracted_pages),
            "ocr_pages_used": ocr_pages_used,
            "extraction_method": "HYBRID_OCR" if ocr_pages_used > 0 else "PYMUPDF_PDFPLUMBER",
            "toc": [{"level": lvl, "title": title, "page": pg} for lvl, title, pg in toc[:80]],
            "sections": sections,
            "tables": tables_summary,
            "deterministic_facts": deterministic_facts,
        }

    @staticmethod
    def _ocr_page(page: Any) -> str:
        ocr = _get_ocr_engine()
        if ocr is None:
            return ""
        try:
            import numpy as np

            pix = page.get_pixmap(dpi=130)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            res = ocr(img)
            # rapidocr v2+ returns RapidOCROutput with .txts or tuple
            if hasattr(res, "txts") and res.txts:
                return "\n".join(res.txts)
            if isinstance(res, tuple) and res[0]:
                return "\n".join([item[1] for item in res[0] if len(item) >= 2])
        except Exception as exc:
            logger.debug(f"OCR page failed: {exc}")
        return ""

    @staticmethod
    def _extract_deterministic_facts(pages: List[Dict[str, Any]], doc_name: str) -> Dict[str, Any]:
        full_text = "\n".join(f"[Page {p['page']}]\n{p['text']}" for p in pages)
        facts: Dict[str, Any] = {
            "source_doc": doc_name,
            "fresh_issue_cr": None,
            "ofs_cr": None,
            "eps_reported": None,
            "nav_reported": None,
            "ronw_reported_pct": None,
            "risk_factor_count": None,
            "litigation_mentions": 0,
            "related_party_mentions": 0,
            "auditor_remarks": [],
            "use_of_proceeds": {},
            "unit_detected": detect_unit_from_text(full_text[:15000]),
        }

        # Count numbered risk factors if visible
        rf_nums = re.findall(r"(?m)^\s*(\d{1,3})\.\s+[A-Z][a-zA-Z ,'-]{15,}", full_text)
        if rf_nums:
            nums = [int(x) for x in rf_nums if 1 <= int(x) <= 150]
            if nums:
                facts["risk_factor_count"] = max(nums)

        facts["litigation_mentions"] = len(re.findall(r"\b(litigation|arbitration|fir|criminal|penalty|show cause)\b", full_text, re.I))
        facts["related_party_mentions"] = len(re.findall(r"\brelated party\b", full_text, re.I))

        # Fresh issue & OFS extraction
        m_fresh = re.search(r"fresh issue\s+(?:of|aggregating\s+up\s+to)\s+(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crore|million|lakh)", full_text, re.I)
        if m_fresh:
            val, _ = normalize_to_crores(float(m_fresh.group(1).replace(",", "")), m_fresh.group(2))
            facts["fresh_issue_cr"] = val

        m_ofs = re.search(r"offer for sale\s+(?:of|aggregating\s+up\s+to)\s+(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crore|million|lakh)", full_text, re.I)
        if m_ofs:
            val, _ = normalize_to_crores(float(m_ofs.group(1).replace(",", "")), m_ofs.group(2))
            facts["ofs_cr"] = val

        # Structured financial statements & EPS/NAV are extracted via Gemini + pdfplumber tables
        # (avoid loose prose regexes that could misread dates like "31 March 2026" as EPS)

        # Use of proceeds heuristic extraction
        for key, pat in [
            ("debt_repayment_cr", r"(?:repayment|prepayment)[^.\n]{0,60}(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crore|million|lakh)"),
            ("capex_cr", r"(?:capital expenditure|setting up|expansion)[^.\n]{0,60}(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crore|million|lakh)"),
            ("working_capital_cr", r"working capital[^.\n]{0,60}(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crore|million|lakh)"),
            ("general_corporate_cr", r"general corporate purposes[^.\n]{0,60}(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crore|million|lakh)"),
        ]:
            m = re.search(pat, full_text, re.I)
            if m:
                val, _ = normalize_to_crores(float(m.group(1).replace(",", "")), m.group(2))
                facts["use_of_proceeds"][key] = val

        return facts


if __name__ == "__main__":
    target_pdf = Path(sys.argv[1])
    max_pg = int(sys.argv[2]) if len(sys.argv) > 2 else 65
    output = ProspectusExtractor().extract_pdf(target_pdf, max_pages_scan=max_pg)
    print(EXTRACT_MARKER + json.dumps(output, default=str))
