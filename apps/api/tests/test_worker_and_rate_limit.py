from datetime import date
from decimal import Decimal

import fakeredis
from rq import Queue
from sqlalchemy import delete

from app.core.rate_limit import allow, set_redis_client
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
from app.worker import run_recon_job, run_upload_job


def test_fake_redis_sliding_counter_allow():
    fake = fakeredis.FakeRedis()
    key = "ai_rl:test_tenant"
    assert allow(fake, key, limit=3, window=60) is True
    assert allow(fake, key, limit=3, window=60) is True
    assert allow(fake, key, limit=3, window=60) is True
    assert allow(fake, key, limit=3, window=60) is False
    assert fake.ttl(key) > 0
    set_redis_client(None)


def test_rq_upload_and_recon_jobs_and_failure_states():
    fake = fakeredis.FakeRedis()
    q = Queue("recon", connection=fake, is_async=False)

    with SyncSessionLocal() as db:
        tenant = Tenant(
            name="RQ Test Tenant",
            gstin="24AAACR0001A1Z5",
            tolerance_amount=Decimal("5.00"),
            date_window_days=5,
        )
        db.add(tenant)
        db.flush()

        # Template with wider tolerance (Rs 25) than tenant default (Rs 5)
        tmpl = MappingTemplate(
            tenant_id=tenant.id,
            name="Wide Tolerance Template",
            source_type="books",
            column_map={"Party GSTIN": "supplier_gstin"},
            tolerance_amount=Decimal("25.00"),
            date_window_days=10,
        )
        db.add(tmpl)
        db.flush()

        # 1. Failed upload job (unsupported file)
        bad_up = Upload(
            tenant_id=tenant.id,
            type="books",
            period="2026-11",
            filename="bad.txt",
            status="queued",
        )
        # 2. Good books & 2B upload jobs
        good_up = Upload(
            tenant_id=tenant.id,
            type="books",
            period="2026-11",
            filename="books.csv",
            status="queued",
            template_id=tmpl.id,
        )
        # 3. Recon with wide template (20.00 diff should match within tolerance)
        good_recon = Reconciliation(
            tenant_id=tenant.id,
            period="2026-11",
            status="queued",
            template_id=tmpl.id,
        )
        # 4. Failed recon job (empty period)
        bad_recon = Reconciliation(
            tenant_id=tenant.id,
            period="2099-01",
            status="queued",
        )
        db.add_all([bad_up, good_up, good_recon, bad_recon])
        db.flush()

        # Add invoice pair differing by Rs 20.00 (over tenant 5.00, within template 25.00)
        db.add(
            BookInvoice(
                tenant_id=tenant.id,
                upload_id=good_up.id,
                period="2026-11",
                supplier_gstin="24AAACS1234F1Z5",
                supplier_name="Sharma Fabrics",
                inv_no_raw="INV-100",
                inv_no_norm="100",
                inv_date=date(2026, 11, 10),
                taxable=Decimal("10000.00"),
                igst=Decimal("0.00"),
                cgst=Decimal("900.00"),
                sgst=Decimal("900.00"),
                total=Decimal("11820.00"),
            )
        )
        db.add(
            Gstr2bInvoice(
                tenant_id=tenant.id,
                period="2026-11",
                supplier_gstin="24AAACS1234F1Z5",
                supplier_name="Sharma Fabrics",
                inv_no_raw="INV-100",
                inv_no_norm="100",
                inv_date=date(2026, 11, 10),
                taxable=Decimal("10000.00"),
                igst=Decimal("0.00"),
                cgst=Decimal("900.00"),
                sgst=Decimal("900.00"),
                total=Decimal("11800.00"),
            )
        )
        db.commit()

        tenant_id = tenant.id
        bad_up_id = bad_up.id
        good_recon_id = good_recon.id
        bad_recon_id = bad_recon.id

    try:
        q.enqueue(
            run_upload_job,
            bad_up_id,
            tenant_id,
            "books",
            "2026-11",
            "bad.txt",
            b"invalid",
            None,
        )
        q.enqueue(run_recon_job, good_recon_id)
        q.enqueue(run_recon_job, bad_recon_id)

        with SyncSessionLocal() as db:
            up_check = db.get(Upload, bad_up_id)
            assert up_check is not None
            assert up_check.status == "failed"
            assert len(up_check.error_report) >= 1

            r_ok = db.get(Reconciliation, good_recon_id)
            assert r_ok is not None
            assert r_ok.status == "done"
            assert r_ok.matched_count == 1
            assert r_ok.summary_json["tolerance_amount"] == "25.00"

            r_fail = db.get(Reconciliation, bad_recon_id)
            assert r_fail is not None
            assert r_fail.status == "failed"
            assert "No uploaded invoices" in r_fail.summary_json.get("error", "")
    finally:
        with SyncSessionLocal() as db:
            db.execute(delete(Discrepancy).where(Discrepancy.tenant_id == tenant_id))
            db.execute(delete(Match).where(Match.tenant_id == tenant_id))
            db.execute(delete(BookInvoice).where(BookInvoice.tenant_id == tenant_id))
            db.execute(delete(Gstr2bInvoice).where(Gstr2bInvoice.tenant_id == tenant_id))
            db.execute(delete(Reconciliation).where(Reconciliation.tenant_id == tenant_id))
            db.execute(delete(Upload).where(Upload.tenant_id == tenant_id))
            db.execute(delete(MappingTemplate).where(MappingTemplate.tenant_id == tenant_id))
            db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            db.commit()
