from __future__ import annotations

import csv
import io
from typing import Optional
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.routes.ipos import _serialize_ipo_summary
from app.core.database import get_db
from app.models import IPO

router = APIRouter(prefix="/screener", tags=["Screener"])


@router.get("")
def screen_ipos(
    board_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    sector: Optional[str] = Query(default=None),
    min_size_cr: Optional[float] = Query(default=None),
    max_size_cr: Optional[float] = Query(default=None),
    min_price: Optional[float] = Query(default=None),
    max_price: Optional[float] = Query(default=None),
    min_ofs_pct: Optional[float] = Query(default=None),
    max_ofs_pct: Optional[float] = Query(default=None),
    min_roe: Optional[float] = Query(default=None),
    min_pat_margin: Optional[float] = Query(default=None),
    max_de: Optional[float] = Query(default=None),
    min_rev_growth: Optional[float] = Query(default=None),
    max_pe: Optional[float] = Query(default=None),
    min_score: Optional[float] = Query(default=None),
    verdict: Optional[str] = Query(default=None),
    risk_level: Optional[str] = Query(default=None),
    min_sub_x: Optional[float] = Query(default=None),
    sort_by: str = Query(default="score"),
    sort_dir: str = Query(default="desc"),
    export: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    q = db.query(IPO)
    if board_type:
        q = q.filter(IPO.board_type == board_type.upper())
    if status:
        q = q.filter(IPO.status == status.upper())

    items = [_serialize_ipo_summary(db, ipo) for ipo in q.all()]

    def keep(x: dict) -> bool:
        if sector and (not x.get("sector") or sector.lower() not in x["sector"].lower()):
            return False
        if min_size_cr is not None and (x.get("total_issue_size_cr") or 0) < min_size_cr:
            return False
        if max_size_cr is not None and (x.get("total_issue_size_cr") or 1e9) > max_size_cr:
            return False
        if min_price is not None and (x.get("price_band_high") or 0) < min_price:
            return False
        if max_price is not None and (x.get("price_band_high") or 1e9) > max_price:
            return False
        if min_ofs_pct is not None and (x.get("ofs_pct") or 0) < min_ofs_pct:
            return False
        if max_ofs_pct is not None and (x.get("ofs_pct") or 100) > max_ofs_pct:
            return False
        if min_roe is not None and (x.get("roe_pct") or -999) < min_roe:
            return False
        if min_pat_margin is not None and (x.get("pat_margin_pct") or -999) < min_pat_margin:
            return False
        if max_de is not None and (x.get("debt_to_equity") or 999) > max_de:
            return False
        if min_rev_growth is not None and (x.get("revenue_growth_yoy_pct") or -999) < min_rev_growth:
            return False
        if max_pe is not None and (x.get("pe_ratio") or 9999) > max_pe:
            return False
        if min_score is not None and (x.get("score") or 0) < min_score:
            return False
        if verdict and x.get("ai_verdict") != verdict.upper():
            return False
        if risk_level:
            rl = risk_level.upper()
            if rl == "LOW" and (x.get("risk_override_triggered") or (x.get("risk_count") or 0) > 0):
                return False
            if rl == "HIGH" and not x.get("risk_override_triggered") and (x.get("risk_count") or 0) == 0:
                return False
            if rl == "OVERRIDE" and not x.get("risk_override_triggered"):
                return False
        if min_sub_x is not None and (x.get("latest_sub_total") or 0) < min_sub_x:
            return False
        return True

    filtered = [i for i in items if keep(i)]
    reverse = sort_dir.lower() != "asc"
    sort_key_map = {
        "score": lambda x: x.get("score") if x.get("score") is not None else -1,
        "valuation": lambda x: x.get("valuation_score") if x.get("valuation_score") is not None else -1,
        "financial_strength": lambda x: x.get("financial_score") if x.get("financial_score") is not None else -1,
        "subscription": lambda x: x.get("latest_sub_total") if x.get("latest_sub_total") is not None else -1,
        "issue_size": lambda x: x.get("total_issue_size_cr") if x.get("total_issue_size_cr") is not None else -1,
        "listing_gain": lambda x: x.get("listing_close_gain_pct") if x.get("listing_close_gain_pct") is not None else -999,
    }
    filtered.sort(key=sort_key_map.get(sort_by, sort_key_map["score"]), reverse=reverse)

    if export == "csv":
        buf = io.StringIO()
        fields = [
            "id", "company_name", "symbol_nse", "board_type", "status", "sector",
            "open_date", "close_date", "price_band_low", "price_band_high",
            "total_issue_size_cr", "ofs_pct", "latest_sub_total", "pe_ratio",
            "roe_pct", "pat_margin_pct", "debt_to_equity", "score", "classification", "ai_verdict",
        ]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        for row in filtered:
            writer.writerow({k: row.get(k) for k in fields})
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=ipo_screener_export.csv"},
        )

    return {"items": filtered, "total": len(filtered)}
