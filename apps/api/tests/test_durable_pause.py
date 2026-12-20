import uuid

from app.ai.checkpointer import close_postgres_checkpointer, init_postgres_checkpointer
from app.ai.graph import (
    init_discrepancy_graph,
    reset_discrepancy_graph,
    resume_discrepancy_graph,
)


def test_durable_pause_survives_restart():
    thread_id = f"item-test-{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": thread_id}}
    evidence = {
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
    }

    try:
        # Boot 1: start analysis until LangGraph interrupt() pauses at human_review
        saver1 = init_postgres_checkpointer()
        graph1 = init_discrepancy_graph(checkpointer=saver1)
        graph1.invoke(
            {
                "discrepancy_id": 9001,
                "tenant_id": 1,
                "evidence": evidence,
                "tool_calls": [],
                "step_count": 0,
                "max_steps": 6,
                "tokens": 0,
            },
            config=config,
        )
        snap_before = graph1.get_state(config)
        assert snap_before.next == ("human_review",)

        # Simulate API container restart: tear down compiled graph and ConnectionPool
        reset_discrepancy_graph()
        close_postgres_checkpointer()

        # Boot 2: brand-new ConnectionPool + PostgresSaver + newly compiled graph
        saver2 = init_postgres_checkpointer()
        graph2 = init_discrepancy_graph(checkpointer=saver2)
        snap_after = graph2.get_state(config)
        assert snap_after.next == ("human_review",)

        resumed = resume_discrepancy_graph(
            thread_id,
            {"action": "approve", "final_text": "Verified POS", "user_id": 1},
        )
        assert resumed["decision"]["action"] == "approve"
        assert resumed["decision"]["final_text"] == "Verified POS"

        snap_done = graph2.get_state(config)
        assert snap_done.next == ()
    finally:
        reset_discrepancy_graph()
        close_postgres_checkpointer()
