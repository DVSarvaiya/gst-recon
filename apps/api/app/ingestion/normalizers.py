from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any

PAN_REGEX = re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b")


def normalize_invoice_no(raw: str) -> str:
    """
    Normalize invoice numbers:
    - Uppercase and split on spaces/special characters
    - Drop leading zeros at the start of numeric segments (e.g. SF1/26/0042 -> SF12642)
    - Strip bare 'INV' prefix when followed solely by digits so INV/0042, INV-42, and 42 align
    """
    if not raw:
        return ""
    parts = re.findall(r"[A-Za-z0-9]+", str(raw).upper())
    if not parts:
        return ""

    normalized_parts = [re.sub(r"(?<![0-9])0+(\d+)", r"\1", p) for p in parts]
    cleaned = "".join(normalized_parts)

    # Canonicalize bare INV<digits> -> <digits>
    m = re.fullmatch(r"INV(\d+)", cleaned)
    if m:
        return m.group(1)

    return cleaned


def parse_date(value: Any) -> date:
    """Parse common Indian/ISO invoice date formats into a Python date."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if value is None:
        raise ValueError("Missing invoice date")

    text = str(value).strip()
    if not text:
        raise ValueError("Empty invoice date")

    formats = (
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d-%b-%Y",
        "%d %b %Y",
        "%Y/%m/%d",
        "%d.%m.%Y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Unrecognized date format: '{text}'")


def parse_decimal(value: Any) -> Decimal:
    """Parse numeric or formatted currency strings into 2-decimal Decimal."""
    if value is None:
        return Decimal("0.00")
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null", "-"}:
        return Decimal("0.00")

    cleaned = re.sub(r"[₹,\s]|^Rs\.?", "", text, flags=re.IGNORECASE)
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric amount: '{value}'") from exc


def mask_pan_in_text(text: str) -> str:
    """Mask standalone 10-character PAN-like tokens before LLM prompts."""
    if not text:
        return ""
    return PAN_REGEX.sub(lambda m: f"{m.group(1)[:2]}XXXXXX{m.group(1)[-2:]}", text)
