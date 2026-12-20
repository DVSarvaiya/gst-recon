from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import UserRole, require_roles
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import MappingTemplate, Upload
from app.db.session import get_db
from app.worker import get_recon_queue, run_upload_job

router = APIRouter(prefix="/uploads", tags=["uploads"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024


@router.post("", status_code=202)
async def create_upload(
    type: str = Form(...),
    period: str = Form(...),
    template_id: Optional[int] = Form(None),
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    if type not in {"books", "gstr2b"}:
        raise HTTPException(status_code=400, detail="type must be 'books' or 'gstr2b'")

    column_map = None
    resolved_template_id: Optional[int] = None
    if template_id is not None:
        t_res = await db.execute(
            select(MappingTemplate).where(
                MappingTemplate.id == template_id, MappingTemplate.tenant_id == ctx.tenant_id
            )
        )
        tmpl = t_res.scalar_one_or_none()
        if tmpl is None:
            raise HTTPException(status_code=404, detail="Mapping template not found")
        column_map = tmpl.column_map
        resolved_template_id = tmpl.id

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 20 MB limit")

    upload = Upload(
        tenant_id=ctx.tenant_id,
        type=type,
        period=period,
        filename=file.filename or f"{type}.dat",
        status="queued",
        template_id=resolved_template_id,
        row_count=0,
        error_report=[],
    )
    db.add(upload)
    await db.commit()
    await db.refresh(upload)

    queue = get_recon_queue()
    queue.enqueue(
        run_upload_job,
        upload.id,
        ctx.tenant_id,
        type,
        period,
        upload.filename,
        content,
        column_map,
        job_timeout=600,
    )

    return {
        "id": upload.id,
        "type": upload.type,
        "period": upload.period,
        "filename": upload.filename,
        "status": upload.status,
    }


@router.get("/{upload_id}")
async def get_upload_status(
    upload_id: int,
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Upload).where(Upload.id == upload_id, Upload.tenant_id == ctx.tenant_id)
    )
    upload = res.scalar_one_or_none()
    if upload is None:
        raise HTTPException(status_code=404, detail="Upload not found")
    return {
        "id": upload.id,
        "type": upload.type,
        "period": upload.period,
        "filename": upload.filename,
        "status": upload.status,
        "row_count": upload.row_count,
        "error_report": upload.error_report,
        "created_at": upload.created_at.isoformat(),
    }
