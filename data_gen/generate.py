import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import random
from typing import Any

from app.ingestion.gstin import compute_gstin_checksum
from app.ingestion.normalizers import normalize_invoice_no

try:
    from faker import Faker
except ImportError:  # pragma: no cover
    Faker = None


STATE_CODES = ["24", "27", "29", "07", "33", "36", "19", "09", "06", "32"]
COMPANY_SUFFIXES = ["Fabrics", "Industries", "Logistics", "Polymers", "Traders", "Components", "Enterprises", "Exports"]


@dataclass
class SupplierProfile:
    gstin: str
    name: str
    email: str
    state_code: str
    months_unfiled: int


def make_valid_gstin(rng: random.Random, state_code: str) -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    digits = "0123456789"
    pan = (
        "".join(rng.choice(letters) for _ in range(5))
        + "".join(rng.choice(digits) for _ in range(4))
        + rng.choice(letters)
    )
    entity = rng.choice("123456789")
    prefix_14 = f"{state_code}{pan}{entity}Z"
    return prefix_14 + compute_gstin_checksum(prefix_14)


def mutate_gstin_typo(rng: random.Random, gstin: str, chars: int = 1) -> str:
    lst = list(gstin)
    positions = rng.sample(range(2, 14), k=chars)
    for pos in positions:
        orig = lst[pos]
        pool = "0123456789" if orig.isdigit() else "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        choices = [c for c in pool if c != orig]
        lst[pos] = rng.choice(choices)
    return "".join(lst)


def generate_suppliers(rng: random.Random, count: int = 40) -> list[SupplierProfile]:
    fake = Faker("en_IN") if Faker else None
    if fake:
        Faker.seed(42)

    suppliers: list[SupplierProfile] = []
    used_gstins: set[str] = set()
    for idx in range(count):
        state = STATE_CODES[idx % len(STATE_CODES)]
        gstin = make_valid_gstin(rng, state)
        while gstin in used_gstins:
            gstin = make_valid_gstin(rng, state)
        used_gstins.add(gstin)

        if fake:
            base_name = fake.company().replace(",", "")
        else:
            base_name = f"Vendor {idx + 1:02d} {COMPANY_SUFFIXES[idx % len(COMPANY_SUFFIXES)]}"

        slug = "".join(c.lower() if c.isalnum() else "" for c in base_name)[:18] or f"vendor{idx+1}"
        suppliers.append(
            SupplierProfile(
                gstin=gstin,
                name=base_name,
                email=f"accounts@{slug}.in",
                state_code=state,
                months_unfiled=2 if idx in (3, 11, 27) else (1 if idx in (7, 19) else 0),
            )
        )
    return suppliers


def generate_dataset(
    num_invoices: int = 1500,
    num_suppliers: int = 40,
    period: str = "2026-10",
    buyer_state: str = "24",
    seed: int = 42,
) -> dict[str, Any]:
    """Generate synthetic purchase register, portal-format GSTR-2B JSON, and ground-truth labels."""
    rng = random.Random(seed)
    suppliers = generate_suppliers(rng, num_suppliers)

    year, month = map(int, period.split("-"))
    period_start = date(year, month, 1)

    book_rows: list[dict[str, Any]] = []
    gstr2b_flat: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []

    # Share proportions from blueprint Section 8:
    # 5% invoice_format, 3% gstin_typo, 4% rounding, 3% tax_split,
    # 5% supplier_not_filed, 2% duplicate, 2% wrong_period, 1% missing_in_books -> 25% total error injection
    n_format = int(num_invoices * 0.05)
    n_gstin = int(num_invoices * 0.03)
    n_rounding = int(num_invoices * 0.04)
    n_tax_split = int(num_invoices * 0.03)
    n_not_filed = int(num_invoices * 0.05)
    n_duplicate = int(num_invoices * 0.02)
    n_period = int(num_invoices * 0.02)
    n_missing_books = int(num_invoices * 0.01)

    error_tags = (
        ["invoice_format"] * n_format
        + ["gstin_typo"] * n_gstin
        + ["rounding"] * n_rounding
        + ["tax_split"] * n_tax_split
        + ["supplier_not_filed"] * n_not_filed
        + ["duplicate"] * n_duplicate
        + ["period_mismatch"] * n_period
        + ["missing_in_books"] * n_missing_books
    )
    n_clean = num_invoices - len(error_tags)
    error_tags += ["clean"] * n_clean
    rng.shuffle(error_tags)

    book_id_seq = 1
    g2b_id_seq = 1

    for idx, tag in enumerate(error_tags, start=1):
        supplier = suppliers[idx % len(suppliers)]
        day_offset = rng.randint(0, 27)
        inv_date = period_start + timedelta(days=day_offset)

        prefix = f"SF{idx % 10 + 1}"
        inv_num_base = f"{prefix}/26/{1000 + idx}"
        taxable = Decimal(str(rng.randint(5000, 125000))) + Decimal("0.00")
        rate = Decimal(rng.choice(["0.05", "0.12", "0.18", "0.28"]))
        tax_total = (taxable * rate).quantize(Decimal("0.01"))

        is_interstate = supplier.state_code != buyer_state
        if is_interstate:
            igst = tax_total
            cgst = Decimal("0.00")
            sgst = Decimal("0.00")
        else:
            igst = Decimal("0.00")
            half = (tax_total / Decimal("2")).quantize(Decimal("0.01"))
            cgst = half
            sgst = (tax_total - half).quantize(Decimal("0.01"))
        cess = Decimal("0.00")
        total = (taxable + igst + cgst + sgst + cess).quantize(Decimal("0.01"))

        b_row = {
            "id": book_id_seq,
            "supplier_gstin": supplier.gstin,
            "supplier_name": supplier.name,
            "inv_no_raw": inv_num_base,
            "inv_no_norm": normalize_invoice_no(inv_num_base),
            "inv_date": inv_date,
            "taxable": taxable,
            "igst": igst,
            "cgst": cgst,
            "sgst": sgst,
            "cess": cess,
            "total": total,
        }
        g_row = {
            "id": g2b_id_seq,
            "supplier_gstin": supplier.gstin,
            "supplier_name": supplier.name,
            "inv_no_raw": inv_num_base,
            "inv_no_norm": normalize_invoice_no(inv_num_base),
            "inv_date": inv_date,
            "taxable": taxable,
            "igst": igst,
            "cgst": cgst,
            "sgst": sgst,
            "cess": cess,
            "total": total,
            "itc_available": True,
        }

        if tag == "clean":
            # Some clean rows intentionally vary formatting that normalizes identically
            if idx % 5 == 0:
                b_row["inv_no_raw"] = f"INV/{idx:04d}"
                b_row["inv_no_norm"] = normalize_invoice_no(b_row["inv_no_raw"])
                g_row["inv_no_raw"] = f"INV-{idx}"
                g_row["inv_no_norm"] = normalize_invoice_no(g_row["inv_no_raw"])

            book_rows.append(b_row)
            gstr2b_flat.append(g_row)
            labels.append({
                "book_id": b_row["id"],
                "gstr2b_id": g_row["id"],
                "expected_status": "matched",
                "expected_root_cause": "none",
            })
            book_id_seq += 1
            g2b_id_seq += 1

        elif tag == "invoice_format":
            # 1-char suffix/prefix difference so rapidfuzz >= 90 triggers Stage 3 fuzzy match
            b_row["inv_no_raw"] = f"AB/{20260000 + idx}X"
            b_row["inv_no_norm"] = normalize_invoice_no(b_row["inv_no_raw"])
            g_row["inv_no_raw"] = f"AB/{20260000 + idx}"
            g_row["inv_no_norm"] = normalize_invoice_no(g_row["inv_no_raw"])
            book_rows.append(b_row)
            gstr2b_flat.append(g_row)
            labels.append({
                "book_id": b_row["id"],
                "gstr2b_id": g_row["id"],
                "expected_status": "candidate_match",
                "expected_root_cause": "invoice_format",
            })
            book_id_seq += 1
            g2b_id_seq += 1

        elif tag == "gstin_typo":
            b_row["supplier_gstin"] = mutate_gstin_typo(rng, supplier.gstin, chars=1)
            book_rows.append(b_row)
            gstr2b_flat.append(g_row)
            labels.append({
                "book_id": b_row["id"],
                "gstr2b_id": g_row["id"],
                "expected_status": "probable_gstin_typo",
                "expected_root_cause": "gstin_typo",
            })
            book_id_seq += 1
            g2b_id_seq += 1

        elif tag == "rounding":
            delta = Decimal(rng.choice(["1.00", "-1.00", "2.50", "-2.00", "3.00"]))
            b_row["total"] = (total + delta).quantize(Decimal("0.01"))
            book_rows.append(b_row)
            gstr2b_flat.append(g_row)
            labels.append({
                "book_id": b_row["id"],
                "gstr2b_id": g_row["id"],
                "expected_status": "matched_with_tolerance",
                "expected_root_cause": "rounding",
            })
            book_id_seq += 1
            g2b_id_seq += 1

        elif tag == "tax_split":
            # Flip IGST vs CGST+SGST in books while keeping total equal
            if igst > 0:
                half = (igst / Decimal("2")).quantize(Decimal("0.01"))
                b_row["igst"] = Decimal("0.00")
                b_row["cgst"] = half
                b_row["sgst"] = (igst - half).quantize(Decimal("0.01"))
            else:
                b_row["igst"] = cgst + sgst
                b_row["cgst"] = Decimal("0.00")
                b_row["sgst"] = Decimal("0.00")
            book_rows.append(b_row)
            gstr2b_flat.append(g_row)
            labels.append({
                "book_id": b_row["id"],
                "gstr2b_id": g_row["id"],
                "expected_status": "tax_split_mismatch",
                "expected_root_cause": "tax_split",
            })
            book_id_seq += 1
            g2b_id_seq += 1

        elif tag == "supplier_not_filed":
            book_rows.append(b_row)
            labels.append({
                "book_id": b_row["id"],
                "gstr2b_id": None,
                "expected_status": "missing_in_2b",
                "expected_root_cause": "supplier_not_filed",
            })
            book_id_seq += 1

        elif tag == "duplicate":
            book_rows.append(b_row)
            gstr2b_flat.append(g_row)
            labels.append({
                "book_id": b_row["id"],
                "gstr2b_id": g_row["id"],
                "expected_status": "matched",
                "expected_root_cause": "none",
            })
            book_id_seq += 1
            g2b_id_seq += 1

            # Inject duplicate copy in books
            dup_row = dict(b_row)
            dup_row["id"] = book_id_seq
            book_rows.append(dup_row)
            labels.append({
                "book_id": dup_row["id"],
                "gstr2b_id": None,
                "expected_status": "duplicate",
                "expected_root_cause": "duplicate",
            })
            book_id_seq += 1

        elif tag == "period_mismatch":
            b_row["inv_date"] = inv_date - timedelta(days=32)
            book_rows.append(b_row)
            gstr2b_flat.append(g_row)
            labels.append({
                "book_id": b_row["id"],
                "gstr2b_id": g_row["id"],
                "expected_status": "period_mismatch",
                "expected_root_cause": "period_mismatch",
            })
            book_id_seq += 1
            g2b_id_seq += 1

        elif tag == "missing_in_books":
            gstr2b_flat.append(g_row)
            labels.append({
                "book_id": None,
                "gstr2b_id": g_row["id"],
                "expected_status": "missing_in_books",
                "expected_root_cause": "unknown",
            })
            g2b_id_seq += 1

    # Format portal-style GSTR-2B JSON
    by_supplier: dict[str, dict[str, Any]] = {}
    for g in gstr2b_flat:
        ctin = g["supplier_gstin"]
        if ctin not in by_supplier:
            by_supplier[ctin] = {"ctin": ctin, "trdnm": g["supplier_name"], "inv": []}
        by_supplier[ctin]["inv"].append(
            {
                "inum": g["inv_no_raw"],
                "dt": g["inv_date"].strftime("%d-%m-%Y"),
                "val": float(g["total"]),
                "txval": float(g["taxable"]),
                "igst": float(g["igst"]),
                "cgst": float(g["cgst"]),
                "sgst": float(g["sgst"]),
                "cess": float(g["cess"]),
                "itcavl": "Y" if g["itc_available"] else "N",
            }
        )

    gstr2b_portal_json = {
        "data": {
            "gstin": f"{buyer_state}AABCS1429B1Z5",
            "rtnprd": period.replace("-", ""),
            "docdata": {"b2b": list(by_supplier.values())},
        }
    }

    return {
        "suppliers": [asdict(s) for s in suppliers],
        "book_rows": book_rows,
        "gstr2b_rows": gstr2b_flat,
        "gstr2b_portal_json": gstr2b_portal_json,
        "labels": labels,
    }


def write_dataset(out_dir: Path, num_invoices: int = 1500, seed: int = 42) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    ds = generate_dataset(num_invoices=num_invoices, seed=seed)

    csv_path = out_dir / "purchase_register.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "Party GSTIN",
                "Party Name",
                "Invoice No",
                "Invoice Date",
                "Taxable Value",
                "IGST",
                "CGST",
                "SGST",
                "Cess",
                "Invoice Value",
            ],
        )
        writer.writeheader()
        for r in ds["book_rows"]:
            writer.writerow(
                {
                    "Party GSTIN": r["supplier_gstin"],
                    "Party Name": r["supplier_name"],
                    "Invoice No": r["inv_no_raw"],
                    "Invoice Date": r["inv_date"].strftime("%d-%m-%Y"),
                    "Taxable Value": str(r["taxable"]),
                    "IGST": str(r["igst"]),
                    "CGST": str(r["cgst"]),
                    "SGST": str(r["sgst"]),
                    "Cess": str(r["cess"]),
                    "Invoice Value": str(r["total"]),
                }
            )

    (out_dir / "gstr2b.json").write_text(
        json.dumps(ds["gstr2b_portal_json"], indent=2), encoding="utf-8"
    )
    (out_dir / "labels.json").write_text(
        json.dumps(ds["labels"], indent=2), encoding="utf-8"
    )
    (out_dir / "suppliers.json").write_text(
        json.dumps(ds["suppliers"], indent=2), encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic GST reconciliation dataset")
    parser.add_argument("--out", type=Path, default=Path("data_gen/output"))
    parser.add_argument("--count", type=int, default=1500)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    write_dataset(args.out, num_invoices=args.count, seed=args.seed)
    print(f"Generated synthetic dataset (~{args.count} invoices) in {args.out}")


if __name__ == "__main__":
    main()
