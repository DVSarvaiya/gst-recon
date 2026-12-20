from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.ai.chat_graph import (
    ALLOWED_RETENTION_DAYS,
    derive_chat_title,
    is_abusive_input,
    run_chat_query,
)
from app.ai.rag.ingest import ChunkPayload
from app.core.rate_limit import enforce_ai_rate_limit
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import (
    BookInvoice,
    ChatMessage,
    ChatSession,
    Discrepancy,
    KbChunk,
    Reconciliation,
    User,
    Vendor,
)
from app.db.session import AsyncSessionLocal, get_db

router = APIRouter(prefix="/assistant", tags=["assistant"])


class ChatRequest(BaseModel):
    question: str
    period: Optional[str] = "2026-10"
    mode: Literal["client_sop", "gst_rules"] = "client_sop"
    session_id: Optional[int] = None


class ChatSettingsRequest(BaseModel):
    retention_days: int  # 0 = Never, 7 = Weekly, 30 = 1 Month (default), 90 = 3 Months, 365 = 1 Year


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def purge_expired_chat_sessions(
    db: AsyncSession,
    *,
    tenant_id: int,
    user_id: int,
    retention_days: int,
) -> int:
    """Delete chat sessions older than the user's configured retention_days (0 = never)."""
    if retention_days <= 0:
        return 0
    cutoff = _utcnow() - timedelta(days=retention_days)
    res = await db.execute(
        delete(ChatSession).where(
            ChatSession.tenant_id == tenant_id,
            ChatSession.user_id == user_id,
            ChatSession.updated_at < cutoff,
        )
    )
    await db.commit()
    return int(res.rowcount or 0)


@router.get("/sessions")
async def list_chat_sessions(
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    u_res = await db.execute(
        select(User).where(User.id == ctx.user_id, User.tenant_id == ctx.tenant_id)
    )
    user = u_res.scalar_one()
    retention_days = int(user.chat_retention_days)

    purged = await purge_expired_chat_sessions(
        db, tenant_id=ctx.tenant_id, user_id=ctx.user_id, retention_days=retention_days
    )

    s_res = await db.execute(
        select(ChatSession)
        .where(
            ChatSession.tenant_id == ctx.tenant_id,
            ChatSession.user_id == ctx.user_id,
        )
        .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
    )
    sessions = s_res.scalars().all()
    return {
        "retention_days": retention_days,
        "purged_count": purged,
        "sessions": [
            {
                "id": s.id,
                "title": s.title,
                "mode": s.mode,
                "created_at": s.created_at.isoformat(),
                "updated_at": s.updated_at.isoformat(),
            }
            for s in sessions
        ],
    }


@router.get("/sessions/{session_id}")
async def get_chat_session(
    session_id: int,
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    s_res = await db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.tenant_id == ctx.tenant_id,
            ChatSession.user_id == ctx.user_id,
        )
    )
    session = s_res.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    m_res = await db.execute(
        select(ChatMessage)
        .where(
            ChatMessage.session_id == session.id,
            ChatMessage.tenant_id == ctx.tenant_id,
            ChatMessage.user_id == ctx.user_id,
        )
        .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
    )
    messages = m_res.scalars().all()
    return {
        "id": session.id,
        "title": session.title,
        "mode": session.mode,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "mode": m.mode,
                "text": m.content,
                "tools": m.tool_calls,
                "citations": m.citations,
                "suggestedQuestions": m.suggested_questions,
                "referencedIds": m.referenced_discrepancy_ids,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
    }


@router.delete("/sessions/{session_id}")
async def delete_chat_session(
    session_id: int,
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    s_res = await db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.tenant_id == ctx.tenant_id,
            ChatSession.user_id == ctx.user_id,
        )
    )
    session = s_res.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    await db.delete(session)
    await db.commit()
    return {"deleted": session_id}


@router.put("/settings")
async def update_chat_settings(
    payload: ChatSettingsRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    if payload.retention_days not in ALLOWED_RETENTION_DAYS:
        raise HTTPException(
            status_code=400,
            detail="retention_days must be one of 0 (never), 7, 30, 90, or 365",
        )

    u_res = await db.execute(
        select(User).where(User.id == ctx.user_id, User.tenant_id == ctx.tenant_id)
    )
    user = u_res.scalar_one()
    user.chat_retention_days = payload.retention_days
    await db.commit()

    purged = await purge_expired_chat_sessions(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        retention_days=payload.retention_days,
    )
    return {"retention_days": payload.retention_days, "purged_count": purged}


@router.post("/chat")
async def chat_sse(
    payload: ChatRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    __=Depends(enforce_ai_rate_limit),
    db: AsyncSession = Depends(get_db),
):
    if is_abusive_input(payload.question):
        async def abusive_stream():
            yield {
                "event": "answer",
                "data": json.dumps(
                    {
                        "session_id": payload.session_id,
                        "answer": (
                            "## Please Keep Questions Respectful\n"
                            "I cannot answer questions containing abusive or offensive language. "
                            "Please rephrase your GST reconciliation question respectfully."
                        ),
                        "citations": [],
                        "suggested_questions": [],
                        "referenced_discrepancy_ids": [],
                    }
                ),
            }
            yield {"event": "done", "data": json.dumps({"status": "blocked"})}

        return EventSourceResponse(abusive_stream())

    u_res = await db.execute(
        select(User).where(User.id == ctx.user_id, User.tenant_id == ctx.tenant_id)
    )
    user = u_res.scalar_one()
    await purge_expired_chat_sessions(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        retention_days=int(user.chat_retention_days),
    )

    # Load or create chat session scoped to (tenant_id, user_id)
    history: list[dict[str, str]] = []
    if payload.session_id is not None:
        s_res = await db.execute(
            select(ChatSession).where(
                ChatSession.id == payload.session_id,
                ChatSession.tenant_id == ctx.tenant_id,
                ChatSession.user_id == ctx.user_id,
            )
        )
        session = s_res.scalar_one_or_none()
        if session is None:
            raise HTTPException(status_code=404, detail="Chat session not found")

        m_res = await db.execute(
            select(ChatMessage)
            .where(
                ChatMessage.session_id == session.id,
                ChatMessage.tenant_id == ctx.tenant_id,
                ChatMessage.user_id == ctx.user_id,
            )
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(6)
        )
        recent = list(reversed(m_res.scalars().all()))
        history = [{"role": m.role, "content": m.content} for m in recent]
        session.mode = payload.mode
        session.updated_at = _utcnow()
    else:
        session = ChatSession(
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            title=derive_chat_title(payload.question),
            mode=payload.mode,
        )
        db.add(session)
        await db.flush()

    db.add(
        ChatMessage(
            session_id=session.id,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            role="user",
            mode=payload.mode,
            content=payload.question,
        )
    )
    await db.commit()
    session_id = session.id
    session_title = session.title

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
    open_discrepancies: list[dict] = []
    for d, b in disc_rows:
        if d.state != "resolved":
            open_discrepancies.append(
                {
                    "id": d.id,
                    "type": d.type,
                    "state": d.state,
                    "supplier_gstin": b.supplier_gstin if b else "",
                    "supplier_name": b.supplier_name if b else "",
                    "amount_at_risk": float(d.amount_at_risk),
                }
            )
        if b:
            e = risk_by_gstin.setdefault(b.supplier_gstin, {"count": 0, "risk": Decimal("0.00")})
            if d.state != "resolved":
                e["count"] += 1
                e["risk"] += d.amount_at_risk

    open_discrepancies.sort(key=lambda item: (-item["amount_at_risk"], item["id"]))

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
        "open_discrepancies": open_discrepancies,
    }

    async def event_stream():
        yield {
            "event": "session",
            "data": json.dumps({"session_id": session_id, "title": session_title}),
        }
        result = run_chat_query(
            tenant_id=ctx.tenant_id,
            period=payload.period or "2026-10",
            question=payload.question,
            mode=payload.mode,
            history=history,
            context_data=context_data,
        )

        answer_text = result.get("answer", "")
        tool_calls = result.get("tool_calls", [])
        citations = result.get("citations", [])
        suggested_questions = result.get("suggested_questions", [])
        ref_ids = result.get("referenced_discrepancy_ids", [])

        # Persist assistant turn in its own async DB session
        async with AsyncSessionLocal() as stream_db:
            stream_db.add(
                ChatMessage(
                    session_id=session_id,
                    tenant_id=ctx.tenant_id,
                    user_id=ctx.user_id,
                    role="assistant",
                    mode=payload.mode,
                    content=answer_text,
                    tool_calls=tool_calls,
                    citations=citations,
                    suggested_questions=suggested_questions,
                    referenced_discrepancy_ids=ref_ids,
                )
            )
            s_obj = (
                await stream_db.execute(
                    select(ChatSession).where(ChatSession.id == session_id)
                )
            ).scalar_one_or_none()
            if s_obj is not None:
                s_obj.updated_at = _utcnow()
            await stream_db.commit()

        for tc in tool_calls:
            yield {"event": "tool_call", "data": json.dumps(tc)}
        yield {
            "event": "answer",
            "data": json.dumps(
                {
                    "session_id": session_id,
                    "answer": answer_text,
                    "citations": citations,
                    "suggested_questions": suggested_questions,
                    "referenced_discrepancy_ids": ref_ids,
                }
            ),
        }
        yield {"event": "done", "data": json.dumps({"status": "ok", "session_id": session_id})}

    return EventSourceResponse(event_stream())
