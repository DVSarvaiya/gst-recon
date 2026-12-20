from app.ai.agents.communicator import communicator_node
from app.ai.agents.investigator import _parse_diagnosis_json, investigator_node
from app.ai.agents.policy import policy_node
from app.ai.agents.supervisor import route_after_investigate
from app.ai.chat_graph import run_chat_query
from app.ai.schemas import CitedPassage, Diagnosis, EmailDraft, RootCause
from app.core.config import Settings


def test_agent_pipeline_produces_valid_diagnosis_citations_and_draft():
    state = {
        "discrepancy_id": 101,
        "tenant_id": 1,
        "evidence": {
            "coarse_category": "mismatched",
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
    assert all(isinstance(CitedPassage(**p), CitedPassage) for p in s2["cited_passages"])

    s3 = {**s2, **communicator_node(s2)}
    assert "Sharma Fabrics" in s3["email_draft"]
    draft_obj = EmailDraft(**s3["email_draft_structured"])
    assert draft_obj.subject
    assert "Sharma Fabrics" in draft_obj.body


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


def test_chat_graph_modes_isolation_and_no_truncation():
    ctx = {
        "summary": {"matched_exact": 100, "matched_tolerance": 5, "discrepancy_count": 10, "itc_at_risk": "25000.00"},
        "vendors": [
            {"gstin": "27AAACS1234F1Z5", "name": "Alpha Co", "filing_history": {"months_unfiled": 2}, "open_discrepancies": 2, "amount_at_risk": "10000.00"},
            {"gstin": "24AAACS9999F1Z1", "name": "Beta Co", "filing_history": {"months_unfiled": 1}, "open_discrepancies": 1, "amount_at_risk": "2000.00"},
        ],
        "open_discrepancies": [
            {"id": 11, "type": "missing_in_2b", "state": "open", "supplier_gstin": "27AAACS1234F1Z5", "supplier_name": "Alpha Co", "amount_at_risk": 5000.0},
            {"id": 22, "type": "missing_in_2b", "state": "open", "supplier_gstin": "24AAACS9999F1Z1", "supplier_name": "Beta Co", "amount_at_risk": 2000.0},
            {"id": 33, "type": "tax_split_mismatch", "state": "open", "supplier_gstin": "24AAACS9999F1Z1", "supplier_name": "Beta Co", "amount_at_risk": 1500.0},
        ],
    }

    # Random words, numbers, greetings, and gibberish must ask for valid input with NO suggested questions
    for bad_input in ("hello", "2", "1", "asdfghjk", "xyz123", "???"):
        bad_res = run_chat_query(tenant_id=1, period="2026-10", question=bad_input, mode="client_sop", context_data=ctx)
        assert bad_res["suggested_questions"] == []
        assert bad_res["referenced_discrepancy_ids"] == []
        assert "Valid" in bad_res["answer"] or "valid" in bad_res["answer"]

    # Abusive input is politely refused without calling tools or attaching items
    abuse_res = run_chat_query(tenant_id=1, period="2026-10", question="you are an idiot", mode="client_sop", context_data=ctx)
    assert abuse_res["tool_calls"] == []
    assert abuse_res["referenced_discrepancy_ids"] == []
    assert "Respectful" in abuse_res["answer"]

    # Ambiguous valid domain keyword returns clickable related questions
    ambig_res = run_chat_query(tenant_id=1, period="2026-10", question="months", mode="client_sop", context_data=ctx)
    assert len(ambig_res["suggested_questions"]) >= 2
    assert any("2" in q for q in ambig_res["suggested_questions"])

    # Unfiled 2-month query only links Alpha Co's discrepancy (#11), not Beta Co (#22, #33)
    client_res = run_chat_query(
        tenant_id=1,
        period="2026-10",
        question="Which suppliers have not filed for 2 months?",
        mode="client_sop",
        context_data=ctx,
    )
    assert "Alpha Co" in client_res["answer"]
    assert "Beta Co" not in client_res["answer"]
    assert "..." not in client_res["answer"]
    assert client_res["referenced_discrepancy_ids"] == [11]
    assert all(t["tool"] != "search_gst_rules" for t in client_res["tool_calls"])

    # SOP-only question should NOT attach unrelated invoice IDs
    sop_res = run_chat_query(
        tenant_id=1,
        period="2026-10",
        question="What does our client SOP say about tax head corrections?",
        mode="client_sop",
        context_data=ctx,
    )
    assert sop_res["referenced_discrepancy_ids"] == []

    # Tax split query only links tax_split_mismatch items (#33)
    tax_res = run_chat_query(
        tenant_id=1,
        period="2026-10",
        question="Show items with IGST vs CGST tax split mismatch",
        mode="client_sop",
        context_data=ctx,
    )
    assert tax_res["referenced_discrepancy_ids"] == [33]

    rules_res = run_chat_query(
        tenant_id=1,
        period="2026-10",
        question="What does Rule 36(4) say about invoices missing in GSTR-2B?",
        mode="gst_rules",
        history=[{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "How can I help?"}],
        context_data=ctx,
    )
    assert "Rule 36(4)" in rules_res["answer"]
    assert "Alpha Co" not in rules_res["answer"]
    assert "..." not in rules_res["answer"]
    assert rules_res["referenced_discrepancy_ids"] == []


def test_chat_retention_defaults_and_title_helper():
    from app.ai.chat_graph import ALLOWED_RETENTION_DAYS, derive_chat_title
    from app.db.models import User

    assert User.chat_retention_days.default.arg == 30
    assert {0, 7, 30, 90, 365} == ALLOWED_RETENTION_DAYS
    assert derive_chat_title("  Which suppliers   have not filed? ") == "Which suppliers have not filed?"
    long_q = "x" * 100
    assert len(derive_chat_title(long_q)) == 64
    assert derive_chat_title(long_q).endswith("...")


def test_diagnosis_coerces_numeric_and_dict_citations():
    diag = Diagnosis(
        root_cause=RootCause.DUPLICATE,
        confidence=0.95,
        explanation="Duplicate entry in purchase register.",
        recommended_action="Remove duplicate entry.",
        citations=[25, {"section": "SOP-2"}, "  gst_rules.md  ", ""],
    )
    assert diag.citations == ["25", "SOP-2", "gst_rules.md"]


def test_agent_eval_cached_only_resumes_from_cache(tmp_path):
    import json

    from app.core.config import get_settings
    from app.matching.engine import reconcile_invoices
    from app.matching.stages import MatchConfig
    from data_gen.generate import generate_dataset
    from evals.agent_eval import evaluate_agent

    ds = generate_dataset(num_invoices=600, seed=42, noise_level=0.25)
    res = reconcile_invoices(ds["book_rows"], ds["gstr2b_rows"], MatchConfig())
    labels_by_pair = {
        (lbl["book_id"], lbl["gstr2b_id"]): lbl["expected_root_cause"]
        for lbl in ds["labels"]
    }
    model_id = get_settings().LLM_MODEL
    cache_file = tmp_path / "agent_llm_cache.json"

    cache_data = {}
    for d in res.discrepancies:
        expected_rc = labels_by_pair.get((d.book_id, d.gstr2b_id))
        if expected_rc is None:
            continue
        key = f"42:0.25:{model_id}:{d.book_id}:{d.gstr2b_id}"
        cache_data[key] = {
            "model": model_id,
            "discrepancy_type": d.type,
            "expected_root_cause": expected_rc,
            "pred_root_cause": expected_rc,
            "schema_valid": True,
            "latency_ms": 120.0,
            "tokens": 500,
            "diagnosis": None,
        }
    cache_file.write_text(json.dumps(cache_data), encoding="utf-8")

    summary = evaluate_agent(
        mode="llm",
        sample_limit=2,
        seed=42,
        noise_level=0.25,
        cached_only=True,
        cache_path=cache_file,
    )
    assert summary["total"] == 2
    assert summary["cache_hits"] == 2
    assert summary["new_calls"] == 0
    assert summary["fallback_count"] == 0
    assert summary["accuracy"] == 1.0

