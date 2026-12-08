"""Project approved source fields into canonical domain target entities."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from app.domains import ordered_packs
from app.domains.base import SourceSpec, TargetTable
from app.services.transforms import INTEGER_CENTS, compact_date, hint_matches_field, split_last_first

ZERO = Decimal("0.00")


def get_customer_sources() -> dict[str, str]:
    """Return raw customer table -> department mapping from registered packs."""
    return {
        spec.raw_table: spec.department
        for pack in ordered_packs()
        for spec in pack.sources
        if spec.department and spec.target_table == "customers_unified"
    }


def get_source_specs() -> dict[str, SourceSpec]:
    """Return SourceSpec objects keyed by raw_table across registered packs."""
    return {spec.raw_table: spec for pack in ordered_packs() for spec in pack.sources}


def get_source_targets() -> dict[str, str]:
    """Return raw_table -> primary canonical target_table mapping."""
    return {spec.raw_table: spec.target_table for pack in ordered_packs() for spec in pack.sources}


def get_target_tables() -> dict[str, TargetTable]:
    """Return TargetTable specifications keyed by table name."""
    return {target.name: target for pack in ordered_packs() for target in pack.targets}


def get_projected_fields() -> dict[str, str]:
    """Return space-joined projected field names per canonical target table."""
    return {name: " ".join(target.projected_field_names()) for name, target in get_target_tables().items()}


def get_money_fields() -> set[str]:
    """Return protected monetary field names across all registered packs."""
    return {f.name for target in get_target_tables().values() for f in target.fields if f.is_money}


def get_decimal_fields() -> set[str]:
    """Return all decimal/money-formatted field names (protected or not) across packs."""
    return {f.name for target in get_target_tables().values() for f in target.fields if f.kind == "money"}


def get_date_fields() -> set[str]:
    """Return date field names across all registered packs."""
    return {f.name for target in get_target_tables().values() for f in target.fields if f.kind == "date"}


def get_integer_fields() -> set[str]:
    """Return integer field names across all registered packs."""
    return {f.name for target in get_target_tables().values() for f in target.fields if f.kind == "int"}


def get_upper_fields() -> set[str]:
    """Return field names normalized to uppercase during projection."""
    return {f.name for target in get_target_tables().values() for f in target.fields if f.upper}


def get_materializer_defaults() -> dict[str, Any]:
    """Return default values for non-null projected columns during materialization."""
    return {
        f.name: f.materializer_default
        for target in get_target_tables().values()
        for f in target.fields
        if f.materializer_default is not None
    }


CUSTOMER_SOURCES = get_customer_sources()
SOURCE_TARGETS = get_source_targets()
PROJECTED_FIELDS = get_projected_fields()
MONEY_FIELDS = get_money_fields()
DATE_FIELDS = get_date_fields()
INTEGER_FIELDS = get_integer_fields()


def quote_identifier(value: str) -> str:
    """Safely double-quote a SQL identifier for DuckDB."""
    return '"' + value.replace('"', '""') + '"'


def parse_money(value: Any, strip_currency: bool = False) -> Decimal | None:
    """Parse exact Decimal dollar value with 2 fractional digits."""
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


def projected_field(source: str, table: str, column: str) -> str | None:
    """Return column name if (source -> table.column) is a valid projected target."""
    spec = get_source_specs().get(source)
    if spec is None or (table != spec.target_table and table not in spec.extra_targets):
        return None
    target = get_target_tables().get(table)
    if target is None:
        return None
    if column in target.projected_field_names() and not column.startswith("raw_"):
        return column
    return None


def approved_projection(conn: Any, migration_id: str):
    """Build per-source confirmed field bindings and collect mapping blockers."""
    schemas: dict[str, set[str]] = defaultdict(set)
    for table, column in conn.execute(
        """
        SELECT table_name, column_name FROM information_schema.columns
        WHERE starts_with(table_name, 'raw_')
        """
    ).fetchall():
        schemas[table].add(column)
    proposals = conn.execute(
        """
        SELECT legacy_table, legacy_column, target_table, target_column, transform_hint
        FROM mapping_proposals WHERE migration_id = ? AND status = 'confirmed'
        """,
        [migration_id],
    ).fetchall()
    for table, column, target in conn.execute(
        """
        SELECT legacy_table, legacy_column, resolved_target FROM quarantined_columns
        WHERE migration_id = ? AND resolution_status = 'MAPPED_MANUALLY'
        """,
        [migration_id],
    ).fetchall():
        target_table, _, target_column = (target or "").partition(".")
        proposals.append((table, column, target_table, target_column, "none"))

    bindings: dict[str, dict[str, tuple[str, str]]] = defaultdict(dict)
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


def transform(value: Any, field: str, hint: str) -> Any:
    """Apply deterministic field-kind and transform-hint normalization."""
    cleaned = str(value).strip() if value is not None else ""
    if field in get_decimal_fields():
        if hint == "integer_cents":
            if not cleaned:
                return ZERO
            return parse_money(Decimal(cleaned).scaleb(-2)) if INTEGER_CENTS.fullmatch(cleaned) else None
        return parse_money(cleaned, hint == "strip_currency")
    if field in get_date_fields():
        if hint == "parse_date_mmddyy":
            return compact_date(cleaned)
        try:
            return date.fromisoformat(cleaned) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned) else None
        except ValueError:
            return None
    if field in get_integer_fields():
        return int(cleaned) if re.fullmatch(r"[+-]?\d+", cleaned) else None
    if hint in {"split_last_first", "split_comma_surname"}:
        parts = split_last_first(cleaned)
        if parts is None:
            return ""
        return parts[1] if hint == "split_last_first" else parts[0]
    if hint in {"split_full_name", "split_last_name"}:
        parts = cleaned.rsplit(None, 1)
        return (parts[0] if parts else "") if hint == "split_full_name" else (parts[1] if len(parts) == 2 else "")
    if hint == "trim_upper" or field in get_upper_fields():
        return cleaned.upper()
    return cleaned


def source_rows(conn: Any, table: str, bindings: dict[str, tuple[str, str]]) -> list[dict[str, Any]]:
    """Project raw table rows according to approved field bindings."""
    columns = sorted({column for column, _ in bindings.values()})
    if not columns:
        return []
    date_fields = get_date_fields()
    selected = ", ".join(quote_identifier(column) for column in columns)
    rows = []
    for index, values in enumerate(conn.execute(f"SELECT {selected} FROM {quote_identifier(table)}").fetchall(), 1):
        raw = dict(zip(columns, values))
        row: dict[str, Any] = {"_row": index}
        for field, (column, hint) in bindings.items():
            row[field] = transform(raw[column], field, hint)
            if field in date_fields:
                row[f"raw_{field}_str"] = raw[column]
        rows.append(row)
    return rows


def _unique_key_rows(rows: list[dict[str, Any]], key_field: str) -> list[dict[str, Any]]:
    """Keep non-blank primary keys, retaining first occurrence if duplicates exist."""
    seen: set[Any] = set()
    retained: list[dict[str, Any]] = []
    for row in rows:
        key = row.get(key_field)
        if not key or key in seen:
            continue
        seen.add(key)
        retained.append(row)
    return retained


def materialize_raw_to_canonical(conn: Any, migration_id: str, *, packs=None) -> None:
    """Materialize staged raw_* tables for active packs and clear inactive canonical tables."""
    schemas, bindings, _ = approved_projection(conn, migration_id)
    targets = get_target_tables()
    defaults = get_materializer_defaults()
    active_list = list(ordered_packs() if packs is None else packs)
    projected_by_source: dict[str, list[dict[str, Any]]] = {}
    batches: dict[str, tuple[list[str], list[list[Any]]]] = {}

    all_canonical_tables = {
        spec.target_table for p in ordered_packs() for spec in p.sources if spec.materialize
    } | {
        extra for p in ordered_packs() for spec in p.sources for extra in spec.extra_targets
    }

    for pack in active_list:
        for spec in pack.sources:
            rows = source_rows(conn, spec.raw_table, bindings[spec.raw_table]) if spec.raw_table in schemas else []
            projected_by_source[spec.raw_table] = rows
            if not spec.materialize:
                continue
            target_table = targets[spec.target_table]
            fields = list(target_table.projected_field_names())
            retained = _unique_key_rows(rows, target_table.primary_key)
            batches[spec.target_table] = (
                fields,
                [[row.get(field, defaults.get(field)) for field in fields] for row in retained],
            )

    conn.begin()
    try:
        for table_name in sorted(all_canonical_tables - batches.keys()):
            conn.execute(f"DELETE FROM {table_name}")
        for target, (fields, rows) in batches.items():
            conn.execute(f"DELETE FROM {target}")
            if rows:
                columns = ", ".join(fields)
                marks = ", ".join("?" for _ in fields)
                conn.executemany(f"INSERT INTO {target} ({columns}) VALUES ({marks})", rows)
        for pack in active_list:
            if pack.post_materialize is not None:
                pack.post_materialize(conn, migration_id, projected_by_source, bindings)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
