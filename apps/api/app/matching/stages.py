from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Optional

try:
    from rapidfuzz import fuzz
    from rapidfuzz.distance import Levenshtein
except ImportError:  # pragma: no cover - fallback when rapidfuzz isn't installed
    from difflib import SequenceMatcher

    class _FallbackFuzz:
        @staticmethod
        def ratio(a: str, b: str) -> float:
            return SequenceMatcher(None, a, b).ratio() * 100.0

    class _FallbackLevenshtein:
        @staticmethod
        def distance(a: str, b: str) -> int:
            if len(a) != len(b):
                return abs(len(a) - len(b)) + sum(x != y for x, y in zip(a, b))
            return sum(x != y for x, y in zip(a, b))

    fuzz = _FallbackFuzz()
    Levenshtein = _FallbackLevenshtein()

from app.matching.scoring import fuzzy_match_confidence, invoice_tax_amount


@dataclass
class MatchConfig:
    tolerance_amount: Decimal = Decimal("5.00")
    date_window_days: int = 5
    fuzzy_invoice_threshold: float = 90.0
    confidence_threshold: float = 0.80


@dataclass
class MatchRecord:
    book_id: Optional[int]
    gstr2b_id: Optional[int]
    stage: str
    confidence: float
    status: str


@dataclass
class DiscrepancyRecord:
    type: str
    book_id: Optional[int]
    gstr2b_id: Optional[int]
    match_index: Optional[int]
    amount_at_risk: Decimal
    confidence: float
    state: str
    details: dict[str, Any] = field(default_factory=dict)


def _date_diff_days(d1: date, d2: date) -> int:
    return abs((d1 - d2).days)


def _tax_heads_agree(book: dict, gstr2b: dict, tolerance: Decimal) -> bool:
    return (
        abs(Decimal(str(book["igst"])) - Decimal(str(gstr2b["igst"]))) <= tolerance
        and abs(Decimal(str(book["cgst"])) - Decimal(str(gstr2b["cgst"]))) <= tolerance
        and abs(Decimal(str(book["sgst"])) - Decimal(str(gstr2b["sgst"]))) <= tolerance
    )


def _is_tax_split_diff(book: dict, gstr2b: dict) -> bool:
    book_igst = Decimal(str(book["igst"]))
    book_cs = Decimal(str(book["cgst"])) + Decimal(str(book["sgst"]))
    g2b_igst = Decimal(str(gstr2b["igst"]))
    g2b_cs = Decimal(str(gstr2b["cgst"])) + Decimal(str(gstr2b["sgst"]))
    return (book_igst > 0 and g2b_igst == 0 and g2b_cs > 0) or (
        g2b_igst > 0 and book_igst == 0 and book_cs > 0
    )


def _is_consecutive_serial_pair(inv_a: str, inv_b: str) -> bool:
    """
    Detect distinct sequential invoice numbers (e.g. TRP2610001 vs TRP2610002)
    so fuzzy matching does not falsely pair consecutive bills of identical value.
    """
    import re

    ma = re.fullmatch(r"^(.*?)(\d+)$", inv_a)
    mb = re.fullmatch(r"^(.*?)(\d+)$", inv_b)
    if not ma or not mb:
        return False
    prefix_a, digits_a = ma.groups()
    prefix_b, digits_b = mb.groups()
    if prefix_a != prefix_b or len(digits_a) != len(digits_b):
        return False
    return 1 <= abs(int(digits_a) - int(digits_b)) <= 2


def run_matching_stages(
    book_rows: list[dict],
    gstr2b_rows: list[dict],
    config: MatchConfig,
) -> tuple[list[MatchRecord], list[DiscrepancyRecord]]:
    """Run deterministic 6-stage matching with strict one-to-one pairing."""
    used_books: set[int] = set()
    used_2b: set[int] = set()
    matches: list[MatchRecord] = []
    discrepancies: list[DiscrepancyRecord] = []

    books_by_id = {r["id"]: r for r in book_rows}

    # Index 2B rows by (gstin, inv_no_norm) for fast O(1) lookup in exact/tolerance/tax-split
    g2b_by_key: dict[tuple[str, str], list[dict]] = {}
    for g in gstr2b_rows:
        g2b_by_key.setdefault((g["supplier_gstin"], g["inv_no_norm"]), []).append(g)

    # Stage 1: Exact match
    for b in book_rows:
        if b["id"] in used_books:
            continue
        candidates = g2b_by_key.get((b["supplier_gstin"], b["inv_no_norm"]), [])
        for g in candidates:
            if g["id"] in used_2b:
                continue
            if (
                b["inv_date"] == g["inv_date"]
                and Decimal(str(b["taxable"])) == Decimal(str(g["taxable"]))
                and Decimal(str(b["igst"])) == Decimal(str(g["igst"]))
                and Decimal(str(b["cgst"])) == Decimal(str(g["cgst"]))
                and Decimal(str(b["sgst"])) == Decimal(str(g["sgst"]))
                and Decimal(str(b["total"])) == Decimal(str(g["total"]))
            ):
                used_books.add(b["id"])
                used_2b.add(g["id"])
                matches.append(
                    MatchRecord(
                        book_id=b["id"],
                        gstr2b_id=g["id"],
                        stage="exact",
                        confidence=1.0,
                        status="matched",
                    )
                )
                break

    # Stage 2: Tolerance match (same GSTIN + inv_no_norm, within date window, tax heads agree)
    # Within tolerance_amount -> open (confidence 0.96); just over (<= 2x tolerance and <= 1%) -> needs_review (0.76)
    extended_tol = config.tolerance_amount * Decimal("2")
    for b in book_rows:
        if b["id"] in used_books:
            continue
        candidates = g2b_by_key.get((b["supplier_gstin"], b["inv_no_norm"]), [])
        for g in candidates:
            if g["id"] in used_2b:
                continue
            b_total = Decimal(str(b["total"]))
            g_total = Decimal(str(g["total"]))
            total_diff = abs(b_total - g_total)
            days_diff = _date_diff_days(b["inv_date"], g["inv_date"])
            if days_diff > config.date_window_days:
                continue
            within_strict = total_diff <= config.tolerance_amount and _tax_heads_agree(
                b, g, config.tolerance_amount
            )
            denom = max(b_total, g_total, Decimal("1.00"))
            within_extended = (
                not within_strict
                and total_diff <= extended_tol
                and float(total_diff / denom) <= 0.01
                and _tax_heads_agree(b, g, extended_tol)
            )
            if within_strict or within_extended:
                used_books.add(b["id"])
                used_2b.add(g["id"])
                conf = 0.96 if within_strict else 0.76
                state = "open" if conf >= config.confidence_threshold else "needs_review"
                m_idx = len(matches)
                matches.append(
                    MatchRecord(
                        book_id=b["id"],
                        gstr2b_id=g["id"],
                        stage="tolerance",
                        confidence=conf,
                        status="matched_with_tolerance",
                    )
                )
                discrepancies.append(
                    DiscrepancyRecord(
                        type="rounding",
                        book_id=b["id"],
                        gstr2b_id=g["id"],
                        match_index=m_idx,
                        amount_at_risk=total_diff,
                        confidence=conf,
                        state=state,
                        details={
                            "book_total": str(b["total"]),
                            "gstr2b_total": str(g["total"]),
                            "diff": str(total_diff),
                            "within_strict_tolerance": within_strict,
                        },
                    )
                )
                break

    # Stage 5 check early for same GSTIN + inv_no_norm with tax split mismatch before fuzzy stages
    for b in book_rows:
        if b["id"] in used_books:
            continue
        candidates = g2b_by_key.get((b["supplier_gstin"], b["inv_no_norm"]), [])
        for g in candidates:
            if g["id"] in used_2b:
                continue
            total_diff = abs(Decimal(str(b["total"])) - Decimal(str(g["total"])))
            days_diff = _date_diff_days(b["inv_date"], g["inv_date"])
            if (
                total_diff <= config.tolerance_amount
                and days_diff <= config.date_window_days
                and _is_tax_split_diff(b, g)
            ):
                used_books.add(b["id"])
                used_2b.add(g["id"])
                m_idx = len(matches)
                matches.append(
                    MatchRecord(
                        book_id=b["id"],
                        gstr2b_id=g["id"],
                        stage="tax_split",
                        confidence=0.92,
                        status="tax_split_mismatch",
                    )
                )
                discrepancies.append(
                    DiscrepancyRecord(
                        type="tax_split_mismatch",
                        book_id=b["id"],
                        gstr2b_id=g["id"],
                        match_index=m_idx,
                        amount_at_risk=invoice_tax_amount(b),
                        confidence=0.92,
                        state="open",
                        details={
                            "book_igst": str(b["igst"]),
                            "book_cgst_sgst": str(Decimal(str(b["cgst"])) + Decimal(str(b["sgst"]))),
                            "gstr2b_igst": str(g["igst"]),
                            "gstr2b_cgst_sgst": str(Decimal(str(g["cgst"])) + Decimal(str(g["sgst"]))),
                        },
                    )
                )
                break

    # Period mismatch check: same GSTIN + inv_no_norm + amount, but date diff > date_window_days
    for b in book_rows:
        if b["id"] in used_books:
            continue
        candidates = g2b_by_key.get((b["supplier_gstin"], b["inv_no_norm"]), [])
        for g in candidates:
            if g["id"] in used_2b:
                continue
            total_diff = abs(Decimal(str(b["total"])) - Decimal(str(g["total"])))
            days_diff = _date_diff_days(b["inv_date"], g["inv_date"])
            if total_diff <= config.tolerance_amount and days_diff > config.date_window_days:
                used_books.add(b["id"])
                used_2b.add(g["id"])
                m_idx = len(matches)
                matches.append(
                    MatchRecord(
                        book_id=b["id"],
                        gstr2b_id=g["id"],
                        stage="period_check",
                        confidence=0.89,
                        status="period_mismatch",
                    )
                )
                discrepancies.append(
                    DiscrepancyRecord(
                        type="period_mismatch",
                        book_id=b["id"],
                        gstr2b_id=g["id"],
                        match_index=m_idx,
                        amount_at_risk=invoice_tax_amount(b),
                        confidence=0.89,
                        state="open",
                        details={
                            "book_date": b["inv_date"].isoformat(),
                            "gstr2b_date": g["inv_date"].isoformat(),
                            "days_diff": days_diff,
                        },
                    )
                )
                break

    # Stage 3: Fuzzy invoice number (same GSTIN, rapidfuzz >= 90, amount within 1%, date within window)
    unmatched_2b_by_gstin: dict[str, list[dict]] = {}
    for g in gstr2b_rows:
        if g["id"] not in used_2b:
            unmatched_2b_by_gstin.setdefault(g["supplier_gstin"], []).append(g)

    for b in book_rows:
        if b["id"] in used_books:
            continue
        best_g: Optional[dict] = None
        best_conf = 0.0
        best_sim = 0.0
        for g in unmatched_2b_by_gstin.get(b["supplier_gstin"], []):
            if g["id"] in used_2b:
                continue
            days_diff = _date_diff_days(b["inv_date"], g["inv_date"])
            if days_diff > config.date_window_days:
                continue
            b_total = Decimal(str(b["total"]))
            g_total = Decimal(str(g["total"]))
            denom = max(b_total, g_total, Decimal("1.00"))
            amt_diff_pct = float(abs(b_total - g_total) / denom)
            if amt_diff_pct > 0.01:
                continue

            if b["inv_no_norm"] == g["inv_no_norm"] and b["inv_no_raw"].upper() == g["inv_no_raw"].upper():
                continue
            if _is_consecutive_serial_pair(b["inv_no_norm"], g["inv_no_norm"]):
                continue

            sim_norm = float(fuzz.ratio(b["inv_no_norm"], g["inv_no_norm"]))
            sim_raw = float(fuzz.ratio(b["inv_no_raw"].upper(), g["inv_no_raw"].upper()))
            sim = max(sim_norm, sim_raw)
            if sim >= config.fuzzy_invoice_threshold:
                conf = fuzzy_match_confidence(sim, amt_diff_pct, days_diff, config.date_window_days)
                if conf > best_conf:
                    best_conf = conf
                    best_g = g
                    best_sim = sim

        if best_g is not None:
            used_books.add(b["id"])
            used_2b.add(best_g["id"])
            needs_human_review = best_conf < config.confidence_threshold
            m_idx = len(matches)
            matches.append(
                MatchRecord(
                    book_id=b["id"],
                    gstr2b_id=best_g["id"],
                    stage="fuzzy_invoice",
                    confidence=best_conf,
                    status="needs_review" if needs_human_review else "candidate_match",
                )
            )
            discrepancies.append(
                DiscrepancyRecord(
                    type="invoice_format",
                    book_id=b["id"],
                    gstr2b_id=best_g["id"],
                    match_index=m_idx,
                    amount_at_risk=Decimal("0.00") if not needs_human_review else invoice_tax_amount(b),
                    confidence=best_conf,
                    state="needs_review" if needs_human_review else "open",
                    details={
                        "book_inv_no": b["inv_no_raw"],
                        "gstr2b_inv_no": best_g["inv_no_raw"],
                        "similarity": round(best_sim, 2),
                    },
                )
            )

    # Stage 4: Fuzzy GSTIN (exact inv_no_norm first, then fuzzy inv_no_norm fallback; GSTIN differs by 1 to 2 chars)
    unmatched_2b_by_inv: dict[str, list[dict]] = {}
    unmatched_2b_all: list[dict] = []
    for g in gstr2b_rows:
        if g["id"] not in used_2b:
            unmatched_2b_by_inv.setdefault(g["inv_no_norm"], []).append(g)
            unmatched_2b_all.append(g)

    for b in book_rows:
        if b["id"] in used_books:
            continue
        best_g = None
        best_dist = 99
        best_fuzzy_inv = False
        for g in unmatched_2b_by_inv.get(b["inv_no_norm"], []):
            if g["id"] in used_2b:
                continue
            total_diff = abs(Decimal(str(b["total"])) - Decimal(str(g["total"])))
            days_diff = _date_diff_days(b["inv_date"], g["inv_date"])
            if total_diff > config.tolerance_amount or days_diff > config.date_window_days:
                continue
            dist = Levenshtein.distance(b["supplier_gstin"], g["supplier_gstin"])
            if 1 <= dist <= 2 and dist < best_dist:
                best_dist = dist
                best_g = g

        # Fallback: combined GSTIN typo + invoice number format variation
        if best_g is None:
            for g in unmatched_2b_all:
                if g["id"] in used_2b:
                    continue
                total_diff = abs(Decimal(str(b["total"])) - Decimal(str(g["total"])))
                days_diff = _date_diff_days(b["inv_date"], g["inv_date"])
                if total_diff > config.tolerance_amount or days_diff > config.date_window_days:
                    continue
                if _is_consecutive_serial_pair(b["inv_no_norm"], g["inv_no_norm"]):
                    continue
                dist = Levenshtein.distance(b["supplier_gstin"], g["supplier_gstin"])
                if 1 <= dist <= 2:
                    sim = max(
                        float(fuzz.ratio(b["inv_no_norm"], g["inv_no_norm"])),
                        float(fuzz.ratio(b["inv_no_raw"].upper(), g["inv_no_raw"].upper())),
                    )
                    if sim >= config.fuzzy_invoice_threshold and dist < best_dist:
                        best_dist = dist
                        best_g = g
                        best_fuzzy_inv = True

        if best_g is not None:
            used_books.add(b["id"])
            used_2b.add(best_g["id"])
            if best_fuzzy_inv:
                conf = 0.76
            else:
                conf = 0.88 if best_dist == 1 else 0.78
            needs_human_review = conf < config.confidence_threshold
            m_idx = len(matches)
            matches.append(
                MatchRecord(
                    book_id=b["id"],
                    gstr2b_id=best_g["id"],
                    stage="fuzzy_gstin",
                    confidence=conf,
                    status="probable_gstin_typo",
                )
            )
            discrepancies.append(
                DiscrepancyRecord(
                    type="probable_gstin_typo",
                    book_id=b["id"],
                    gstr2b_id=best_g["id"],
                    match_index=m_idx,
                    amount_at_risk=invoice_tax_amount(b),
                    confidence=conf,
                    state="needs_review" if needs_human_review else "open",
                    details={
                        "book_gstin": b["supplier_gstin"],
                        "gstr2b_gstin": best_g["supplier_gstin"],
                        "edit_distance": best_dist,
                        "combined_invoice_format": best_fuzzy_inv,
                    },
                )
            )

    # Stage 6: Leftovers (duplicate in books, missing in 2B, missing in books)
    seen_book_keys: set[tuple[str, str]] = set()
    for bid in used_books:
        b = books_by_id[bid]
        seen_book_keys.add((b["supplier_gstin"], b["inv_no_norm"]))

    for b in book_rows:
        if b["id"] in used_books:
            continue
        key = (b["supplier_gstin"], b["inv_no_norm"])
        is_dup = key in seen_book_keys
        seen_book_keys.add(key)

        disc_type = "duplicate" if is_dup else "missing_in_2b"
        discrepancies.append(
            DiscrepancyRecord(
                type=disc_type,
                book_id=b["id"],
                gstr2b_id=None,
                match_index=None,
                amount_at_risk=invoice_tax_amount(b),
                confidence=0.98 if is_dup else 0.95,
                state="open",
                details={
                    "reason": "Repeated (supplier_gstin, inv_no_norm) in purchase register"
                    if is_dup
                    else "Invoice present in books but missing from GSTR-2B",
                },
            )
        )

    for g in gstr2b_rows:
        if g["id"] in used_2b:
            continue
        discrepancies.append(
            DiscrepancyRecord(
                type="missing_in_books",
                book_id=None,
                gstr2b_id=g["id"],
                match_index=None,
                amount_at_risk=Decimal("0.00"),
                confidence=0.95,
                state="open",
                details={
                    "reason": "Invoice present in GSTR-2B but not recorded in purchase register",
                    "itc_available": bool(g.get("itc_available", True)),
                },
            )
        )

    return matches, discrepancies
