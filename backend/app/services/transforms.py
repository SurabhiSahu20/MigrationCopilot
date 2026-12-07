"""Local-only checks for explicit, bounded transform hints."""

from datetime import datetime
from decimal import Decimal
import re

COMPACT_DATE = re.compile(r"[0-9]{6}")
INTEGER_CENTS = re.compile(r"[+-]?[0-9]{1,12}")
LAST_FIRST = re.compile(r"([^,]+),([^,]+)")
NEW_HINT_FIELDS = {
    "parse_date_mmddyy": {"ro_open_date", "ro_close_date", "entry_date"},
    "integer_cents": {"ro_total", "line_total", "debit_amount", "credit_amount", "customer_deposit",
                      "balance_due", "labor_amount", "parts_amount"},
    "split_last_first": {"first_name"},
}


def compact_date(value):
    if not COMPACT_DATE.fullmatch(value):
        return None
    try:
        # Explicit pivot matching the standard %y convention.
        result = datetime.strptime(value, "%m%d%y").date()
        return result if result.strftime("%m%d%y") == value else None
    except ValueError:
        return None


def split_last_first(value):
    match = LAST_FIRST.fullmatch(value)
    return tuple(part.strip() for part in match.groups()) if match and all(
        part.strip() for part in match.groups()
    ) else None


def hint_matches_field(field, hint):
    if hint == "parse_date_mmddyy":
        from app.services.materializer import get_date_fields

        return field in get_date_fields()
    if hint == "integer_cents":
        from app.services.materializer import get_money_fields

        return field in get_money_fields()
    return hint not in NEW_HINT_FIELDS or field in NEW_HINT_FIELDS[hint]


def compatible_mapping(conn, source, column, field, hint):
    from app.services.materializer import (
        get_date_fields,
        get_integer_fields,
        get_money_fields,
        quote_identifier,
        transform,
    )
    from app.services.masking import DATE_MDY_REGEX, DATE_MON_REGEX

    if not hint_matches_field(field, hint):
        return False
    date_fields = get_date_fields()
    money_fields = get_money_fields()
    integer_fields = get_integer_fields()
    if field not in money_fields | date_fields | integer_fields and hint != "split_last_first":
        return True
    if hint == "integer_cents" and not re.search(r"(?:^|[^A-Z0-9])CENTS?(?:$|[^A-Z0-9])", column.upper()):
        return False  # Ambiguous integer units require explicit source metadata.
    name = quote_identifier(column)
    values = conn.execute(f"""
        SELECT {name} FROM {quote_identifier(source)}
        WHERE {name} IS NOT NULL AND trim(CAST({name} AS VARCHAR)) <> '' LIMIT 50
    """).fetchall()
    if not values:
        return hint not in NEW_HINT_FIELDS
    valid = 0
    for (raw,) in values:
        sample = str(raw).strip()
        parsed = transform(sample, field, hint)
        if hint == "integer_cents":
            good = parsed is not None and parsed * 100 == Decimal(sample)
        elif hint == "split_last_first":
            parts = split_last_first(sample)
            good = parts is not None and ",".join(parts) == ",".join(part.strip() for part in sample.split(","))
        elif hint == "parse_date_mmddyy":
            good = parsed is not None and parsed.strftime("%m%d%y") == sample
        elif field in date_fields:
            # Existing non-ISO formats remain visible to deterministic Rule 006.
            good = parsed is not None or bool(DATE_MDY_REGEX.fullmatch(sample) or DATE_MON_REGEX.fullmatch(sample))
        else:
            good = parsed is not None
        valid += good
    # Unusual values should still reach validation for standard mappings.
    return valid == len(values) if hint in NEW_HINT_FIELDS else valid / len(values) >= 0.8
