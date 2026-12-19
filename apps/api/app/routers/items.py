import json
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.ai.graph import get_discrepancy_graph, resume_discrepancy_graph
from app.ai.rag.ingest import ChunkPayload
from app.core.auth import UserRole, require_roles
from app.core.rate_limit import enforce_ai_rate_limit
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import (
    AgentRun,
    BookInvoice,
    Decision,
    Discrepancy,
    Gstr2bInvoice,
    KbChunk,
    Match,
    Vendor,
)
from app.db.session import get_db

router = APIRouter(tags=["items"])


class DecisionRequest(BaseModel):
    action: str  # approve | edit | reject
    final_text: Optional[str] = None
    root_cause_override: Optional[str] = None


class BulkDecisionRequest(BaseModel):
    item_ids: list[int]
    action: str = "approve"
    notes: Optional[str] = "Bulk approved safe tolerance match"


class ConfirmMatchRequest(BaseModel):
    confirmed: bool


def _serialize_invoice(inv: BookInvoice | Gstr2bInvoice | None) -> Optional[dict[str, Any]]:
    if inv is None:
        return None
    return {
        "id": inv.id,
        "supplier_gstin": inv.supplier_gstin,
        "supplier_name": inv.supplier_name,
        "inv_no_raw": inv.inv_no_raw,
        "inv_no_norm": inv.inv_no_norm,
        "inv_date": inv.inv_date.isoformat(),
        "taxable": str(inv.taxable),
        "igst": str(inv.igst),
        "cgst": str(inv.cgst),
        "sgst": str(inv.sgst),
        "cess": str(inv.cess),
        "total": str(inv.total),
        "gstin_valid": inv.gstin_valid,
    }


@router.get("/items/{item_id}")
async def get_item_detail(
    item_id: int,
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    d_res = await db.execute(
        select(Discrepancy).where(
            Discrepancy.id == item_id, Discrepancy.tenant_id == ctx.tenant_id
        )
    )
    disc = d_res.scalar_one_or_none()
    if disc is None:
        raise HTTPException(status_code=404, detail="Discrepancy item not found")

    book = None
    if disc.book_id:
        b_res = await db.execute(
            select(BookInvoice).where(
                BookInvoice.id == disc.book_id, BookInvoice.tenant_id == ctx.tenant_id
            )
        )
        book = b_res.scalar_one_or_none()

    g2b = None
    if disc.gstr2b_id:
        g_res = await db.execute(
            select(Gstr2bInvoice).where(
                Gstr2bInvoice.id == disc.gstr2b_id, Gstr2bInvoice.tenant_id == ctx.tenant_id
            )
        )
        g2b = g_res.scalar_one_or_none()

    run_res = await db.execute(
        select(AgentRun)
        .where(AgentRun.discrepancy_id == disc.id, AgentRun.tenant_id == ctx.tenant_id)
        .order_by(AgentRun.id.desc())
        .limit(1)
    )
    latest_run = run_res.scalar_one_or_none()

    dec_res = await db.execute(
        select(Decision)
        .where(Decision.discrepancy_id == disc.id, Decision.tenant_id == ctx.tenant_id)
        .order_by(Decision.timestamp.asc())
    )
    decisions = dec_res.scalars().all()

    return {
        "id": disc.id,
        "reconciliation_id": disc.reconciliation_id,
        "period": disc.period,
        "type": disc.type,
        "state": disc.state,
        "confidence": disc.confidence,
        "amount_at_risk": str(disc.amount_at_risk),
        "match_id": disc.match_id,
        "details": disc.details,
        "book_invoice": _serialize_invoice(book),
        "gstr2b_invoice": _serialize_invoice(g2b),
        "latest_agent_run": {
            "id": latest_run.id,
            "diagnosis": latest_run.diagnosis,
            "tool_calls": latest_run.tool_calls,
            "email_draft": latest_run.email_draft,
            "tokens": latest_run.tokens,
            "latency_ms": latest_run.latency_ms,
            "model": latest_run.model,
            "created_at": latest_run.created_at.isoformat(),
        }
        if latest_run
        else None,
        "decisions": [
            {
                "id": dec.id,
                "action": dec.action,
                "final_text": dec.final_text,
                "root_cause_override": dec.root_cause_override,
                "timestamp": dec.timestamp.isoformat(),
            }
            for dec in decisions
        ],
    }


@router.post("/items/{item_id}/analyze")
async def analyze_item_sse(
    item_id: int,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    __=Depends(enforce_ai_rate_limit),
    db: AsyncSession = Depends(get_db),
):
    d_res = await db.execute(
        select(Discrepancy).where(
            Discrepancy.id == item_id, Discrepancy.tenant_id == ctx.tenant_id
        )
    )
    disc = d_res.scalar_one_or_none()
    if disc is None:
        raise HTTPException(status_code=404, detail="Discrepancy item not found")

    book = (
        await db.execute(
            select(BookInvoice).where(
                BookInvoice.id == disc.book_id, BookInvoice.tenant_id == ctx.tenant_id
            )
        )
    ).scalar_one_or_none() if disc.book_id else None

    g2b = (
        await db.execute(
            select(Gstr2bInvoice).where(
                Gstr2bInvoice.id == disc.gstr2b_id, Gstr2bInvoice.tenant_id == ctx.tenant_id
            )
        )
    ).scalar_one_or_none() if disc.gstr2b_id else None

    gstin = (book.supplier_gstin if book else None) or (g2b.supplier_gstin if g2b else None)
    vendor = (
        await db.execute(
            select(Vendor).where(Vendor.tenant_id == ctx.tenant_id, Vendor.gstin == gstin)
        )
    ).scalar_one_or_none() if gstin else None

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

    thread_id = f"tenant-{ctx.tenant_id}-disc-{disc.id}"
    disc.thread_id = thread_id
    await db.commit()

    evidence = {
        "discrepancy_type": disc.type,
        "period": disc.period,
        "book_invoice": _serialize_invoice(book),
        "gstr2b_invoice": _serialize_invoice(g2b),
        "vendor": {
            "gstin": vendor.gstin,
            "name": vendor.name,
            "email": vendor.email,
            "filing_history": vendor.filing_history,
        }
        if vendor
        else None,
        "kb_chunks": kb_chunks,
    }

    async def event_stream():
        t0 = time.perf_counter()
        yield {"event": "status", "data": json.dumps({"step": "investigate", "message": "Investigator analyzing records..."})}

        graph = get_discrepancy_graph()
        config = {"configurable": {"thread_id": thread_id}}
        state_out = graph.invoke(
            {
                "discrepancy_id": disc.id,
                "tenant_id": ctx.tenant_id,
                "evidence": evidence,
                "tool_calls": [],
                "step_count": 0,
                "max_steps": 6,
                "tokens": 0,
            },
            config=config,
        )

        # Retrieve full snapshot (paused at human_review interrupt)
        snapshot = graph.get_state(config)
        vals = snapshot.values if snapshot else state_out
        diagnosis = vals.get("diagnosis")
        diag_dict = diagnosis.model_dump() if hasattr(diagnosis, "model_dump") else (diagnosis or {})
        tool_calls = vals.get("tool_calls", [])
        email_draft = vals.get("email_draft", "")
        cited_passages = vals.get("cited_passages", [])
        latency_ms = int((time.perf_counter() - t0) * 1000)

        for tc in tool_calls:
            yield {"event": "tool_call", "data": json.dumps(tc)}

        yield {"event": "diagnosis", "data": json.dumps(diag_dict)}
        yield {"event": "citations", "data": json.dumps(cited_passages)}
        yield {"event": "email_draft", "data": json.dumps({"email_draft": email_draft})}

        # Persist AgentRun audit record
        run = AgentRun(
            tenant_id=ctx.tenant_id,
            discrepancy_id=disc.id,
            diagnosis=diag_dict,
            tool_calls=tool_calls,
            email_draft=email_draft,
            tokens=int(vals.get("tokens", 0)),
            latency_ms=latency_ms,
            model=str(vals.get("model", "deterministic-investigator")),
        )
        db.add(run)
        await db.commit()

        yield {
            "event": "done",
            "data": json.dumps(
                {
                    "status": "paused_for_human_review",
                    "thread_id": thread_id,
                    "latency_ms": latency_ms,
                }
            ),
        }

    return EventSourceResponse(event_stream())


@router.post("/items/{item_id}/decision")
async def decide_item(
    item_id: int,
    payload: DecisionRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    if payload.action not in {"approve", "edit", "reject"}:
        raise HTTPException(status_code=400, detail="action must be approve, edit, or reject")

    d_res = await db.execute(
        select(Discrepancy).where(
            Discrepancy.id == item_id, Discrepancy.tenant_id == ctx.tenant_id
        )
    )
    disc = d_res.scalar_one_or_none()
    if disc is None:
        raise HTTPException(status_code=404, detail="Discrepancy item not found")

    if disc.thread_id:
        try:
            resume_discrepancy_graph(
                disc.thread_id,
                {
                    "action": payload.action,
                    "final_text": payload.final_text,
                    "user_id": ctx.user_id,
                },
            )
        except Exception:
            # Graph may not be paused in current process memory if server restarted
            pass

    if payload.action == "reject":
        disc.state = "open"
    elif disc.type in {"missing_in_2b", "tax_split_mismatch", "probable_gstin_typo"} and payload.final_text:
        disc.state = "awaiting_vendor"
    else:
        disc.state = "resolved"

    decision = Decision(
        tenant_id=ctx.tenant_id,
        discrepancy_id=disc.id,
        user_id=ctx.user_id,
        action=payload.action,
        final_text=payload.final_text,
        root_cause_override=payload.root_cause_override,
    )
    db.add(decision)
    await db.commit()

    return {"id": disc.id, "state": disc.state, "action": payload.action}


@router.post("/items/bulk-decision")
async def bulk_decision(
    payload: BulkDecisionRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Discrepancy).where(
            Discrepancy.tenant_id == ctx.tenant_id,
            Discrepancy.id.in_(payload.item_ids),
        )
    )
    items = res.scalars().all()
    updated = 0
    for disc in items:
        disc.state = "resolved" if payload.action == "approve" else disc.state
        db.add(
            Decision(
                tenant_id=ctx.tenant_id,
                discrepancy_id=disc.id,
                user_id=ctx.user_id,
                action=payload.action,
                final_text=payload.notes,
            )
        )
        updated += 1

    await db.commit()
    return {"updated": updated}


@router.post("/matches/{match_id}/confirm")
async def confirm_match(
    match_id: int,
    payload: ConfirmMatchRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    m_res = await db.execute(
        select(Match).where(Match.id == match_id, Match.tenant_id == ctx.tenant_id)
    )
    match = m_res.scalar_one_or_none()
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")

    d_res = await db.execute(
        select(Discrepancy).where(
            Discrepancy.match_id == match.id, Discrepancy.tenant_id == ctx.tenant_id
        )
    )
    disc = d_res.scalar_one_or_none()

    if payload.confirmed:
        match.status = "matched"
        match.confidence = 1.0
        if disc:
            disc.state = "resolved"
    else:
        match.status = "rejected"
        if disc:
            disc.type = "missing_in_2b" if disc.book_id else "missing_in_books"
            disc.state = "open"

    await db.commit()
    return {"match_id": match.id, "status": match.status, "confirmed": payload.confirmed}
