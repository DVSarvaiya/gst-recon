from decimal import Decimal
import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.ai.chat_graph import run_chat_query
from app.ai.rag.ingest import ChunkPayload
from app.core.rate_limit import enforce_ai_rate_limit
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import BookInvoice, Discrepancy, KbChunk, Reconciliation, Vendor
from app.db.session import get_db

router = APIRouter(prefix="/assistant", tags=["assistant"])


class ChatRequest(BaseModel):
    question: str
    period: Optional[str] = "2026-10"
    mode: Literal["client_sop", "gst_rules"] = "client_sop"


@router.post("/chat")
async def chat_sse(
    payload: ChatRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    __=Depends(enforce_ai_rate_limit),
    db: AsyncSession = Depends(get_db),
):
    recon = (
        await db.execute(
            select(Reconciliation)
            .where(Reconciliation.tenant_id == ctx.tenant_id)
            .order_by(Reconciliation.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    vendors = (
        await db.execute(select(Vendor).where(Vendor.tenant_id == ctx.tenant_id))
    ).scalars().all()

    disc_rows = (
        await db.execute(
            select(Discrepancy, BookInvoice)
            .outerjoin(BookInvoice, Discrepancy.book_id == BookInvoice.id)
            .where(Discrepancy.tenant_id == ctx.tenant_id)
        )
    ).all()

    risk_by_gstin: dict[str, dict] = {}
    referenced_ids = []
    for d, b in disc_rows:
        if d.state != "resolved":
            referenced_ids.append(d.id)
        if b:
            e = risk_by_gstin.setdefault(b.supplier_gstin, {"count": 0, "risk": Decimal("0.00")})
            if d.state != "resolved":
                e["count"] += 1
                e["risk"] += d.amount_at_risk

    vendor_dicts = [
        {
            "gstin": v.gstin,
            "name": v.name,
            "filing_history": v.filing_history,
            "open_discrepancies": risk_by_gstin.get(v.gstin, {}).get("count", 0),
            "amount_at_risk": str(risk_by_gstin.get(v.gstin, {}).get("risk", Decimal("0.00"))),
        }
        for v in vendors
    ]

    chunk_rows = (
        await db.execute(
            select(KbChunk).where(
                (KbChunk.tenant_id.is_(None)) | (KbChunk.tenant_id == ctx.tenant_id)
            )
        )
    ).scalars().all()
    kb_chunks = [
        ChunkPayload(
            source=c.source,
            section=c.section,
            text=c.text,
            url=c.url,
            tenant_id=c.tenant_id,
        )
        for c in chunk_rows
    ]

    context_data = {
        "summary": recon.summary_json if recon else {},
        "vendors": vendor_dicts,
        "kb_chunks": kb_chunks,
        "referenced_ids": referenced_ids[:10],
    }

    async def event_stream():
        result = run_chat_query(
            tenant_id=ctx.tenant_id,
            period=payload.period or "2026-10",
            question=payload.question,
            mode=payload.mode,
            context_data=context_data,
        )
        for tc in result.get("tool_calls", []):
            yield {"event": "tool_call", "data": json.dumps(tc)}
        yield {
            "event": "answer",
            "data": json.dumps(
                {
                    "answer": result.get("answer", ""),
                    "citations": result.get("citations", []),
                    "suggested_questions": result.get("suggested_questions", []),
                    "referenced_discrepancy_ids": result.get("referenced_discrepancy_ids", []),
                }
            ),
        }
        yield {"event": "done", "data": json.dumps({"status": "ok"})}

    return EventSourceResponse(event_stream())
