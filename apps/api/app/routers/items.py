import json
import logging
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.ai.graph import get_discrepancy_graph, resume_discrepancy_graph
from app.core.auth import UserRole, require_roles
from app.core.rate_limit import enforce_ai_rate_limit
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import (
    AgentRun,
    BookInvoice,
    Decision,
    Discrepancy,
    Gstr2bInvoice,
    Match,
    Vendor,
)
from app.db.session import get_db

router = APIRouter(tags=["items"])
logger = logging.getLogger(__name__)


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


class ImsActionRequest(BaseModel):
    ims_action: str  # accepted | rejected | pending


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
        "ims_action": inv.ims_action,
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
        "carried_from_id": disc.carried_from_id,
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
            "used_fallback": latest_run.used_fallback,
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

    similar_invoices: list[dict[str, Any]] = []
    if gstin:
        sim_stmt = select(BookInvoice).where(
            BookInvoice.tenant_id == ctx.tenant_id,
            BookInvoice.supplier_gstin == gstin,
        )
        if book is not None:
            sim_stmt = sim_stmt.where(BookInvoice.id != book.id)
        candidates = (await db.execute(sim_stmt.order_by(BookInvoice.id.desc()).limit(25))).scalars().all()
        target_total = book.total if book else (g2b.total if g2b else None)
        if target_total is not None:
            candidates.sort(key=lambda r: abs(r.total - target_total))
        for cand in candidates[:5]:
            if target_total is None or target_total == 0 or abs(cand.total - target_total) <= (target_total * 25 / 100):
                similar_invoices.append(
                    {
                        "id": cand.id,
                        "supplier_gstin": cand.supplier_gstin,
                        "inv_no_raw": cand.inv_no_raw,
                        "inv_no_norm": cand.inv_no_norm,
                        "inv_date": cand.inv_date.isoformat(),
                        "total": str(cand.total),
                    }
                )

    if disc.type in {"missing_in_2b", "duplicate"}:
        coarse_category = "missing_in_2b"
    elif disc.type == "missing_in_books":
        coarse_category = "missing_in_books"
    else:
        coarse_category = "mismatched"

    thread_id = f"item-{disc.id}"
    disc.thread_id = thread_id
    await db.commit()

    evidence = {
        "coarse_category": coarse_category,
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
        "similar_invoices": similar_invoices,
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
        used_fallback = bool(vals.get("used_fallback", False))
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
            used_fallback=used_fallback,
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
                    "used_fallback": used_fallback,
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
        graph = get_discrepancy_graph()
        config = {"configurable": {"thread_id": disc.thread_id}}
        snapshot = graph.get_state(config)
        if not snapshot or not snapshot.next:
            raise HTTPException(
                status_code=409,
                detail="No pending human-review interrupt found for this discrepancy. Run AI analysis first.",
            )
        try:
            resume_discrepancy_graph(
                disc.thread_id,
                {
                    "action": payload.action,
                    "final_text": payload.final_text,
                    "user_id": ctx.user_id,
                },
            )
        except Exception as exc:
            logger.exception(
                "Failed resuming discrepancy graph for item_id=%s thread_id=%s",
                item_id,
                disc.thread_id,
            )
            raise HTTPException(
                status_code=500,
                detail=f"Failed to resume paused approval workflow: {exc}",
            ) from exc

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


@router.post("/items/{item_id}/ims")
async def update_ims_action(
    item_id: int,
    payload: ImsActionRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    if payload.ims_action not in {"accepted", "rejected", "pending"}:
        raise HTTPException(
            status_code=400, detail="ims_action must be accepted, rejected, or pending"
        )
    d_res = await db.execute(
        select(Discrepancy).where(
            Discrepancy.id == item_id, Discrepancy.tenant_id == ctx.tenant_id
        )
    )
    disc = d_res.scalar_one_or_none()
    if disc is None:
        raise HTTPException(status_code=404, detail="Discrepancy item not found")

    if disc.book_id:
        book = (
            await db.execute(
                select(BookInvoice).where(
                    BookInvoice.id == disc.book_id, BookInvoice.tenant_id == ctx.tenant_id
                )
            )
        ).scalar_one_or_none()
        if book:
            book.ims_action = payload.ims_action

    if disc.gstr2b_id:
        g2b = (
            await db.execute(
                select(Gstr2bInvoice).where(
                    Gstr2bInvoice.id == disc.gstr2b_id, Gstr2bInvoice.tenant_id == ctx.tenant_id
                )
            )
        ).scalar_one_or_none()
        if g2b:
            g2b.ims_action = payload.ims_action

    await db.commit()
    return {"item_id": disc.id, "ims_action": payload.ims_action}
