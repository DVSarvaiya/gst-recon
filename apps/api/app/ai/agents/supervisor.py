from app.ai.schemas import DiscrepancyGraphState, RootCause


def route_after_investigate(state: DiscrepancyGraphState) -> str:
    """
    Rule-based Supervisor router with step budget guard.
    - If step budget exceeded or root cause is UNKNOWN -> pause directly at human_review.
    - Otherwise proceed to policy_check to attach grounded GST rules / client SOP citations.
    """
    step_count = state.get("step_count", 0)
    max_steps = state.get("max_steps", 6)
    if step_count >= max_steps:
        return "human_review"

    diagnosis = state.get("diagnosis")
    if diagnosis is None or diagnosis.root_cause == RootCause.UNKNOWN:
        return "human_review"
    return "policy_check"


def route_after_policy(state: DiscrepancyGraphState) -> str:
    """Skip email drafting for internal-only items like rounding/duplicate if no vendor outreach needed."""
    diagnosis = state.get("diagnosis")
    if diagnosis and diagnosis.root_cause in {RootCause.ROUNDING, RootCause.DUPLICATE}:
        return "draft_email"  # generates concise internal note rather than supplier email
    return "draft_email"
