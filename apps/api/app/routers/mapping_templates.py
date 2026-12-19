from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import UserRole, require_roles
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import MappingTemplate
from app.db.session import get_db

router = APIRouter(prefix="/mapping-templates", tags=["mapping-templates"])


class MappingTemplateCreate(BaseModel):
    name: str
    source_type: str = "books"
    column_map: dict[str, str]
    tolerance_amount: Decimal = Field(default=Decimal("5.00"))
    date_window_days: int = Field(default=5, ge=0, le=90)


@router.get("")
async def list_mapping_templates(
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(
        select(MappingTemplate).where(MappingTemplate.tenant_id == ctx.tenant_id)
    )
    items = res.scalars().all()
    return [
        {
            "id": t.id,
            "name": t.name,
            "source_type": t.source_type,
            "column_map": t.column_map,
            "tolerance_amount": str(t.tolerance_amount),
            "date_window_days": t.date_window_days,
        }
        for t in items
    ]


@router.post("", status_code=201)
async def create_mapping_template(
    payload: MappingTemplateCreate,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tmpl = MappingTemplate(
        tenant_id=ctx.tenant_id,
        name=payload.name,
        source_type=payload.source_type,
        column_map=payload.column_map,
        tolerance_amount=payload.tolerance_amount,
        date_window_days=payload.date_window_days,
    )
    db.add(tmpl)
    await db.commit()
    await db.refresh(tmpl)
    return {
        "id": tmpl.id,
        "name": tmpl.name,
        "source_type": tmpl.source_type,
        "column_map": tmpl.column_map,
        "tolerance_amount": str(tmpl.tolerance_amount),
        "date_window_days": tmpl.date_window_days,
    }
