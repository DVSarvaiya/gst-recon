from datetime import date
from decimal import Decimal

from app.ingestion.normalizers import (
    mask_pan_in_text,
    normalize_invoice_no,
    parse_date,
    parse_decimal,
)


def test_invoice_no_normalization_canonical():
    assert normalize_invoice_no("INV/0042") == "42"
    assert normalize_invoice_no("INV-42") == "42"
    assert normalize_invoice_no("42") == "42"
    assert normalize_invoice_no("inv 00042") == "42"


def test_invoice_no_preserves_custom_prefixes():
    assert normalize_invoice_no("SF1/26/0042") == "SF12642"
    assert normalize_invoice_no("AB-20260001X") == "AB20260001X"


def test_parse_date_formats():
    assert parse_date("2026-10-12") == date(2026, 10, 12)
    assert parse_date("12-10-2026") == date(2026, 10, 12)
    assert parse_date("12/10/2026") == date(2026, 10, 12)
    assert parse_date("12-Oct-2026") == date(2026, 10, 12)


def test_parse_decimal_currency():
    assert parse_decimal("₹50,000.00") == Decimal("50000.00")
    assert parse_decimal("Rs. 1,234.5") == Decimal("1234.50")
    assert parse_decimal("") == Decimal("0.00")


def test_mask_pan_in_text():
    masked = mask_pan_in_text("Supplier PAN AAACS1234F on invoice")
    assert "AAACS1234F" not in masked
    assert "AAXXXXXX4F" in masked
