from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.ai.rag.retriever import RetrievedChunk, ahybrid_search_db, hybrid_search_db
from app.db.session import SyncSessionLocal
from app.ingestion.gstin import validate_gstin
from app.ingestion.normalizers import mask_pan_in_text


def get_invoice_pair(evidence: dict[str, Any]) -> dict[str, Any]:
    """Read-only tool: return masked side-by-side purchase register and GSTR-2B records."""
    book = evidence.get("book_invoice")
    g2b = evidence.get("gstr2b_invoice")
    return {
        "book_invoice": {
            "supplier_gstin": book.get("supplier_gstin"),
            "supplier_name": mask_pan_in_text(str(book.get("supplier_name", ""))),
            "inv_no_raw": book.get("inv_no_raw"),
            "inv_no_norm": book.get("inv_no_norm"),
            "inv_date": str(book.get("inv_date")),
            "taxable": str(book.get("taxable")),
            "igst": str(book.get("igst")),
            "cgst": str(book.get("cgst")),
            "sgst": str(book.get("sgst")),
            "total": str(book.get("total")),
        }
        if book
        else None,
        "gstr2b_invoice": {
            "supplier_gstin": g2b.get("supplier_gstin"),
            "supplier_name": mask_pan_in_text(str(g2b.get("supplier_name", ""))),
            "inv_no_raw": g2b.get("inv_no_raw"),
            "inv_no_norm": g2b.get("inv_no_norm"),
            "inv_date": str(g2b.get("inv_date")),
            "taxable": str(g2b.get("taxable")),
            "igst": str(g2b.get("igst")),
            "cgst": str(g2b.get("cgst")),
            "sgst": str(g2b.get("sgst")),
            "total": str(g2b.get("total")),
        }
        if g2b
        else None,
    }


def validate_gstin_tool(gstin: str) -> dict[str, Any]:
    """Read-only tool: validate 15-char GSTIN format and mod-36 checksum."""
    res = validate_gstin(gstin)
    return {"gstin": res.normalized, "valid": res.valid, "reason": res.reason}


def get_vendor_history(evidence: dict[str, Any]) -> dict[str, Any]:
    """Read-only tool: inspect vendor filing history and mismatch count."""
    vendor = evidence.get("vendor") or {}
    return {
        "gstin": vendor.get("gstin", ""),
        "name": vendor.get("name", "Supplier"),
        "filing_history": vendor.get("filing_history", {}),
    }


def get_filing_pattern(evidence: dict[str, Any]) -> dict[str, Any]:
    """Read-only tool: summarize recent months filed vs unfiled."""
    history = (evidence.get("vendor") or {}).get("filing_history", {})
    months_unfiled = int(history.get("months_unfiled", 0))
    return {
        "months_unfiled": months_unfiled,
        "payment_hold_recommended": months_unfiled >= 2,
    }


def find_similar_invoices(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """Read-only tool: return nearby invoices from the same supplier/period provided in evidence."""
    return list(evidence.get("similar_invoices") or [])[:5]


def _clean_chunk_body(text: str, section: str) -> str:
    """Strip duplicated section heading prefix without truncating mid-sentence."""
    lines = text.splitlines()
    if lines and lines[0].strip() == section.strip():
        return "\n".join(lines[1:]).strip()
    return text.strip()


def _format_rag_hits(hits: list[RetrievedChunk]) -> list[dict[str, Any]]:
    if not hits:
        return [{"status": "not found in the knowledge base"}]
    return [
        {
            "source": h.source,
            "section": h.section,
            "excerpt": _clean_chunk_body(h.text, h.section),
            "score": h.score,
            "url": h.url,
        }
        for h in hits
    ]


def search_gst_rules(
    query: str,
    *,
    session: Optional[Session] = None,
    min_score: Optional[float] = None,
) -> list[dict[str, Any]]:
    """Read-only RAG tool: search shared public GST material in pgvector (tenant_id is None)."""
    if session is not None:
        hits = hybrid_search_db(
            session, query, tenant_id=None, scope="rules", top_k=4, min_score=min_score
        )
        return _format_rag_hits(hits)
    with SyncSessionLocal() as db:
        hits = hybrid_search_db(
            db, query, tenant_id=None, scope="rules", top_k=4, min_score=min_score
        )
        return _format_rag_hits(hits)


def search_client_sop(
    query: str,
    tenant_id: int,
    *,
    session: Optional[Session] = None,
    min_score: Optional[float] = None,
) -> list[dict[str, Any]]:
    """Read-only RAG tool: search tenant-specific SOP chunks in pgvector."""
    if session is not None:
        hits = hybrid_search_db(
            session, query, tenant_id=tenant_id, scope="sop", top_k=4, min_score=min_score
        )
        return _format_rag_hits(hits)
    with SyncSessionLocal() as db:
        hits = hybrid_search_db(
            db, query, tenant_id=tenant_id, scope="sop", top_k=4, min_score=min_score
        )
        return _format_rag_hits(hits)


async def asearch_gst_rules(
    session: AsyncSession,
    query: str,
    *,
    min_score: Optional[float] = None,
) -> list[dict[str, Any]]:
    """Async read-only RAG tool: search shared public GST material in pgvector."""
    hits = await ahybrid_search_db(
        session, query, tenant_id=None, scope="rules", top_k=4, min_score=min_score
    )
    return _format_rag_hits(hits)


async def asearch_client_sop(
    session: AsyncSession,
    query: str,
    tenant_id: int,
    *,
    min_score: Optional[float] = None,
) -> list[dict[str, Any]]:
    """Async read-only RAG tool: search tenant-specific SOP chunks in pgvector."""
    hits = await ahybrid_search_db(
        session, query, tenant_id=tenant_id, scope="sop", top_k=4, min_score=min_score
    )
    return _format_rag_hits(hits)


def get_vendor_contact(evidence: dict[str, Any]) -> dict[str, str]:
    """Read-only tool: fetch supplier name and email for drafting follow-up."""
    vendor = evidence.get("vendor") or {}
    book = evidence.get("book_invoice") or {}
    g2b = evidence.get("gstr2b_invoice") or {}
    name = vendor.get("name") or book.get("supplier_name") or g2b.get("supplier_name") or "Supplier Team"
    email = vendor.get("email") or "accounts@supplier.example"
    return {"name": str(name), "email": str(email)}


def get_email_template(root_cause: str) -> str:
    """Read-only tool: return structured email template by root cause."""
    templates = {
        "tax_split": (
            "Subject: GST Tax Head Verification — Invoice {inv_no}\n\n"
            "Dear {vendor_name} team,\n\n"
            "Invoice {inv_no} dated {inv_date} (Total Rs {total}) shows a tax-head difference between your GSTR-1/2B filing "
            "and our purchase register (IGST vs CGST+SGST). Please confirm the Place of Supply and let us know if an amendment is needed.\n\n"
            "Regards,\nAccounts Team"
        ),
        "supplier_not_filed": (
            "Subject: Missing Invoice in GSTR-2B — Invoice {inv_no}\n\n"
            "Dear {vendor_name} team,\n\n"
            "Invoice {inv_no} dated {inv_date} (Tax amount Rs {tax_amount}) is recorded in our purchase register but is not yet "
            "reflected in our GSTR-2B for {period}. Kindly file/upload the invoice in GSTR-1 so we can process ITC reconciliation.\n\n"
            "Regards,\nAccounts Team"
        ),
        "gstin_typo": (
            "Subject: GSTIN Verification Required — Invoice {inv_no}\n\n"
            "Dear {vendor_name} team,\n\n"
            "We noticed a GSTIN discrepancy for invoice {inv_no} dated {inv_date} between our books ({book_gstin}) and GSTR-2B ({g2b_gstin}). "
            "Please share the signed tax invoice copy so we can confirm the correct GSTIN.\n\n"
            "Regards,\nAccounts Team"
        ),
    }
    return templates.get(
        root_cause,
        (
            "Subject: GST Reconciliation Clarification — Invoice {inv_no}\n\n"
            "Dear {vendor_name} team,\n\n"
            "Please review invoice {inv_no} dated {inv_date} (Total Rs {total}) regarding: {explanation}\n"
            "Kindly confirm the details at your earliest convenience.\n\n"
            "Regards,\nAccounts Team"
        ),
    )


def get_reconciliation_stats(summary: dict[str, Any]) -> dict[str, Any]:
    """Fixed parameterized tool for Assistant chat."""
    return {
        "total_books": summary.get("total_books", 0),
        "total_2b": summary.get("total_2b", 0),
        "matched_exact": summary.get("matched_exact", 0),
        "matched_tolerance": summary.get("matched_tolerance", 0),
        "discrepancy_count": summary.get("discrepancy_count", 0),
        "itc_at_risk": summary.get("itc_at_risk", "0.00"),
        "by_type": summary.get("by_type", {}),
    }


def list_vendors_by_status(vendors: list[dict[str, Any]], min_months_unfiled: int = 1) -> list[dict[str, Any]]:
    """Fixed parameterized tool for Assistant chat."""
    results = []
    for v in vendors:
        unfiled = int((v.get("filing_history") or {}).get("months_unfiled", 0))
        if unfiled >= min_months_unfiled:
            results.append(
                {
                    "gstin": v.get("gstin"),
                    "name": v.get("name"),
                    "months_unfiled": unfiled,
                    "open_discrepancies": v.get("open_discrepancies", 0),
                    "amount_at_risk": v.get("amount_at_risk", "0.00"),
                }
            )
    results.sort(key=lambda x: (-x["months_unfiled"], x["name"]))
    return results
