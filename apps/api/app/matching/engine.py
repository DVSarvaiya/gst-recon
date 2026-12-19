from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.matching.scoring import compute_itc_at_risk
from app.matching.stages import DiscrepancyRecord, MatchConfig, MatchRecord, run_matching_stages


@dataclass
class ReconciliationResult:
    matches: list[MatchRecord]
    discrepancies: list[DiscrepancyRecord]
    summary: dict[str, Any]


def reconcile_invoices(
    book_rows: list[dict],
    gstr2b_rows: list[dict],
    config: MatchConfig | None = None,
) -> ReconciliationResult:
    """Execute full deterministic matching pipeline and summarize metrics."""
    cfg = config or MatchConfig()
    matches, discrepancies = run_matching_stages(book_rows, gstr2b_rows, cfg)

    status_counts = Counter(m.status for m in matches)
    disc_counts = Counter(d.type for d in discrepancies)
    itc_at_risk = compute_itc_at_risk(
        [{"amount_at_risk": d.amount_at_risk, "state": d.state} for d in discrepancies]
    )

    summary = {
        "total_books": len(book_rows),
        "total_2b": len(gstr2b_rows),
        "matched_exact": status_counts.get("matched", 0),
        "matched_tolerance": status_counts.get("matched_with_tolerance", 0),
        "needs_review": sum(1 for d in discrepancies if d.state == "needs_review"),
        "discrepancy_count": len(discrepancies),
        "by_type": dict(disc_counts),
        "itc_at_risk": str(itc_at_risk),
    }

    return ReconciliationResult(
        matches=matches,
        discrepancies=discrepancies,
        summary=summary,
    )
