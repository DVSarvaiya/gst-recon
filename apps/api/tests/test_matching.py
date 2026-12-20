from datetime import date
from decimal import Decimal

from app.ingestion.normalizers import normalize_invoice_no
from app.matching.engine import reconcile_invoices
from app.matching.stages import MatchConfig


def _inv(
    id_: int,
    gstin: str = "24AAACS1234F1Z5",
    inv_no: str = "INV/0042",
    dt: date = date(2026, 10, 12),
    taxable: str = "50000.00",
    igst: str = "0.00",
    cgst: str = "4500.00",
    sgst: str = "4500.00",
    total: str = "59000.00",
):
    return {
        "id": id_,
        "supplier_gstin": gstin,
        "supplier_name": "Sharma Fabrics",
        "inv_no_raw": inv_no,
        "inv_no_norm": normalize_invoice_no(inv_no),
        "inv_date": dt,
        "taxable": Decimal(taxable),
        "igst": Decimal(igst),
        "cgst": Decimal(cgst),
        "sgst": Decimal(sgst),
        "cess": Decimal("0.00"),
        "total": Decimal(total),
        "itc_available": True,
    }


def test_stage1_exact_match():
    books = [_inv(1, inv_no="INV/0042")]
    g2b = [_inv(10, inv_no="INV-42")]
    res = reconcile_invoices(books, g2b, MatchConfig())
    assert len(res.matches) == 1
    assert res.matches[0].stage == "exact"
    assert res.matches[0].confidence == 1.0
    assert len(res.discrepancies) == 0


def test_stage2_tolerance_match():
    books = [_inv(1, total="59002.00")]
    g2b = [_inv(10, total="59000.00")]
    res = reconcile_invoices(books, g2b, MatchConfig(tolerance_amount=Decimal("5.00")))
    assert res.matches[0].stage == "tolerance"
    assert res.discrepancies[0].type == "rounding"


def test_stage3_fuzzy_invoice_no():
    books = [_inv(1, inv_no="AB/20260042X")]
    g2b = [_inv(10, inv_no="AB/20260042")]
    res = reconcile_invoices(books, g2b, MatchConfig())
    assert res.matches[0].stage == "fuzzy_invoice"
    assert res.discrepancies[0].type == "invoice_format"


def test_stage4_fuzzy_gstin():
    books = [_inv(1, gstin="24AAACS1234F1Z5", inv_no="SF/26/101")]
    g2b = [_inv(10, gstin="24AAACS1235F1Z5", inv_no="SF/26/101")]
    res = reconcile_invoices(books, g2b, MatchConfig())
    assert res.matches[0].stage == "fuzzy_gstin"
    assert res.discrepancies[0].type == "probable_gstin_typo"


def test_stage5_tax_split_mismatch():
    books = [_inv(1, igst="0.00", cgst="4500.00", sgst="4500.00")]
    g2b = [_inv(10, igst="9000.00", cgst="0.00", sgst="0.00")]
    res = reconcile_invoices(books, g2b, MatchConfig())
    assert res.matches[0].stage == "tax_split"
    assert res.discrepancies[0].type == "tax_split_mismatch"


def test_period_mismatch():
    books = [_inv(1, dt=date(2026, 9, 10))]
    g2b = [_inv(10, dt=date(2026, 10, 12))]
    res = reconcile_invoices(books, g2b, MatchConfig(date_window_days=5))
    assert res.matches[0].stage == "period_check"
    assert res.discrepancies[0].type == "period_mismatch"
    assert res.discrepancies[0].details["days_diff"] == 32


def test_stage6_duplicates_and_leftovers():
    books = [
        _inv(1, inv_no="SF/26/1001"),
        _inv(2, inv_no="SF/26/1001"),  # duplicate
        _inv(3, inv_no="SF/26/1002"),  # missing in 2b
    ]
    g2b = [
        _inv(10, inv_no="SF/26/1001"),
        _inv(11, inv_no="SF/26/9999"),  # missing in books
    ]
    res = reconcile_invoices(books, g2b, MatchConfig())
    disc_types = {d.type for d in res.discrepancies}
    assert disc_types == {"duplicate", "missing_in_2b", "missing_in_books"}


def test_consecutive_serial_invoices_not_falsely_paired():
    books = [_inv(1, inv_no="TRP/26/10001")]
    g2b = [_inv(10, inv_no="TRP/26/10002")]
    res = reconcile_invoices(books, g2b, MatchConfig())
    assert len(res.matches) == 0
    assert {d.type for d in res.discrepancies} == {"missing_in_2b", "missing_in_books"}


def test_near_tolerance_routes_to_needs_review_not_invoice_format():
    books = [_inv(1, inv_no="SF/26/101", total="59007.00")]
    g2b = [_inv(10, inv_no="SF/26/101", total="59000.00")]
    res = reconcile_invoices(books, g2b, MatchConfig(tolerance_amount=Decimal("5.00")))
    assert len(res.matches) == 1
    assert res.matches[0].stage == "tolerance"
    assert res.discrepancies[0].type == "rounding"
    assert res.discrepancies[0].state == "needs_review"


def test_combined_gstin_typo_and_invoice_format_routes_to_needs_review():
    books = [_inv(1, gstin="24AAACS1234F1ZY", inv_no="CG/20260001A")]
    g2b = [_inv(10, gstin="24AAACS1235F1ZY", inv_no="CG/20260001")]
    res = reconcile_invoices(books, g2b, MatchConfig())
    assert len(res.matches) == 1
    assert res.matches[0].stage == "fuzzy_gstin"
    assert res.discrepancies[0].type == "probable_gstin_typo"
    assert res.discrepancies[0].state == "needs_review"
