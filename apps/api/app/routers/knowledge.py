from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.rag.ingest import chunk_markdown_by_heading, embed_texts
from app.core.auth import UserRole, require_roles
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import KbChunk, KbDocument
from app.db.session import get_db

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get("/docs")
async def list_knowledge_docs(
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(KbDocument).where(
            (KbDocument.tenant_id.is_(None)) | (KbDocument.tenant_id == ctx.tenant_id)
        )
    )
    docs = res.scalars().all()
    return [
        {
            "id": d.id,
            "scope": "shared" if d.tenant_id is None else "client_sop",
            "title": d.title,
            "source": d.source,
            "url": d.url,
            "created_at": d.created_at.isoformat(),
        }
        for d in docs
    ]


@router.post("/docs", status_code=201)
async def upload_knowledge_doc(
    title: str = Form(...),
    file: UploadFile = File(...),
    url: Optional[str] = Form(None),
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    content_bytes = await file.read()
    content = content_bytes.decode("utf-8", errors="replace")
    source_name = file.filename or title

    doc = KbDocument(
        tenant_id=ctx.tenant_id,
        title=title,
        source=source_name,
        url=url,
        content=content,
    )
    db.add(doc)
    await db.flush()

    chunks = chunk_markdown_by_heading(
        content,
        source=source_name,
        url=url,
        tenant_id=ctx.tenant_id,
    )
    embeddings = embed_texts([c.text for c in chunks])
    for ch, emb in zip(chunks, embeddings):
        db.add(
            KbChunk(
                document_id=doc.id,
                tenant_id=ctx.tenant_id,
                source=ch.source,
                section=ch.section,
                url=ch.url,
                text=ch.text,
                embedding=emb,
            )
        )

    await db.commit()
    return {"id": doc.id, "title": doc.title, "chunks_indexed": len(chunks)}


@router.delete("/docs/{doc_id}")
async def delete_knowledge_doc(
    doc_id: int,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN])),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(KbDocument).where(
            KbDocument.id == doc_id, KbDocument.tenant_id == ctx.tenant_id
        )
    )
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(
            status_code=404,
            detail="Tenant knowledge document not found (shared public documents cannot be deleted here)",
        )
    await db.delete(doc)
    await db.commit()
    return {"deleted": doc_id}
