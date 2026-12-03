"""Reconcile source money, the verified package, and controller decisions."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from app.services.materializer import MONEY_FIELDS, SOURCE_TARGETS, approved_projection, source_rows
from uuid import uuid4

ZERO = Decimal("0.00")
FIELDS = ("ro_total", "ro_line_total", "gl_debits", "gl_credits", "customer_deposit", "balance_due")
SOURCE_CONTROLS = {
    "raw_repair_orders": ("ro_id", {"ro_total", "balance_due"}),
    "raw_ro_lines": ("ro_line_id", {"line_total", "labor_amount", "parts_amount"}),
    "raw_gl_journals": ("journal_entry_id", {"debit_amount", "credit_amount"}),
    "raw_customers_sales": ("unified_customer_id", {"customer_deposit"}),
    "raw_customers_service": ("unified_customer_id", {"balance_due"}),
    "raw_customers_accounting": ("unified_customer_id", {"customer_deposit", "balance_due"}),
}
EXPORT_COLUMNS = {
    "customers_unified": "unified_customer_id first_name last_name email phone address customer_deposit balance_due source_departments tier",
    "vehicles": "vin model_year make model trim current_odometer unified_customer_id vin_valid tier",
    "repair_orders": "ro_id unified_customer_id vin status ro_open_date ro_close_date odometer_reading ro_total calculated_line_sum balance_due tier",
    "ro_lines": "ro_line_id ro_id line_number op_code description labor_amount parts_amount line_total",
    "gl_journals": "journal_entry_id entry_date description total_debits total_credits is_balanced tier",
    "gl_journal_lines": "gl_line_id journal_entry_id account_code account_name memo debit_amount credit_amount",
}
TARGET_METRIC = {
    "line_total": "ro_line_total", "debit_amount": "gl_debits", "credit_amount": "gl_credits",
    "total_debits": "gl_debits", "total_credits": "gl_credits",
    "labor_amount": None, "parts_amount": None,
}


def records(conn, query, parameters=()):
    result = conn.execute(query, parameters)
    return [dict(zip((column[0] for column in result.description), row))
            for row in result.fetchall()]


def source_money(conn, migration_id):
    """Compare the approved source projection with the separately edited canonical data."""
    from app.services.ai_mapper import FALLBACK_SCHEMA_MAP

    lineage = {(table, legacy.strip()): unified for table, legacy, unified in conn.execute("""
        SELECT legacy_source_table, legacy_customer_id, unified_customer_id FROM merge_lineage
    """).fetchall()}
    schemas, bindings, blockers = approved_projection(conn, migration_id)
    facts = defaultdict(lambda: ZERO)
    void_orders = set()
    for table, (identifier, fields) in SOURCE_CONTROLS.items():
        if table not in schemas:
            continue
        entity = SOURCE_TARGETS[table] if table != "raw_gl_journals" else "gl_journals"
        mapped = bindings[table]
        required = fields | {identifier}
        if entity == "repair_orders":
            required.add("status")
        elif entity == "ro_lines":
            required.add("ro_id")
        if missing := required - mapped.keys():
            blockers.append({"code": "UNAPPROVED_SOURCE_FIELDS", "table": table, "fields": sorted(missing)})
        baseline = FALLBACK_SCHEMA_MAP[table]["mappings"]
        protected_columns = {column for column in schemas[table] if baseline.get(column, (None,))[0] in MONEY_FIELDS}
        mapped_columns = {column for field, (column, _) in mapped.items() if field in MONEY_FIELDS}
        if remaining := protected_columns - mapped_columns:
            blockers.append({"code": "UNAPPROVED_MONEY_COLUMNS", "table": table, "fields": sorted(remaining)})

        for row in source_rows(conn, table, mapped):
            ref = row.get(identifier) or ""
            if entity == "repair_orders" and row.get("status") == "VOID":
                void_orders.add(ref)
            if entity == "customers_unified":
                ref = lineage.get((table, ref), f"{table}/{ref}")
            key_ref = ref or f'{table}/row/{row["_row"]}'
            for column in sorted(MONEY_FIELDS & mapped.keys()):
                field = TARGET_METRIC.get(column, column)
                amount = row[column]
                if amount is None:
                    blockers.append({
                        "code": "UNPARSEABLE_AMOUNT", "table": table, "field": mapped[column][0],
                        "record_ref": key_ref, "row": row["_row"],
                    })
                    continue
                if column in {"customer_deposit", "balance_due"} and amount < ZERO:
                    blockers.append({
                        "code": "NEGATIVE_MONEY_BALANCE", "table": table, "field": mapped[column][0],
                        "record_ref": key_ref, "row": row["_row"], "amount": str(amount),
                    })
                if field is None or (field == "ro_total" and ref in void_orders):
                    continue
                if entity == "ro_lines" and row.get("ro_id") in void_orders:
                    continue
                facts[entity, key_ref, field] += amount

    for table, column, target in conn.execute("""
        SELECT legacy_table, legacy_column, target_column FROM mapping_proposals
        WHERE migration_id = ? AND status <> 'confirmed'
    """, [migration_id]).fetchall():
        if target in MONEY_FIELDS and column not in {source for source, _ in bindings[table].values()}:
            blockers.append({"code": "UNAPPROVED_MONEY_COLUMNS", "table": table, "field": column})

    return facts, blockers, void_orders


def verified_rows(conn, migration_id, void_orders):
    excluded = defaultdict(set)
    held = defaultdict(set)
    for table, ref in conn.execute("""
        SELECT DISTINCT entity_table, record_ref FROM reconciliation_ledger
        WHERE migration_id = ? AND NOT superseded AND action = 'EXCLUDED_BY_CONTROLLER'
    """, [migration_id]).fetchall():
        excluded[table].add(ref)
    for table, ref in conn.execute("""
        SELECT DISTINCT entity_table, record_ref FROM review_queue
        WHERE migration_id = ? AND tier = 3 AND status = 'PENDING'
    """, [migration_id]).fetchall():
        held[table].add(ref)

    package = {}
    orphan_lines = []
    for table, column_list in EXPORT_COLUMNS.items():
        columns = column_list.split()
        rows = records(conn, f"SELECT {', '.join(columns)} FROM {table} ORDER BY {columns[0]}")
        retained = []
        for row in rows:
            ref = row[columns[0]]
            if table == "repair_orders":
                if ref in void_orders:
                    excluded[table].add(ref)
                    continue
                if (row["vin"] in excluded["vehicles"]
                        or row["unified_customer_id"] in excluded["customers_unified"]):
                    excluded[table].add(ref)
                elif (row["vin"] in held["vehicles"]
                        or row["unified_customer_id"] in held["customers_unified"]):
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
                elif parent not in package["repair_orders"][1]:
                    orphan_lines.append(ref)
                    continue
            if table == "gl_journal_lines":
                if row["journal_entry_id"] not in package["gl_journals"][1]:
                    continue
            if ref not in excluded[table] and ref not in held[table]:
                retained.append(row)
        package[table] = (columns, {row[columns[0]]: row for row in retained})

    customers = package["customers_unified"][1]
    legacy_owners = dict(conn.execute("SELECT legacy_customer_id, unified_customer_id FROM merge_lineage").fetchall())
    for vehicle in package["vehicles"][1].values():
        owner = legacy_owners.get(vehicle["unified_customer_id"], vehicle["unified_customer_id"])
        vehicle["unified_customer_id"] = owner if owner in customers else None

    line_sums = defaultdict(lambda: ZERO)
    for line in package["ro_lines"][1].values():
        if line["line_total"] is not None:
            line_sums[line["ro_id"]] += line["line_total"]
    for ref, order in package["repair_orders"][1].items():
        order["calculated_line_sum"] = line_sums[ref]
    return package, excluded, orphan_lines


def record_amounts(conn, table, ref):
    """Capture field-specific amounts at the point of a controller adjustment."""
    if table == "repair_orders":
        row = conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = ?", [ref]).fetchone()
        return {"ro_total": row[0]} if row else {}
    if table == "ro_lines":
        row = conn.execute("SELECT line_total FROM ro_lines WHERE ro_line_id = ?", [ref]).fetchone()
        return {"ro_line_total": row[0]} if row else {}
    if table == "gl_journals":
        debit, credit = conn.execute("""
            SELECT COALESCE(SUM(debit_amount), 0.00), COALESCE(SUM(credit_amount), 0.00)
            FROM gl_journal_lines WHERE journal_entry_id = ?
        """, [ref]).fetchone()
        return {"gl_debits": debit, "gl_credits": credit}
    return {}


def log_void_orders(conn, migration_id):
    """Record each source VOID order once, independently of its dollar amount."""
    conn.execute("""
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
    """, [migration_id, migration_id])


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


def reconcile(conn, migration_id):
    legacy, blockers, void_orders = source_money(conn, migration_id)
    package, excluded, orphans = verified_rows(conn, migration_id, void_orders)
    for ref in orphans:
        blockers.append({"code": "ORPHAN_RO_LINE", "record_ref": ref})
    current_step, stale = conn.execute("""
        SELECT current_step, stale_from_step FROM migrations WHERE migration_id = ?
    """, [migration_id]).fetchone()
    if current_step < 6 or stale is not None:
        blockers.append({"code": "REVIEW_REQUIRED"})

    pending = conn.execute("""
        SELECT COUNT(*) FROM review_queue WHERE migration_id = ? AND tier = 3 AND status = 'PENDING'
    """, [migration_id]).fetchone()[0]

    verified = defaultdict(lambda: ZERO)
    for table, fields in {
        "repair_orders": {"ro_total": "ro_total", "balance_due": "balance_due"},
        "ro_lines": {"line_total": "ro_line_total"},
        "customers_unified": {"customer_deposit": "customer_deposit", "balance_due": "balance_due"},
    }.items():
        for ref, row in package[table][1].items():
            if table == "repair_orders" and ref in void_orders:
                continue
            if (table == "repair_orders" and not pending
                    and row["ro_total"] != row["calculated_line_sum"]):
                blockers.append({"code": "RULE_RO_003", "record_ref": ref})
            for column, field in fields.items():
                verified[table, ref, field] += row[column] if row[column] is not None else ZERO
    for line in package["gl_journal_lines"][1].values():
        journal = line["journal_entry_id"]
        for field, column in (("gl_debits", "debit_amount"), ("gl_credits", "credit_amount")):
            if line[column] is not None:
                verified["gl_journals", journal, field] += line[column]
    for ref, row in package["gl_journals"][1].items():
        row["total_debits"] = verified["gl_journals", ref, "gl_debits"]
        row["total_credits"] = verified["gl_journals", ref, "gl_credits"]
        row["is_balanced"] = row["total_debits"] == row["total_credits"]
        if not row["is_balanced"]:
            blockers.append({"code": "RULE_GL_004", "record_ref": ref})

    adjustments = defaultdict(lambda: ZERO)
    for table, ref, field, amount in conn.execute("""
        SELECT l.entity_table, l.record_ref, a.money_field, SUM(a.amount)
        FROM reconciliation_adjustments a JOIN reconciliation_ledger l USING (ledger_id)
        WHERE l.migration_id = ? AND NOT l.superseded GROUP BY l.entity_table, l.record_ref, a.money_field
    """, [migration_id]).fetchall():
        if (table, ref, field) in verified:
            adjustments[table, ref, field] = amount

    totals = {field: [ZERO] * 6 for field in FIELDS}
    exclusions = []
    for key in sorted(legacy.keys() | verified.keys() | adjustments.keys()):
        table, ref, field = key
        original = legacy.get(key, ZERO)
        output = verified.get(key, ZERO)
        approved = adjustments.get(key, ZERO)
        exclusion = original if ref in excluded[table] else ZERO
        if exclusion:
            exclusions.append({
                "entity_table": table, "record_ref": ref, "field": field, "amount": str(exclusion),
                "disposition": "VOID_EXCLUDED_FROM_REVENUE" if table == "repair_orders" and ref in void_orders
                else "EXCLUDED_BY_CONTROLLER",
            })
        residual = original - output - approved - exclusion
        for index, value in enumerate((original, output, approved, exclusion, residual, abs(residual))):
            totals[field][index] += value

    columns = ("legacy_total", "verified_total", "approved_adjustments",
               "explicitly_excluded_dollars", "unexplained_dollars", "unexplained_absolute")
    control_totals = [{"field": field, **dict(zip(columns, map(str, amounts)))}
                      for field, amounts in totals.items()]
    # Opposite discrepancies must not cancel across records or money fields.
    unexplained = sum((amounts[-1] for amounts in totals.values()), ZERO)
    return Reconciliation(control_totals, unexplained, pending, blockers, package, exclusions)


def financial_source_findings(conn, migration_id):
    _, blockers, _ = source_money(conn, migration_id)
    for ref, amount in conn.execute("""
        SELECT l.ro_line_id, l.line_total FROM ro_lines l
        LEFT JOIN repair_orders r USING (ro_id) WHERE r.ro_id IS NULL
    """).fetchall():
        yield {
            "finding_id": f"find_{uuid4().hex[:10]}", "migration_id": migration_id,
            "rule_id": "RULE_FK_005_PRE", "severity": "CRITICAL", "tier": 3,
            "touches_money": False, "entity_table": "ro_lines", "record_ref": ref,
            "legacy_value": None, "expected_value": None, "delta_amount": amount if amount is not None else ZERO,
            "message": "The RO line has no staged repair order. Exclude it with a reason or correct the source.",
        }
    for blocker in blockers:
        if blocker["code"] not in {"UNPARSEABLE_AMOUNT", "NEGATIVE_MONEY_BALANCE"}:
            continue
        negative = blocker["code"] == "NEGATIVE_MONEY_BALANCE"
        yield {
            "finding_id": f"find_{uuid4().hex[:10]}", "migration_id": migration_id,
            "rule_id": "RULE_MONEY_007" if negative else "UNPARSEABLE_AMOUNT", "severity": "CRITICAL", "tier": 3,
            "touches_money": True, "entity_table": blocker["table"],
            "record_ref": f'{blocker["record_ref"]}/{blocker["field"]}/{blocker["row"]}',
            "legacy_value": blocker.get("amount"), "expected_value": "Nonnegative balance" if negative else None,
            "delta_amount": Decimal(blocker["amount"]) if negative else ZERO,
            "message": f'Source correction required for {blocker["table"]}.{blocker["field"]}.',
        }
