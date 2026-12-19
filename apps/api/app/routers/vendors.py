from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import BookInvoice, Discrepancy, Vendor
from app.db.session import get_db

router = APIRouter(prefix="/vendors", tags=["vendors"])


@router.get("")
async def list_vendors(
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    v_res = await db.execute(select(Vendor).where(Vendor.tenant_id == ctx.tenant_id))
    vendors = v_res.scalars().all()

    d_res = await db.execute(
        select(Discrepancy, BookInvoice)
        .outerjoin(BookInvoice, Discrepancy.book_id == BookInvoice.id)
        .where(Discrepancy.tenant_id == ctx.tenant_id)
    )
    disc_rows = d_res.all()

    stats_by_gstin: dict[str, dict] = {}
    for disc, book in disc_rows:
        gstin = book.supplier_gstin if book else None
        if not gstin:
            continue
        entry = stats_by_gstin.setdefault(
            gstin,
            {"open_count": 0, "awaiting_vendor": 0, "amount_at_risk": Decimal("0.00")},
        )
        if disc.state != "resolved":
            entry["open_count"] += 1
            entry["amount_at_risk"] += disc.amount_at_risk
        if disc.state == "awaiting_vendor":
            entry["awaiting_vendor"] += 1

    output = []
    for v in vendors:
        st = stats_by_gstin.get(
            v.gstin, {"open_count": 0, "awaiting_vendor": 0, "amount_at_risk": Decimal("0.00")}
        )
        output.append(
            {
                "id": v.id,
                "gstin": v.gstin,
                "name": v.name,
                "email": v.email,
                "filing_history": v.filing_history,
                "open_discrepancies": st["open_count"],
                "awaiting_vendor": st["awaiting_vendor"],
                "amount_at_risk": str(st["amount_at_risk"]),
            }
        )
    output.sort(key=lambda x: (-float(x["amount_at_risk"]), x["name"]))
    return output
