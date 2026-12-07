"""Allowlist-only metadata profiler and pre-flight PII firewall scrubber."""

import re
import json
from decimal import Decimal
from typing import Dict, List, Any, Set, Union
import duckdb
from pydantic import BaseModel
from app.services.materializer import quote_identifier

class PIILeakageBlockedError(Exception):
    """Raised when raw customer PII is detected in an outbound AI payload."""
    pass

class MaskedColumnProfile(BaseModel):
    column_name: str
    inferred_type: str
    null_rate: float
    distinct_ratio: float
    min_length: int
    max_length: int
    masked_sample_patterns: List[str]

class MaskedTableProfile(BaseModel):
    table_name: str
    row_count: int
    columns: List[MaskedColumnProfile]

# Regex patterns for detecting and scrubbing data types to abstract patterns
EMAIL_REGEX = re.compile(r'^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$')
PHONE_REGEX = re.compile(r'^\+?1?\s*\(?[0-9]{3}\)?[-.\s]?[0-9]{3}[-.\s]?[0-9]{4}$')
DATE_ISO_REGEX = re.compile(r'^\d{4}-\d{2}-\d{2}$')
DATE_MDY_REGEX = re.compile(r'^\d{1,2}/\d{1,2}/\d{2,4}$')
DATE_MON_REGEX = re.compile(r'^\d{1,2}-[a-zA-Z]{3}-\d{2,4}$')
DECIMAL_REGEX = re.compile(r'^-?\$?\s*\d+(\.\d{1,4})?$')
INT_REGEX = re.compile(r'^-?\d+$')
VIN_REGEX = re.compile(r'^[A-HJ-NPR-Z0-9]{17}$', re.IGNORECASE)

def scrub_value_to_pattern(val: str, col_name: str) -> str:
    """Deterministically convert a raw data value into a synthetic pattern string."""
    v = str(val).strip()
    if not v:
        return "[EMPTY]"
    
    col_lower = col_name.lower()
    
    # 1. Email pattern
    if "@" in v and EMAIL_REGEX.match(v):
        return "[MASKED_EMAIL: a***@d***.com]"
    
    # 2. Phone pattern
    digits = re.sub(r'\D', '', v)
    if len(digits) == 10 or ("phone" in col_lower or "mobile" in col_lower or "ph_" in col_lower):
        if len(digits) >= 7:
            return "[MASKED_PHONE: (XXX) XXX-XXXX]"

    # 3. VIN pattern
    if ("vin" in col_lower or "vh_id" in col_lower) or (len(v) == 17 and VIN_REGEX.match(v)):
        return "[PATTERN_VIN: 17-CHAR-ALPHANUM]"

    # 4. SSN / Tax ID pattern
    if re.match(r'^\d{3}-\d{2}-\d{4}$', v):
        return "[MASKED_TAX_ID: XXX-XX-XXXX]"

    if "date" in col_lower and re.fullmatch(r"[0-9]{6}", v):
        return "[PATTERN_DATE: MMDDYY]"
    if re.search(r"(?:^|[^a-z0-9])cents?(?:$|[^a-z0-9])", col_lower) and INT_REGEX.match(v):
        return "[PATTERN_INTEGER_CENTS]"
    if "," in v and ("name" in col_lower or "full_nm" in col_lower):
        return "[PATTERN_NAME: LAST,FIRST]"

    # 5. Currency / Monetary amount pattern
    if ("amt" in col_lower or "bal" in col_lower or "tot" in col_lower or "dr_" in col_lower or "cr_" in col_lower or "dep" in col_lower) and DECIMAL_REGEX.match(v):
        return "[PATTERN_DECIMAL: $###.##]"

    # 6. Dates
    if DATE_ISO_REGEX.match(v):
        return "[PATTERN_DATE: YYYY-MM-DD]"
    if DATE_MDY_REGEX.match(v):
        return "[PATTERN_DATE: MM/DD/YYYY]"
    if DATE_MON_REGEX.match(v):
        return "[PATTERN_DATE: DD-Mon-YY]"

    # 7. Name / Free-text person columns
    name_hints = ["name", "fname", "lname", "cust", "full_nm", "addr", "street"]
    if any(h in col_lower for h in name_hints):
        parts = v.split()
        if len(parts) >= 2:
            return f"[MASKED_NAME: <Alpha({len(parts[0])})> <Alpha({len(parts[1])})>]"
        return f"[MASKED_NAME: <Alpha({len(v)})>]"

    # 8. Numeric amounts & counts
    if DECIMAL_REGEX.match(v):
        return "[PATTERN_DECIMAL: ###.##]"
    if INT_REGEX.match(v):
        return "[PATTERN_INT: #####]"

    # 9. Generic Alphanumeric identifier
    if len(v) <= 12 and re.match(r'^[A-Za-z0-9_-]+$', v):
        return f"[PATTERN_CODE: <Alphanum({len(v)})>]"

    return f"[PATTERN_TEXT: <Text(len={len(v)})>]"

def infer_column_type(sample_values: List[str]) -> str:
    """Infer high-level column data type from sample values."""
    non_empty = [v for v in sample_values if v and v != "None"]
    if not non_empty:
        return "VARCHAR"
    
    all_int = all(INT_REGEX.match(v) for v in non_empty)
    if all_int:
        return "INTEGER"
    
    all_dec = all(DECIMAL_REGEX.match(v) for v in non_empty)
    if all_dec:
        return "DECIMAL"
    
    all_date = all(
        DATE_ISO_REGEX.match(v) or DATE_MDY_REGEX.match(v) or DATE_MON_REGEX.match(v)
        for v in non_empty
    )
    if all_date:
        return "DATE"
    
    return "VARCHAR"

def build_masked_table_profile(
    conn: duckdb.DuckDBPyConnection,
    table_name: str
) -> MaskedTableProfile:
    """Profile a raw table and scrub all real data into an allowlist-only metadata profile."""
    table_sql = quote_identifier(table_name)
    total_rows = conn.execute(f'SELECT COUNT(*) FROM {table_sql}').fetchone()[0]
    columns_info = conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
        [table_name]
    ).fetchall()
    
    column_profiles: List[MaskedColumnProfile] = []
    
    for (col_name,) in columns_info:
        if col_name == "_raw_row_num":
            continue
        
        # Calculate null / empty rate
        column_sql = quote_identifier(col_name)
        null_count = conn.execute(
            f'SELECT COUNT(*) FROM {table_sql} WHERE {column_sql} IS NULL OR {column_sql} = \'\' OR {column_sql} = \'None\''
        ).fetchone()[0]
        null_rate = round(null_count / total_rows, 4) if total_rows > 0 else 0.0
        
        # Calculate distinct count
        distinct_count = conn.execute(
            f'SELECT COUNT(DISTINCT {column_sql}) FROM {table_sql} WHERE {column_sql} IS NOT NULL AND {column_sql} != \'\''
        ).fetchone()[0]
        distinct_ratio = round(distinct_count / total_rows, 4) if total_rows > 0 else 0.0
        
        # Fetch non-null samples
        sample_rows = conn.execute(
            f'SELECT {column_sql} FROM {table_sql} WHERE {column_sql} IS NOT NULL AND {column_sql} != \'\' LIMIT 50'
        ).fetchall()
        samples = [str(r[0]) for r in sample_rows]
        
        lengths = [len(s) for s in samples] if samples else [0]
        min_length = min(lengths)
        max_length = max(lengths)
        inferred_type = infer_column_type(samples)
        
        # Generate exactly 3 distinct pattern strings
        patterns: List[str] = []
        for s in samples:
            pat = scrub_value_to_pattern(s, col_name)
            if pat not in patterns:
                patterns.append(pat)
            if len(patterns) >= 3:
                break
        
        if not patterns:
            patterns = ["[PATTERN: EMPTY]"]
        
        column_profiles.append(MaskedColumnProfile(
            column_name=col_name,
            inferred_type=inferred_type,
            null_rate=null_rate,
            distinct_ratio=distinct_ratio,
            min_length=min_length,
            max_length=max_length,
            masked_sample_patterns=patterns
        ))
    
    return MaskedTableProfile(
        table_name=table_name,
        row_count=total_rows,
        columns=column_profiles
    )

def collect_raw_pii_set(conn: duckdb.DuckDBPyConnection) -> Set[str]:
    """Collect raw PII tokens using each registered domain pack's FieldSpec.is_pii metadata."""
    from app.domains import ordered_packs

    pii_tokens: Set[str] = set()
    staged_tables = {
        t[0]
        for t in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE starts_with(table_name, 'raw_')"
        ).fetchall()
    }
    stop_words = {"street", "avenue", "austin", "texas", "example", "road", "drive"}

    for pack in ordered_packs():
        vocab = pack.load_vocab()
        pii_headers_cfg = vocab.get("pii_headers", {})
        targets_by_name = {t.name: t for t in pack.targets}
        for spec in pack.sources:
            if spec.raw_table not in staged_tables:
                continue
            target = targets_by_name.get(spec.target_table)
            if target is None:
                continue
            pii_fields = [f for f in target.fields if f.is_pii]
            if not pii_fields:
                continue
            cols = [
                c[0]
                for c in conn.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
                    [spec.raw_table],
                ).fetchall()
            ]
            for field in pii_fields:
                hints = [h.lower() for h in (field.name, *pii_headers_cfg.get(field.name, ()))]
                matched_cols = [c for c in cols if any(h in c.lower() for h in hints)]
                for pcol in matched_cols:
                    rows = conn.execute(
                        f"SELECT DISTINCT {quote_identifier(pcol)} FROM {quote_identifier(spec.raw_table)}"
                    ).fetchall()
                    for (val,) in rows:
                        if val is None:
                            continue
                        val_str = str(val).strip()
                        if not val_str:
                            continue
                        if field.pii_token_mode == "exact":
                            if len(val_str) >= 8:
                                pii_tokens.add(val_str.lower())
                            continue
                        for word in re.findall(r"[A-Za-z0-9_.-]+", val_str):
                            if (
                                len(word) >= 4
                                or (field.pii_short_name and len(word) >= 2 and word.isalpha())
                            ) and word.lower() not in stop_words:
                                pii_tokens.add(word.lower())
    return pii_tokens


def assert_no_pii_in_payload(payload: Union[str, Dict[str, Any], List[Any]], raw_pii_set: Set[str]) -> bool:
    """Pre-flight firewall assertion: aborts with PIILeakageBlockedError if any raw PII token leaks."""
    if isinstance(payload, (dict, list)):
        payload_str = json.dumps(payload, default=str)
    else:
        payload_str = str(payload)
    
    payload_lower = payload_str.lower()
    
    for token in raw_pii_set:
        # Word boundary token matching to prevent substrings like 'Mark' matching 'marketing'
        pattern = rf'(?<![^\W_]){re.escape(token)}(?![^\W_])'
        if re.search(pattern, payload_lower):
            raise PIILeakageBlockedError(
                "PII Leakage Blocked! A prohibited raw token was detected in the outbound AI payload."
            )
    
    return True
