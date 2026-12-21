import json
import re
from pathlib import Path


def build_readme_eval_section(results_dir: Path) -> str:
    matcher_path = results_dir / "matcher_eval.json"
    rag_path = results_dir / "rag_eval.json"
    agent_fb_path = results_dir / "agent_eval_fallback.json"
    agent_llm_path = results_dir / "agent_eval_llm.json"

    matcher = json.loads(matcher_path.read_text()) if matcher_path.exists() else {}
    rag = json.loads(rag_path.read_text()) if rag_path.exists() else {}
    agent_fb = json.loads(agent_fb_path.read_text()) if agent_fb_path.exists() else {}
    agent_llm = json.loads(agent_llm_path.read_text()) if agent_llm_path.exists() else None

    rows = [
        "| Suite | Scope | Target | Measured Result |",
        "| :--- | :--- | :--- | :--- |",
    ]
    if matcher:
        rows.append(
            f"| **Matcher Eval** (`evals/matcher_eval.py`) | "
            f"{matcher['total_items']} items (seed={matcher['seed']}, noise={matcher['noise_level']}) | "
            f"`F1 >= 0.90` | **P {matcher['precision']:.4f}, R {matcher['recall']:.4f}, F1 {matcher['overall_f1']:.4f}** "
            f"(Hard cases: {matcher.get('hard_case_accuracy', 'N/A')}) |"
        )
    if rag:
        ret = rag["retrieval"]
        gen = rag["generation"]
        split_label = rag.get("split", "test")
        rows.append(
            f"| **RAG Retrieval** (`evals/rag_eval.py`, `{split_label}` split via pgvector) | "
            f"{rag['in_corpus_total']} in-corpus ({ret['paraphrase_total']} paraphrases) + {rag['out_of_corpus_total']} out-of-corpus | "
            f"`Hit@4 >= 0.85` | **Hit@4 {ret['hit_rate_at_4']:.4f}, MRR {ret['mrr']:.4f}, "
            f"Paraphrase {ret['paraphrase_hit_rate_at_4']:.4f}, OOC Refusal {ret['ooc_refusal_rate']:.4f}** |"
        )
        rows.append(
            f"| **RAG Generation** (`evals/rag_eval.py`, `{rag['mode']}`) | "
            f"Citation grounding & OOC refusal (`{split_label}` split) | Grounded citations | "
            f"**Citation Grounding {gen['citation_grounding_rate']:.4f}, OOC Refusal {gen['ooc_generation_refusal_rate']:.4f}** |"
        )
    if agent_fb:
        rows.append(
            f"| **Agent Eval (Fallback)** (`evals/agent_eval.py`) | "
            f"{agent_fb['total']} items (seed={agent_fb['seed']}, noise={agent_fb['noise_level']}, no `discrepancy_type` hint) | "
            f"`Acc >= 0.80`, `Schema >= 0.99` | **Acc {agent_fb['accuracy']:.4f}, Schema {agent_fb['schema_validity']:.4f}, "
            f"Fallback {agent_fb['fallback_count']}/{agent_fb['total']}, Avg {agent_fb['avg_latency_ms']:.2f} ms** |"
        )
    if agent_llm:
        model_label = agent_llm.get("model", "LLM")
        target_tot = agent_llm.get("target_total", agent_llm["total"])
        count_label = (
            f"{agent_llm['total']} items"
            if agent_llm["total"] == target_tot
            else f"{agent_llm['total']}/{target_tot} cached items"
        )
        rows.append(
            f"| **Agent Eval (Live LLM: `{model_label}`)** (`evals/agent_eval.py`) | "
            f"{count_label} (seed={agent_llm['seed']}, noise={agent_llm['noise_level']}, no `discrepancy_type` hint) | "
            f"`Acc >= 0.80`, `Fallback = 0` | **Acc {agent_llm['accuracy']:.4f}, Schema {agent_llm['schema_validity']:.4f}, "
            f"Fallback {agent_llm['fallback_count']}/{agent_llm['total']}, Avg {agent_llm['avg_latency_ms']:.2f} ms, "
            f"{agent_llm['avg_tokens']} tok/item** |"
        )

    lines = ["\n".join(rows), ""]
    if matcher and matcher.get("per_class"):
        lines.append("<details>")
        lines.append(
            f"<summary>Matcher Eval Per-Class Breakdown ({matcher['total_items']} items, seed={matcher['seed']}, noise={matcher['noise_level']})</summary>"
        )
        lines.append("")
        lines.append("| Class | Precision | Recall | F1 | Support |")
        lines.append("| :--- | :---: | :---: | :---: | :---: |")
        for cls, m in matcher["per_class"].items():
            lines.append(
                f"| `{cls}` | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} | {m['support']} |"
            )
        lines.append("")
        lines.append("</details>")
        lines.append("")

    lines.append(
        "> **Limitations:** All matching and agent evaluations run on synthetic datasets rather than production taxpayer filings, "
        "with strict dev/held-out separation: matcher logic was developed on `seed=42` and evaluated on held-out `seed=2026` (`noise_level=0.25`), "
        "while `RAG_MIN_SIMILARITY=0.50` was calibrated on `data_gen/kb_seed/rag_dev_questions.json` and evaluated on held-out "
        "`data_gen/kb_seed/rag_test_questions.json`. Combined errors (simultaneous GSTIN typo and invoice format variation, or near-tolerance "
        "differences above Rs 5.00) surface as low-confidence **Needs Review** items requiring human confirmation, and GST-adjacent "
        "out-of-corpus queries can pass cosine retrieval before being refused during generation. Live LLM agent calls are persistently "
        "cached per item in `evals/results/agent_llm_cache.json` across free-tier daily caps so all 80 held-out items complete without repeating calls."
    )
    return "\n".join(lines)


def update_readme(readme_path: Path, results_dir: Path) -> None:
    content = readme_path.read_text(encoding="utf-8")
    section = build_readme_eval_section(results_dir)
    pattern = re.compile(
        r"<!-- EVAL_RESULTS_START -->.*?<!-- EVAL_RESULTS_END -->",
        flags=re.DOTALL,
    )
    replacement = f"<!-- EVAL_RESULTS_START -->\n{section}\n<!-- EVAL_RESULTS_END -->"
    if not pattern.search(content):
        raise ValueError("Markers <!-- EVAL_RESULTS_START --> / <!-- EVAL_RESULTS_END --> not found in README.md")
    readme_path.write_text(pattern.sub(replacement, content), encoding="utf-8")


if __name__ == "__main__":
    update_readme(Path("README.md"), Path("evals/results"))
    print("Updated README.md evaluation results from evals/results/*.json")
