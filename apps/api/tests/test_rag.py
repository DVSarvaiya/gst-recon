from sqlalchemy import delete

from app.ai.rag.ingest import chunk_markdown_by_heading, embed_texts
from app.ai.rag.retriever import hybrid_search_db
from app.ai.tools.read_tools import search_gst_rules
from app.db.models import KbChunk, KbDocument, Tenant
from app.db.session import SyncSessionLocal


def test_tenant_isolation_and_scope_in_pgvector_db():
    with SyncSessionLocal() as db:
        t1 = Tenant(name="RAG Tenant One", gstin="24AAACT0001A1Z5")
        t2 = Tenant(name="RAG Tenant Two", gstin="27AAACT0002B1Z5")
        db.add_all([t1, t2])
        db.flush()

        doc_shared = KbDocument(
            tenant_id=None,
            title="Test Public Rule",
            source="test_rules.md",
            content="## Rule 36(4) Test\nITC requires invoice in GSTR-2B.",
        )
        doc_t1 = KbDocument(
            tenant_id=t1.id,
            title="T1 SOP",
            source="t1_sop.md",
            content="## SOP-T1\nTenant 1 holds payment after 2 months unfiled.",
        )
        doc_t2 = KbDocument(
            tenant_id=t2.id,
            title="T2 SOP",
            source="t2_sop.md",
            content="## SOP-T2 Secret\nTenant 2 secret discount approval rule.",
        )
        db.add_all([doc_shared, doc_t1, doc_t2])
        db.flush()

        created_doc_ids = [doc_shared.id, doc_t1.id, doc_t2.id]
        created_tenant_ids = [t1.id, t2.id]

        try:
            for doc in (doc_shared, doc_t1, doc_t2):
                chunks = chunk_markdown_by_heading(
                    doc.content, source=doc.source, tenant_id=doc.tenant_id
                )
                embs = embed_texts([c.text for c in chunks], batch_size=16)
                for c, emb in zip(chunks, embs):
                    db.add(
                        KbChunk(
                            document_id=doc.id,
                            tenant_id=doc.tenant_id,
                            source=c.source,
                            section=c.section,
                            text=c.text,
                            embedding=emb,
                        )
                    )
            db.commit()

            sop_hits_t1 = hybrid_search_db(
                db,
                "secret discount approval rule",
                tenant_id=t1.id,
                scope="sop",
                top_k=4,
                min_score=0.0,
            )
            assert all(h.tenant_id == t1.id for h in sop_hits_t1)
            assert not any("Tenant 2" in h.text for h in sop_hits_t1)

            rule_hits = hybrid_search_db(
                db,
                "secret discount approval rule",
                tenant_id=t1.id,
                scope="rules",
                top_k=4,
                min_score=0.0,
            )
            assert all(h.tenant_id is None for h in rule_hits)
            assert not any("Tenant 2" in h.text or "Tenant 1" in h.text for h in rule_hits)
        finally:
            db.execute(delete(KbChunk).where(KbChunk.document_id.in_(created_doc_ids)))
            db.execute(delete(KbDocument).where(KbDocument.id.in_(created_doc_ids)))
            db.execute(delete(Tenant).where(Tenant.id.in_(created_tenant_ids)))
            db.commit()


def test_paraphrase_retrieval_and_out_of_corpus_refusal_in_pgvector_db():
    with SyncSessionLocal() as db:
        # Uses seeded GST rules & Apex Trading Co SOP in test DB
        paraphrase_rules = hybrid_search_db(
            db,
            "Can a buyer claim tax credit when the seller forgot to report the bill in their monthly return?",
            tenant_id=1,
            scope="rules",
            top_k=4,
        )
        assert len(paraphrase_rules) >= 1
        assert any(
            "16(2)(aa)" in h.section or "36(4)" in h.section
            for h in paraphrase_rules
        )

        paraphrase_sop = hybrid_search_db(
            db,
            "How long must a supplier miss filings before we freeze their invoice payout?",
            tenant_id=1,
            scope="sop",
            top_k=4,
        )
        assert len(paraphrase_sop) >= 1
        assert any("SOP-1" in h.section for h in paraphrase_sop)

        ooc = search_gst_rules(
            "What is the capital city of Karnataka and its population?",
            session=db,
        )
        assert ooc == [{"status": "not found in the knowledge base"}]
