from app.ai.agents.communicator import communicator_node
from app.ai.agents.investigator import _parse_diagnosis_json, investigator_node
from app.ai.agents.policy import policy_node
from app.ai.agents.supervisor import route_after_investigate
from app.ai.schemas import Diagnosis, RootCause
from app.core.config import Settings


def test_agent_pipeline_produces_valid_diagnosis_citations_and_draft():
    state = {
        "discrepancy_id": 101,
        "tenant_id": 1,
        "evidence": {
            "discrepancy_type": "tax_split_mismatch",
            "period": "2026-10",
            "book_invoice": {
                "supplier_gstin": "24AAACS1234F1Z5",
                "supplier_name": "Sharma Fabrics",
                "inv_no_raw": "INV/0042",
                "inv_no_norm": "42",
                "inv_date": "2026-10-12",
                "taxable": "50000.00",
                "igst": "0.00",
                "cgst": "4500.00",
                "sgst": "4500.00",
                "total": "59000.00",
            },
            "gstr2b_invoice": {
                "supplier_gstin": "24AAACS1234F1Z5",
                "supplier_name": "Sharma Fabrics",
                "inv_no_raw": "INV-42",
                "inv_no_norm": "42",
                "inv_date": "2026-10-12",
                "taxable": "50000.00",
                "igst": "9000.00",
                "cgst": "0.00",
                "sgst": "0.00",
                "total": "59000.00",
            },
            "vendor": {"name": "Sharma Fabrics", "email": "accounts@sharma.in"},
        },
        "tool_calls": [],
        "step_count": 0,
        "max_steps": 6,
        "tokens": 0,
    }

    s1 = {**state, **investigator_node(state)}
    assert isinstance(s1["diagnosis"], Diagnosis)
    assert s1["diagnosis"].root_cause == RootCause.TAX_SPLIT
    assert route_after_investigate(s1) == "policy_check"

    s2 = {**s1, **policy_node(s1)}
    assert len(s2["diagnosis"].citations) >= 1

    s3 = {**s2, **communicator_node(s2)}
    assert "Sharma Fabrics" in s3["email_draft"]


def test_supervisor_routes_unknown_directly_to_human_review():
    diag = Diagnosis(
        root_cause=RootCause.UNKNOWN,
        confidence=0.4,
        explanation="Unclear",
        recommended_action="Review manually",
        citations=[],
    )
    assert route_after_investigate({"diagnosis": diag, "step_count": 1, "max_steps": 6}) == "human_review"


def test_provider_agnostic_llm_settings_and_json_fallback():
    groq_cfg = Settings(_env_file=None, LLM_PROVIDER="groq", LLM_API_KEY="gsk_test", LLM_MODEL="openai/gpt-oss-120b")
    assert groq_cfg.effective_llm_base_url == "https://api.groq.com/openai/v1"
    assert groq_cfg.effective_llm_api_key == "gsk_test"

    gemini_cfg = Settings(_env_file=None, LLM_PROVIDER="gemini", LLM_API_KEY="AIza_test")
    assert gemini_cfg.effective_llm_base_url == "https://generativelanguage.googleapis.com/v1beta/openai/"

    ollama_cfg = Settings(_env_file=None, LLM_PROVIDER="ollama")
    assert ollama_cfg.effective_llm_base_url == "http://localhost:11434/v1"

    raw = 'Here is the analysis:\n```json\n{"root_cause": "tax_split", "confidence": 0.91, "explanation": "IGST vs CGST", "recommended_action": "Verify POS", "citations": []}\n```'
    parsed = _parse_diagnosis_json(raw)
    assert parsed.root_cause == RootCause.TAX_SPLIT
    assert parsed.confidence == 0.91
