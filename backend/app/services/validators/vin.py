"""ISO 3779 / 49 CFR 565 17-character VIN Check-Digit Validator."""

import re
from typing import Tuple, Optional

# Transliteration mapping per ISO 3779 / 49 CFR 565
VIN_TRANSLITERATION = {
    'A': 1, 'B': 2, 'C': 3, 'D': 4, 'E': 5, 'F': 6, 'G': 7, 'H': 8,
    'J': 1, 'K': 2, 'L': 3, 'M': 4, 'N': 5, 'P': 7, 'R': 9,
    'S': 2, 'T': 3, 'U': 4, 'V': 5, 'W': 6, 'X': 7, 'Y': 8, 'Z': 9
}

# Position weights (0 to 16)
VIN_WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]

# Strict 17-char pattern forbidding letters I, O, Q
VIN_REGEX = re.compile(r'^[A-HJ-NPR-Z0-9]{17}$')

def validate_iso_3779_vin(raw_vin: Optional[str]) -> Tuple[bool, str, Optional[str]]:
    """Validate 17-char VIN against ISO 3779 / 49 CFR 565 check-digit specification.
    
    Returns:
        (is_valid, reason, expected_check_digit)
    """
    if not raw_vin or not isinstance(raw_vin, str):
        return False, "VIN is missing or empty", None
    
    vin = raw_vin.strip().upper()
    
    if len(vin) != 17:
        return False, f"Invalid length {len(vin)} (must be exactly 17 characters)", None
    
    # Check for forbidden characters (I, O, Q)
    forbidden = [c for c in vin if c in {'I', 'O', 'Q'}]
    if forbidden:
        return False, f"Contains forbidden ISO characters: {', '.join(set(forbidden))}", None
    
    if not VIN_REGEX.match(vin):
        return False, "Contains invalid characters outside [A-HJ-NPR-Z0-9]", None
    
    # Compute check digit
    total = 0
    for i, char in enumerate(vin):
        if char.isdigit():
            val = int(char)
        else:
            val = VIN_TRANSLITERATION.get(char, 0)
        total += val * VIN_WEIGHTS[i]
    
    rem = total % 11
    expected_check_digit = 'X' if rem == 10 else str(rem)
    actual_check_digit = vin[8]
    
    if actual_check_digit != expected_check_digit:
        return False, f"Check digit mismatch at position 9: actual '{actual_check_digit}', expected '{expected_check_digit}'", expected_check_digit
    
    return True, "Valid ISO 3779 VIN", expected_check_digit
