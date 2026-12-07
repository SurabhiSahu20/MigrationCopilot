"""Reconcile source money, the verified package, and controller decisions."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import uuid4

from app.domains import ordered_packs
from app.domains.base import ControlTotal
from app.services.materializer import (
    approved_projection,
    get_money_fields,
    get_source_specs,
    get_target_tables,
    source_rows,
)

ZERO = Decimal("0.00")


def get_control_totals(packs=None) -> list[ControlTotal]:
    """Return ControlTotal definitions across the given (or all) packs in display order."""
    pack_list = ordered_packs() if packs is None else packs
    indexed = [
        (ct.display_order, idx, ct)
        for idx, ct in enumerate(
            ct for pack in pack_list for ct in pack.control_totals
        )
    ]
    indexed.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in indexed]


def get_fields(packs=None) -> tuple[str, ...]:
    """Return ordered unique protected control-total metric names."""
    seen: list[str] = []
    for ct in get_control_totals(packs):
        if ct.metric not in seen:
            seen.append(ct.metric)
    return tuple(seen)


def get_export_columns(packs=None) -> dict[str, str]:
    """Return export column lists keyed by canonical target table name."""
    pack_list = ordered_packs() if packs is None else packs
    return {
        target.name: " ".join(target.export_columns)
        for pack in pack_list
        for target in pack.targets
    }


def _active_packs(conn: Any):
    """Return packs with staged raw_* sources or populated canonical tables in this workspace."""
    staged = {
        row[0]
        for row in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE starts_with(table_name, 'raw_')"
        ).fetchall()
    }
    all_registered = ordered_packs()
    active = []
    for pack in all_registered:
        if any(spec.raw_table in staged for spec in pack.sources):
            active.append(pack)
            continue
        if any(conn.execute(f"SELECT 1 FROM {t.name} LIMIT 1").fetchone() is not None for t in pack.targets):
            active.append(pack)
    return active or all_registered


FIELDS = get_fields()
EXPORT_COLUMNS = get_export_columns()


def _source_domains() -> dict[str, str]:
    return {spec.raw_table: pack.name for pack in ordered_packs() for spec in pack.sources}


def records(conn: Any, query: str, parameters: Any = ()) -> list[dict[str, Any]]:
    """Execute a SQL query and return rows as column-keyed dicts."""
    result = conn.execute(query, parameters)
    return [dict(zip((column[0] for column in result.description), row)) for row in result.fetchall()]


def source_money(conn: Any, migration_id: str):
    """Compare the approved source projection with the separately edited canonical data."""
    lineage = {
        (table, legacy.strip()): unified
        for table, legacy, unified in conn.execute(
            "SELECT legacy_source_table, legacy_customer_id, unified_customer_id FROM merge_lineage"
        ).fetchall()
    }
    schemas, bindings, blockers = approved_projection(conn, migration_id)
    facts: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: ZERO)
    void_orders: set[str] = set()
    money_fields = get_money_fields()
    control_totals = get_control_totals()
    metric_by_entity_field = {
        (ct.entity_table, ct.source_field): ct for ct in control_totals
    }
    target_tables = get_target_tables()

    for spec in (s for p in ordered_packs() for s in p.sources):
        table = spec.raw_table
        if table not in schemas:
            continue
        entity = spec.effective_entity
        target_spec = target_tables.get(spec.target_table)
        target_money = {f.name for f in target_spec.fields if f.is_money} if target_spec else set()
        if not spec.required_fields and not target_money and not any(
            ct.entity_table in {spec.target_table, entity} for ct in control_totals
        ):
            continue

        mapped = bindings[table]
        required = set(spec.required_fields) | {spec.record_key}
        if missing := required - mapped.keys():
            blockers.append({"code": "UNAPPROVED_SOURCE_FIELDS", "table": table, "fields": sorted(missing)})

        for row in source_rows(conn, table, mapped):
            ref = row.get(spec.record_key) or ""
            if entity == "repair_orders" and row.get("status") == "VOID":
                void_orders.add(ref)
            if entity == "customers_unified":
                ref = lineage.get((table, ref), f"{table}/{ref}")
            key_ref = ref or f'{table}/row/{row["_row"]}'
            for column in sorted(money_fields & mapped.keys()):
                amount = row[column]
                if amount is None:
                    blockers.append(
                        {
                            "code": "UNPARSEABLE_AMOUNT",
                            "table": table,
                            "field": mapped[column][0],
                            "record_ref": key_ref,
                            "row": row["_row"],
                        }
                    )
                    continue
                if column in spec.nonnegative_money_fields and amount < ZERO:
                    blockers.append(
                        {
                            "code": "NEGATIVE_MONEY_BALANCE",
                            "table": table,
                            "field": mapped[column][0],
                            "record_ref": key_ref,
                            "row": row["_row"],
                            "amount": str(amount),
                        }
                    )
                ct = metric_by_entity_field.get((entity, column))
                if ct is None:
                    continue
                if ct.exclude_when is not None and ct.exclude_when(row):
                    continue
                if (
                    spec.parent_table == "repair_orders"
                    and spec.child_parent_key
                    and row.get(spec.child_parent_key) in void_orders
                ):
                    continue
                facts[entity, key_ref, ct.metric] += amount

    for table, column, target in conn.execute(
        """
        SELECT legacy_table, legacy_column, target_column FROM mapping_proposals
        WHERE migration_id = ? AND status <> 'confirmed'
        """,
        [migration_id],
    ).fetchall():
        if target in money_fields and column not in {source for source, _ in bindings[table].values()}:
            blockers.append({"code": "UNAPPROVED_MONEY_COLUMNS", "table": table, "field": column})

    return facts, blockers, void_orders


def verified_rows(conn: Any, migration_id: str, void_orders: set[str], active_packs=None):
    """Collect verified, excluded, held, and orphan rows across active canonical tables."""
    excluded: dict[str, set[str]] = defaultdict(set)
    held: dict[str, set[str]] = defaultdict(set)
    for table, ref in conn.execute(
        """
        SELECT DISTINCT entity_table, record_ref FROM reconciliation_ledger
        WHERE migration_id = ? AND NOT superseded AND action = 'EXCLUDED_BY_CONTROLLER'
        """,
        [migration_id],
    ).fetchall():
        excluded[table].add(ref)
    for table, ref in conn.execute(
        """
        SELECT DISTINCT entity_table, record_ref FROM review_queue
        WHERE migration_id = ? AND tier = 3 AND status = 'PENDING'
        """,
        [migration_id],
    ).fetchall():
        held[table].add(ref)

    package = {}
    orphan_lines = []
    for table, column_list in get_export_columns(active_packs).items():
        columns = column_list.split()
        rows = records(conn, f"SELECT {', '.join(columns)} FROM {table} ORDER BY {columns[0]}")
        retained = []
        for row in rows:
            ref = row[columns[0]]
            if table == "repair_orders":
                if ref in void_orders:
                    excluded[table].add(ref)
                    continue
                if row["vin"] in excluded["vehicles"] or row["unified_customer_id"] in excluded["customers_unified"]:
                    excluded[table].add(ref)
                elif row["vin"] in held["vehicles"] or row["unified_customer_id"] in held["customers_unified"]:
                    held[table].add(ref)
            if table == "ro_lines":
                if ref in excluded[table] or ref in held[table]:
                    continue
                parent = row["ro_id"]
                if parent in void_orders:
                    continue
                if parent in excluded["repair_orders"]:
                    excluded[table].add(ref)
                elif parent in held["repair_orders"]:
                    held[table].add(ref)
                elif "repair_orders" not in package or parent not in package["repair_orders"][1]:
                    orphan_lines.append(ref)
                    continue
            if table == "gl_journal_lines":
                if "gl_journals" not in package or row["journal_entry_id"] not in package["gl_journals"][1]:
                    continue
            if ref not in excluded[table] and ref not in held[table]:
                retained.append(row)
        package[table] = (columns, {row[columns[0]]: row for row in retained})

    if "customers_unified" in package and "vehicles" in package:
        customers = package["customers_unified"][1]
        legacy_owners = dict(conn.execute("SELECT legacy_customer_id, unified_customer_id FROM merge_lineage").fetchall())
        for vehicle in package["vehicles"][1].values():
            owner = legacy_owners.get(vehicle["unified_customer_id"], vehicle["unified_customer_id"])
            vehicle["unified_customer_id"] = owner if owner in customers else None

    if "ro_lines" in package and "repair_orders" in package:
        line_sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for line in package["ro_lines"][1].values():
            if line["line_total"] is not None:
                line_sums[line["ro_id"]] += line["line_total"]
        for ref, order in package["repair_orders"][1].items():
            order["calculated_line_sum"] = line_sums[ref]
    return package, excluded, orphan_lines


def record_amounts(conn: Any, table: str, ref: str) -> dict[str, Decimal]:
    """Capture field-specific amounts at the point of a controller adjustment."""
    if table == "repair_orders":
        row = conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = ?", [ref]).fetchone()
        return {"ro_total": row[0]} if row else {}
    if table == "ro_lines":
        row = conn.execute("SELECT line_total FROM ro_lines WHERE ro_line_id = ?", [ref]).fetchone()
        return {"ro_line_total": row[0]} if row else {}
    if table == "gl_journals":
        debit, credit = conn.execute(
            """
            SELECT COALESCE(SUM(debit_amount), 0.00), COALESCE(SUM(credit_amount), 0.00)
            FROM gl_journal_lines WHERE journal_entry_id = ?
            """,
            [ref],
        ).fetchone()
        return {"gl_debits": debit, "gl_credits": credit}
    target = get_target_tables().get(table)
    table_cts = [ct for ct in get_control_totals() if ct.entity_table == table]
    if not target or not table_cts:
        return {}
    cols = ", ".join(ct.source_field for ct in table_cts)
    row = conn.execute(f"SELECT {cols} FROM {table} WHERE {target.primary_key} = ?", [ref]).fetchone()
    if not row:
        return {}
    return {ct.metric: val for ct, val in zip(table_cts, row) if val is not None}


def log_void_orders(conn: Any, migration_id: str) -> None:
    """Record each source VOID order once, independently of its dollar amount."""
    conn.execute(
        """
        INSERT INTO reconciliation_ledger (
            ledger_id, migration_id, entity_table, record_ref, tier, action, actor,
            legacy_amount, verified_amount, variance_amount
        )
        SELECT uuid(), ?, 'repair_orders', r.ro_id, 1, 'VOID_EXCLUDED_FROM_REVENUE',
               'SYSTEM_DETERMINISTIC', r.ro_total, 0.00, r.ro_total
        FROM repair_orders r WHERE r.status = 'VOID' AND NOT EXISTS (
            SELECT 1 FROM reconciliation_ledger l
            WHERE l.migration_id = ? AND NOT l.superseded AND l.record_ref = r.ro_id AND l.action = 'VOID_EXCLUDED_FROM_REVENUE'
        )
        """,
        [migration_id, migration_id],
    )


@dataclass
class Reconciliation:
    control_totals: list
    unexplained_dollars: Decimal
    tier3_pending_count: int
    blockers: list
    package: dict
    exclusions: list

    def summary(self):
        return {
            "control_totals": self.control_totals,
            "unexplained_dollars": str(self.unexplained_dollars),
            "tier3_pending_count": self.tier3_pending_count,
            "blockers": self.blockers,
            "can_release": not self.blockers and self.tier3_pending_count == 0 and self.unexplained_dollars == ZERO,
        }


def reconcile(conn: Any, migration_id: str) -> Reconciliation:
    """Reconcile source totals, verified package totals, approved adjustments, and exclusions."""
    active_packs = _active_packs(conn)
    legacy, blockers, void_orders = source_money(conn, migration_id)
    package, excluded, orphans = verified_rows(conn, migration_id, void_orders, active_packs=active_packs)
    for ref in orphans:
        blockers.append({"code": "ORPHAN_RO_LINE", "record_ref": ref})
    current_step, stale = conn.execute(
        "SELECT current_step, stale_from_step FROM migrations WHERE migration_id = ?",
        [migration_id],
    ).fetchone()
    if current_step < 6 or stale is not None:
        blockers.append({"code": "REVIEW_REQUIRED"})

    pending = conn.execute(
        "SELECT COUNT(*) FROM review_queue WHERE migration_id = ? AND tier = 3 AND status = 'PENDING'",
        [migration_id],
    ).fetchone()[0]

    control_totals_spec = get_control_totals(active_packs)
    fields = get_fields(active_packs)
    verified: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: ZERO)

    cts_by_entity: dict[str, list[ControlTotal]] = defaultdict(list)
    for ct in control_totals_spec:
        if ct.entity_table != "gl_journals":
            cts_by_entity[ct.entity_table].append(ct)

    for table, cts in cts_by_entity.items():
        if table not in package:
            continue
        for ref, row in package[table][1].items():
            if table == "repair_orders" and ref in void_orders:
                continue
            if table == "repair_orders" and not pending and row["ro_total"] != row["calculated_line_sum"]:
                blockers.append({"code": "RULE_RO_003", "record_ref": ref})
            for ct in cts:
                if ct.exclude_when is not None and ct.exclude_when(row):
                    continue
                val = row.get(ct.source_field)
                verified[table, ref, ct.metric] += val if val is not None else ZERO

    if "gl_journal_lines" in package and "gl_journals" in package:
        gl_cts = [ct for ct in control_totals_spec if ct.entity_table == "gl_journals"]
        for line in package["gl_journal_lines"][1].values():
            journal = line["journal_entry_id"]
            for ct in gl_cts:
                if line.get(ct.source_field) is not None:
                    verified["gl_journals", journal, ct.metric] += line[ct.source_field]
        for ref, row in package["gl_journals"][1].items():
            row["total_debits"] = verified["gl_journals", ref, "gl_debits"]
            row["total_credits"] = verified["gl_journals", ref, "gl_credits"]
            row["is_balanced"] = row["total_debits"] == row["total_credits"]
            if not row["is_balanced"]:
                blockers.append({"code": "RULE_GL_004", "record_ref": ref})

    adjustments: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: ZERO)
    for table, ref, field, amount in conn.execute(
        """
        SELECT l.entity_table, l.record_ref, a.money_field, SUM(a.amount)
        FROM reconciliation_adjustments a JOIN reconciliation_ledger l USING (ledger_id)
        WHERE l.migration_id = ? AND NOT l.superseded GROUP BY l.entity_table, l.record_ref, a.money_field
        """,
        [migration_id],
    ).fetchall():
        if (table, ref, field) in verified:
            adjustments[table, ref, field] = amount

    totals = {field: [ZERO] * 6 for field in fields}
    exclusions = []
    for key in sorted(legacy.keys() | verified.keys() | adjustments.keys()):
        table, ref, field = key
        original = legacy.get(key, ZERO)
        output = verified.get(key, ZERO)
        approved = adjustments.get(key, ZERO)
        exclusion = original if ref in excluded[table] else ZERO
        if exclusion:
            exclusions.append(
                {
                    "entity_table": table,
                    "record_ref": ref,
                    "field": field,
                    "amount": str(exclusion),
                    "disposition": "VOID_EXCLUDED_FROM_REVENUE"
                    if table == "repair_orders" and ref in void_orders
                    else "EXCLUDED_BY_CONTROLLER",
                }
            )
        residual = original - output - approved - exclusion
        for index, value in enumerate((original, output, approved, exclusion, residual, abs(residual))):
            totals[field][index] += value

    columns = (
        "legacy_total",
        "verified_total",
        "approved_adjustments",
        "explicitly_excluded_dollars",
        "unexplained_dollars",
        "unexplained_absolute",
    )
    control_totals = [{"field": field, **dict(zip(columns, map(str, amounts)))} for field, amounts in totals.items()]
    unexplained = sum((amounts[-1] for amounts in totals.values()), ZERO)
    return Reconciliation(control_totals, unexplained, pending, blockers, package, exclusions)


def financial_source_findings(conn: Any, migration_id: str):
    """Emit Tier 3 findings for unparseable or negative money values detected at source."""
    _, blockers, _ = source_money(conn, migration_id)
    domains = _source_domains()
    for blocker in blockers:
        if blocker["code"] not in {"UNPARSEABLE_AMOUNT", "NEGATIVE_MONEY_BALANCE"}:
            continue
        negative = blocker["code"] == "NEGATIVE_MONEY_BALANCE"
        yield {
            "finding_id": f"find_{uuid4().hex[:10]}",
            "migration_id": migration_id,
            "rule_id": "RULE_MONEY_007" if negative else "UNPARSEABLE_AMOUNT",
            "domain": domains.get(blocker["table"], "core"),
            "severity": "CRITICAL",
            "tier": 3,
            "touches_money": True,
            "entity_table": blocker["table"],
            "record_ref": f'{blocker["record_ref"]}/{blocker["field"]}/{blocker["row"]}',
            "legacy_value": blocker.get("amount"),
            "expected_value": "Nonnegative balance" if negative else None,
            "delta_amount": Decimal(blocker["amount"]) if negative else ZERO,
            "message": f'Source correction required for {blocker["table"]}.{blocker["field"]}.',
        }
