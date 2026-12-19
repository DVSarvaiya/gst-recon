from typing import Any

from langgraph.graph import END, START, StateGraph

from app.ai.schemas import ChatGraphState
from app.ai.tools.read_tools import (
    get_reconciliation_stats,
    list_vendors_by_status,
    search_client_sop,
    search_gst_rules,
)


def route_and_answer(state: ChatGraphState, context_data: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Assistant chat graph node using fixed parameterized tools and RAG (no free-form text-to-SQL).
    """
    question = (state.get("question") or "").strip()
    q_lower = question.lower()
    tenant_id = int(state.get("tenant_id") or 1)
    data = context_data or {}

    tool_calls: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    parts: list[str] = []

    if any(k in q_lower for k in ("supplier", "vendor", "filed", "filing", "month")):
        vendors = list_vendors_by_status(data.get("vendors", []), min_months_unfiled=1)
        tool_calls.append({"tool": "list_vendors_by_status", "count": len(vendors)})
        if vendors:
            lines = [
                f"- **{v['name']}** (`{v['gstin']}`): {v['months_unfiled']} month(s) unfiled, "
                f"{v['open_discrepancies']} open item(s), Rs {v['amount_at_risk']} at risk"
                for v in vendors[:8]
            ]
            parts.append("Suppliers with pending GSTR-1/2B filings:\n" + "\n".join(lines))
        else:
            parts.append("All tracked suppliers are currently up to date on filings.")

    if any(k in q_lower for k in ("itc", "risk", "summary", "how many", "matched", "total", "status")):
        stats = get_reconciliation_stats(data.get("summary", {}))
        tool_calls.append({"tool": "get_reconciliation_stats", "status": "ok"})
        parts.append(
            f"Reconciliation summary: {stats['matched_exact']} exact matches, "
            f"{stats['matched_tolerance']} tolerance matches, {stats['discrepancy_count']} flagged items, "
            f"total ITC at risk Rs {stats['itc_at_risk']}."
        )

    sop_hits = search_client_sop(question, tenant_id=tenant_id, chunks=data.get("kb_chunks"))
    gst_hits = search_gst_rules(question, chunks=data.get("kb_chunks"))
    tool_calls.append({"tool": "search_client_sop", "hits": len(sop_hits)})
    tool_calls.append({"tool": "search_gst_rules", "hits": len(gst_hits)})

    valid_hits = [
        h for h in (sop_hits[:2] + gst_hits[:2]) if h.get("status") != "not found in the knowledge base"
    ]
    if valid_hits:
        citations.extend(valid_hits)
        parts.append(
            "Relevant rules & client SOP:\n"
            + "\n".join(f"- [{h['source']} | {h['section']}]: {h['excerpt'][:220]}..." for h in valid_hits)
        )
    elif not parts:
        parts.append("Not found in the knowledge base. Please refine your question or upload relevant SOPs.")

    parts.append("\n_Note: Reference material only, not tax advice; verify with a qualified professional._")

    return {
        "answer": "\n\n".join(parts),
        "tool_calls": tool_calls,
        "citations": citations,
        "referenced_discrepancy_ids": data.get("referenced_ids", []),
    }


def run_chat_query(
    *,
    tenant_id: int,
    period: str,
    question: str,
    context_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    graph = StateGraph(ChatGraphState)
    graph.add_node("answer_node", lambda s: route_and_answer(s, context_data=context_data))
    graph.add_edge(START, "answer_node")
    graph.add_edge("answer_node", END)
    app = graph.compile()
    return app.invoke({"tenant_id": tenant_id, "period": period, "question": question})
