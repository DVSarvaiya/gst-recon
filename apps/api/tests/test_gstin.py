import random

from app.ingestion.gstin import compute_gstin_checksum, validate_gstin
from data_gen.generate import make_valid_gstin, mutate_gstin_typo


def test_valid_generated_gstin():
    rng = random.Random(123)
    for state in ("24", "27", "29", "07"):
        gstin = make_valid_gstin(rng, state)
        res = validate_gstin(gstin)
        assert res.valid is True
        assert res.normalized == gstin


def test_checksum_failure_detected():
    rng = random.Random(99)
    gstin = make_valid_gstin(rng, "24")
    bad_check = "0" if gstin[-1] != "0" else "1"
    bad_gstin = gstin[:-1] + bad_check
    res = validate_gstin(bad_gstin)
    assert res.valid is False
    assert "Checksum mismatch" in res.reason


def test_gstin_typo_mutation_fails_checksum():
    rng = random.Random(7)
    gstin = make_valid_gstin(rng, "27")
    mutated = mutate_gstin_typo(rng, gstin, chars=1)
    assert mutated != gstin
    assert compute_gstin_checksum(gstin[:14]) == gstin[14]
    assert validate_gstin(mutated).valid is False


def test_invalid_length_and_state():
    assert validate_gstin("24AAACS1234").valid is False
    assert validate_gstin("00AAACS1234F1Z5").valid is False
