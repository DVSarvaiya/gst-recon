import argparse
import sys
import time
from collections import Counter, defaultdict

from app.ai.agents.communicator import communicator_node
from app.ai.agents.investigator import investigator_node
from app.ai.agents.policy import policy_node
from app.ai.schemas import Diagnosis
from app.matching.engine import reconcile_invoices
from app.matching.stages import MatchConfig
from data_gen.generate import generate_dataset


def evaluate_agent(sample_limit: int = 80) -> dict:
    ds = generate_dataset(num_invoices=600, seed=42)
    res = reconcile_invoices(ds["book_rows"], ds["gstr2b_rows"], MatchConfig())

    books_by_id = {b["id"]: b for b in ds["book_rows"]}
    g2b_by_id = {g["id"]: g for g in ds["gstr2b_rows"]}
    labels_by_pair = {(lbl["book_id"], lbl["gstr2b_id"]): lbl["expected_root_cause"] for lbl in ds["labels"]}

    correct = 0
    schema_valid = 0
    total = 0
    latencies_ms = []
    confusion = defaultdict(Counter)

    for disc in res.discrepancies:
        expected_rc = labels_by_pair.get((disc.book_id, disc.gstr2b_id))
        if not expected_rc or expected_rc == "none":
            continue
        if total >= sample_limit:
            break

        total += 1
        t0 = time.perf_counter()
        state = {
            "discrepancy_id": total,
            "tenant_id": 1,
            "evidence": {
                "discrepancy_type": disc.type,
                "period": "2026-10",
                "book_invoice": books_by_id.get(disc.book_id),
                "gstr2b_invoice": g2b_by_id.get(disc.gstr2b_id),
                "vendor": {"name": "Sample Vendor", "email": "accounts@vendor.in", "filing_history": {"months_unfiled": 2 if disc.type == "missing_in_2b" else 0}},
            },
            "tool_calls": [],
            "step_count": 0,
            "max_steps": 6,
            "tokens": 0,
        }
        out1 = investigator_node(state)
        state.update(out1)
        out2 = policy_node(state)
        state.update(out2)
        out3 = communicator_node(state)
        state.update(out3)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)

        diag = state.get("diagnosis")
        if isinstance(diag, Diagnosis):
            schema_valid += 1
            pred_rc = diag.root_cause.value
        else:
            pred_rc = "invalid"

        confusion[expected_rc][pred_rc] += 1
        if pred_rc == expected_rc:
            correct += 1

    return {
        "total": total,
        "accuracy": correct / total if total else 0.0,
        "schema_validity": schema_valid / total if total else 0.0,
        "avg_latency_ms": sum(latencies_ms) / len(latencies_ms) if latencies_ms else 0.0,
        "confusion": {k: dict(v) for k, v in confusion.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate AI agent root-cause classification & schema validity")
    parser.add_argument("--limit", type=int, default=80)
    parser.add_argument("--min-accuracy", type=float, default=0.85)
    parser.add_argument("--min-schema-valid", type=float, default=0.99)
    args = parser.parse_args()

    res = evaluate_agent(sample_limit=args.limit)
    print(f"Agent Evaluation ({res['total']} flagged discrepancies)")
    print(f"Root-cause accuracy: {res['accuracy']:.4f}")
    print(f"Schema validity:     {res['schema_validity']:.4f}")
    print(f"Avg latency (ms):    {res['avg_latency_ms']:.2f}")

    if res["accuracy"] < args.min_accuracy or res["schema_validity"] < args.min_schema_valid:
        print("FAIL: Agent metrics below CI threshold", file=sys.stderr)
        sys.exit(1)
    print("PASS: Agent metrics meet CI targets")


if __name__ == "__main__":
    main()
