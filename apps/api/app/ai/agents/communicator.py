from decimal import Decimal
from typing import Any

from app.ai.schemas import DiscrepancyGraphState, RootCause
from app.ai.tools.read_tools import get_email_template, get_vendor_contact


def communicator_node(state: DiscrepancyGraphState) -> dict[str, Any]:
    """Communicator agent: drafts editable vendor email or internal note. Never auto-sends."""
    diagnosis = state.get("diagnosis")
    evidence = state.get("evidence") or {}
    tool_calls = list(state.get("tool_calls") or [])

    if diagnosis is None:
        return {"email_draft": "", "step_count": int(state.get("step_count", 0)) + 1}

    book = evidence.get("book_invoice") or {}
    g2b = evidence.get("gstr2b_invoice") or {}
    inv_no = book.get("inv_no_raw") or g2b.get("inv_no_raw") or "N/A"
    inv_date = str(book.get("inv_date") or g2b.get("inv_date") or "N/A")
    total = str(book.get("total") or g2b.get("total") or "0.00")
    tax_amount = str(
        Decimal(str(book.get("igst", 0)))
        + Decimal(str(book.get("cgst", 0)))
        + Decimal(str(book.get("sgst", 0)))
    )

    if diagnosis.root_cause in {RootCause.ROUNDING, RootCause.DUPLICATE, RootCause.INVOICE_FORMAT}:
        draft = (
            f"[Internal Accountant Note — No Supplier Email Needed]\n"
            f"Invoice {inv_no} ({inv_date}): {diagnosis.explanation}\n"
            f"Action: {diagnosis.recommended_action}"
        )
    else:
        contact = get_vendor_contact(evidence)
        tool_calls.append({"tool": "get_vendor_contact", "email": contact["email"]})
        template = get_email_template(diagnosis.root_cause.value)
        tool_calls.append({"tool": "get_email_template", "root_cause": diagnosis.root_cause.value})
        draft = template.format(
            inv_no=inv_no,
            inv_date=inv_date,
            total=total,
            tax_amount=tax_amount,
            period=evidence.get("period", "current period"),
            vendor_name=contact["name"],
            book_gstin=book.get("supplier_gstin", "N/A"),
            g2b_gstin=g2b.get("supplier_gstin", "N/A"),
            explanation=diagnosis.explanation,
        )

    return {
        "email_draft": draft,
        "tool_calls": tool_calls,
        "step_count": int(state.get("step_count", 0)) + 1,
    }
