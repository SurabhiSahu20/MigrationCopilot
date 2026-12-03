from conftest import confirm_fixture_mappings
import pytest
from decimal import Decimal
from app.db.duckdb_manager import get_workspace_db, close_workspace_db
from app.services.ingestion import ingest_synthetic_bundle
from app.services.rule_engine import run_deterministic_rules

def test_deterministic_rule_engine_synthetic_100_percent_recall():
    migration_id = "test_rule_engine_mig_01"
    conn = get_workspace_db(migration_id)
    
    # 1. Ingest synthetic data
    ingest_synthetic_bundle(migration_id)
    confirm_fixture_mappings(conn, migration_id)
    
    # 2. Run deterministic rule engine
    results = run_deterministic_rules(conn, migration_id)
    summary = results["summary"]
    findings = results["findings"]
    
    # 3. Assert injected flaw detection recall
    vin_findings = [f for f in findings if f["rule_id"] == "RULE_VIN_001"]
    assert len(vin_findings) == 8, f"Expected exactly 8 bad VINs, got {len(vin_findings)}"
    
    odo_findings = [f for f in findings if f["rule_id"] == "RULE_ODO_002"]
    assert len(odo_findings) == 4, f"Expected exactly 4 odometer rollbacks, got {len(odo_findings)}"
    
    ro_sum_findings = [f for f in findings if f["rule_id"] == "RULE_RO_003"]
    assert len(ro_sum_findings) == 6, f"Expected exactly 6 broken RO totals, got {len(ro_sum_findings)}"
    
    gl_findings = [f for f in findings if f["rule_id"] == "RULE_GL_004"]
    assert len(gl_findings) >= 3, f"Expected at least 3 unbalanced GLs, got {len(gl_findings)}"
    
    fk_findings = [f for f in findings if f["rule_id"] == "RULE_FK_005_PRE"]
    assert len(fk_findings) >= 4, f"Expected at least 4 orphaned open ROs, got {len(fk_findings)}"
    
    type_findings = [f for f in findings if f["rule_id"] == "RULE_TYPE_006"]
    assert len(type_findings) >= 15, f"Expected at least 15 non-ISO dates, got {len(type_findings)}"

    # 4. Assert financial amounts
    assert Decimal(summary["unexplained_dollars"]) > Decimal("0.00"), "Unexplained dollars must be strictly > 0 before controller resolution"
    assert summary["tier3_critical_count"] > 0

    close_workspace_db(migration_id)
