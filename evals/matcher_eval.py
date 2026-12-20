import argparse
import sys
from collections import Counter, defaultdict

from app.matching.engine import reconcile_invoices
from app.matching.stages import MatchConfig
from data_gen.generate import generate_dataset


def evaluate_matcher(num_invoices: int = 1500, seed: int = 42) -> dict:
    ds = generate_dataset(num_invoices=num_invoices, seed=seed)
    res = reconcile_invoices(ds["book_rows"], ds["gstr2b_rows"], MatchConfig())

    # Build predicted status per (book_id, gstr2b_id)
    pred_by_pair: dict[tuple[int | None, int | None], str] = {}
    for m in res.matches:
        pred_by_pair[(m.book_id, m.gstr2b_id)] = m.status
    for d in res.discrepancies:
        if d.type in {"missing_in_2b", "missing_in_books", "duplicate"}:
            pred_by_pair[(d.book_id, d.gstr2b_id)] = d.type

    # Map needs_review candidate_match cleanly for evaluation
    def normalize_pred(status: str) -> str:
        if status == "needs_review":
            return "candidate_match"
        return status

    tp = Counter()
    fp = Counter()
    fn = Counter()
    confusion: dict[str, Counter] = defaultdict(Counter)

    for lbl in ds["labels"]:
        key = (lbl["book_id"], lbl["gstr2b_id"])
        expected = lbl["expected_status"]
        predicted = normalize_pred(pred_by_pair.get(key, "unmatched"))
        confusion[expected][predicted] += 1
        if predicted == expected:
            tp[expected] += 1
        else:
            fn[expected] += 1
            fp[predicted] += 1

    classes = sorted(set(tp.keys()) | set(fn.keys()))
    per_class = {}
    total_tp = sum(tp.values())
    total_fp = sum(fp.values())
    total_fn = sum(fn.values())

    for cls in classes:
        c_tp = tp[cls]
        c_fp = fp[cls]
        c_fn = fn[cls]
        prec = c_tp / (c_tp + c_fp) if (c_tp + c_fp) else 0.0
        rec = c_tp / (c_tp + c_fn) if (c_tp + c_fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        per_class[cls] = {"precision": prec, "recall": rec, "f1": f1, "support": c_tp + c_fn}

    micro_prec = total_tp / (total_tp + total_fp) if (total_tp + total_fp) else 0.0
    micro_rec = total_tp / (total_tp + total_fn) if (total_tp + total_fn) else 0.0
    overall_f1 = (
        2 * micro_prec * micro_rec / (micro_prec + micro_rec)
        if (micro_prec + micro_rec)
        else 0.0
    )

    return {
        "overall_f1": overall_f1,
        "precision": micro_prec,
        "recall": micro_rec,
        "per_class": per_class,
        "confusion": {k: dict(v) for k, v in confusion.items()},
        "total_items": len(ds["labels"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate deterministic GST matching engine")
    parser.add_argument("--count", type=int, default=1500)
    parser.add_argument("--min-f1", type=float, default=0.97)
    args = parser.parse_args()

    report = evaluate_matcher(num_invoices=args.count)
    print(f"Matcher Evaluation ({report['total_items']} labelled items)")
    print(f"Overall Precision={report['precision']:.4f} Recall={report['recall']:.4f} F1={report['overall_f1']:.4f}")
    print("\nPer-class metrics:")
    for cls, m in report["per_class"].items():
        print(f"  {cls:24s} P={m['precision']:.3f} R={m['recall']:.3f} F1={m['f1']:.3f} (n={m['support']})")

    if report["overall_f1"] < args.min_f1:
        print(f"\nFAIL: Overall F1 {report['overall_f1']:.4f} < {args.min_f1:.4f}", file=sys.stderr)
        sys.exit(1)
    print(f"\nPASS: Overall F1 {report['overall_f1']:.4f} >= {args.min_f1:.4f}")


if __name__ == "__main__":
    main()
