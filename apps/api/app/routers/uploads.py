import json
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import UserRole, require_roles
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import BookInvoice, Gstr2bInvoice, MappingTemplate, Upload
from app.db.session import AsyncSessionLocal, get_db
from app.ingestion.parsers import parse_gstr2b_json, parse_purchase_register

router = APIRouter(prefix="/uploads", tags=["uploads"])


async def _process_upload_job(
    upload_id: int,
    tenant_id: int,
    upload_type: str,
    period: str,
    filename: str,
    file_bytes: bytes,
    column_map: Optional[dict[str, str]],
) -> None:
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(Upload).where(Upload.id == upload_id, Upload.tenant_id == tenant_id)
        )
        upload = res.scalar_one_or_none()
        if upload is None:
            return
        upload.status = "parsing"
        await db.commit()

        try:
            if upload_type == "books":
                parsed = parse_purchase_register(file_bytes, filename, period, column_map)
                for row in parsed.rows:
                    db.add(
                        BookInvoice(
                            tenant_id=tenant_id,
                            upload_id=upload_id,
                            **row,
                        )
                    )
            elif upload_type == "gstr2b":
                parsed = parse_gstr2b_json(file_bytes, period)
                for row in parsed.rows:
                    db.add(
                        Gstr2bInvoice(
                            tenant_id=tenant_id,
                            upload_id=upload_id,
                            **row,
                        )
                    )
            else:
                raise ValueError(f"Unsupported upload type: {upload_type}")

            upload.status = "done"
            upload.row_count = len(parsed.rows)
            upload.error_report = parsed.errors[:100]
            await db.commit()
        except Exception as exc:
            upload.status = "failed"
            upload.error_report = [{"row": 0, "field": "file", "message": str(exc)}]
            await db.commit()


@router.post("", status_code=202)
async def create_upload(
    background_tasks: BackgroundTasks,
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
    if template_id is not None:
        t_res = await db.execute(
            select(MappingTemplate).where(
                MappingTemplate.id == template_id, MappingTemplate.tenant_id == ctx.tenant_id
            )
        )
        tmpl = t_res.scalar_one_or_none()
        if tmpl:
            column_map = tmpl.column_map

    content = await file.read()
    upload = Upload(
        tenant_id=ctx.tenant_id,
        type=type,
        period=period,
        filename=file.filename or f"{type}.dat",
        status="queued",
        row_count=0,
        error_report=[],
    )
    db.add(upload)
    await db.commit()
    await db.refresh(upload)

    background_tasks.add_task(
        _process_upload_job,
        upload.id,
        ctx.tenant_id,
        type,
        period,
        upload.filename,
        content,
        column_map,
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
