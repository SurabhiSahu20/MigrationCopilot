"""Deterministic Rule Engine orchestrating 100% row scan across all validation rules."""

from typing import Dict, List, Any
from decimal import Decimal
import duckdb
import uuid

from app.services.reconciliation import financial_source_findings
from app.services.materializer import materialize_raw_to_canonical
from app.services.validators.vin import validate_iso_3779_vin
from app.services.validators.financials import validate_ro_line_sums, validate_gl_journals
from app.services.validators.integrity import (
    validate_odometer_monotonicity,
    validate_fk_integrity_pre,
    validate_types_and_dates
)

def run_deterministic_rules(conn: duckdb.DuckDBPyConnection, migration_id: str) -> Dict[str, Any]:
    """Execute all deterministic rules over 100% of rows in canonicalized tables."""
    # 1. Ensure canonical tables are materialized
    materialize_raw_to_canonical(conn, migration_id)
    
    # Clear previous findings for this migration
    conn.execute("DELETE FROM validation_findings WHERE migration_id = ?", [migration_id])
    
    all_findings: List[Dict[str, Any]] = []
    
    # 2. RULE_VIN_001: Scan all vehicles
    vehicle_rows = conn.execute("SELECT vin FROM vehicles").fetchall()
    for (vin,) in vehicle_rows:
        is_valid, reason, expected_cd = validate_iso_3779_vin(vin)
        if not is_valid:
            conn.execute("UPDATE vehicles SET vin_valid = FALSE, tier = 3 WHERE vin = ?", [vin])
            all_findings.append({
                "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                "migration_id": migration_id,
                "rule_id": "RULE_VIN_001",
                "severity": "CRITICAL",
                "tier": 3,
                "touches_money": False,
                "entity_table": "vehicles",
                "record_ref": vin,
                "legacy_value": vin,
                "expected_value": f"Check digit '{expected_cd}'" if expected_cd else "Valid ISO 3779 VIN",
                "delta_amount": Decimal("0.00"),
                "message": f"Invalid VIN '{vin}': {reason}"
            })

    # 3. RULE_ODO_002: Odometer monotonicity
    odo_findings = validate_odometer_monotonicity(conn, migration_id)
    for f in odo_findings:
        conn.execute("UPDATE repair_orders SET tier = 3 WHERE ro_id = ?", [f["record_ref"]])
    all_findings.extend(odo_findings)

    # 4. RULE_RO_003 & RULE_RO_008: RO line sums vs header
    ro_findings = validate_ro_line_sums(conn, migration_id)
    for f in ro_findings:
        if f["entity_table"] == "repair_orders":
            conn.execute("UPDATE repair_orders SET tier = 3 WHERE ro_id = ?", [f["record_ref"]])
    all_findings.extend(ro_findings)

    # 5. RULE_GL_004: GL debits == credits
    gl_findings = validate_gl_journals(conn, migration_id)
    all_findings.extend(gl_findings)

    # 6. RULE_FK_005_PRE: Foreign key integrity for open ROs
    fk_findings = validate_fk_integrity_pre(conn, migration_id)
    for f in fk_findings:
        if f["tier"] == 3:
            conn.execute("UPDATE repair_orders SET tier = 3 WHERE ro_id = ?", [f["record_ref"]])
    all_findings.extend(fk_findings)

    # 7. RULE_TYPE_006: Types and date normalizations
    type_findings = validate_types_and_dates(conn, migration_id)
    all_findings.extend(type_findings)

    all_findings.extend(financial_source_findings(conn, migration_id))

    # 8. Insert findings into DuckDB
    for f in all_findings:
        conn.execute("""
            INSERT INTO validation_findings (
                finding_id, migration_id, rule_id, severity, tier,
                touches_money, entity_table, record_ref, legacy_value,
                expected_value, delta_amount, message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            f["finding_id"], f["migration_id"], f["rule_id"], f["severity"],
            f["tier"], f["touches_money"], f["entity_table"], f["record_ref"],
            f["legacy_value"], f["expected_value"], f["delta_amount"], f["message"]
        ])

    # Update migrations stepper state
    conn.execute("UPDATE migrations SET current_step = 4, stale_from_step = CASE WHEN stale_from_step IS NOT NULL THEN 5 END WHERE migration_id = ?", [migration_id])

    return {
        "migration_id": migration_id,
        "summary": validation_summary(conn, migration_id),
        "findings": [{**f, "delta_amount": str(f["delta_amount"])} for f in all_findings]
    }

def validation_summary(conn, migration_id):
    tier1_clean = conn.execute("""
        SELECT (SELECT COUNT(*) FROM vehicles WHERE tier = 1) +
               (SELECT COUNT(*) FROM repair_orders WHERE tier = 1) +
               (SELECT COUNT(*) FROM gl_journals WHERE tier = 1)
    """).fetchone()[0]
    total, tier2, tier3, amount = conn.execute("""
        SELECT COUNT(*), COUNT(*) FILTER (WHERE tier = 2), COUNT(*) FILTER (WHERE tier = 3),
               COALESCE(SUM(ABS(delta_amount)) FILTER (WHERE touches_money), 0.00)
        FROM validation_findings WHERE migration_id = ?
    """, [migration_id]).fetchone()
    return {"tier1_clean_records": tier1_clean, "tier2_warning_count": tier2,
            "tier3_critical_count": tier3, "total_findings": total, "unexplained_dollars": str(amount)}
