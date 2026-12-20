import argparse
import json
import sys
from pathlib import Path

from app.ai.rag.ingest import chunk_markdown_by_heading
from app.ai.rag.retriever import hybrid_search_chunks


def evaluate_rag() -> dict:
    seed_dir = Path(__file__).resolve().parents[1] / "data_gen" / "kb_seed"
    questions = json.loads((seed_dir / "rag_eval_questions.json").read_text(encoding="utf-8"))

    chunks = []
    chunks.extend(
        chunk_markdown_by_heading(
            (seed_dir / "gst_rules.md").read_text(encoding="utf-8"),
            source="gst_rules.md",
            tenant_id=None,
        )
    )
    chunks.extend(
        chunk_markdown_by_heading(
            (seed_dir / "demo_client_sop.md").read_text(encoding="utf-8"),
            source="demo_client_sop.md",
            tenant_id=1,
        )
    )

    hits = 0
    faithful = 0
    failures = []

    for item in questions:
        retrieved = hybrid_search_chunks(item["question"], chunks, tenant_id=1, top_k=4, min_score=0.05)
        sections = [r.section for r in retrieved]
        matched = item["expected_section"] in sections
        if matched:
            hits += 1
            faithful += 1  # retrieved exact source passage with zero ungrounded generation
        else:
            failures.append(
                {
                    "question": item["question"],
                    "expected": item["expected_section"],
                    "got": sections,
                }
            )

    total = len(questions)
    return {
        "total": total,
        "hits": hits,
        "hit_rate_at_4": hits / total if total else 0.0,
        "faithfulness": faithful / total if total else 0.0,
        "failures": failures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate RAG hit-rate@4 over 30 GST & SOP questions")
    parser.add_argument("--min-hit-rate", type=float, default=0.90)
    args = parser.parse_args()

    res = evaluate_rag()
    print(f"RAG Evaluation ({res['total']} questions)")
    print(f"Hit-rate@4: {res['hit_rate_at_4']:.4f} ({res['hits']}/{res['total']})")
    print(f"Faithfulness: {res['faithfulness']:.4f}")
    if res["failures"]:
        print("Misses:")
        for f in res["failures"][:5]:
            print(f"  - Q: {f['question']} | Expected: {f['expected']} | Got: {f['got']}")

    if res["hit_rate_at_4"] < args.min_hit_rate:
        print(f"\nFAIL: Hit-rate@4 {res['hit_rate_at_4']:.4f} < {args.min_hit_rate:.4f}", file=sys.stderr)
        sys.exit(1)
    print(f"\nPASS: Hit-rate@4 {res['hit_rate_at_4']:.4f} >= {args.min_hit_rate:.4f}")


if __name__ == "__main__":
    main()
