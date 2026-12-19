from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.rag.ingest import chunk_markdown_by_heading, embed_texts
from app.core.auth import hash_password
from app.db.models import (
    BookInvoice,
    Discrepancy,
    Gstr2bInvoice,
    KbChunk,
    KbDocument,
    MappingTemplate,
    Match,
    Reconciliation,
    Tenant,
    Upload,
    User,
    Vendor,
)
from app.matching.engine import reconcile_invoices
from app.matching.stages import MatchConfig
from data_gen.generate import generate_dataset


async def seed_demo_workspace(db: AsyncSession) -> None:
    """Seed ready-made demo workspace with synthetic data, users, SOPs, and reconciliation."""
    existing = await db.execute(select(Tenant).limit(1))
    if existing.scalar_one_or_none() is not None:
        return

    tenant = Tenant(
        name="Apex Trading Co (Demo)",
        gstin="24AABCS1429B1Z5",
        tolerance_amount=Decimal("5.00"),
        date_window_days=5,
        confidence_threshold=0.80,
    )
    db.add(tenant)
    await db.flush()

    users = [
        User(
            tenant_id=tenant.id,
            email="meera@apextrading.in",
            name="Meera Patel",
            hashed_password=hash_password("demo1234"),
            role="accountant",
        ),
        User(
            tenant_id=tenant.id,
            email="shah@apextrading.in",
            name="Mr. R. Shah",
            hashed_password=hash_password("demo1234"),
            role="viewer",
        ),
        User(
            tenant_id=tenant.id,
            email="admin@apextrading.in",
            name="Implementation Admin",
            hashed_password=hash_password("demo1234"),
            role="admin",
        ),
    ]
    db.add_all(users)

    template = MappingTemplate(
        tenant_id=tenant.id,
        name="Tally Prime Purchase Export",
        source_type="books",
        column_map={
            "Party GSTIN": "supplier_gstin",
            "Party Name": "supplier_name",
            "Invoice No": "inv_no_raw",
            "Invoice Date": "inv_date",
            "Taxable Value": "taxable",
            "IGST": "igst",
            "CGST": "cgst",
            "SGST": "sgst",
            "Cess": "cess",
            "Invoice Value": "total",
        },
        tolerance_amount=Decimal("5.00"),
        date_window_days=5,
    )
    db.add(template)

    # Seed Knowledge Base documents (shared + tenant SOP)
    kb_dir = Path(__file__).resolve().parents[4] / "data_gen" / "kb_seed"
    for filename, t_id, title, url in [
        ("gst_rules.md", None, "Public GST ITC & Reconciliation Rules", "https://cbic-gst.gov.in/"),
        ("demo_client_sop.md", tenant.id, "Apex Trading Co — GST SOP", None),
    ]:
        fp = kb_dir / filename
        if fp.exists():
            content = fp.read_text(encoding="utf-8")
            doc = KbDocument(
                tenant_id=t_id,
                title=title,
                source=filename,
                url=url,
                content=content,
            )
            db.add(doc)
            await db.flush()

            chunks = chunk_markdown_by_heading(content, source=filename, url=url, tenant_id=t_id)
            embeddings = embed_texts([c.text for c in chunks])
            for c, emb in zip(chunks, embeddings):
                db.add(
                    KbChunk(
                        document_id=doc.id,
                        tenant_id=t_id,
                        source=c.source,
                        section=c.section,
                        url=c.url,
                        text=c.text,
                        embedding=emb,
                    )
                )

    # Seed synthetic 240-invoice demo period for fast startup
    period = "2026-10"
    ds = generate_dataset(num_invoices=240, num_suppliers=18, period=period, seed=42)

    for s in ds["suppliers"]:
        db.add(
            Vendor(
                tenant_id=tenant.id,
                gstin=s["gstin"],
                name=s["name"],
                email=s["email"],
                filing_history={"months_unfiled": s["months_unfiled"], "last_filed": "2026-09"},
            )
        )

    up_books = Upload(
        tenant_id=tenant.id,
        type="books",
        period=period,
        filename="apex_purchase_register_oct2026.csv",
        status="done",
        row_count=len(ds["book_rows"]),
        error_report=[],
    )
    up_2b = Upload(
        tenant_id=tenant.id,
        type="gstr2b",
        period=period,
        filename="apex_gstr2b_oct2026.json",
        status="done",
        row_count=len(ds["gstr2b_rows"]),
        error_report=[],
    )
    db.add_all([up_books, up_2b])
    await db.flush()

    book_id_map: dict[int, BookInvoice] = {}
    for b in ds["book_rows"]:
        rec = BookInvoice(
            tenant_id=tenant.id,
            upload_id=up_books.id,
            period=period,
            supplier_gstin=b["supplier_gstin"],
            supplier_name=b["supplier_name"],
            inv_no_raw=b["inv_no_raw"],
            inv_no_norm=b["inv_no_norm"],
            inv_date=b["inv_date"],
            taxable=b["taxable"],
            igst=b["igst"],
            cgst=b["cgst"],
            sgst=b["sgst"],
            cess=b["cess"],
            total=b["total"],
            gstin_valid=True,
        )
        db.add(rec)
        book_id_map[b["id"]] = rec

    g2b_id_map: dict[int, Gstr2bInvoice] = {}
    for g in ds["gstr2b_rows"]:
        rec = Gstr2bInvoice(
            tenant_id=tenant.id,
            upload_id=up_2b.id,
            period=period,
            supplier_gstin=g["supplier_gstin"],
            supplier_name=g["supplier_name"],
            inv_no_raw=g["inv_no_raw"],
            inv_no_norm=g["inv_no_norm"],
            inv_date=g["inv_date"],
            taxable=g["taxable"],
            igst=g["igst"],
            cgst=g["cgst"],
            sgst=g["sgst"],
            cess=g["cess"],
            total=g["total"],
            itc_available=g["itc_available"],
            gstin_valid=True,
        )
        db.add(rec)
        g2b_id_map[g["id"]] = rec

    await db.flush()

    # Run deterministic matcher and persist Reconciliation, Matches, Discrepancies
    result = reconcile_invoices(ds["book_rows"], ds["gstr2b_rows"], MatchConfig())
    recon = Reconciliation(
        tenant_id=tenant.id,
        period=period,
        status="done",
        total_books=result.summary["total_books"],
        total_2b=result.summary["total_2b"],
        matched_count=result.summary["matched_exact"] + result.summary["matched_tolerance"],
        discrepancy_count=result.summary["discrepancy_count"],
        itc_at_risk=Decimal(result.summary["itc_at_risk"]),
        summary_json=result.summary,
    )
    db.add(recon)
    await db.flush()

    match_records: list[Match] = []
    for m in result.matches:
        db_match = Match(
            tenant_id=tenant.id,
            reconciliation_id=recon.id,
            period=period,
            book_id=book_id_map[m.book_id].id if m.book_id else None,
            gstr2b_id=g2b_id_map[m.gstr2b_id].id if m.gstr2b_id else None,
            stage=m.stage,
            confidence=m.confidence,
            status=m.status,
        )
        db.add(db_match)
        match_records.append(db_match)

    await db.flush()

    for d in result.discrepancies:
        db.add(
            Discrepancy(
                tenant_id=tenant.id,
                reconciliation_id=recon.id,
                period=period,
                type=d.type,
                book_id=book_id_map[d.book_id].id if d.book_id else None,
                gstr2b_id=g2b_id_map[d.gstr2b_id].id if d.gstr2b_id else None,
                match_id=match_records[d.match_index].id if d.match_index is not None else None,
                amount_at_risk=d.amount_at_risk,
                confidence=d.confidence,
                state=d.state,
                details=d.details,
            )
        )

    await db.commit()
