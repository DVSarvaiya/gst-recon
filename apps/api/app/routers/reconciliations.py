from decimal import Decimal
import io
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
import openpyxl
from pydantic import BaseModel
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import UserRole, require_roles
from app.core.tenant import TenantContext, get_tenant_context
from app.db.models import (
    BookInvoice,
    Decision,
    Discrepancy,
    Gstr2bInvoice,
    Match,
    Reconciliation,
    Tenant,
)
from app.db.session import AsyncSessionLocal, get_db
from app.matching.engine import reconcile_invoices
from app.matching.stages import MatchConfig

router = APIRouter(prefix="/reconciliations", tags=["reconciliations"])


class StartReconRequest(BaseModel):
    period: str


async def _run_recon_job(recon_id: int, tenant_id: int, period: str) -> None:
    async with AsyncSessionLocal() as db:
        t_res = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
        tenant = t_res.scalar_one()

        r_res = await db.execute(
            select(Reconciliation).where(
                Reconciliation.id == recon_id, Reconciliation.tenant_id == tenant_id
            )
        )
        recon = r_res.scalar_one_or_none()
        if recon is None:
            return
        recon.status = "running"
        await db.commit()

        b_res = await db.execute(
            select(BookInvoice).where(
                BookInvoice.tenant_id == tenant_id, BookInvoice.period == period
            )
        )
        books = b_res.scalars().all()

        g_res = await db.execute(
            select(Gstr2bInvoice).where(
                Gstr2bInvoice.tenant_id == tenant_id, Gstr2bInvoice.period == period
            )
        )
        g2bs = g_res.scalars().all()

        book_dicts = [
            {
                "id": b.id,
                "supplier_gstin": b.supplier_gstin,
                "supplier_name": b.supplier_name,
                "inv_no_raw": b.inv_no_raw,
                "inv_no_norm": b.inv_no_norm,
                "inv_date": b.inv_date,
                "taxable": b.taxable,
                "igst": b.igst,
                "cgst": b.cgst,
                "sgst": b.sgst,
                "cess": b.cess,
                "total": b.total,
            }
            for b in books
        ]
        g2b_dicts = [
            {
                "id": g.id,
                "supplier_gstin": g.supplier_gstin,
                "supplier_name": g.supplier_name,
                "inv_no_raw": g.inv_no_raw,
                "inv_no_norm": g.inv_no_norm,
                "inv_date": g.inv_date,
                "taxable": g.taxable,
                "igst": g.igst,
                "cgst": g.cgst,
                "sgst": g.sgst,
                "cess": g.cess,
                "total": g.total,
                "itc_available": g.itc_available,
            }
            for g in g2bs
        ]

        cfg = MatchConfig(
            tolerance_amount=tenant.tolerance_amount,
            date_window_days=tenant.date_window_days,
            confidence_threshold=tenant.confidence_threshold,
        )
        result = reconcile_invoices(book_dicts, g2b_dicts, cfg)

        match_models = []
        for m in result.matches:
            mm = Match(
                tenant_id=tenant_id,
                reconciliation_id=recon_id,
                period=period,
                book_id=m.book_id,
                gstr2b_id=m.gstr2b_id,
                stage=m.stage,
                confidence=m.confidence,
                status=m.status,
            )
            db.add(mm)
            match_models.append(mm)
        await db.flush()

        for d in result.discrepancies:
            db.add(
                Discrepancy(
                    tenant_id=tenant_id,
                    reconciliation_id=recon_id,
                    period=period,
                    type=d.type,
                    book_id=d.book_id,
                    gstr2b_id=d.gstr2b_id,
                    match_id=match_models[d.match_index].id if d.match_index is not None else None,
                    amount_at_risk=d.amount_at_risk,
                    confidence=d.confidence,
                    state=d.state,
                    details=d.details,
                )
            )

        recon.status = "done"
        recon.total_books = result.summary["total_books"]
        recon.total_2b = result.summary["total_2b"]
        recon.matched_count = (
            result.summary["matched_exact"] + result.summary["matched_tolerance"]
        )
        recon.discrepancy_count = result.summary["discrepancy_count"]
        recon.itc_at_risk = Decimal(result.summary["itc_at_risk"])
        recon.summary_json = result.summary
        await db.commit()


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
            "created_at": r.created_at.isoformat(),
        }
        for r in items
    ]


@router.post("", status_code=202)
async def start_reconciliation(
    payload: StartReconRequest,
    background_tasks: BackgroundTasks,
    ctx: TenantContext = Depends(get_tenant_context),
    _=Depends(require_roles([UserRole.ADMIN, UserRole.ACCOUNTANT])),
    db: AsyncSession = Depends(get_db),
):
    recon = Reconciliation(
        tenant_id=ctx.tenant_id,
        period=payload.period,
        status="queued",
    )
    db.add(recon)
    await db.commit()
    await db.refresh(recon)
    background_tasks.add_task(_run_recon_job, recon.id, ctx.tenant_id, payload.period)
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
            gstin or name, {"supplier_name": name, "gstin": gstin, "amount_at_risk": Decimal("0.00"), "count": 0}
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
                "supplier_name": (b.supplier_name if b else None) or (g.supplier_name if g else "Unknown"),
                "supplier_gstin": (b.supplier_gstin if b else None) or (g.supplier_gstin if g else ""),
                "book_inv_no": b.inv_no_raw if b else None,
                "gstr2b_inv_no": g.inv_no_raw if g else None,
                "book_total": str(b.total) if b else None,
                "gstr2b_total": str(g.total) if g else None,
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
            ]
        )
        for d, b, g in rows:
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
