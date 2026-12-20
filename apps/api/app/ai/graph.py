from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.ai.agents.communicator import communicator_node
from app.ai.agents.investigator import investigator_node
from app.ai.agents.policy import policy_node
from app.ai.agents.supervisor import route_after_investigate
from app.ai.checkpointer import get_checkpointer
from app.ai.schemas import DiscrepancyGraphState


def human_review_node(state: DiscrepancyGraphState) -> dict[str, Any]:
    """Pause graph via LangGraph interrupt() until accountant approves, edits, or rejects."""
    diagnosis = state.get("diagnosis")
    payload = {
        "discrepancy_id": state.get("discrepancy_id"),
        "diagnosis": diagnosis.model_dump() if diagnosis else None,
        "cited_passages": state.get("cited_passages", []),
        "email_draft": state.get("email_draft", ""),
    }
    decision = interrupt(payload)
    return {"decision": decision}


def save_node(state: DiscrepancyGraphState) -> dict[str, Any]:
    """Terminal audit step after human approval decision is supplied."""
    return {
        "decision": state.get("decision"),
        "step_count": int(state.get("step_count", 0)) + 1,
    }


def build_discrepancy_graph(checkpointer=None):
    graph = StateGraph(DiscrepancyGraphState)
    graph.add_node("investigate", investigator_node)
    graph.add_node("policy_check", policy_node)
    graph.add_node("draft_email", communicator_node)
    graph.add_node("human_review", human_review_node)
    graph.add_node("save", save_node)

    graph.add_edge(START, "investigate")
    graph.add_conditional_edges(
        "investigate",
        route_after_investigate,
        {
            "policy_check": "policy_check",
            "human_review": "human_review",
        },
    )
    graph.add_edge("policy_check", "draft_email")
    graph.add_edge("draft_email", "human_review")
    graph.add_edge("human_review", "save")
    graph.add_edge("save", END)

    return graph.compile(checkpointer=checkpointer or get_checkpointer())


_compiled_graph = None


def init_discrepancy_graph(checkpointer=None):
    """Compile and cache the discrepancy graph once at startup."""
    global _compiled_graph
    _compiled_graph = build_discrepancy_graph(checkpointer=checkpointer)
    return _compiled_graph


def reset_discrepancy_graph() -> None:
    """Clear the cached compiled graph (used to simulate process restart in tests)."""
    global _compiled_graph
    _compiled_graph = None


def get_discrepancy_graph():
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_discrepancy_graph()
    return _compiled_graph


def resume_discrepancy_graph(thread_id: str, decision: dict[str, Any]) -> dict[str, Any]:
    """Resume a paused discrepancy workflow with the accountant's approval decision."""
    app = get_discrepancy_graph()
    config = {"configurable": {"thread_id": thread_id}}
    return app.invoke(Command(resume=decision), config=config)
