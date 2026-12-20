from typing import Any

from app.ai.schemas import CitedPassage, Diagnosis, DiscrepancyGraphState, RootCause
from app.ai.tools.read_tools import search_client_sop, search_gst_rules

ROOT_CAUSE_QUERIES = {
    RootCause.GSTIN_TYPO: "supplier GSTIN typo GSTR-1 amendment checksum",
    RootCause.INVOICE_FORMAT: "Rule 46 invoice number format slashes leading zeros",
    RootCause.ROUNDING: "Circular 183 rounding tolerance minor value differences",
    RootCause.TAX_SPLIT: "Place of Supply IGST vs CGST SGST tax head correction",
    RootCause.SUPPLIER_NOT_FILED: "Section 16(2)(aa) Rule 36(4) missing in GSTR-2B payment hold non-filing supplier",
    RootCause.PERIOD_MISMATCH: "Section 16(4) period mismatch time limit",
    RootCause.DUPLICATE: "Section 17(5) duplicate purchase entry reverse",
    RootCause.UNKNOWN: "unbooked invoice GSTR-2B GRN Section 16(2)(b)",
}


def policy_node(state: DiscrepancyGraphState) -> dict[str, Any]:
    """Policy (RAG) agent: attaches cited GST rules & tenant SOP passages from pgvector."""
    diagnosis = state.get("diagnosis")
    tenant_id = int(state.get("tenant_id") or 1)
    tool_calls = list(state.get("tool_calls") or [])

    if diagnosis is None:
        return {"cited_passages": [], "step_count": int(state.get("step_count", 0)) + 1}

    query = ROOT_CAUSE_QUERIES.get(diagnosis.root_cause, diagnosis.explanation)
    db_session = (state.get("evidence") or {}).get("_db_session")

    gst_hits = search_gst_rules(query, session=db_session)
    tool_calls.append({"tool": "search_gst_rules", "hits": len(gst_hits)})

    sop_hits = search_client_sop(query, tenant_id=tenant_id, session=db_session)
    tool_calls.append({"tool": "search_client_sop", "hits": len(sop_hits)})

    valid_passages = [
        CitedPassage(**h)
        for h in (gst_hits[:2] + sop_hits[:2])
        if h.get("status") != "not found in the knowledge base"
    ]

    if not valid_passages:
        citations = ["Not found in the knowledge base — verify against official CBIC notifications."]
    else:
        citations = [
            f"[{i}] {p.source} — {p.section}"
            for i, p in enumerate(valid_passages, start=1)
        ]

    updated_diagnosis = Diagnosis(
        root_cause=diagnosis.root_cause,
        confidence=diagnosis.confidence,
        explanation=diagnosis.explanation,
        recommended_action=diagnosis.recommended_action,
        citations=citations,
    )

    return {
        "diagnosis": updated_diagnosis,
        "cited_passages": [p.model_dump() for p in valid_passages],
        "tool_calls": tool_calls,
        "step_count": int(state.get("step_count", 0)) + 1,
    }
