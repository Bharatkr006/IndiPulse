from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import AIResearchReport, IPO, IPOScore

router = APIRouter(prefix="/reports", tags=["AI Research Reports"])


@router.get("")
def list_reports(db: Session = Depends(get_db)):
    rows = (
        db.query(AIResearchReport, IPO)
        .join(IPO, AIResearchReport.ipo_id == IPO.id)
        .order_by(AIResearchReport.updated_at.desc())
        .all()
    )
    items = []
    for rep, ipo in rows:
        score = db.query(IPOScore).filter(IPOScore.ipo_id == ipo.id).order_by(IPOScore.id.desc()).first()
        items.append(
            {
                "id": rep.id,
                "ipo_id": ipo.id,
                "company_name": ipo.company_name,
                "symbol_nse": ipo.symbol_nse,
                "board_type": ipo.board_type,
                "status": ipo.status,
                "verdict": rep.verdict,
                "score": score.final_score if score else None,
                "classification": score.classification if score else None,
                "model_used": rep.model_used,
                "gemini_status": rep.gemini_status,
                "executive_summary": rep.executive_summary,
                "long_term_view": rep.long_term_view,
                "listing_gain_view": rep.listing_gain_view,
                "sections": rep.sections_json,
                "citations": rep.citations_json,
                "updated_at": rep.updated_at,
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/{ipo_id}/markdown")
def export_report_markdown(ipo_id: int, db: Session = Depends(get_db)):
    rep = db.query(AIResearchReport).filter(AIResearchReport.ipo_id == ipo_id).order_by(AIResearchReport.id.desc()).first()
    if not rep:
        raise HTTPException(status_code=404, detail="Research report not found")
    return PlainTextResponse(
        content=rep.markdown_body,
        headers={"Content-Disposition": f"attachment; filename=ipo_report_{ipo_id}.md"},
    )
