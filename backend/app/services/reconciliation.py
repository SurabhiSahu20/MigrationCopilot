"""Reconcile source money, the verified package, and controller decisions."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
import json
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


def active_packs(conn: Any, migration_id: str | None = None):
    """Return confirmed active packs when domains are confirmed, otherwise inferred non-empty packs."""
    query = (
        "SELECT domains_confirmed, active_domains FROM migrations WHERE migration_id = ?"
        if migration_id is not None
        else "SELECT domains_confirmed, active_domains FROM migrations LIMIT 1"
    )
    row = conn.execute(query, [migration_id] if migration_id is not None else []).fetchone()
    all_registered = ordered_packs()
    if row and bool(row[0]):
        raw_domains = row[1]
        if isinstance(raw_domains, str):
            confirmed = {str(d) for d in json.loads(raw_domains)}
        elif isinstance(raw_domains, list):
            confirmed = {str(d) for d in raw_domains}
        else:
            confirmed = set()
        return [pack for pack in all_registered if pack.name in confirmed]

    staged = {
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE starts_with(table_name, 'raw_')"
        ).fetchall()
    }
    active = []
    for pack in all_registered:
        if any(spec.raw_table in staged for spec in pack.sources):
            active.append(pack)
            continue
        if any(conn.execute(f"SELECT 1 FROM {t.name} LIMIT 1").fetchone() is not None for t in pack.targets):
            active.append(pack)
    return active


_active_packs = active_packs


FIELDS = get_fields()
EXPORT_COLUMNS = get_export_columns()


def _source_domains() -> dict[str, str]:
    return {spec.raw_table: pack.name for pack in ordered_packs() for spec in pack.sources}


def _table_domains() -> dict[str, str]:
    return {target.name: pack.name for pack in ordered_packs() for target in pack.targets}


def _blocker_domain(blocker: dict[str, Any], raw_domains: dict[str, str], table_domains: dict[str, str]) -> str | None:
    code = blocker.get("code")
    if code == "REVIEW_REQUIRED":
        return None
    if code in {"ORPHAN_RO_LINE", "RULE_RO_003"}:
        return "service"
    if code == "RULE_GL_004":
        return "accounting"
    table = blocker.get("table")
    if not table:
        return None
    return raw_domains.get(table) or table_domains.get(table)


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
    active = active_packs(conn, migration_id)
    active_raw = {spec.raw_table for p in active for spec in p.sources}
    facts: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: ZERO)
    void_orders: set[str] = set()
    money_fields = get_money_fields()
    control_totals = get_control_totals(active)
    metric_by_entity_field = {
        (ct.entity_table, ct.source_field): ct for ct in control_totals
    }
    target_tables = get_target_tables()

    for spec in (s for p in active for s in p.sources):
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
        if table in active_raw and target in money_fields and column not in {source for source, _ in bindings[table].values()}:
            blockers.append({"code": "UNAPPROVED_MONEY_COLUMNS", "table": table, "field": column})

    return facts, blockers, void_orders


def _verified_rows_with_upstream(conn: Any, migration_id: str, void_orders: set[str], active_packs_list=None):
    """Collect verified, excluded, held, orphan, and upstream-held candidate rows."""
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

    direct_held: dict[str, set[str]] = defaultdict(set, {t: set(refs) for t, refs in held.items()})
    upstream_held: dict[str, set[str]] = defaultdict(set)
    upstream_held_rows: dict[str, dict[str, dict]] = defaultdict(dict)
    package = {}
    orphan_lines = []
    for table, column_list in get_export_columns(active_packs_list).items():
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
                    if ref not in direct_held["repair_orders"] and ref not in excluded["repair_orders"]:
                        upstream_held["repair_orders"].add(ref)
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
                    if (
                        parent in upstream_held["repair_orders"]
                        and ref not in direct_held["ro_lines"]
                        and ref not in excluded["ro_lines"]
                    ):
                        upstream_held["ro_lines"].add(ref)
                    held[table].add(ref)
                elif "repair_orders" not in package or parent not in package["repair_orders"][1]:
                    orphan_lines.append(ref)
                    continue
            if table == "gl_journal_lines":
                if "gl_journals" not in package or row["journal_entry_id"] not in package["gl_journals"][1]:
                    continue
            if ref not in excluded[table] and ref not in held[table]:
                retained.append(row)
            elif ref in upstream_held[table]:
                upstream_held_rows[table][ref] = row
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
    return package, excluded, orphan_lines, upstream_held_rows


def verified_rows(conn: Any, migration_id: str, void_orders: set[str], active_packs=None):
    """Collect verified, excluded, held, and orphan rows across active canonical tables."""
    package, excluded, orphan_lines, _ = _verified_rows_with_upstream(
        conn, migration_id, void_orders, active_packs_list=active_packs
    )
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


TOTAL_COLUMNS = (
    "legacy_total",
    "verified_total",
    "approved_adjustments",
    "explicitly_excluded_dollars",
    "unexplained_dollars",
    "unexplained_absolute",
)


@dataclass
class Reconciliation:
    control_totals: list
    unexplained_dollars: Decimal
    tier3_pending_count: int
    blockers: list
    package: dict
    exclusions: list
    active_domains: list[str] = field(default_factory=list)
    domain_control_totals: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    domain_unexplained: dict[str, Decimal] = field(default_factory=dict)
    domain_blockers: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    domain_pending_tier3: dict[str, int] = field(default_factory=dict)
    unsigned_domains: list[str] = field(default_factory=list)

    def summary(self):
        return {
            "control_totals": self.control_totals,
            "unexplained_dollars": str(self.unexplained_dollars),
            "tier3_pending_count": self.tier3_pending_count,
            "blockers": self.blockers,
            "unsigned_domains": self.unsigned_domains,
            "can_release": (
                not self.blockers
                and self.tier3_pending_count == 0
                and self.unexplained_dollars == ZERO
                and not self.unsigned_domains
            ),
        }


def _verified_amounts(
    package: dict,
    void_orders: set[str],
    control_totals_spec: list[ControlTotal],
    blockers: list[dict[str, Any]],
    service_pending: int,
    extra_rows: dict[str, dict[str, dict]] | None = None,
) -> dict[tuple[str, str, str], Decimal]:
    """Sum verified control-total amounts from package rows (and optional extra_rows)."""
    verified: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: ZERO)
    cts_by_entity: dict[str, list[ControlTotal]] = defaultdict(list)
    for ct in control_totals_spec:
        if ct.entity_table != "gl_journals":
            cts_by_entity[ct.entity_table].append(ct)

    for table, cts in cts_by_entity.items():
        sources = []
        if table in package:
            sources.append(package[table][1].items())
        if extra_rows and table in extra_rows:
            sources.append(extra_rows[table].items())
        for items in sources:
            for ref, row in items:
                if table == "repair_orders" and ref in void_orders:
                    continue
                if (
                    extra_rows is None
                    and table == "repair_orders"
                    and not service_pending
                    and row["ro_total"] != row["calculated_line_sum"]
                ):
                    blockers.append({"code": "RULE_RO_003", "record_ref": ref})
                for ct in cts:
                    if ct.exclude_when is not None and ct.exclude_when(row):
                        continue
                    val = row.get(ct.source_field)
                    verified[table, ref, ct.metric] += val if val is not None else ZERO

    if extra_rows is None and "gl_journal_lines" in package and "gl_journals" in package:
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
    return verified


def _summarize_domain_totals(
    active: list,
    legacy: dict[tuple[str, str, str], Decimal],
    verified: dict[tuple[str, str, str], Decimal],
    upstream_verified: dict[tuple[str, str, str], Decimal],
    adjustments: dict[tuple[str, str, str], Decimal],
    excluded: dict[str, set[str]],
) -> tuple[dict[str, list[dict[str, str]]], dict[str, Decimal]]:
    """Compute isolated control totals and unexplained dollars per active domain pack."""
    domain_totals: dict[str, list[dict[str, str]]] = {}
    domain_unexplained: dict[str, Decimal] = {}
    all_keys = sorted(legacy.keys() | verified.keys() | upstream_verified.keys() | adjustments.keys())
    for pack in active:
        pack_tables = {t.name for t in pack.targets}
        pack_fields = get_fields([pack])
        totals = {field: [ZERO] * 6 for field in pack_fields}
        for key in all_keys:
            table, ref, field = key
            if table not in pack_tables or field not in totals:
                continue
            original = legacy.get(key, ZERO)
            output = verified.get(key, ZERO) + upstream_verified.get(key, ZERO)
            approved = adjustments.get(key, ZERO)
            exclusion = original if ref in excluded[table] else ZERO
            residual = original - output - approved - exclusion
            for index, value in enumerate((original, output, approved, exclusion, residual, abs(residual))):
                totals[field][index] += value
        domain_totals[pack.name] = [
            {"field": field, **dict(zip(TOTAL_COLUMNS, map(str, amounts)))}
            for field, amounts in totals.items()
        ]
        domain_unexplained[pack.name] = sum((amounts[-1] for amounts in totals.values()), ZERO)
    return domain_totals, domain_unexplained


def reconcile(conn: Any, migration_id: str) -> Reconciliation:
    """Reconcile source totals, verified package totals, approved adjustments, and exclusions."""
    active = active_packs(conn, migration_id)
    legacy, blockers, void_orders = source_money(conn, migration_id)
    if not active:
        blockers.append({"code": "NO_ACTIVE_DOMAINS"})
    package, excluded, orphans, upstream_held_rows = _verified_rows_with_upstream(
        conn, migration_id, void_orders, active_packs_list=active
    )
    for ref in orphans:
        blockers.append({"code": "ORPHAN_RO_LINE", "record_ref": ref})
    current_step, stale = conn.execute(
        "SELECT current_step, stale_from_step FROM migrations WHERE migration_id = ?",
        [migration_id],
    ).fetchone()
    if current_step < 6 or stale is not None:
        blockers.append({"code": "REVIEW_REQUIRED"})

    domain_pending_tier3 = {
        domain: count
        for domain, count in conn.execute(
            """
            SELECT domain, COUNT(*) FROM review_queue
            WHERE migration_id = ? AND tier = 3 AND status = 'PENDING'
            GROUP BY domain
            """,
            [migration_id],
        ).fetchall()
    }
    pending = sum(domain_pending_tier3.values())

    control_totals_spec = get_control_totals(active)
    fields = get_fields(active)
    verified = _verified_amounts(
        package, void_orders, control_totals_spec, blockers, domain_pending_tier3.get("service", 0)
    )
    upstream_verified = (
        _verified_amounts({}, void_orders, control_totals_spec, [], 0, extra_rows=upstream_held_rows)
        if upstream_held_rows
        else {}
    )

    adjustments: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: ZERO)
    all_verified_keys = verified.keys() | upstream_verified.keys()
    for table, ref, field_name, amount in conn.execute(
        """
        SELECT l.entity_table, l.record_ref, a.money_field, SUM(a.amount)
        FROM reconciliation_adjustments a JOIN reconciliation_ledger l USING (ledger_id)
        WHERE l.migration_id = ? AND NOT l.superseded GROUP BY l.entity_table, l.record_ref, a.money_field
        """,
        [migration_id],
    ).fetchall():
        if (table, ref, field_name) in all_verified_keys:
            adjustments[table, ref, field_name] = amount

    totals = {field_name: [ZERO] * 6 for field_name in fields}
    exclusions = []
    for key in sorted(legacy.keys() | verified.keys() | adjustments.keys()):
        table, ref, field_name = key
        original = legacy.get(key, ZERO)
        output = verified.get(key, ZERO)
        approved = adjustments.get(key, ZERO)
        exclusion = original if ref in excluded[table] else ZERO
        if exclusion:
            exclusions.append(
                {
                    "entity_table": table,
                    "record_ref": ref,
                    "field": field_name,
                    "amount": str(exclusion),
                    "disposition": "VOID_EXCLUDED_FROM_REVENUE"
                    if table == "repair_orders" and ref in void_orders
                    else "EXCLUDED_BY_CONTROLLER",
                }
            )
        residual = original - output - approved - exclusion
        for index, value in enumerate((original, output, approved, exclusion, residual, abs(residual))):
            totals[field_name][index] += value

    control_totals = [
        {"field": field_name, **dict(zip(TOTAL_COLUMNS, map(str, amounts)))}
        for field_name, amounts in totals.items()
    ]
    unexplained = sum((amounts[-1] for amounts in totals.values()), ZERO)
    domain_totals, domain_unexplained = _summarize_domain_totals(
        active, legacy, verified, upstream_verified, adjustments, excluded
    )
    raw_domains, table_domains = _source_domains(), _table_domains()
    domain_blockers = {p.name: [] for p in active}
    for blocker in blockers:
        owner = _blocker_domain(blocker, raw_domains, table_domains)
        if owner is None:
            for dom in domain_blockers:
                domain_blockers[dom].append(blocker)
        elif owner in domain_blockers:
            domain_blockers[owner].append(blocker)

    signed = {
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT domain FROM domain_signoffs WHERE migration_id = ? AND NOT superseded",
            [migration_id],
        ).fetchall()
    }
    unsigned_domains = [p.name for p in active if p.name not in signed]
    return Reconciliation(
        control_totals=control_totals,
        unexplained_dollars=unexplained,
        tier3_pending_count=pending,
        blockers=blockers,
        package=package,
        exclusions=exclusions,
        active_domains=[p.name for p in active],
        domain_control_totals=domain_totals,
        domain_unexplained=domain_unexplained,
        domain_blockers=domain_blockers,
        domain_pending_tier3=domain_pending_tier3,
        unsigned_domains=unsigned_domains,
    )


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
