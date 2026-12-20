import io
import json

import openpyxl

from app.ingestion.parsers import parse_gstr2b_json, parse_purchase_register


def test_parse_csv_with_custom_mapping_template():
    csv_bytes = (
        "Vendor Tax ID,Vendor Title,Bill No,Bill Date,Taxable,IGST Amt,CGST Amt,SGST Amt,Gross Total\n"
        "24AAACS1234F1ZY,Sharma Fabrics,INV/0042,12-10-2026,50000.00,0,4500,4500,59000.00\n"
    ).encode("utf-8")
    col_map = {
        "Vendor Tax ID": "supplier_gstin",
        "Vendor Title": "supplier_name",
        "Bill No": "inv_no_raw",
        "Bill Date": "inv_date",
        "Taxable": "taxable",
        "IGST Amt": "igst",
        "CGST Amt": "cgst",
        "SGST Amt": "sgst",
        "Gross Total": "total",
    }
    res = parse_purchase_register(csv_bytes, "custom_books.csv", "2026-10", column_map=col_map)
    assert len(res.rows) == 1
    assert len(res.errors) == 0
    assert res.rows[0]["inv_no_norm"] == "42"
    assert res.rows[0]["gstin_valid"] is True


def test_parse_xlsx_purchase_register():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Party GSTIN", "Party Name", "Invoice No", "Invoice Date", "Taxable Value", "IGST", "CGST", "SGST", "Invoice Value"])
    ws.append(["27AAACS1234F1ZS", "Metro Steel", "MS/26/001", "2026-10-15", "10000", "1800", "0", "0", "11800"])
    buf = io.BytesIO()
    wb.save(buf)

    res = parse_purchase_register(buf.getvalue(), "books.xlsx", "2026-10")
    assert len(res.rows) == 1
    assert res.rows[0]["supplier_name"] == "Metro Steel"
    assert res.rows[0]["inv_no_norm"] == "MS261"


def test_parse_gstr2b_portal_json_and_flat_list():
    portal_payload = {
        "data": {
            "docdata": {
                "b2b": [
                    {
                        "ctin": "24AAACS1234F1Z5",
                        "trdnm": "Sharma Fabrics",
                        "inv": [
                            {
                                "inum": "INV-42",
                                "dt": "12-10-2026",
                                "txval": 50000.0,
                                "igst": 0.0,
                                "cgst": 4500.0,
                                "sgst": 4500.0,
                                "val": 59000.0,
                                "itcavl": "Y",
                            }
                        ],
                    }
                ]
            }
        }
    }
    res_portal = parse_gstr2b_json(json.dumps(portal_payload).encode("utf-8"), "2026-10")
    assert len(res_portal.rows) == 1
    assert res_portal.rows[0]["itc_available"] is True

    flat_payload = [
        {
            "ctin": "24AAACS1234F1Z5",
            "trdnm": "Sharma Fabrics",
            "inum": "INV-99",
            "dt": "2026-10-14",
            "txval": 1000,
            "igst": 180,
            "val": 1180,
            "itcavl": "N",
        }
    ]
    res_flat = parse_gstr2b_json(json.dumps(flat_payload).encode("utf-8"), "2026-10")
    assert len(res_flat.rows) == 1
    assert res_flat.rows[0]["itc_available"] is False


def test_parse_malformed_files_and_errors():
    # Missing required columns
    try:
        parse_purchase_register(b"ColA,ColB\n1,2\n", "bad.csv", "2026-10")
        assert False, "Expected ValueError for missing columns"
    except ValueError as exc:
        assert "Missing required mapped columns" in str(exc)

    # Unsupported extension
    try:
        parse_purchase_register(b"hello", "notes.txt", "2026-10")
        assert False, "Expected ValueError for unsupported extension"
    except ValueError as exc:
        assert "Unsupported" in str(exc)

    # Invalid GSTIN checksum + bad date row errors reported
    bad_csv = (
        "Party GSTIN,Party Name,Invoice No,Invoice Date,Taxable Value,Invoice Value\n"
        "24AAACS1234F1Z0,Bad Checksum,INV-1,12-10-2026,1000,1180\n"
        "24AAACS1234F1ZY,Bad Date,INV-2,not-a-date,1000,1180\n"
    ).encode("utf-8")
    res = parse_purchase_register(bad_csv, "errs.csv", "2026-10")
    assert len(res.rows) == 1  # Bad checksum row still parsed with warning; bad date skipped
    assert res.rows[0]["gstin_valid"] is False
    assert len(res.errors) == 2

    # Invalid JSON for GSTR-2B
    try:
        parse_gstr2b_json(b"{not-valid-json", "2026-10")
        assert False, "Expected JSONDecodeError"
    except json.JSONDecodeError:
        pass
