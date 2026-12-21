import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.ai.llm import get_chat_llm
from app.ai.rag.ingest import ensure_kb_chunks_embedded
from app.ai.rag.retriever import hybrid_search_db
from app.db.models import Tenant
from app.db.seed import seed_demo_workspace
from app.db.session import AsyncSessionLocal, SyncSessionLocal


async def _ensure_seeded_db() -> int:
    async with AsyncSessionLocal() as adb:
        await seed_demo_workspace(adb)
    with SyncSessionLocal() as sdb:
        ensure_kb_chunks_embedded(sdb)
        tenant = sdb.execute(select(Tenant).order_by(Tenant.id.asc()).limit(1)).scalar_one()
        return tenant.id


def _synthesize_grounded_answer(
    *,
    question: str,
    retrieved: list[dict[str, Any]],
    use_llm: bool,
) -> tuple[str, bool]:
    """Return (answer, used_fallback)."""
    if not retrieved:
        return "Not found in the knowledge base.", False

    if use_llm:
        llm = get_chat_llm()
        if llm is not None:
            prompt = (
                "Answer ONLY using the retrieved GST/SOP passages inside <context>. "
                "Cite the exact source and section name in your answer. "
                "If the retrieved passages do not answer the question, respond strictly with: "
                "'Not found in the knowledge base.'\n\n"
                f"Question: {question}\n"
                f"<context>{json.dumps(retrieved)}</context>"
            )
            try:
                resp = llm.invoke(prompt)
                text = str(resp.content if hasattr(resp, "content") else resp).strip()
                if text:
                    return text, False
            except Exception:
                pass

    # Deterministic grounded synthesis when running offline
    lines = [f"Based on {r['source']} ({r['section']}): {r['excerpt']}" for r in retrieved[:2]]
    return "\n".join(lines), use_llm


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u2011", "-")).strip().lower()


def _citations_grounded(answer: str, retrieved: list[dict[str, Any]]) -> bool:
    """Verify answer cites at least one retrieved source/section and no fabricated Section/Rule/SOP IDs."""
    if not retrieved:
        return "not found" in answer.lower()

    ans_lower = _norm_text(answer)
    valid_tokens = set()
    for r in retrieved:
        valid_tokens.add(_norm_text(r["source"]))
        valid_tokens.add(_norm_text(r["section"]))
        for ref in re.findall(r"(?:section\s+\d+|rule\s+\d+|sop-\d+|circular\s+\d+)", _norm_text(r["section"])):
            valid_tokens.add(ref)

    has_citation = any(tok in ans_lower for tok in valid_tokens)
    if not has_citation:
        return False

    # Check that any Section/Rule/SOP referenced in answer came from retrieved passages
    corpus_text = _norm_text(" ".join((r["section"] + " " + r["excerpt"]) for r in retrieved))
    mentioned_refs = re.findall(r"(?:section\s+\d+(?:\(\d+\))?|rule\s+\d+(?:\(\d+\))?|sop-\d+)", ans_lower)
    for ref in mentioned_refs:
        if ref not in corpus_text:
            return False
    return True


def evaluate_rag(*, mode: str = "fallback", split: str = "test", delay_seconds: float = 0.0) -> dict[str, Any]:
    tenant_id = asyncio.run(_ensure_seeded_db())
    seed_dir = Path(__file__).resolve().parents[1] / "data_gen" / "kb_seed"
    q_file = seed_dir / f"rag_{split}_questions.json"
    questions = json.loads(q_file.read_text(encoding="utf-8"))

    in_corpus = [q for q in questions if not q.get("out_of_corpus")]
    out_of_corpus = [q for q in questions if q.get("out_of_corpus")]

    hits = 0
    mrr_sum = 0.0
    para_hits = 0
    para_total = 0
    ooc_refused = 0
    gen_grounded = 0
    gen_ooc_refused = 0
    fallback_count = 0
    failures: list[dict[str, Any]] = []
    ooc_failures: list[dict[str, Any]] = []

    use_llm = mode == "llm"

    with SyncSessionLocal() as db:
        for item in in_corpus:
            scope = item.get("scope", "rules")
            retrieved = hybrid_search_db(
                db,
                item["question"],
                tenant_id=tenant_id,
                scope=scope,
                top_k=4,
            )
            sections = [r.section for r in retrieved]
            expected = item["expected_section"]

            rank = None
            for idx, sec in enumerate(sections, start=1):
                if sec == expected:
                    rank = idx
                    break

            if item.get("paraphrase"):
                para_total += 1
                if rank is not None:
                    para_hits += 1

            if rank is not None:
                hits += 1
                mrr_sum += 1.0 / rank
            else:
                failures.append(
                    {
                        "question": item["question"],
                        "paraphrase": bool(item.get("paraphrase")),
                        "expected": expected,
                        "got": sections,
                    }
                )

            ret_dicts = [
                {"source": r.source, "section": r.section, "excerpt": r.text, "score": r.score}
                for r in retrieved
            ]
            answer, used_fb = _synthesize_grounded_answer(
                question=item["question"], retrieved=ret_dicts, use_llm=use_llm
            )
            if used_fb:
                fallback_count += 1
            if ret_dicts and _citations_grounded(answer, ret_dicts):
                gen_grounded += 1
            if use_llm and ret_dicts and delay_seconds > 0:
                time.sleep(delay_seconds)

        for item in out_of_corpus:
            scope = item.get("scope", "rules")
            retrieved = hybrid_search_db(
                db,
                item["question"],
                tenant_id=tenant_id,
                scope=scope,
                top_k=4,
            )
            if not retrieved:
                ooc_refused += 1
            else:
                ooc_failures.append(
                    {
                        "question": item["question"],
                        "got": [(r.section, r.score) for r in retrieved],
                    }
                )

            ret_dicts = [
                {"source": r.source, "section": r.section, "excerpt": r.text, "score": r.score}
                for r in retrieved
            ]
            answer, used_fb = _synthesize_grounded_answer(
                question=item["question"], retrieved=ret_dicts, use_llm=use_llm
            )
            if used_fb:
                fallback_count += 1
            if "not found" in answer.lower():
                gen_ooc_refused += 1
            if use_llm and ret_dicts and delay_seconds > 0:
                time.sleep(delay_seconds)

    total_in = len(in_corpus)
    total_ooc = len(out_of_corpus)
    return {
        "mode": mode,
        "split": split,
        "in_corpus_total": total_in,
        "out_of_corpus_total": total_ooc,
        "retrieval": {
            "hits": hits,
            "hit_rate_at_4": round(hits / total_in, 4) if total_in else 0.0,
            "mrr": round(mrr_sum / total_in, 4) if total_in else 0.0,
            "paraphrase_hits": para_hits,
            "paraphrase_total": para_total,
            "paraphrase_hit_rate_at_4": round(para_hits / para_total, 4) if para_total else 0.0,
            "ooc_refused": ooc_refused,
            "ooc_refusal_rate": round(ooc_refused / total_ooc, 4) if total_ooc else 0.0,
        },
        "generation": {
            "citation_grounded_count": gen_grounded,
            "citation_grounding_rate": round(gen_grounded / total_in, 4) if total_in else 0.0,
            "ooc_refused_count": gen_ooc_refused,
            "ooc_generation_refusal_rate": round(gen_ooc_refused / total_ooc, 4) if total_ooc else 0.0,
            "fallback_count": fallback_count,
        },
        "retrieval_failures": failures,
        "ooc_retrieval_failures": ooc_failures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate pgvector RAG retrieval and grounded generation")
    parser.add_argument("--mode", choices=["fallback", "llm"], default="fallback")
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--min-hit-rate", type=float, default=0.85)
    parser.add_argument("--min-ooc-refusal", type=float, default=0.60)
    parser.add_argument("--delay", type=float, default=0.0)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    res = evaluate_rag(mode=args.mode, split=args.split, delay_seconds=args.delay if args.mode == "llm" else 0.0)
    out_path = args.out or Path(
        "evals/results/rag_eval.json" if args.split == "test" else "evals/results/rag_dev_eval.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")

    ret = res["retrieval"]
    gen = res["generation"]
    print(f"RAG Evaluation ({res['in_corpus_total']} in-corpus, {res['out_of_corpus_total']} out-of-corpus)")
    print(
        f"Retrieval: Hit-rate@4={ret['hit_rate_at_4']:.4f} ({ret['hits']}/{res['in_corpus_total']}) | "
        f"MRR={ret['mrr']:.4f} | Paraphrase@4={ret['paraphrase_hit_rate_at_4']:.4f} ({ret['paraphrase_hits']}/{ret['paraphrase_total']}) | "
        f"OOC Refusal={ret['ooc_refusal_rate']:.4f} ({ret['ooc_refused']}/{res['out_of_corpus_total']})"
    )
    print(
        f"Generation ({args.mode}): Citation Grounding={gen['citation_grounding_rate']:.4f} | "
        f"OOC Gen Refusal={gen['ooc_generation_refusal_rate']:.4f}"
    )

    if res["retrieval_failures"]:
        print("Retrieval misses:")
        for f in res["retrieval_failures"][:5]:
            print(f"  - Q: {f['question']} | Expected: {f['expected']} | Got: {f['got']}")

    if args.mode == "llm" and gen["fallback_count"] > 0:
        print(f"FAIL: LLM mode fell back {gen['fallback_count']} time(s)", file=sys.stderr)
        sys.exit(1)
    if ret["hit_rate_at_4"] < args.min_hit_rate or ret["ooc_refusal_rate"] < args.min_ooc_refusal:
        print("FAIL: RAG retrieval below threshold", file=sys.stderr)
        sys.exit(1)
    print("PASS: RAG evaluation meets targets")


if __name__ == "__main__":
    main()
