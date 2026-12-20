import io
from decimal import Decimal
from typing import Optional

import openpyxl
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import UserRole, require_roles
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import (
    BookInvoice,
    Decision,
    Discrepancy,
    Gstr2bInvoice,
    MappingTemplate,
    Reconciliation,
    Upload,
)
from app.db.session import get_db
from app.worker import get_recon_queue, run_recon_job

router = APIRouter(prefix="/reconciliations", tags=["reconciliations"])


class StartReconRequest(BaseModel):
    period: str
    template_id: Optional[int] = None


class CarryForwardRequest(BaseModel):
    target_period: Optional[str] = None


def _next_period(period: str) -> str:
    year_str, month_str = period.split("-")
    year, month = int(year_str), int(month_str)
    if month == 12:
        return f"{year + 1:04d}-01"
    return f"{year:04d}-{month + 1:02d}"


@router.get("")
async def list_reconciliations(
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Reconciliation)
        .where(Reconciliation.tenant_id == ctx.tenant_id)
        .order_by(Reconciliation.id.desc())
    )
    items = res.scalars().all()
    return [
        {
            "id": r.id,
            "period": r.period,
            "status": r.status,
            "total_books": r.total_books,
            "total_2b": r.total_2b,
            "matched_count": r.matched_count,
            "discrepancy_count": r.discrepancy_count,
            "itc_at_risk": str(r.itc_at_risk),
            "summary": r.summary_json,
            "created_at": r.created_at.isoformat(),
        }
        for r in items
    ]


@router.post("", status_code=202)
async def start_reconciliation(
    payload: StartReconRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    resolved_template_id = payload.template_id
    if resolved_template_id is not None:
        tmpl = (
            await db.execute(
                select(MappingTemplate).where(
                    MappingTemplate.id == resolved_template_id,
                    MappingTemplate.tenant_id == ctx.tenant_id,
                )
            )
        ).scalar_one_or_none()
        if tmpl is None:
            raise HTTPException(status_code=404, detail="Mapping template not found")
    else:
        last_upload = (
            await db.execute(
                select(Upload)
                .where(
                    Upload.tenant_id == ctx.tenant_id,
                    Upload.period == payload.period,
                    Upload.type == "books",
                    Upload.template_id.is_not(None),
                )
                .order_by(Upload.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if last_upload is not None:
            resolved_template_id = last_upload.template_id

    recon = Reconciliation(
        tenant_id=ctx.tenant_id,
        period=payload.period,
        status="queued",
        template_id=resolved_template_id,
    )
    db.add(recon)
    await db.commit()
    await db.refresh(recon)

    queue = get_recon_queue()
    queue.enqueue(run_recon_job, recon.id, job_timeout=600)
    return {"id": recon.id, "period": recon.period, "status": recon.status}


@router.get("/{recon_id}/summary")
async def get_reconciliation_summary(
    recon_id: int,
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    r_res = await db.execute(
        select(Reconciliation).where(
            Reconciliation.id == recon_id, Reconciliation.tenant_id == ctx.tenant_id
        )
    )
    recon = r_res.scalar_one_or_none()
    if recon is None:
        raise HTTPException(status_code=404, detail="Reconciliation not found")

    d_res = await db.execute(
        select(Discrepancy, BookInvoice, Gstr2bInvoice)
        .outerjoin(BookInvoice, Discrepancy.book_id == BookInvoice.id)
        .outerjoin(Gstr2bInvoice, Discrepancy.gstr2b_id == Gstr2bInvoice.id)
        .where(
            Discrepancy.reconciliation_id == recon_id,
            Discrepancy.tenant_id == ctx.tenant_id,
        )
    )
    rows = d_res.all()

    pending_approvals = sum(1 for d, _, _ in rows if d.state != "resolved")
    needs_review_count = sum(1 for d, _, _ in rows if d.state == "needs_review")
    by_supplier: dict[str, dict] = {}
    for d, b, g in rows:
        if d.state == "resolved":
            continue
        name = (b.supplier_name if b else None) or (g.supplier_name if g else "Unknown")
        gstin = (b.supplier_gstin if b else None) or (g.supplier_gstin if g else "")
        entry = by_supplier.setdefault(
            gstin or name,
            {"supplier_name": name, "gstin": gstin, "amount_at_risk": Decimal("0.00"), "count": 0},
        )
        entry["amount_at_risk"] += d.amount_at_risk
        entry["count"] += 1

    top_suppliers = sorted(
        by_supplier.values(), key=lambda x: float(x["amount_at_risk"]), reverse=True
    )[:6]

    return {
        "id": recon.id,
        "period": recon.period,
        "status": recon.status,
        "error": recon.summary_json.get("error") if isinstance(recon.summary_json, dict) else None,
        "total_books": recon.total_books,
        "total_2b": recon.total_2b,
        "matched_count": recon.matched_count,
        "discrepancy_count": recon.discrepancy_count,
        "pending_approvals": pending_approvals,
        "needs_review_count": needs_review_count,
        "itc_at_risk": str(recon.itc_at_risk),
        "summary": recon.summary_json,
        "top_suppliers_at_risk": [
            {**s, "amount_at_risk": str(s["amount_at_risk"])} for s in top_suppliers
        ],
    }


@router.post("/{recon_id}/carry-forward")
async def carry_forward_unresolved(
    recon_id: int,
    payload: CarryForwardRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    """Carry unresolved discrepancies from this reconciliation into the next tax period."""
    source_recon = (
        await db.execute(
            select(Reconciliation).where(
                Reconciliation.id == recon_id, Reconciliation.tenant_id == ctx.tenant_id
            )
        )
    ).scalar_one_or_none()
    if source_recon is None:
        raise HTTPException(status_code=404, detail="Reconciliation not found")

    target_period = payload.target_period or _next_period(source_recon.period)
    if target_period == source_recon.period:
        raise HTTPException(status_code=400, detail="Target period must differ from source period")

    unresolved = (
        await db.execute(
            select(Discrepancy).where(
                Discrepancy.reconciliation_id == source_recon.id,
                Discrepancy.tenant_id == ctx.tenant_id,
                Discrepancy.state != "resolved",
            )
        )
    ).scalars().all()

    target_recon = (
        await db.execute(
            select(Reconciliation)
            .where(
                Reconciliation.tenant_id == ctx.tenant_id,
                Reconciliation.period == target_period,
            )
            .order_by(Reconciliation.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if target_recon is None:
        target_recon = Reconciliation(
            tenant_id=ctx.tenant_id,
            period=target_period,
            status="done",
            total_books=0,
            total_2b=0,
            matched_count=0,
            discrepancy_count=0,
            itc_at_risk=Decimal("0.00"),
            summary_json={"carried_forward": 0, "by_type": {}},
        )
        db.add(target_recon)
        await db.flush()

    existing_carried = set(
        (
            await db.execute(
                select(Discrepancy.carried_from_id).where(
                    Discrepancy.reconciliation_id == target_recon.id,
                    Discrepancy.tenant_id == ctx.tenant_id,
                    Discrepancy.carried_from_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )

    carried_count = 0
    added_risk = Decimal("0.00")
    by_type = dict((target_recon.summary_json or {}).get("by_type") or {})

    for disc in unresolved:
        if disc.id in existing_carried:
            continue
        new_disc = Discrepancy(
            tenant_id=ctx.tenant_id,
            reconciliation_id=target_recon.id,
            period=target_period,
            type=disc.type,
            book_id=disc.book_id,
            gstr2b_id=disc.gstr2b_id,
            match_id=None,
            amount_at_risk=disc.amount_at_risk,
            confidence=disc.confidence,
            state=disc.state,
            carried_from_id=disc.id,
            details={
                **(disc.details or {}),
                "carried_from_period": source_recon.period,
            },
        )
        db.add(new_disc)
        carried_count += 1
        added_risk += disc.amount_at_risk
        by_type[disc.type] = int(by_type.get(disc.type, 0)) + 1

    target_recon.discrepancy_count += carried_count
    target_recon.itc_at_risk = (target_recon.itc_at_risk + added_risk).quantize(Decimal("0.01"))
    target_recon.summary_json = {
        **(target_recon.summary_json or {}),
        "carried_forward": int((target_recon.summary_json or {}).get("carried_forward", 0)) + carried_count,
        "by_type": by_type,
        "discrepancy_count": target_recon.discrepancy_count,
        "itc_at_risk": str(target_recon.itc_at_risk),
    }

    await db.commit()
    return {
        "source_reconciliation_id": source_recon.id,
        "target_reconciliation_id": target_recon.id,
        "target_period": target_period,
        "carried_count": carried_count,
    }


@router.get("/{recon_id}/items")
async def get_reconciliation_items(
    recon_id: int,
    type: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Discrepancy, BookInvoice, Gstr2bInvoice)
        .outerjoin(BookInvoice, Discrepancy.book_id == BookInvoice.id)
        .outerjoin(Gstr2bInvoice, Discrepancy.gstr2b_id == Gstr2bInvoice.id)
        .where(
            Discrepancy.reconciliation_id == recon_id,
            Discrepancy.tenant_id == ctx.tenant_id,
        )
    )
    if type:
        stmt = stmt.where(Discrepancy.type == type)
    if state:
        stmt = stmt.where(Discrepancy.state == state)

    res = await db.execute(stmt.order_by(Discrepancy.amount_at_risk.desc(), Discrepancy.id.asc()))
    all_rows = res.all()

    if search:
        q = search.strip().lower()
        filtered = []
        for d, b, g in all_rows:
            hay = " ".join(
                [
                    b.supplier_name if b else "",
                    b.supplier_gstin if b else "",
                    b.inv_no_raw if b else "",
                    g.supplier_name if g else "",
                    g.inv_no_raw if g else "",
                    d.type,
                ]
            ).lower()
            if q in hay:
                filtered.append((d, b, g))
        all_rows = filtered

    total = len(all_rows)
    start = (page - 1) * page_size
    page_rows = all_rows[start : start + page_size]

    items = []
    for d, b, g in page_rows:
        items.append(
            {
                "id": d.id,
                "type": d.type,
                "state": d.state,
                "confidence": d.confidence,
                "amount_at_risk": str(d.amount_at_risk),
                "match_id": d.match_id,
                "carried_from_id": d.carried_from_id,
                "supplier_name": (b.supplier_name if b else None) or (g.supplier_name if g else "Unknown"),
                "supplier_gstin": (b.supplier_gstin if b else None) or (g.supplier_gstin if g else ""),
                "book_inv_no": b.inv_no_raw if b else None,
                "gstr2b_inv_no": g.inv_no_raw if g else None,
                "book_total": str(b.total) if b else None,
                "gstr2b_total": str(g.total) if g else None,
                "ims_action": (g.ims_action if g else None) or (b.ims_action if b else "pending"),
                "details": d.details,
            }
        )

    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.get("/{recon_id}/export")
async def export_reconciliation(
    recon_id: int,
    format: str = Query("xlsx", pattern="^(xlsx|pdf)$"),
    ctx: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    r_res = await db.execute(
        select(Reconciliation).where(
            Reconciliation.id == recon_id, Reconciliation.tenant_id == ctx.tenant_id
        )
    )
    recon = r_res.scalar_one_or_none()
    if recon is None:
        raise HTTPException(status_code=404, detail="Reconciliation not found")

    d_res = await db.execute(
        select(Discrepancy, BookInvoice, Gstr2bInvoice)
        .outerjoin(BookInvoice, Discrepancy.book_id == BookInvoice.id)
        .outerjoin(Gstr2bInvoice, Discrepancy.gstr2b_id == Gstr2bInvoice.id)
        .where(
            Discrepancy.reconciliation_id == recon_id,
            Discrepancy.tenant_id == ctx.tenant_id,
        )
        .order_by(Discrepancy.id.asc())
    )
    rows = d_res.all()

    dec_res = await db.execute(
        select(Decision).where(Decision.tenant_id == ctx.tenant_id).order_by(Decision.timestamp.desc())
    )
    decisions = dec_res.scalars().all()

    if format == "xlsx":
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Discrepancies"
        ws.append(
            [
                "Item ID",
                "Type",
                "State",
                "Supplier GSTIN",
                "Supplier Name",
                "Book Invoice No",
                "GSTR-2B Invoice No",
                "Book Total",
                "2B Total",
                "ITC At Risk",
                "Confidence",
                "IMS Action",
            ]
        )
        for d, b, g in rows:
            ims = (g.ims_action if g else None) or (b.ims_action if b else "pending")
            ws.append(
                [
                    d.id,
                    d.type,
                    d.state,
                    (b.supplier_gstin if b else None) or (g.supplier_gstin if g else ""),
                    (b.supplier_name if b else None) or (g.supplier_name if g else ""),
                    b.inv_no_raw if b else "",
                    g.inv_no_raw if g else "",
                    float(b.total) if b else 0.0,
                    float(g.total) if g else 0.0,
                    float(d.amount_at_risk),
                    d.confidence,
                    ims,
                ]
            )

        ws_dec = wb.create_sheet("Decision Log")
        ws_dec.append(["Decision ID", "Discrepancy ID", "User ID", "Action", "Notes", "Timestamp"])
        for dec in decisions:
            ws_dec.append(
                [dec.id, dec.discrepancy_id, dec.user_id, dec.action, dec.final_text or "", dec.timestamp.isoformat()]
            )

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename=gst_recon_{recon.period}.xlsx"},
        )

    # PDF ITC Summary
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 800
    c.setFont("Helvetica-Bold", 14)
    c.drawString(48, y, f"GST Reconciliation & ITC Summary — Period {recon.period}")
    y -= 28
    c.setFont("Helvetica", 11)
    c.drawString(48, y, f"Total Purchase Register Invoices: {recon.total_books}")
    y -= 18
    c.drawString(48, y, f"Total GSTR-2B Invoices: {recon.total_2b}")
    y -= 18
    c.drawString(48, y, f"Matched Invoices: {recon.matched_count}")
    y -= 18
    c.drawString(48, y, f"Flagged Discrepancies: {recon.discrepancy_count}")
    y -= 18
    c.drawString(48, y, f"Total ITC at Risk: Rs {recon.itc_at_risk}")
    y -= 30
    c.setFont("Helvetica-Bold", 11)
    c.drawString(48, y, "Disclaimer: Reference material only, not tax advice. Verify with a qualified professional.")
    c.save()
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=itc_summary_{recon.period}.pdf"},
    )
