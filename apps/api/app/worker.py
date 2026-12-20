import logging
from decimal import Decimal
from typing import Optional

import redis
from rq import Queue, Worker
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import (
    BookInvoice,
    Discrepancy,
    Gstr2bInvoice,
    MappingTemplate,
    Match,
    Reconciliation,
    Tenant,
    Upload,
)
from app.db.session import SyncSessionLocal
from app.ingestion.parsers import parse_gstr2b_json, parse_purchase_register
from app.matching.engine import reconcile_invoices
from app.matching.stages import MatchConfig

logger = logging.getLogger(__name__)


def get_recon_queue() -> Queue:
    settings = get_settings()
    conn = redis.from_url(settings.REDIS_URL)
    return Queue("recon", connection=conn)


def run_upload_job(
    upload_id: int,
    tenant_id: int,
    upload_type: str,
    period: str,
    filename: str,
    file_bytes: bytes,
    column_map: Optional[dict[str, str]],
) -> None:
    """RQ job: parse uploaded purchase register or GSTR-2B file in its own DB session."""
    with SyncSessionLocal() as db:
        upload = db.execute(
            select(Upload).where(Upload.id == upload_id, Upload.tenant_id == tenant_id)
        ).scalar_one_or_none()
        if upload is None:
            return
        upload.status = "parsing"
        db.commit()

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
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.exception("Upload job %s failed", upload_id)
            upload = db.execute(
                select(Upload).where(Upload.id == upload_id, Upload.tenant_id == tenant_id)
            ).scalar_one_or_none()
            if upload is not None:
                upload.status = "failed"
                upload.error_report = [{"row": 0, "field": "file", "message": str(exc)}]
                db.commit()


def run_recon_job(reconciliation_id: int) -> None:
    """RQ job: execute deterministic 6-stage matching using template or tenant config."""
    with SyncSessionLocal() as db:
        recon = db.execute(
            select(Reconciliation).where(Reconciliation.id == reconciliation_id)
        ).scalar_one_or_none()
        if recon is None:
            return

        tenant_id = recon.tenant_id
        period = recon.period
        recon.status = "running"
        db.commit()

        try:
            tenant = db.execute(select(Tenant).where(Tenant.id == tenant_id)).scalar_one()

            tol_amount = tenant.tolerance_amount
            date_window = tenant.date_window_days
            if recon.template_id is not None:
                tmpl = db.execute(
                    select(MappingTemplate).where(
                        MappingTemplate.id == recon.template_id,
                        MappingTemplate.tenant_id == tenant_id,
                    )
                ).scalar_one_or_none()
                if tmpl is not None:
                    tol_amount = tmpl.tolerance_amount
                    date_window = tmpl.date_window_days

            books = db.execute(
                select(BookInvoice).where(
                    BookInvoice.tenant_id == tenant_id, BookInvoice.period == period
                )
            ).scalars().all()
            g2bs = db.execute(
                select(Gstr2bInvoice).where(
                    Gstr2bInvoice.tenant_id == tenant_id, Gstr2bInvoice.period == period
                )
            ).scalars().all()

            if not books and not g2bs:
                raise ValueError(f"No uploaded invoices found for period {period}")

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
                tolerance_amount=tol_amount,
                date_window_days=date_window,
                confidence_threshold=tenant.confidence_threshold,
            )
            result = reconcile_invoices(book_dicts, g2b_dicts, cfg)

            match_models = []
            for m in result.matches:
                mm = Match(
                    tenant_id=tenant_id,
                    reconciliation_id=reconciliation_id,
                    period=period,
                    book_id=m.book_id,
                    gstr2b_id=m.gstr2b_id,
                    stage=m.stage,
                    confidence=m.confidence,
                    status=m.status,
                )
                db.add(mm)
                match_models.append(mm)
            db.flush()

            for d in result.discrepancies:
                db.add(
                    Discrepancy(
                        tenant_id=tenant_id,
                        reconciliation_id=reconciliation_id,
                        period=period,
                        type=d.type,
                        book_id=d.book_id,
                        gstr2b_id=d.gstr2b_id,
                        match_id=match_models[d.match_index].id
                        if d.match_index is not None
                        else None,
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
            recon.summary_json = {
                **result.summary,
                "tolerance_amount": str(tol_amount),
                "date_window_days": date_window,
            }
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.exception("Reconciliation job %s failed", reconciliation_id)
            recon = db.execute(
                select(Reconciliation).where(Reconciliation.id == reconciliation_id)
            ).scalar_one_or_none()
            if recon is not None:
                recon.status = "failed"
                recon.summary_json = {"error": str(exc)}
                db.commit()


def run_worker() -> None:
    settings = get_settings()
    conn = redis.from_url(settings.REDIS_URL)
    worker = Worker(["recon", "gst_recon"], connection=conn)
    worker.work()


if __name__ == "__main__":
    run_worker()
