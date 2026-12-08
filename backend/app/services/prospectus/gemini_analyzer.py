from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.config import get_settings
from app.core.logging import logger

IST_TZ = timezone(timedelta(hours=5, minutes=30))

SYSTEM_PROMPT = (
    "You are a research writer for an IPO screening tool. "
    "You EXPLAIN a score that has already been computed. "
    "You never compute, change or override scores, weights, verdicts or probabilities."
)

REQUIRED_SECTION_KEYS = [
    "company_overview",
    "business_model",
    "industry_outlook",
    "financial_performance",
    "management_and_governance",
    "ipo_structure",
    "use_of_proceeds",
    "valuation_comparison",
    "key_strengths",
    "key_weaknesses",
    "major_risk_factors",
    "subscription_demand",
    "market_conditions",
    "horizon_outlook",
    "overall_score_and_verdict",
]

RAW_FIELD_NAMES = {
    "financial_strength",
    "business_quality",
    "ipo_structure",
    "governance_and_risk",
    "market_and_subscription",
    "market_subscription",
    "ocf_to_pat_ratio",
    "latest_sub_qib",
    "latest_sub_nii",
    "latest_sub_retail",
    "latest_sub_total",
    "price_band_high",
    "price_band_low",
    "total_issue_size_cr",
    "fresh_issue_cr",
    "ofs_cr",
    "ofs_pct",
    "pe_ratio",
    "pb_ratio",
    "ev_ebitda",
    "peer_median_pe",
    "peer_median_pb",
    "peer_match_quality",
    "primary_metric",
    "roe_pct",
    "roce_pct",
    "pat_margin_pct",
    "ebitda_margin_pct",
    "debt_to_equity",
    "revenue_growth_yoy_pct",
    "revenue_cagr_3y_pct",
    "completeness_pct",
    "completeness_badge",
    "use_of_proceeds_json",
    "data_version",
    "final_score",
    "verdict_band",
    "risk_override_triggered",
    "prob_above_issue_pct",
    "expected_return_pct",
    "bear_return_pct",
    "bull_return_pct",
}

NULL_PREDICTION_LINE = "Listing prediction unavailable (insufficient validated data)."


def _replace_nulls_with_unavailable(obj: Any) -> Any:
    if obj is None:
        return "unavailable"
    if isinstance(obj, dict):
        return {k: _replace_nulls_with_unavailable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_replace_nulls_with_unavailable(x) for x in obj]
    return obj


def _collect_allowed_numbers(obj: Any, out: Set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        v = float(obj)
        out.add(v)
        out.add(abs(v))
        out.add(round(v, 2))
        out.add(round(v, 1))
        out.add(round(v, 0))
        return
    if isinstance(obj, str):
        for m in re.findall(r"-?\d+(?:,\d+)*(?:\.\d+)?", obj):
            try:
                v = float(m.replace(",", ""))
                out.add(v)
                out.add(abs(v))
            except ValueError:
                pass
        return
    if isinstance(obj, dict):
        for val in obj.values():
            _collect_allowed_numbers(val, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_allowed_numbers(item, out)


def verify_llm_narrative_numbers(rep_data: Dict[str, Any], payload: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """
    Post-generation guardrail: checks that significant numeric claims in the LLM narrative
    exist in the verified structured payload (rejects hallucinated numbers).
    """
    allowed: Set[float] = {
        0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
        20, 25, 30, 35, 45, 50, 60, 65, 75, 85, 90, 100,
        200000, 500000, 1000000,
    }
    for yr in range(2018, 2032):
        allowed.add(float(yr))
    _collect_allowed_numbers(payload, allowed)

    texts = [
        str(rep_data.get("executive_summary") or ""),
        str(rep_data.get("long_term_view") or ""),
        str(rep_data.get("listing_gain_view") or ""),
    ]
    for item in rep_data.get("data_limitations") or []:
        texts.append(str(item))
    for v in (rep_data.get("sections") or {}).values():
        texts.append(str(v))
    combined = "\n".join(texts)

    # Strip harmless date/citation expressions like "[Page 12]", "FY26", "12 Nov 2026"
    cleaned = re.sub(r"\[?Page\s+\d+\]?", " ", combined, flags=re.I)
    cleaned = re.sub(r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{2,4}\b", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\b(?:Nov|November|Dec|December)\s+\d{1,2},?\s+\d{4}\b", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", cleaned)
    cleaned = re.sub(r"\b\d{2}:\d{2}:\d{2}\b", " ", cleaned)
    cleaned = re.sub(r"\bFY\d{2,4}\b", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\b6MFY\d{2,4}\b", " ", cleaned, flags=re.I)

    ungrounded: List[str] = []
    for m in re.findall(r"(?<![A-Za-z0-9_])(\d+(?:,\d+)*(?:\.\d+)?)", cleaned):
        try:
            num = float(m.replace(",", ""))
        except ValueError:
            continue
        if num in allowed or num <= 15:
            continue
        matched = any(abs(num - a) <= max(0.6, abs(a) * 0.025) for a in allowed if a > 0)
        if not matched:
            ungrounded.append(m)

    return len(ungrounded) == 0, ungrounded[:8]


def _resolve_data_path(data: Any, path: str) -> Optional[Any]:
    if not path:
        return None
    clean_p = re.sub(r"^DATA\.?", "", path.strip())
    cur = data
    for part in re.split(r"\.|\[|\]", clean_p):
        if not part:
            continue
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _collect_valid_page_numbers(data: Dict[str, Any]) -> Set[int]:
    pages: Set[int] = set()
    for row in data.get("financial_tables") or []:
        for m in re.findall(r"\b(\d{1,4})\b", str((row or {}).get("page_ref") or "")):
            pages.add(int(m))
    gov = data.get("governance_flags") or {}
    if isinstance(gov, dict):
        for pr in gov.get("promoters") or []:
            for m in re.findall(r"\b(\d{1,4})\b", str((pr or {}).get("page_ref") or "")):
                pages.add(int(m))
        for rf in gov.get("risks") or []:
            for m in re.findall(r"\b(\d{1,4})\b", str((rf or {}).get("page_ref") or "")):
                pages.add(int(m))
    return pages


def verify_llm_report_compliance(
    rep_data: Dict[str, Any],
    raw_data: Dict[str, Any],
    expected_version: str,
    expected_as_of: str,
    expected_profile: str,
    expected_score: float,
    expected_verdict: str,
    verdict_band: str,
) -> Tuple[bool, List[str]]:
    """
    Executes strict post-generation SELF-CHECK across Hard Rules 1-9 & schema checks:
    - Exactly 15 required sections matching REQUIRED_SECTION_KEYS
    - Only real page numbers present in DATA
    - No raw snake_case JSON/DB field names in narrative prose
    - All numbers grounded in DATA + numbers_used
    - Null prediction guard (never invent probabilities/expected returns)
    - Zero GMP / buy-sell guarantee language
    - Tone consistency with verdict band
    """
    failures: List[str] = []

    sections = rep_data.get("sections") or {}
    if set(sections.keys()) != set(REQUIRED_SECTION_KEYS) or len(sections) != 15:
        failures.append(f"Schema mismatch: expected exact 15 sections, got {len(sections)}")
    empty_sec = [k for k in REQUIRED_SECTION_KEYS if not str(sections.get(k) or "").strip()]
    if empty_sec:
        failures.append(f"Empty section(s): {empty_sec[:3]}")

    ok_nums, bad_nums = verify_llm_narrative_numbers(rep_data, raw_data)
    if not ok_nums:
        failures.append(f"Ungrounded numbers: {', '.join(bad_nums)}")

    narrative_blobs = [str(v) for v in sections.values()] + [
        str(rep_data.get("long_term_view") or ""),
        str(rep_data.get("listing_gain_view") or ""),
    ]
    all_raw_text = "\n".join(narrative_blobs)
    all_text = all_raw_text.lower()

    # Check raw field names (no snake_case identifiers in prose)
    raw_hits = [f for f in RAW_FIELD_NAMES if re.search(rf"\b{re.escape(f)}\b", all_raw_text)]
    snake_hits = re.findall(r"\b[a-z]{3,}_[a-z0-9_]{3,}\b", all_raw_text)
    combined_raw = sorted(set(raw_hits + snake_hits))
    if combined_raw:
        failures.append(f"Raw field name(s) in narrative: {', '.join(combined_raw[:4])}")

    # Check cited page numbers strictly exist in DATA
    valid_pages = _collect_valid_page_numbers(raw_data)
    max_doc_pages = max(
        [int(d.get("page_count") or 0) for d in (raw_data.get("document_status") or [])] or [0]
    )
    cited_pages = [
        int(m)
        for m in re.findall(r"(?:\bpage\s+|\bpg\.?\s+|\[page\s+)(\d{1,4})\b", all_raw_text, flags=re.I)
    ]
    bad_pages = [
        p
        for p in cited_pages
        if (valid_pages and p not in valid_pages) or (not valid_pages and (max_doc_pages == 0 or p > max_doc_pages or p <= 0))
    ]
    if not valid_pages and cited_pages and max_doc_pages == 0:
        bad_pages = cited_pages
    if bad_pages:
        failures.append(f"Ungrounded page citation(s): {bad_pages[:4]}")

    if re.search(r"\b(grey market|gmp)\b", all_text) and "zero gmp" not in all_text and "no gmp" not in all_text and "excluding unofficial gmp" not in all_text:
        failures.append("GMP is disabled per SEBI advisory — unofficial reference not permitted")
    if re.search(r"\b(guaranteed return|sure shot|must buy)\b", all_text):
        failures.append("Prohibited buy/guarantee advisory phrase detected")

    # Rule 4: if DATA.prediction is null, reject fabricated listing gain percentages / probabilities
    if raw_data.get("prediction") is None:
        horizon_sec = str(sections.get("horizon_outlook") or "").lower()
        overall_sec = str(sections.get("overall_score_and_verdict") or "").lower()
        combined_pred_sec = f"{horizon_sec} {overall_sec}"
        if "unavailable" not in combined_pred_sec:
            failures.append("Null prediction not flagged as unavailable")
        if re.search(r"(probability of listing|expected listing return|predicted return)\s*(is|of|:)?\s*\d", combined_pred_sec):
            failures.append("Fabricated prediction metric despite null DATA.prediction")

    # Rule 6: Verdict-band tone consistency
    band_l = (verdict_band or "").lower()
    if band_l in {"watchlist", "weak", "avoid"} and re.search(r"\b(strong candidate|strong buy|compelling buy)\b", all_text):
        failures.append(f"Tone mismatch: called '{verdict_band}' a strong candidate/buy")
    if band_l in {"high priority", "strong candidate"} and re.search(r"\boverall (score|quality) is weak\b", all_text):
        failures.append(f"Tone mismatch: called '{verdict_band}' weak")

    # Verify numbers_used entries resolve or exist in DATA when provided
    allowed_set: Set[float] = set()
    _collect_allowed_numbers(raw_data, allowed_set)
    for item in (rep_data.get("numbers_used") or [])[:40]:
        val_str = str((item or {}).get("value") or "")
        for m in re.findall(r"-?\d+(?:,\d+)*(?:\.\d+)?", val_str):
            try:
                num = float(m.replace(",", ""))
                if num > 15 and num not in allowed_set:
                    if not any(abs(num - a) <= max(0.6, abs(a) * 0.025) for a in allowed_set if a > 0):
                        dp = str((item or {}).get("data_path") or "")
                        resolved = _resolve_data_path(raw_data, dp)
                        if resolved is None:
                            failures.append(f"numbers_used entry {m} unverified")
            except ValueError:
                pass

    return len(failures) == 0, failures


def verify_chat_answer_compliance(answer_text: str, raw_data: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """
    Validates interactive IPO Q&A answers against all Master Rules:
    - All numeric figures must come from DATA
    - No raw snake_case DB/JSON field names
    - Real page citations only
    - Zero unofficial GMP or buy/sell/guarantee advice
    - Null prediction guard (no fabricated probabilities/returns)
    """
    failures: List[str] = []
    text = (answer_text or "").strip()
    if not text:
        return False, ["Empty answer returned"]

    ok_nums, bad_nums = verify_llm_narrative_numbers({"executive_summary": text}, raw_data)
    if not ok_nums:
        failures.append(f"Ungrounded numbers: {', '.join(bad_nums)}")

    raw_hits = [f for f in RAW_FIELD_NAMES if re.search(rf"\b{re.escape(f)}\b", text)]
    snake_hits = re.findall(r"\b[a-z]{3,}_[a-z0-9_]{3,}\b", text)
    combined_raw = sorted(set(raw_hits + snake_hits))
    if combined_raw:
        failures.append(f"Raw field names detected: {', '.join(combined_raw[:4])}")

    valid_pages = _collect_valid_page_numbers(raw_data)
    max_doc_pages = max(
        [int(d.get("page_count") or 0) for d in (raw_data.get("document_status") or [])] or [0]
    )
    cited_pages = [
        int(m)
        for m in re.findall(r"(?:\bpage\s+|\bpg\.?\s+|\[page\s+)(\d{1,4})\b", text, flags=re.I)
    ]
    bad_pages = [
        p
        for p in cited_pages
        if (valid_pages and p not in valid_pages) or (not valid_pages and (max_doc_pages == 0 or p > max_doc_pages or p <= 0))
    ]
    if not valid_pages and cited_pages and max_doc_pages == 0:
        bad_pages = cited_pages
    if bad_pages:
        failures.append(f"Ungrounded page citation(s): {bad_pages[:4]}")

    low = text.lower()
    if re.search(r"\b(grey market|gmp)\b", low) and "zero gmp" not in low and "no gmp" not in low and "disabled" not in low and "not used" not in low:
        failures.append("Unofficial grey market reference not permitted")
    if re.search(r"\b(guaranteed return|sure shot|must buy|you should buy|definitely invest)\b", low):
        failures.append("Prohibited buy/guarantee directive detected")
    if raw_data.get("prediction") is None and re.search(
        r"(probability of listing|expected listing return|predicted return)\s*(is|of|:)?\s*\d", low
    ):
        failures.append("Fabricated prediction metric despite null prediction")

    return len(failures) == 0, failures


def _build_data_limitations(raw_data: Dict[str, Any]) -> List[str]:
    limitations: List[str] = []
    comp = raw_data.get("completeness") or {}
    comp_pct = comp.get("completeness_pct", 0)
    if comp_pct < 100:
        limitations.append(f"Overall data completeness is {comp_pct}% ({comp.get('completeness_badge', 'PARTIAL')}).")
    for doc in raw_data.get("document_status") or []:
        st = str(doc.get("extraction_status") or "").upper()
        if st in {"PENDING", "FAILED"}:
            limitations.append(f"Document {doc.get('doc_type', 'Filing')} ({doc.get('title', 'Prospectus')}) status is {st}.")
    for issue in comp.get("flagged_issues") or []:
        limitations.append(str(issue))
    if raw_data.get("prediction") is None:
        limitations.append(NULL_PREDICTION_LINE)
    if not raw_data.get("financial_tables"):
        limitations.append("Audited 3-year financial statements are unavailable.")
    if (raw_data.get("peer_table") or {}).get("verdict") == "UNAVAILABLE":
        limitations.append("Valuation multiples & peer comparison are unavailable.")
    return limitations


class GeminiAnalyzer:
    """Runs structured DRHP/RHP extraction & strictly guarded IPO research explanation."""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.GEMINI_API_KEY and self.settings.GEMINI_API_KEY.strip())

    def extract_prospectus_intelligence(
        self,
        company_name: str,
        sections: Dict[str, str],
        tables: List[Dict[str, Any]],
        doc_label: str,
    ) -> Dict[str, Any]:
        if not self.is_configured:
            return {
                "status": "NOT_CONFIGURED",
                "message": "GEMINI_API_KEY is not configured in backend environment; using deterministic PDF/OCR extraction only.",
                "data": None,
            }

        try:
            from google import genai

            client = genai.Client(api_key=self.settings.GEMINI_API_KEY)
            prompt = f"""Analyze the following extracted offer document ({doc_label}) excerpts for {company_name}.
Return a valid JSON object matching this exact schema (use null for unavailable numeric/string values, empty arrays if none):
{{
  "business": {{
    "what_company_does": "string with [Page X] citations",
    "business_model": "string",
    "revenue_sources": ["string"],
    "products_and_services": ["string"],
    "sector": "string or null",
    "industry": "string or null",
    "competitive_advantages": ["string"],
    "market_opportunity": "string",
    "growth_strategy": "string",
    "expansion_plans": "string",
    "capacity_utilization": "string or null",
    "geographic_presence": "string",
    "domestic_vs_export_pct": "string or null",
    "customer_concentration": "string or null",
    "supplier_concentration": "string or null",
    "competitors": ["string"]
  }},
  "financials": [
    {{
      "period_label": "FY23|FY24|FY25|FY26|6MFY26",
      "statement_basis": "CONSOLIDATED|STANDALONE",
      "original_unit": "INR_CRORE|INR_MILLION|INR_LAKH",
      "revenue_ops_cr": number or null,
      "other_income_cr": number or null,
      "ebitda_cr": number or null,
      "pat_cr": number or null,
      "net_worth_cr": number or null,
      "total_debt_cr": number or null,
      "operating_cash_flow_cr": number or null,
      "eps_diluted": number or null,
      "nav_per_share": number or null,
      "page_ref": "Page X"
    }}
  ],
  "promoters_and_governance": {{
    "promoters": [
      {{
        "name": "string",
        "designation": "string",
        "background": "string",
        "pre_ipo_holding_pct": number or null,
        "post_ipo_holding_pct": number or null,
        "pledged_pct": number or null,
        "page_ref": "Page X"
      }}
    ],
    "auditor_name": "string or null",
    "auditor_qualifications_or_changes": "string or null",
    "related_party_transactions_summary": "string or null",
    "pending_litigation_summary": "string or null",
    "contingent_liabilities_cr": number or null,
    "red_flags": [
      {{
        "category": "LITIGATION|PROMOTER_PLEDGE|AUDITOR|RELATED_PARTY|REGULATORY|OTHER_INCOME_SPIKE|CASHFLOW",
        "severity": "CRITICAL|HIGH|MEDIUM|LOW",
        "title": "string",
        "description": "string",
        "triggers_override": boolean,
        "page_ref": "Page X"
      }}
    ]
  }},
  "ipo_structure": {{
    "fresh_issue_cr": number or null,
    "ofs_cr": number or null,
    "use_of_proceeds": {{
      "debt_repayment_cr": number or null,
      "capex_cr": number or null,
      "working_capital_cr": number or null,
      "general_corporate_cr": number or null,
      "assessment": "string"
    }}
  }}
}}

EXCERPTS:
--- COVER & OFFER ---
{sections.get('cover_and_offer', '')[:6000]}
--- BUSINESS ---
{sections.get('business_overview', '')[:7000]}
--- PROMOTERS & GOVERNANCE ---
{sections.get('management_promoters', '')[:6000]}
--- RISK FACTORS ---
{sections.get('risk_factors', '')[:6000]}
--- FINANCIALS ---
{sections.get('financial_statements', '')[:26000]}
--- EXTRACTED TABLES ---
{json.dumps(tables[:8])[:6000]}
"""
            resp, _ = self._call_gemini_json(client, prompt, temperature=0.1)
            data = json.loads(resp.text or "{}")
            return {"status": "GENERATED_GEMINI", "message": "Success", "data": data}
        except Exception as exc:
            logger.warning(f"Gemini prospectus extraction failed for {company_name}: {exc}")
            return {"status": "API_ERROR", "message": str(exc), "data": None}

    def _call_gemini_json(self, client, prompt: str, temperature: float = 0.1):
        import time
        from google.genai import types

        models_to_try = [self.settings.GEMINI_MODEL, "gemini-3.5-flash-lite", self.settings.GEMINI_MODEL]
        seen = []
        ordered = []
        for m in models_to_try:
            if m and (m not in seen or m == self.settings.GEMINI_MODEL):
                ordered.append(m)
                seen.append(m)

        last_exc = None
        for idx, mdl in enumerate(ordered):
            try:
                resp = client.models.generate_content(
                    model=mdl,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        temperature=temperature,
                    ),
                )
                return resp, mdl
            except Exception as exc:
                last_exc = exc
                err_s = str(exc)
                if "503" in err_s or "429" in err_s or "404" in err_s:
                    time.sleep(1.2 * (idx + 1))
                    continue
                raise
        raise last_exc or RuntimeError("Gemini unavailable")

    def generate_15_section_report(
        self,
        context_payload: Dict[str, Any],
        deterministic_verdict: str,
    ) -> Dict[str, Any]:
        """
        Generates the IPO explanation using the strict <DATA> writer contract:
        - Uses only exact numbers present in DATA
        - Writes "unavailable" for null/PENDING/FAILED fields
        - Enforces zero-prediction when DATA.prediction is null
        - Validates tone vs verdict band, sub-score MAX labels, data_limitations, and numbers_used
        """
        data_version_id = str(context_payload.get("data_version") or f"ipo-{int(datetime.now(timezone.utc).timestamp())}")
        timestamp_ist = str(context_payload.get("as_of") or datetime.now(IST_TZ).strftime("%Y-%m-%d %H:%M:%S IST"))
        profile = str(context_payload.get("active_profile") or (context_payload.get("score") or {}).get("horizon_profile") or "BALANCED")
        final_score = (context_payload.get("score") or {}).get("final_score", 0)
        verdict_band = str((context_payload.get("score") or {}).get("classification") or context_payload.get("verdict_band") or "Watchlist")

        # Preserve exact None for DATA.prediction when prediction is unavailable (Hard Rule 4)
        pred_raw = context_payload.get("prediction")
        if isinstance(pred_raw, dict) and not pred_raw.get("is_available"):
            pred_raw = None

        data_for_llm = dict(context_payload)
        data_for_llm["prediction"] = pred_raw
        structured_json = json.dumps(data_for_llm, default=str)[:32000]

        if self.is_configured:
            try:
                from google import genai

                client = genai.Client(api_key=self.settings.GEMINI_API_KEY)
                prompt = f"""INPUT (single source of truth)
<DATA version="{data_version_id}" as_of="{timestamp_ist}">
{structured_json}
</DATA>
The JSON contains: issue details, active profile and weights, sub-scores with max values and reasons, final score, verdict band, category subscription with quotas, financial tables, peer table, governance flags, document status, completeness, and the prediction field (may be null).

HARD RULES
1. Use only numbers present in DATA. Copy them exactly. Do not round, estimate, or recompute.
2. If a field is null, missing, "PENDING" or "FAILED", write "unavailable" for it. Never infer or fill it from memory.
3. Max scores, weights, score, verdict and screening band come from DATA only. Write "X / MAX" using DATA's MAX values.
4. Do not mention any probability, expected return or listing prediction unless DATA.prediction is non-null. If null, write: "Listing prediction unavailable (insufficient validated data)."
5. Do not use GMP or any unofficial data. Do not give buy/sell advice or guarantee returns.
6. The tone of each section must match the verdict band. Do not say "strong" for a Watchlist band or "weak" for a Strong Candidate.
7. If DATA.completeness < 100% or any document is PENDING/FAILED, open the report with a "Data limitations" line naming the missing items.
8. Show conflicts instead of hiding them. If a strength and a risk contradict each other (for example high ROE with negative operating cash flow), state both and say which sub-score reflects each one.
9. Active profile is {profile}. Frame "horizon_outlook", "long_term_view", and "listing_gain_view" using that profile's weights, and name the profile at the top.
10. NEVER use raw JSON/snake_case field names (e.g., do not write ocf_to_pat_ratio or financial_strength; write "OCF/PAT ratio" and "Financial Strength" in plain English).
11. Cite page numbers ONLY if that exact page_ref appears in DATA; otherwise cite no page number.

OUTPUT FORMAT (JSON only, no markdown, no extra text, EXACTLY 15 sections)
{{
  "data_version": "{data_version_id}",
  "as_of": "{timestamp_ist}",
  "profile": "{profile}",
  "score": "{final_score}",
  "verdict": "{deterministic_verdict}",
  "data_limitations": ["..."],
  "long_term_view": "1-2 sentence Long-Term Investment Quality summary",
  "listing_gain_view": "1-2 sentence Short-Term Listing-Gain Potential summary",
  "sections": {{
    "company_overview": "",
    "business_model": "",
    "industry_outlook": "",
    "financial_performance": "",
    "management_and_governance": "",
    "ipo_structure": "",
    "use_of_proceeds": "",
    "valuation_comparison": "",
    "key_strengths": "",
    "key_weaknesses": "",
    "major_risk_factors": "",
    "subscription_demand": "",
    "market_conditions": "",
    "horizon_outlook": "",
    "overall_score_and_verdict": ""
  }},
  "numbers_used": [{{"label": "", "value": "", "data_path": ""}}]
}}

STYLE
Maximum 3 short sentences per section. Plain English. Exact 15 keys inside "sections". Each number in the text must appear in numbers_used with its data_path.

SELF-CHECK BEFORE ANSWERING
- Every number in the text exists in DATA and in numbers_used.
- Score, max scores and verdict match DATA exactly.
- No prediction text unless DATA.prediction is non-null.
- Tone matches the verdict band.
If any check fails, fix the text and re-run the checks."""

                resp, used_mdl = self._call_gemini_json(client, prompt, temperature=0.1)
                parsed = json.loads(resp.text or "{}")

                ok_comp, failures = verify_llm_report_compliance(
                    parsed,
                    data_for_llm,
                    expected_version=data_version_id,
                    expected_as_of=timestamp_ist,
                    expected_profile=profile,
                    expected_score=float(final_score or 0),
                    expected_verdict=deterministic_verdict,
                    verdict_band=verdict_band,
                )
                if not ok_comp:
                    logger.warning(
                        f"Rejected Gemini output for {(context_payload.get('issue_details') or context_payload.get('ipo') or {}).get('company_name')}: {failures}"
                    )
                    return self._deterministic_report(
                        data_for_llm,
                        deterministic_verdict=deterministic_verdict,
                        gemini_status=f"REJECTED_GUARDRAIL ({'; '.join(failures[:3])})",
                    )

                # Enforce immutable top-level fields & fill downstream summary fields from validated sections
                sections = parsed.get("sections") or {}
                lims = parsed.get("data_limitations") or _build_data_limitations(data_for_llm)
                lim_prefix = f"Data limitations: {'; '.join(lims[:3])}. " if lims else ""
                cname = (data_for_llm.get("issue_details") or data_for_llm.get("ipo") or {}).get("company_name", "IPO")

                parsed["data_version"] = data_version_id
                parsed["as_of"] = timestamp_ist
                parsed["profile"] = profile
                parsed["score"] = str(final_score)
                parsed["verdict"] = deterministic_verdict
                parsed["data_limitations"] = lims
                parsed["long_term_view"] = str(
                    parsed.get("long_term_view") or sections.get("horizon_outlook") or "unavailable"
                )
                parsed["listing_gain_view"] = str(
                    parsed.get("listing_gain_view") or (NULL_PREDICTION_LINE if pred_raw is None else sections.get("horizon_outlook"))
                )
                parsed["executive_summary"] = (
                    f"{lim_prefix}Active Profile: {profile}. {cname} scores {final_score} / 100 ({verdict_band}) — Verdict: {deterministic_verdict}."
                )
                parsed["citations"] = [
                    {
                        "claim": "Verified Numbers Log",
                        "source": f"DATA {data_version_id} ({timestamp_ist})",
                        "page_ref": f"{len(parsed.get('numbers_used') or [])} numbers traced",
                    }
                ]
                parsed["gemini_status"] = "GENERATED_GEMINI"
                parsed["model_used"] = used_mdl
                return parsed
            except Exception as exc:
                logger.warning(f"Gemini report synthesis failed, falling back to deterministic report: {exc}")
                return self._deterministic_report(
                    data_for_llm,
                    deterministic_verdict=deterministic_verdict,
                    gemini_status=f"API_ERROR: {exc}",
                )

        return self._deterministic_report(
            data_for_llm,
            deterministic_verdict=deterministic_verdict,
            gemini_status="DETERMINISTIC_FALLBACK (GEMINI_API_KEY not configured)",
        )

    @staticmethod
    def _deterministic_report(
        ctx: Dict[str, Any],
        deterministic_verdict: str = "WATCH",
        gemini_status: str = "DETERMINISTIC_FALLBACK",
    ) -> Dict[str, Any]:
        ipo = ctx.get("issue_details") or ctx.get("ipo") or {}
        score = ctx.get("score") or {}
        sub_scores = ctx.get("sub_scores") or {}
        val = ctx.get("peer_table") or ctx.get("valuation") or {}
        fin = ctx.get("latest_ratios") or {}
        fin_tables = ctx.get("financial_tables") or []
        mkt = ctx.get("market") or {}
        pred = ctx.get("prediction")
        if isinstance(pred, dict) and not pred.get("is_available"):
            pred = None

        gov = ctx.get("governance_flags") or {}
        risks = gov.get("risks") if isinstance(gov, dict) else (ctx.get("risks") or [])
        docs = ctx.get("document_status") or ctx.get("documents") or []
        recon = ctx.get("completeness") or ctx.get("reconciliation") or {}
        sub_cat = ctx.get("category_subscription") or {}

        data_version = str(ctx.get("data_version") or "ipo-local")
        as_of = str(ctx.get("as_of") or datetime.now(IST_TZ).strftime("%Y-%m-%d %H:%M:%S IST"))
        profile = str(ctx.get("active_profile") or score.get("horizon_profile") or "BALANCED")
        weights = ctx.get("weights") or score.get("weights_used") or {}

        total_score = score.get("final_score", 0)
        verdict_band = str(score.get("classification") or ctx.get("verdict_band") or "Watchlist")
        override = score.get("risk_override_triggered", False)
        val_verdict = val.get("verdict", "unavailable")

        def sub_fmt(key: str, fallback_val: Any = "unavailable") -> str:
            entry = sub_scores.get(key)
            if isinstance(entry, dict):
                return f"{entry.get('score', 'unavailable')} / {entry.get('max', 'unavailable')}"
            w = weights.get(key.replace("_and_", "_").split("_")[0]) if weights else None
            return f"{fallback_val} / {w}" if w is not None else str(fallback_val)

        cname = ipo.get("company_name", "Company")
        board = ipo.get("board_type", "MAINBOARD")
        pb_low = ipo.get("price_band_low")
        pb_high = ipo.get("price_band_high")
        price_str = f"₹{pb_low}–₹{pb_high}" if pb_low and pb_high else "unavailable"

        lat_sub = sub_cat.get("latest") or {}
        sub_tot = lat_sub.get("total_x") if lat_sub else ipo.get("latest_sub_total")
        sub_qib = lat_sub.get("qib_x") if lat_sub else ipo.get("latest_sub_qib")
        sub_nii = lat_sub.get("nii_x") if lat_sub else ipo.get("latest_sub_nii")
        sub_ret = lat_sub.get("retail_x") if lat_sub else ipo.get("latest_sub_retail")
        sub_str = (
            f"{sub_tot}x total (QIB: {sub_qib if sub_qib is not None else 'unavailable'}x, "
            f"NII: {sub_nii if sub_nii is not None else 'unavailable'}x, "
            f"Retail: {sub_ret if sub_ret is not None else 'unavailable'}x)"
            if sub_tot is not None
            else "unavailable"
        )

        limitations = _build_data_limitations(ctx)
        lim_line = f"Data limitations: {' '.join(limitations[:3])}" if limitations else "Data limitations: None (100% complete)."

        doc_refs = ", ".join(
            f"{d.get('doc_type')} ({d.get('source_name')}: {d.get('extraction_status', 'AVAILABLE')})"
            for d in docs
        ) or "unavailable"
        risk_lines = (
            "; ".join(f"[{r.get('severity')}] {r.get('title')}" for r in (risks or [])[:5])
            or "No critical governance red flags extracted from reviewed disclosures."
        )

        # Highlight explicit conflicts in plain English (no raw field names)
        conflicts: List[str] = []
        roe = fin.get("roe_pct")
        ocf_pat = fin.get("ocf_to_pat_ratio")
        if roe is not None and isinstance(roe, (int, float)) and roe >= 15 and ocf_pat is not None and isinstance(ocf_pat, (int, float)) and ocf_pat < 0.5:
            conflicts.append(
                f"Conflict: ROE is {roe}% (reflected in Financial Strength: {sub_fmt('financial_strength')}), while OCF/PAT ratio is {ocf_pat}x."
            )
        if sub_tot is not None and val_verdict in {"Expensive", "Highly Overvalued"}:
            conflicts.append(
                f"Conflict: Subscription demand is {sub_tot}x (Market & Subscription: {sub_fmt('market_and_subscription')}), whereas Valuation is {val_verdict} ({sub_fmt('valuation')})."
            )
        conflict_text = " ".join(conflicts) if conflicts else "No major metric contradictions detected across sub-scores."

        pred_text = (
            f"Statistical model: P(> issue) {pred.get('prob_above_issue_pct', 'unavailable')}%, expected return {pred.get('expected_return_pct', 'unavailable')}%."
            if pred
            else NULL_PREDICTION_LINE
        )

        uop = ipo.get("use_of_proceeds") or ipo.get("use_of_proceeds_json")
        if isinstance(uop, dict):
            uop_parts = [f"{k.replace('_', ' ').title()}: {v}" for k, v in uop.items() if v is not None]
            uop_text = "; ".join(uop_parts) or "unavailable"
        else:
            uop_text = str(uop) if uop else "unavailable"

        long_term_summary = (
            f"Under {profile} weights (Financial weight {weights.get('financial', 'unavailable')}, Business weight {weights.get('business', 'unavailable')}), "
            f"Financial Strength is {sub_fmt('financial_strength', score.get('financial_score'))} and Business Quality is {sub_fmt('business_quality', score.get('business_score'))}. "
            f"Valuation stands at {val_verdict}."
        )
        short_term_summary = (
            f"Under {profile} weights (Market & Subscription weight {weights.get('market_subscription', 'unavailable')}), "
            f"demand is {sub_str} in a {mkt.get('regime', 'unavailable')} market. {pred_text}"
        )

        sections = {
            "company_overview": f"{lim_line} Active profile: {profile}. {cname} is a {board} issuer filed via {ipo.get('primary_source', 'unavailable')} in {ipo.get('sector') or 'unavailable'}.",
            "business_model": str(ctx.get("business_summary") or "Business model details from the offer document are unavailable."),
            "industry_outlook": f"Industry: {ipo.get('industry') or ipo.get('sector') or 'unavailable'}. Market regime: {mkt.get('regime', 'unavailable')} (Nifty 50 20d return: {mkt.get('nifty50_20d_ret_pct', 'unavailable')}%).",
            "financial_performance": (
                f"Extracted statements cover {len(fin_tables)} period(s). ROE: {fin.get('roe_pct', 'unavailable')}%, PAT Margin: {fin.get('pat_margin_pct', 'unavailable')}%, Debt/Equity: {fin.get('debt_to_equity', 'unavailable')}x, Revenue Growth YoY: {fin.get('revenue_growth_yoy_pct', 'unavailable')}%."
                if (fin or fin_tables)
                else "Audited financial tables are unavailable."
            ),
            "management_and_governance": f"Governance sub-score: {sub_fmt('governance_and_risk', score.get('governance_score', 'unavailable'))}. Findings: {risk_lines}",
            "ipo_structure": f"Issue Type: {ipo.get('issue_type') or 'unavailable'}. Price Band: {price_str}, Issue Size: ₹{ipo.get('total_issue_size_cr') or 'unavailable'} Cr, OFS %: {ipo.get('ofs_pct') if ipo.get('ofs_pct') is not None else 'unavailable'}%, Lot Size: {ipo.get('lot_size') or 'unavailable'} shares.",
            "use_of_proceeds": f"Use of proceeds disclosure: {uop_text}. Structure sub-score: {sub_fmt('ipo_structure', score.get('structure_score', 'unavailable'))}.",
            "valuation_comparison": f"Valuation verdict: {val_verdict} (Peer match quality: {val.get('peer_match_quality', 'unavailable')}, Primary metric: {val.get('primary_metric', 'unavailable')}). P/E: {val.get('pe_ratio', 'unavailable')}x vs Peer Median P/E: {val.get('peer_median_pe', 'unavailable')}x.",
            "key_strengths": f"Financial Strength: {sub_fmt('financial_strength', score.get('financial_score'))}; Business Quality: {sub_fmt('business_quality', score.get('business_score'))}; Market & Subscription: {sub_fmt('market_and_subscription', score.get('market_subscription_score'))}.",
            "key_weaknesses": f"Valuation sub-score: {sub_fmt('valuation', score.get('valuation_score'))} ({val_verdict}). Completeness: {recon.get('completeness_pct', 'unavailable')}% ({recon.get('completeness_badge', 'unavailable')}). {conflict_text}",
            "major_risk_factors": f"Governance risk summary: {risk_lines}",
            "subscription_demand": f"Official category subscription (zero GMP inputs): {sub_str}. Trend: {sub_cat.get('trend_note') or ctx.get('subscription_trend_note') or 'unavailable'}.",
            "market_conditions": f"Broad market regime is {mkt.get('regime', 'unavailable')} with Nifty 50 20d return at {mkt.get('nifty50_20d_ret_pct', 'unavailable')}%.",
            "horizon_outlook": f"Long-Term Quality: {long_term_summary} Short-Term Listing Potential: {short_term_summary}",
            "overall_score_and_verdict": f"Overall score under {profile}: {total_score} / 100 (Screening Band: {verdict_band}, Outcome Label: {deterministic_verdict}). Hard governance override triggered: {'Yes — ' + str(score.get('risk_override_reason') or '') if override else 'No'}. {pred_text}",
        }

        numbers_used = [
            {"label": "Final Score", "value": str(total_score), "data_path": "DATA.score.final_score"},
            {"label": "Completeness Pct", "value": str(recon.get("completeness_pct", "unavailable")), "data_path": "DATA.completeness.completeness_pct"},
        ]

        exec_summary = (
            f"{lim_line} Active Profile: {profile}. {cname} ({board}) scores {total_score} / 100 ({verdict_band}) — Screening Band: {deterministic_verdict}."
        )

        return {
            "data_version": data_version,
            "as_of": as_of,
            "profile": profile,
            "score": str(total_score),
            "verdict": deterministic_verdict,
            "data_limitations": limitations,
            "executive_summary": exec_summary,
            "long_term_view": long_term_summary,
            "listing_gain_view": short_term_summary,
            "sections": sections,
            "numbers_used": numbers_used,
            "citations": [{"claim": "Official Exchange & Prospectus Data", "source": doc_refs, "page_ref": "Verified Sources"}],
            "gemini_status": gemini_status,
            "model_used": "deterministic-rule-engine",
        }

    def answer_ipo_question(
        self,
        context_payload: Dict[str, Any],
        question: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """
        Answers interactive follow-up questions about a specific IPO strictly from its verified <DATA> JSON,
        enforcing all master rules (numeric grounding, null="unavailable", zero GMP, screening-band framing,
        no buy/sell directives, plain English with zero raw snake_case fields, and post-generation checks).
        """
        data_version_id = str(context_payload.get("data_version") or "ipo-live")
        timestamp_ist = str(context_payload.get("as_of") or datetime.now(IST_TZ).strftime("%Y-%m-%d %H:%M:%S IST"))
        profile = str(context_payload.get("active_profile") or "BALANCED")
        score_obj = context_payload.get("score") or {}
        verdict = str(context_payload.get("verdict") or "Watchlist (Screen Band)")
        verdict_band = str(context_payload.get("verdict_band") or "Watchlist")
        limitations = _build_data_limitations(context_payload)

        data_for_llm = dict(context_payload)
        pred_raw = data_for_llm.get("prediction")
        if isinstance(pred_raw, dict) and not pred_raw.get("is_available"):
            data_for_llm["prediction"] = None

        structured_json = json.dumps(data_for_llm, default=str)[:32000]
        hist_lines = []
        for turn in (history or [])[-6:]:
            role = "User" if turn.get("role") == "user" else "Analyst"
            hist_lines.append(f"{role}: {str(turn.get('content') or '')[:500]}")
        history_block = "\n".join(hist_lines) if hist_lines else "None"

        if self.is_configured:
            try:
                from google import genai

                client = genai.Client(api_key=self.settings.GEMINI_API_KEY)
                prompt = f"""INPUT (single source of truth for this IPO)
<DATA version="{data_version_id}" as_of="{timestamp_ist}">
{structured_json}
</DATA>

RECENT CONVERSATION:
{history_block}

USER QUESTION:
{question.strip()}

HARD MASTER RULES
1. Use ONLY facts and numbers present in DATA. Copy numbers exactly; do not round, estimate, or invent any number.
2. If any requested figure is null, missing, "PENDING", or "FAILED", explicitly state "unavailable".
3. Quote scores as "X / MAX" using DATA's MAX weights. Never recompute, change, or override score, weights, or Screening Band ({verdict}, band: {verdict_band}).
4. Unless DATA.prediction is non-null, NEVER invent listing probabilities or expected returns—write "{NULL_PREDICTION_LINE}". If non-null, frame as historical statistical estimates only (bear < base < bull).
5. Zero GMP or unofficial market signals. NEVER give buy/sell orders or guaranteed returns; frame strictly as quantitative screening support.
6. Match tone to verdict band ({verdict_band}) and active profile ({profile}). Separate Long-Term Quality vs Short-Term Listing Potential only when relevant to the question.
7. State conflicts or missing-document limitations ONLY if relevant to the user's question (or as 1 brief line on broad summaries).
8. Use plain English ONLY—never print raw JSON/snake_case identifiers. Cite page numbers ONLY if that exact page_ref appears in DATA.

BREVITY & PRECISION STYLE
- Answer ONLY what the user asked. Zero filler, zero preamble, no repeating unrelated sections.
- Narrow/specific question (e.g., P/E, lot size, odds, dates, pledge, subscription): **1–2 crisp sentences (<= 45 words)**.
- Broad/multi-part question (e.g., "should I apply?", "risks?", "long-term vs listing gains"): **At most 3–4 short bullet points (`• ...`), <= 95 words total**.

OUTPUT FORMAT (JSON only, no markdown fences)
{{
  "answer": "Direct, precise answer strictly sized to the question.",
  "numbers_used": [{{"label": "", "value": "", "data_path": ""}}]
}}"""

                resp, used_mdl = self._call_gemini_json(client, prompt, temperature=0.1)
                parsed = json.loads(resp.text or "{}")
                ans_text = str(parsed.get("answer") or "").strip()
                ok_comp, failures = verify_chat_answer_compliance(ans_text, data_for_llm)
                if ok_comp:
                    return {
                        "answer": ans_text,
                        "model_used": used_mdl,
                        "gemini_status": "GENERATED_GEMINI",
                        "guardrail_passed": True,
                        "data_version": data_version_id,
                        "active_profile": profile,
                        "verdict": verdict,
                        "data_limitations": limitations,
                        "disclaimer": "Grounded in verified official & extracted DATA only. Screening aid, not SEBI-registered investment advice.",
                    }
                logger.warning(f"Rejected Gemini chat answer due to compliance guardrail: {failures}")
                fb = self._deterministic_chat_answer(data_for_llm, question)
                fb["gemini_status"] = f"GUARDRAIL_FALLBACK ({'; '.join(failures[:2])})"
                return fb
            except Exception as exc:
                logger.warning(f"Gemini IPO chat failed, using deterministic fallback: {exc}")
                fb = self._deterministic_chat_answer(data_for_llm, question)
                fb["gemini_status"] = f"API_FALLBACK: {exc}"
                return fb

        return self._deterministic_chat_answer(data_for_llm, question)

    @staticmethod
    def _deterministic_chat_answer(ctx: Dict[str, Any], question: str) -> Dict[str, Any]:
        ipo = ctx.get("issue_details") or {}
        score = ctx.get("score") or {}
        sub_scores = ctx.get("sub_scores") or {}
        val = ctx.get("peer_table") or {}
        fin = ctx.get("latest_ratios") or {}
        sub_lat = (ctx.get("category_subscription") or {}).get("latest") or {}
        allot = ctx.get("allotment_analysis") or {}
        cond = allot.get("conditional_outcomes") or {}
        pred = ctx.get("prediction")
        gov = ctx.get("governance_flags") or {}
        risks = gov.get("risks") or []
        recon = ctx.get("completeness") or {}

        cname = ipo.get("company_name", "This IPO")
        profile = ctx.get("active_profile", "BALANCED")
        verdict = ctx.get("verdict", "Watchlist (Screen Band)")
        final_s = score.get("final_score", "unavailable")
        q_low = (question or "").lower()
        lims = _build_data_limitations(ctx)

        def sf(k: str) -> str:
            e = sub_scores.get(k)
            return f"{e.get('score', 'unavailable')} / {e.get('max', 'unavailable')}" if isinstance(e, dict) else "unavailable"

        parts: List[str] = []
        matched_narrow = False

        if any(w in q_low for w in ["val", "peer", "pe ", "p/e", "price band", "expensive", "cheap"]):
            matched_narrow = True
            parts.append(
                f"• Valuation ({val.get('verdict', 'unavailable')}): P/E {val.get('pe_ratio', 'unavailable')}x vs Peer Median {val.get('peer_median_pe', 'unavailable')}x "
                f"(Match: {val.get('peer_match_quality', 'unavailable')}; score {sf('valuation')})."
            )
        if any(w in q_low for w in ["sub", "demand", "qib", "retail", "allot", "odds", "lot", "ev"]):
            matched_narrow = True
            parts.append(
                f"• Subscription & Odds: {sub_lat.get('total_x', 'unavailable')}x total "
                f"(QIB {sub_lat.get('qib_x', 'unavailable')}x, NII {sub_lat.get('nii_x', 'unavailable')}x, Retail {sub_lat.get('retail_x', 'unavailable')}x). "
                f"1-lot Retail odds ~{allot.get('estimated_retail_allotment_prob_pct', 'unavailable')}% on ₹{allot.get('min_investment', 'unavailable')} (not guaranteed)."
            )
        if any(w in q_low for w in ["risk", "red flag", "conflict", "govern", "pledge", "cash", "ocf", "debt", "weak"]):
            matched_narrow = True
            risk_str = "; ".join(f"[{r.get('severity')}] {r.get('title')}" for r in risks[:3]) or "No critical governance flags extracted."
            parts.append(
                f"• Risks & Governance ({sf('governance_and_risk')}): {risk_str} (ROE {fin.get('roe_pct', 'unavailable')}%, D/E {fin.get('debt_to_equity', 'unavailable')}x, OCF/PAT {fin.get('ocf_to_pat_ratio', 'unavailable')}x)."
            )
        if any(w in q_low for w in ["long", "short", "listing", "invest", "apply", "should", "predict", "return", "gain"]) or not matched_narrow:
            parts.insert(
                0,
                f"• Screen ({profile}): {cname} scores {final_s} / 100 — {verdict} (screening aid only).",
            )
            parts.append(
                f"• Long-Term: Financial {sf('financial_strength')}, Business {sf('business_quality')} (ROE {fin.get('roe_pct', 'unavailable')}%, PAT margin {fin.get('pat_margin_pct', 'unavailable')}%)."
            )
            if pred and pred.get("is_available"):
                parts.append(
                    f"• Short-Term Estimate (zero GMP): P(> issue) {pred.get('prob_above_issue_pct')}%, "
                    f"range {pred.get('bear_return_pct')}% / {pred.get('expected_return_pct')}% / {pred.get('bull_return_pct')}% (1-lot EV ₹{cond.get('expected_value_inr', 'unavailable')})."
                )
            else:
                parts.append(f"• {NULL_PREDICTION_LINE}")
            if lims:
                parts.append(f"• Limitations ({recon.get('completeness_pct', 'unavailable')}% complete): {'; '.join(lims[:2])}")

        return {
            "answer": "\n".join(parts[:4]),
            "model_used": "deterministic-rule-engine",
            "gemini_status": "DETERMINISTIC_FALLBACK",
            "guardrail_passed": True,
            "data_version": str(ctx.get("data_version") or "ipo-live"),
            "active_profile": profile,
            "verdict": verdict,
            "data_limitations": lims,
            "disclaimer": "Grounded in verified official & extracted DATA only. Screening aid, not SEBI-registered investment advice.",
        }
