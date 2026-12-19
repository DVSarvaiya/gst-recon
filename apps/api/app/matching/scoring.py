from decimal import Decimal
from typing import Iterable


def invoice_tax_amount(inv: dict) -> Decimal:
    """Total ITC / tax component on an invoice."""
    return (
        Decimal(str(inv.get("igst", 0)))
        + Decimal(str(inv.get("cgst", 0)))
        + Decimal(str(inv.get("sgst", 0)))
        + Decimal(str(inv.get("cess", 0)))
    )


def compute_itc_at_risk(discrepancies: Iterable[dict]) -> Decimal:
    """Sum of amount_at_risk across unresolved/open discrepancies."""
    total = Decimal("0.00")
    for disc in discrepancies:
        if disc.get("state") != "resolved":
            total += Decimal(str(disc.get("amount_at_risk", 0)))
    return total.quantize(Decimal("0.01"))


def fuzzy_match_confidence(similarity_score: float, amount_diff_pct: float, days_diff: int, max_days: int) -> float:
    """Compute calibrated confidence in [0.50, 0.96] for Stage 3 fuzzy invoice matches."""
    sim_factor = max(0.0, min(1.0, similarity_score / 100.0))
    amt_penalty = min(0.15, amount_diff_pct * 5.0)
    date_penalty = 0.0 if max_days <= 0 else min(0.10, (abs(days_diff) / max_days) * 0.08)
    raw = sim_factor - amt_penalty - date_penalty
    return round(max(0.50, min(0.96, raw)), 3)
