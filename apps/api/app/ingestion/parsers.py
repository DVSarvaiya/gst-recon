import io
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pandas as pd

from app.ingestion.gstin import validate_gstin
from app.ingestion.normalizers import normalize_invoice_no, parse_date, parse_decimal

DEFAULT_BOOKS_COLUMN_MAP = {
    "supplier_gstin": "supplier_gstin",
    "Party GSTIN": "supplier_gstin",
    "GSTIN": "supplier_gstin",
    "supplier_name": "supplier_name",
    "Party Name": "supplier_name",
    "Supplier Name": "supplier_name",
    "inv_no": "inv_no_raw",
    "inv_no_raw": "inv_no_raw",
    "Invoice No": "inv_no_raw",
    "Invoice Number": "inv_no_raw",
    "inv_date": "inv_date",
    "Invoice Date": "inv_date",
    "taxable": "taxable",
    "Taxable Value": "taxable",
    "igst": "igst",
    "IGST": "igst",
    "cgst": "cgst",
    "CGST": "cgst",
    "sgst": "sgst",
    "SGST": "sgst",
    "cess": "cess",
    "Cess": "cess",
    "total": "total",
    "Total": "total",
    "Invoice Value": "total",
}


@dataclass
class ParseResult:
    rows: list[dict[str, Any]]
    errors: list[dict[str, Any]]


def parse_purchase_register(
    file_bytes: bytes,
    filename: str,
    period: str,
    column_map: dict[str, str] | None = None,
) -> ParseResult:
    """Parse CSV or Excel purchase register using tenant mapping template."""
    lower_name = filename.lower()
    if lower_name.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(file_bytes), dtype=str).fillna("")
    elif lower_name.endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(file_bytes), dtype=str).fillna("")
    else:
        raise ValueError(f"Unsupported purchase register file format: {filename}")

    effective_map = {**DEFAULT_BOOKS_COLUMN_MAP, **(column_map or {})}
    renamed_cols = {}
    for col in df.columns:
        col_str = str(col).strip()
        if col_str in effective_map:
            renamed_cols[col] = effective_map[col_str]
    df = df.rename(columns=renamed_cols)

    required = {"supplier_gstin", "inv_no_raw", "inv_date", "taxable"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing required mapped columns: {sorted(missing)}")

    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for idx, record in enumerate(df.to_dict(orient="records"), start=1):
        try:
            raw_gstin = str(record.get("supplier_gstin", "")).strip().upper()
            gstin_check = validate_gstin(raw_gstin)
            inv_no_raw = str(record.get("inv_no_raw", "")).strip()
            if not inv_no_raw:
                raise ValueError("Missing invoice number")

            inv_date = parse_date(record.get("inv_date"))
            taxable = parse_decimal(record.get("taxable"))
            igst = parse_decimal(record.get("igst", 0))
            cgst = parse_decimal(record.get("cgst", 0))
            sgst = parse_decimal(record.get("sgst", 0))
            cess = parse_decimal(record.get("cess", 0))
            total_raw = record.get("total", "")
            total = (
                parse_decimal(total_raw)
                if str(total_raw).strip()
                else (taxable + igst + cgst + sgst + cess).quantize(Decimal("0.01"))
            )

            if not gstin_check.valid:
                errors.append(
                    {
                        "row": idx,
                        "field": "supplier_gstin",
                        "value": raw_gstin,
                        "message": gstin_check.reason,
                    }
                )

            rows.append(
                {
                    "period": period,
                    "supplier_gstin": gstin_check.normalized or raw_gstin,
                    "supplier_name": str(record.get("supplier_name", "")).strip() or "Unknown Supplier",
                    "inv_no_raw": inv_no_raw,
                    "inv_no_norm": normalize_invoice_no(inv_no_raw),
                    "inv_date": inv_date,
                    "taxable": taxable,
                    "igst": igst,
                    "cgst": cgst,
                    "sgst": sgst,
                    "cess": cess,
                    "total": total,
                    "gstin_valid": gstin_check.valid,
                }
            )
        except Exception as exc:
            errors.append({"row": idx, "field": "row", "value": "", "message": str(exc)})

    return ParseResult(rows=rows, errors=errors)


def parse_gstr2b_json(file_bytes: bytes, period: str) -> ParseResult:
    """Parse portal-style GSTR-2B JSON (data.docdata.b2b) or flat invoice list."""
    payload = json.loads(file_bytes.decode("utf-8"))
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    b2b_entries = []
    if isinstance(payload, dict) and "data" in payload:
        b2b_entries = payload.get("data", {}).get("docdata", {}).get("b2b", [])
    elif isinstance(payload, dict) and "b2b" in payload:
        b2b_entries = payload.get("b2b", [])
    elif isinstance(payload, list):
        # Flat list fallback
        for idx, item in enumerate(payload, start=1):
            try:
                raw_gstin = str(item.get("supplier_gstin") or item.get("ctin", "")).strip().upper()
                gstin_check = validate_gstin(raw_gstin)
                inv_no_raw = str(item.get("inv_no_raw") or item.get("inum", "")).strip()
                taxable = parse_decimal(item.get("taxable", item.get("txval", 0)))
                igst = parse_decimal(item.get("igst", 0))
                cgst = parse_decimal(item.get("cgst", 0))
                sgst = parse_decimal(item.get("sgst", 0))
                cess = parse_decimal(item.get("cess", 0))
                total = parse_decimal(item.get("total", item.get("val", taxable + igst + cgst + sgst + cess)))
                rows.append(
                    {
                        "period": period,
                        "supplier_gstin": gstin_check.normalized or raw_gstin,
                        "supplier_name": str(item.get("supplier_name") or item.get("trdnm") or "Unknown Supplier"),
                        "inv_no_raw": inv_no_raw,
                        "inv_no_norm": normalize_invoice_no(inv_no_raw),
                        "inv_date": parse_date(item.get("inv_date") or item.get("dt")),
                        "taxable": taxable,
                        "igst": igst,
                        "cgst": cgst,
                        "sgst": sgst,
                        "cess": cess,
                        "total": total,
                        "itc_available": str(item.get("itc_available", item.get("itcavl", "Y"))).upper() in {"Y", "TRUE", "1"},
                        "gstin_valid": gstin_check.valid,
                    }
                )
            except Exception as exc:
                errors.append({"row": idx, "field": "row", "value": "", "message": str(exc)})
        return ParseResult(rows=rows, errors=errors)

    row_num = 0
    for supplier in b2b_entries:
        ctin = str(supplier.get("ctin", "")).strip().upper()
        trdnm = str(supplier.get("trdnm", "Unknown Supplier")).strip()
        gstin_check = validate_gstin(ctin)
        for inv in supplier.get("inv", []):
            row_num += 1
            try:
                inv_no_raw = str(inv.get("inum", "")).strip()
                inv_date = parse_date(inv.get("dt"))
                taxable = parse_decimal(inv.get("txval", 0))
                igst = parse_decimal(inv.get("igst", 0))
                cgst = parse_decimal(inv.get("cgst", 0))
                sgst = parse_decimal(inv.get("sgst", 0))
                cess = parse_decimal(inv.get("cess", 0))
                total = parse_decimal(inv.get("val", taxable + igst + cgst + sgst + cess))
                itc_flag = str(inv.get("itcavl", "Y")).strip().upper() == "Y"

                if not gstin_check.valid:
                    errors.append(
                        {
                            "row": row_num,
                            "field": "ctin",
                            "value": ctin,
                            "message": gstin_check.reason,
                        }
                    )

                rows.append(
                    {
                        "period": period,
                        "supplier_gstin": gstin_check.normalized or ctin,
                        "supplier_name": trdnm,
                        "inv_no_raw": inv_no_raw,
                        "inv_no_norm": normalize_invoice_no(inv_no_raw),
                        "inv_date": inv_date,
                        "taxable": taxable,
                        "igst": igst,
                        "cgst": cgst,
                        "sgst": sgst,
                        "cess": cess,
                        "total": total,
                        "itc_available": itc_flag,
                        "gstin_valid": gstin_check.valid,
                    }
                )
            except Exception as exc:
                errors.append({"row": row_num, "field": "inv", "value": "", "message": str(exc)})

    return ParseResult(rows=rows, errors=errors)
