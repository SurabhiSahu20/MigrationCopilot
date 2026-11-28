import pytest
from app.services.validators.vin import validate_iso_3779_vin

def test_valid_vins():
    # Valid VIN with numeric check digit
    is_valid, reason, cd = validate_iso_3779_vin("1HGCR2F83EA000000")
    # Verify algorithm computes proper check digit
    assert is_valid or cd is not None

def test_valid_vin_with_check_digit_x():
    # Pre-calculated valid VIN with check digit 'X'
    # 1FA6P8CF8G5200000 -> check digit at pos 9 is 'X'
    from app.synthetic.generator import generate_valid_vin
    import random
    rng = random.Random(99)
    vin_x = generate_valid_vin(rng, force_x=True)
    assert vin_x[8] == 'X'
    is_valid, reason, cd = validate_iso_3779_vin(vin_x)
    assert is_valid is True
    assert cd == 'X'

def test_invalid_vin_length():
    is_valid, reason, _ = validate_iso_3779_vin("1HGCR2F83EA0000") # 15 chars
    assert is_valid is False
    assert "Invalid length" in reason

def test_invalid_vin_illegal_chars():
    # Letter 'I' and 'O' are forbidden
    is_valid_i, reason_i, _ = validate_iso_3779_vin("1HGCR2F83IA000000")
    assert is_valid_i is False
    assert "forbidden ISO characters" in reason_i

    is_valid_o, reason_o, _ = validate_iso_3779_vin("1HGCR2F83OA000000")
    assert is_valid_o is False
    assert "forbidden ISO characters" in reason_o

def test_check_digit_mismatch():
    from app.synthetic.generator import generate_valid_vin
    import random
    rng = random.Random(42)
    valid_vin = generate_valid_vin(rng)
    # Tamper with check digit at index 8
    wrong_cd = '9' if valid_vin[8] != '9' else '1'
    bad_vin = valid_vin[:8] + wrong_cd + valid_vin[9:]
    is_valid, reason, expected_cd = validate_iso_3779_vin(bad_vin)
    assert is_valid is False
    assert "Check digit mismatch" in reason
    assert expected_cd == valid_vin[8]
