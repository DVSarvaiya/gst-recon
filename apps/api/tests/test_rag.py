from app.ai.rag.ingest import chunk_markdown_by_heading
from app.ai.rag.retriever import hybrid_search_chunks


def test_tenant_isolation_in_rag_retrieval():
    shared = chunk_markdown_by_heading(
        "## Section 16(2)(aa)\nITC requires invoice in GSTR-2B.",
        source="gst_rules.md",
        tenant_id=None,
    )
    t1 = chunk_markdown_by_heading(
        "## SOP-1\nTenant 1 holds payment after 2 months unfiled.",
        source="t1_sop.md",
        tenant_id=1,
    )
    t2 = chunk_markdown_by_heading(
        "## SOP-99\nTenant 2 secret discount rule.",
        source="t2_sop.md",
        tenant_id=2,
    )
    corpus = shared + t1 + t2
    hits_t1 = hybrid_search_chunks("secret discount rule", corpus, tenant_id=1, top_k=4, min_score=0.05)
    assert all(h.tenant_id in (None, 1) for h in hits_t1)
    assert not any("Tenant 2" in h.text for h in hits_t1)
