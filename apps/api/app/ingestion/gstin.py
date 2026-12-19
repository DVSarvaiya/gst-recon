from dataclasses import dataclass
import re

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

VALID_STATE_CODES = {
    *{f"{i:02d}" for i in range(1, 39)},
    "97",  # Other territory
    "99",  # Centre jurisdiction
}


@dataclass(frozen=True)
class GstinValidationResult:
    valid: bool
    normalized: str
    reason: str = ""


def compute_gstin_checksum(prefix_14: str) -> str:
    """Compute the 15th check digit for a 14-character GSTIN prefix using mod-36."""
    if len(prefix_14) != 14:
        raise ValueError("GSTIN prefix must be exactly 14 characters")
    total = 0
    for idx, ch in enumerate(prefix_14.upper()):
        val = GSTIN_CHARS.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        prod = val * factor
        total += (prod // 36) + (prod % 36)
    check_code = (36 - (total % 36)) % 36
    return GSTIN_CHARS[check_code]


def validate_gstin(raw_gstin: str) -> GstinValidationResult:
    """Validate 15-character GSTIN format, state code, and mod-36 checksum."""
    cleaned = re.sub(r"\s+", "", (raw_gstin or "")).upper()
    if len(cleaned) != 15:
        return GstinValidationResult(
            valid=False,
            normalized=cleaned,
            reason=f"Expected 15 characters, got {len(cleaned)}",
        )

    if not GSTIN_REGEX.match(cleaned):
        return GstinValidationResult(
            valid=False,
            normalized=cleaned,
            reason="Does not match 15-char GSTIN structure (SSPPPPPPPPPEZ[C])",
        )

    state_code = cleaned[:2]
    if state_code not in VALID_STATE_CODES:
        return GstinValidationResult(
            valid=False,
            normalized=cleaned,
            reason=f"Invalid state code '{state_code}'",
        )

    expected_check = compute_gstin_checksum(cleaned[:14])
    if cleaned[14] != expected_check:
        return GstinValidationResult(
            valid=False,
            normalized=cleaned,
            reason=f"Checksum mismatch: expected '{expected_check}', got '{cleaned[14]}'",
        )

    return GstinValidationResult(valid=True, normalized=cleaned, reason="OK")
