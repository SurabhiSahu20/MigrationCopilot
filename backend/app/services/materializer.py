"""Project approved source fields into the supported STAR entities."""

from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import re

from app.services.transforms import INTEGER_CENTS, compact_date, hint_matches_field, split_last_first

CUSTOMER_SOURCES = {
    "raw_customers_sales": "SALES",
    "raw_customers_service": "SERVICE",
    "raw_customers_accounting": "ACCOUNTING",
}
SOURCE_TARGETS = {
    **{table: "customers_unified" for table in CUSTOMER_SOURCES},
    "raw_vehicles": "vehicles",
    "raw_repair_orders": "repair_orders",
    "raw_ro_lines": "ro_lines",
    "raw_gl_journals": "gl_journal_lines",
}
PROJECTED_FIELDS = {
    "customers_unified": "unified_customer_id first_name last_name email phone address customer_deposit balance_due",
    "vehicles": "vin model_year make model trim current_odometer unified_customer_id",
    "repair_orders": "ro_id legacy_customer_id vin status ro_open_date raw_ro_open_date_str ro_close_date raw_ro_close_date_str odometer_reading ro_total balance_due",
    "ro_lines": "ro_line_id ro_id line_number op_code description labor_amount parts_amount line_total",
    "gl_journal_lines": "gl_line_id journal_entry_id account_code account_name memo debit_amount credit_amount",
    "gl_journals": "journal_entry_id entry_date raw_entry_date_str description",
}
MONEY_FIELDS = {"ro_total", "line_total", "debit_amount", "credit_amount", "customer_deposit",
                "balance_due", "labor_amount", "parts_amount"}
DATE_FIELDS = {"ro_open_date", "ro_close_date", "entry_date"}
INTEGER_FIELDS = {"model_year", "current_odometer", "odometer_reading", "line_number"}
ZERO = Decimal("0.00")


def quote_identifier(value):
    return '"' + value.replace('"', '""') + '"'


def parse_money(value, strip_currency=False):
    if value is None or not str(value).strip():
        return ZERO
    text = str(value).strip()
    if strip_currency and re.fullmatch(r"[-+]?\$?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        text = text.replace("$", "").replace(",", "")
    try:
        amount = Decimal(text)
        if amount.is_finite() and abs(amount) <= Decimal("9999999999.99"):
            cents = amount.quantize(ZERO)
            if cents == amount:
                return cents
    except InvalidOperation:
        pass
    return None


def projected_field(source, table, column):
    primary = SOURCE_TARGETS.get(source)
    if primary is None or (table != primary and not (primary == "gl_journal_lines" and table == "gl_journals")):
        return None
    if column in PROJECTED_FIELDS[table].split() and not column.startswith("raw_"):
        return column
    return None


def approved_projection(conn, migration_id):
    schemas = defaultdict(set)
    for table, column in conn.execute("""
        SELECT table_name, column_name FROM information_schema.columns
        WHERE starts_with(table_name, 'raw_')
    """).fetchall():
        schemas[table].add(column)
    proposals = conn.execute("""
        SELECT legacy_table, legacy_column, target_table, target_column, transform_hint
        FROM mapping_proposals WHERE migration_id = ? AND status = 'confirmed'
    """, [migration_id]).fetchall()
    for table, column, target in conn.execute("""
        SELECT legacy_table, legacy_column, resolved_target FROM quarantined_columns
        WHERE migration_id = ? AND resolution_status = 'MAPPED_MANUALLY'
    """, [migration_id]).fetchall():
        target_table, _, target_column = (target or "").partition(".")
        proposals.append((table, column, target_table, target_column, "none"))

    bindings = defaultdict(dict)
    blockers = []
    for table, column, target_table, target, hint in proposals:
        if not projected_field(table, target_table, target) or column not in schemas[table] or not hint_matches_field(target, hint):
            blockers.append({"code": "UNSUPPORTED_MAPPING", "table": table, "field": column})
            continue
        occupied = bindings[table]
        keys = (target, "last_name") if hint in {"split_full_name", "split_last_first"} and target == "first_name" else (target,)
        if any(key in occupied for key in keys) or any(column == source for source, _ in occupied.values()):
            blockers.append({"code": "AMBIGUOUS_MAPPING", "table": table, "field": column})
            continue
        occupied[target] = (column, hint)
        if len(keys) == 2:
            occupied["last_name"] = (column, "split_comma_surname" if hint == "split_last_first" else "split_last_name")
    return schemas, bindings, blockers


def transform(value, field, hint):
    cleaned = str(value).strip() if value is not None else ""
    if field in MONEY_FIELDS:
        if hint == "integer_cents":
            if not cleaned:
                return ZERO
            return parse_money(Decimal(cleaned).scaleb(-2)) if INTEGER_CENTS.fullmatch(cleaned) else None
        return parse_money(cleaned, hint == "strip_currency")
    if field in DATE_FIELDS:
        if hint == "parse_date_mmddyy":
            return compact_date(cleaned)
        try:
            return date.fromisoformat(cleaned) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned) else None
        except ValueError:
            return None
    if field in INTEGER_FIELDS:
        return int(cleaned) if re.fullmatch(r"[+-]?\d+", cleaned) else None
    if hint in {"split_last_first", "split_comma_surname"}:
        parts = split_last_first(cleaned)
        if parts is None:
            return ""
        return parts[1] if hint == "split_last_first" else parts[0]
    if hint in {"split_full_name", "split_last_name"}:
        parts = cleaned.rsplit(None, 1)
        return (parts[0] if parts else "") if hint == "split_full_name" else (parts[1] if len(parts) == 2 else "")
    if hint == "trim_upper" or field in {"vin", "status"}:
        return cleaned.upper()
    return cleaned


def source_rows(conn, table, bindings):
    columns = sorted({column for column, _ in bindings.values()})
    if not columns:
        return []
    selected = ", ".join(quote_identifier(column) for column in columns)
    rows = []
    for index, values in enumerate(conn.execute(f"SELECT {selected} FROM {quote_identifier(table)}").fetchall(), 1):
        raw = dict(zip(columns, values))
        row = {"_row": index}
        for field, (column, hint) in bindings.items():
            row[field] = transform(raw[column], field, hint)
            if field in DATE_FIELDS:
                row[f"raw_{field}_str"] = raw[column]
        rows.append(row)
    return rows


def materialize_raw_to_canonical(conn, migration_id):
    _, bindings, _ = approved_projection(conn, migration_id)
    batches = {}
    defaults = {"vin": "", "status": "", "ro_id": "", "line_number": 1,
                "journal_entry_id": "", "account_code": ""}
    for source, target in SOURCE_TARGETS.items():
        rows = source_rows(conn, source, bindings[source])
        if target == "customers_unified":
            continue
        fields = PROJECTED_FIELDS[target].split()
        batches[target] = (fields, [
            [row.get(field, defaults.get(field)) for field in fields]
            for row in rows if row.get(fields[0])
        ])
        if target == "gl_journal_lines":
            headers = defaultdict(list)
            for row in rows:
                if row.get("journal_entry_id"):
                    headers[row["journal_entry_id"]].append(row)
            batches["gl_journals"] = (PROJECTED_FIELDS["gl_journals"].split(), [
                (journal, min((r["entry_date"] for r in group if r.get("entry_date")), default=None),
                 min((r["raw_entry_date_str"] for r in group if r.get("raw_entry_date_str")), default=None),
                 min((r.get("description") or r.get("memo") or "" for r in group)))
                for journal, group in headers.items()
            ])

    conn.begin()
    try:
        for target, (fields, rows) in batches.items():
            conn.execute(f"DELETE FROM {target}")
            if rows:
                columns = ", ".join(fields)
                marks = ", ".join("?" for _ in fields)
                conn.executemany(f"INSERT INTO {target} ({columns}) VALUES ({marks})", rows)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
