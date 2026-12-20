import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from app.ai.agents.communicator import communicator_node
from app.ai.agents.investigator import investigator_node
from app.ai.agents.policy import policy_node
from app.ai.schemas import Diagnosis, EmailDraft
from app.core.config import get_settings
from app.db.session import SyncSessionLocal
from app.matching.engine import reconcile_invoices
from app.matching.stages import MatchConfig
from data_gen.generate import generate_dataset


def _coarse_category(disc_type: str) -> str:
    if disc_type in {"missing_in_2b", "duplicate"}:
        return "missing_in_2b"
    if disc_type == "missing_in_books":
        return "missing_in_books"
    return "mismatched"


def _build_similar(book: dict[str, Any] | None, all_books: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not book:
        return []
    gstin = book["supplier_gstin"]
    bid = book["id"]
    target_total = book["total"]
    cands = [
        b
        for b in all_books
        if b["supplier_gstin"] == gstin and b["id"] != bid
    ]
    cands.sort(key=lambda r: abs(r["total"] - target_total))
    out = []
    for c in cands[:5]:
        if target_total == 0 or abs(c["total"] - target_total) <= (target_total * 25 / 100):
            out.append(
                {
                    "id": c["id"],
                    "supplier_gstin": c["supplier_gstin"],
                    "inv_no_raw": c["inv_no_raw"],
                    "inv_no_norm": c["inv_no_norm"],
                    "inv_date": c["inv_date"].isoformat(),
                    "total": str(c["total"]),
                }
            )
    return out


def _per_class_metrics(confusion: dict[str, Counter]) -> dict[str, dict[str, Any]]:
    classes = sorted(set(confusion.keys()) | {p for row in confusion.values() for p in row.keys()})
    metrics: dict[str, dict[str, Any]] = {}
    for cls in classes:
        tp = confusion[cls][cls]
        fn = sum(v for k, v in confusion[cls].items() if k != cls)
        fp = sum(confusion[other][cls] for other in confusion if other != cls)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        metrics[cls] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "support": tp + fn,
        }
    return metrics


def evaluate_agent(
    *,
    mode: str = "fallback",
    sample_limit: int = 80,
    seed: int = 2026,
    noise_level: float = 0.25,
    delay_seconds: float = 0.0,
) -> dict[str, Any]:
    prev_provider = os.environ.get("LLM_PROVIDER")
    if mode == "fallback":
        os.environ["LLM_PROVIDER"] = "none"
    get_settings.cache_clear()

    if mode == "llm":
        s = get_settings()
        if s.LLM_PROVIDER.lower() == "none" or (not s.effective_llm_api_key and s.LLM_PROVIDER.lower() != "ollama"):
            raise RuntimeError("LLM mode requested, but no LLM provider/API key is configured.")

    try:
        ds = generate_dataset(num_invoices=600, seed=seed, noise_level=noise_level)
        res = reconcile_invoices(ds["book_rows"], ds["gstr2b_rows"], MatchConfig())

        books_by_id = {b["id"]: b for b in ds["book_rows"]}
        g2b_by_id = {g["id"]: g for g in ds["gstr2b_rows"]}
        labels_by_pair = {
            (lbl["book_id"], lbl["gstr2b_id"]): lbl["expected_root_cause"]
            for lbl in ds["labels"]
        }

        correct = 0
        schema_valid = 0
        fallback_count = 0
        total = 0
        latencies_ms: list[float] = []
        total_tokens = 0
        confusion: dict[str, Counter] = defaultdict(Counter)

        with SyncSessionLocal() as db:
            # Group labeled discrepancies by type and round-robin sample so small --limit covers all classes
            by_type: dict[str, list[Any]] = defaultdict(list)
            for disc in res.discrepancies:
                expected_rc = labels_by_pair.get((disc.book_id, disc.gstr2b_id))
                if not expected_rc or expected_rc == "none":
                    continue
                by_type[disc.type].append((disc, expected_rc))

            sampled: list[tuple[Any, str]] = []
            queues = [by_type[k] for k in sorted(by_type.keys())]
            idx = 0
            while len(sampled) < sample_limit:
                added = False
                for q in queues:
                    if idx < len(q):
                        sampled.append(q[idx])
                        added = True
                        if len(sampled) >= sample_limit:
                            break
                if not added:
                    break
                idx += 1

            for disc, expected_rc in sampled:
                total += 1
                book = books_by_id.get(disc.book_id)
                g2b = g2b_by_id.get(disc.gstr2b_id)
                t0 = time.perf_counter()
                state: dict[str, Any] = {
                    "discrepancy_id": total,
                    "tenant_id": 1,
                    "evidence": {
                        "coarse_category": _coarse_category(disc.type),
                        "period": "2026-10",
                        "book_invoice": book,
                        "gstr2b_invoice": g2b,
                        "vendor": {
                            "name": (book or g2b or {}).get("supplier_name", "Sample Vendor"),
                            "email": "accounts@vendor.in",
                            "filing_history": {"months_unfiled": 2 if disc.type == "missing_in_2b" else 0},
                        },
                        "similar_invoices": _build_similar(book, ds["book_rows"]),
                        "_db_session": db,
                    },
                    "tool_calls": [],
                    "step_count": 0,
                    "max_steps": 6,
                    "tokens": 0,
                }
                state.update(investigator_node(state))
                state.update(policy_node(state))
                state.update(communicator_node(state))
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                latencies_ms.append(elapsed_ms)
                if delay_seconds > 0:
                    time.sleep(delay_seconds)

                if state.get("used_fallback"):
                    fallback_count += 1
                total_tokens += int(state.get("tokens", 0))

                diag = state.get("diagnosis")
                draft_obj = state.get("email_draft_structured")
                draft_ok = isinstance(draft_obj, dict) and bool(EmailDraft.model_validate(draft_obj))
                if isinstance(diag, Diagnosis) and draft_ok:
                    schema_valid += 1
                    pred_rc = diag.root_cause.value
                else:
                    pred_rc = "invalid"

                confusion[expected_rc][pred_rc] += 1
                if pred_rc == expected_rc:
                    correct += 1

        return {
            "mode": mode,
            "seed": seed,
            "noise_level": noise_level,
            "total": total,
            "accuracy": round(correct / total, 4) if total else 0.0,
            "schema_validity": round(schema_valid / total, 4) if total else 0.0,
            "fallback_count": fallback_count,
            "avg_latency_ms": round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0,
            "avg_tokens": round(total_tokens / total, 1) if total else 0.0,
            "per_class": _per_class_metrics(confusion),
            "confusion": {k: dict(v) for k, v in confusion.items()},
        }
    finally:
        if prev_provider is None:
            os.environ.pop("LLM_PROVIDER", None)
        else:
            os.environ["LLM_PROVIDER"] = prev_provider
        get_settings.cache_clear()


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate AI agent root-cause classification & schema validity")
    parser.add_argument("--mode", choices=["fallback", "llm", "both"], default="fallback")
    parser.add_argument("--limit", type=int, default=80)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--noise-level", type=float, default=0.25)
    parser.add_argument("--min-accuracy", type=float, default=0.80)
    parser.add_argument("--min-schema-valid", type=float, default=0.99)
    parser.add_argument("--delay", type=float, default=0.0)
    parser.add_argument("--out-dir", type=Path, default=Path("evals/results"))
    args = parser.parse_args()

    modes = ["fallback", "llm"] if args.mode == "both" else [args.mode]
    args.out_dir.mkdir(parents=True, exist_ok=True)

    failed = False
    for m in modes:
        res = evaluate_agent(
            mode=m,
            sample_limit=args.limit,
            seed=args.seed,
            noise_level=args.noise_level,
            delay_seconds=args.delay if m == "llm" else 0.0,
        )
        out_path = args.out_dir / f"agent_eval_{m}.json"
        out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")

        print(f"\nAgent Evaluation [{m.upper()}] ({res['total']} items, seed={res['seed']}, noise={res['noise_level']})")
        print(f"Root-cause accuracy: {res['accuracy']:.4f}")
        print(f"Schema validity:     {res['schema_validity']:.4f}")
        print(f"Fallback count:      {res['fallback_count']} / {res['total']}")
        print(f"Avg latency (ms):    {res['avg_latency_ms']:.2f} | Avg tokens: {res['avg_tokens']}")

        if m == "llm" and res["fallback_count"] > 0:
            print(f"FAIL: LLM mode silently fell back {res['fallback_count']} time(s)", file=sys.stderr)
            failed = True
        if res["accuracy"] < args.min_accuracy or res["schema_validity"] < args.min_schema_valid:
            print(f"FAIL: [{m}] below threshold", file=sys.stderr)
            failed = True

    if failed:
        sys.exit(1)
    print("\nPASS: Agent evaluation meets targets")


if __name__ == "__main__":
    main()
