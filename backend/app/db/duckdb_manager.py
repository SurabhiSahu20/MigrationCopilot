"""Per-workspace in-memory DuckDB connection manager & schema initializer."""

import duckdb
from fastapi import HTTPException
from app.config import settings
from typing import Dict, Optional
import threading

_lock = threading.Lock()
_active_workspaces: Dict[str, duckdb.DuckDBPyConnection] = {}

SCHEMA_DDL = """
-- Core Workflow & Tracking Tables
CREATE TABLE IF NOT EXISTS migrations (
    migration_id VARCHAR PRIMARY KEY,
    current_step INT NOT NULL DEFAULT 1,
    stale_from_step INT,
    status VARCHAR NOT NULL DEFAULT 'IN_PROGRESS',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    export_downloaded BOOLEAN NOT NULL DEFAULT FALSE,
    synthetic_manifest JSON,
    mapping_mode VARCHAR,
    mapping_benchmark JSON,
    dedup_run_id UUID,
    ai_calls INT NOT NULL DEFAULT 0,
    ai_reserved_tokens BIGINT NOT NULL DEFAULT 0,
    ai_reserved_usd DECIMAL(24, 12) NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS mapping_proposals (
    proposal_id VARCHAR PRIMARY KEY,
    migration_id VARCHAR NOT NULL,
    legacy_table VARCHAR NOT NULL,
    legacy_column VARCHAR NOT NULL,
    target_table VARCHAR NOT NULL,
    target_column VARCHAR NOT NULL,
    confidence DOUBLE NOT NULL,
    reasoning VARCHAR NOT NULL,
    transform_hint VARCHAR DEFAULT 'none',
    status VARCHAR NOT NULL DEFAULT 'proposed_high_confidence',
    retry_count INT DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (migration_id, legacy_table, legacy_column)
);

CREATE TABLE IF NOT EXISTS mapping_outbound_requests (
    migration_id VARCHAR NOT NULL,
    legacy_table VARCHAR NOT NULL,
    turn INT NOT NULL,
    request_json JSON NOT NULL,
    PRIMARY KEY (migration_id, legacy_table, turn)
);

CREATE TABLE IF NOT EXISTS mapping_runs (
    event_id UUID DEFAULT uuid(),
    migration_id VARCHAR NOT NULL,
    legacy_table VARCHAR NOT NULL,
    mode VARCHAR NOT NULL,
    turn INT NOT NULL,
    revision_count INT NOT NULL,
    request_hash VARCHAR,
    input_tokens INT,
    output_tokens INT,
    latency_ms DOUBLE,
    stop_reason VARCHAR,
    fallback_reason VARCHAR,
    error_class VARCHAR
);

CREATE TABLE IF NOT EXISTS review_assistance_runs (
    review_id VARCHAR PRIMARY KEY,
    migration_id VARCHAR NOT NULL,
    resolution VARCHAR NOT NULL,
    source VARCHAR NOT NULL,
    numbers_grounded BOOLEAN NOT NULL,
    advice_json JSON,
    shown_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS duplicate_advice (
    migration_id VARCHAR NOT NULL,
    cluster_id VARCHAR NOT NULL,
    advice_json JSON NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantined_columns (
    quarantine_id VARCHAR PRIMARY KEY,
    migration_id VARCHAR NOT NULL,
    legacy_table VARCHAR NOT NULL,
    legacy_column VARCHAR NOT NULL,
    reason VARCHAR NOT NULL,
    sample_pattern VARCHAR NOT NULL,
    null_rate DOUBLE DEFAULT 0.0,
    resolution_status VARCHAR NOT NULL DEFAULT 'QUARANTINED',
    resolved_target VARCHAR,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS validation_findings (
    finding_id VARCHAR PRIMARY KEY,
    migration_id VARCHAR NOT NULL,
    rule_id VARCHAR NOT NULL,
    severity VARCHAR NOT NULL,
    tier INT NOT NULL,
    touches_money BOOLEAN NOT NULL,
    entity_table VARCHAR NOT NULL,
    record_ref VARCHAR NOT NULL,
    legacy_value VARCHAR,
    expected_value VARCHAR,
    delta_amount DECIMAL(12, 2) DEFAULT 0.00,
    message VARCHAR NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- A known orphan needs one review decision even when both passes report it.
CREATE VIEW IF NOT EXISTS actionable_validation_findings AS
SELECT f.* FROM validation_findings f
WHERE NOT (
            f.rule_id = 'RULE_FK_005_POST' AND EXISTS (
                SELECT 1 FROM validation_findings pre
                WHERE pre.migration_id = f.migration_id AND pre.entity_table = f.entity_table
                    AND pre.record_ref = f.record_ref
                    AND (pre.rule_id = 'RULE_FK_005_CLOSED' OR
                        (pre.rule_id = 'RULE_FK_005_PRE' AND pre.legacy_value LIKE 'cust:%'))
            )
        );

CREATE TABLE IF NOT EXISTS review_queue (
    review_id VARCHAR PRIMARY KEY,
    migration_id VARCHAR NOT NULL,
    tier INT NOT NULL,
    item_type VARCHAR NOT NULL,
    entity_table VARCHAR NOT NULL,
    record_ref VARCHAR NOT NULL,
    rule_id VARCHAR,
    touches_money BOOLEAN NOT NULL DEFAULT FALSE,
    legacy_payload_json VARCHAR NOT NULL,
    proposed_payload_json VARCHAR NOT NULL,
    dollar_delta DECIMAL(12, 2) DEFAULT 0.00,
    status VARCHAR NOT NULL DEFAULT 'PENDING',
    reviewer_id VARCHAR,
    reviewer_role VARCHAR,
    decision VARCHAR,
    decision_note VARCHAR,
    decided_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reconciliation_ledger (
    ledger_id VARCHAR PRIMARY KEY,
    review_id VARCHAR,
    migration_id VARCHAR NOT NULL,
    entity_table VARCHAR NOT NULL,
    record_ref VARCHAR NOT NULL,
    tier INT NOT NULL,
    action VARCHAR NOT NULL,
    legacy_amount DECIMAL(38, 2) DEFAULT 0.00,
    verified_amount DECIMAL(38, 2) DEFAULT 0.00,
    variance_amount DECIMAL(38, 2) DEFAULT 0.00,
    actor VARCHAR NOT NULL,
    superseded BOOLEAN NOT NULL DEFAULT FALSE,
    logged_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reconciliation_adjustments (
    ledger_id VARCHAR NOT NULL,
    money_field VARCHAR NOT NULL,
    amount DECIMAL(38, 2) NOT NULL,
    PRIMARY KEY (ledger_id, money_field)
);

CREATE TABLE IF NOT EXISTS signoff_records (
    signoff_id VARCHAR PRIMARY KEY,
    migration_id VARCHAR NOT NULL,
    manifest_sha256 VARCHAR NOT NULL,
    signature_hex VARCHAR NOT NULL,
    signed_by_user VARCHAR NOT NULL,
    signed_by_role VARCHAR NOT NULL,
    attestation_text VARCHAR NOT NULL,
    total_legacy_dollars DECIMAL(38, 2) NOT NULL,
    total_verified_dollars DECIMAL(38, 2) NOT NULL,
    unexplained_dollars DECIMAL(38, 2) NOT NULL,
    signed_at_utc TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Canonical STAR Target Tables
CREATE TABLE IF NOT EXISTS customers_unified (
    unified_customer_id VARCHAR PRIMARY KEY,
    first_name VARCHAR,
    last_name VARCHAR,
    email VARCHAR,
    phone VARCHAR,
    address VARCHAR,
    customer_deposit DECIMAL(12, 2) DEFAULT 0.00,
    balance_due DECIMAL(12, 2) DEFAULT 0.00,
    source_departments VARCHAR,
    tier INT DEFAULT 1
);

CREATE TABLE IF NOT EXISTS merge_lineage (
    lineage_id VARCHAR PRIMARY KEY,
    unified_customer_id VARCHAR NOT NULL,
    legacy_source_table VARCHAR NOT NULL,
    legacy_customer_id VARCHAR NOT NULL,
    match_score DOUBLE NOT NULL,
    match_method VARCHAR NOT NULL,
    status VARCHAR NOT NULL DEFAULT 'PENDING',
    approved_by VARCHAR
);

CREATE TABLE IF NOT EXISTS vehicles (
    vin VARCHAR PRIMARY KEY,
    model_year INT,
    make VARCHAR,
    model VARCHAR,
    trim VARCHAR,
    current_odometer INT,
    unified_customer_id VARCHAR,
    vin_valid BOOLEAN DEFAULT TRUE,
    tier INT DEFAULT 1
);

CREATE TABLE IF NOT EXISTS repair_orders (
    ro_id VARCHAR PRIMARY KEY,
    legacy_customer_id VARCHAR,
    unified_customer_id VARCHAR,
    vin VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    ro_open_date DATE,
    raw_ro_open_date_str VARCHAR,
    ro_close_date DATE,
    raw_ro_close_date_str VARCHAR,
    odometer_reading INT,
    ro_total DECIMAL(12, 2),
    calculated_line_sum DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    balance_due DECIMAL(12, 2) DEFAULT 0.00,
    tier INT DEFAULT 1
);

CREATE TABLE IF NOT EXISTS ro_lines (
    ro_line_id VARCHAR PRIMARY KEY,
    ro_id VARCHAR NOT NULL,
    line_number INT NOT NULL,
    op_code VARCHAR,
    description VARCHAR,
    labor_amount DECIMAL(12, 2),
    parts_amount DECIMAL(12, 2),
    line_total DECIMAL(12, 2)
);

CREATE TABLE IF NOT EXISTS gl_journals (
    journal_entry_id VARCHAR PRIMARY KEY,
    entry_date DATE,
    raw_entry_date_str VARCHAR,
    description VARCHAR,
    total_debits DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    total_credits DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    is_balanced BOOLEAN NOT NULL DEFAULT TRUE,
    tier INT DEFAULT 1
);

CREATE TABLE IF NOT EXISTS gl_journal_lines (
    gl_line_id VARCHAR PRIMARY KEY,
    journal_entry_id VARCHAR NOT NULL,
    account_code VARCHAR NOT NULL,
    account_name VARCHAR,
    memo VARCHAR,
    debit_amount DECIMAL(12, 2),
    credit_amount DECIMAL(12, 2)
);
"""

def get_workspace_db(migration_id: str) -> duckdb.DuckDBPyConnection:
    """Get or initialize in-memory DuckDB connection for a given migration."""
    with _lock:
        if migration_id not in _active_workspaces:
            if len(_active_workspaces) >= settings.MAX_ACTIVE_WORKSPACES:
                raise HTTPException(429, "Workspace capacity reached.")
            # Ephemeral in-memory database to prevent customer PII at rest
            conn = duckdb.connect(":memory:", config={"temp_directory": "", "memory_limit": "128MB", "threads": "2"})
            conn.execute(SCHEMA_DDL)
            conn.execute("INSERT OR REPLACE INTO migrations (migration_id, current_step) VALUES (?, 1)", [migration_id])
            _active_workspaces[migration_id] = conn
        return _active_workspaces[migration_id]

def close_workspace_db(migration_id: str) -> bool:
    """Close and wipe in-memory DuckDB workspace."""
    with _lock:
        if migration_id in _active_workspaces:
            conn = _active_workspaces.pop(migration_id)
            try:
                conn.close()
            except Exception:
                pass
            return True
        return False

def list_workspaces() -> list[str]:
    """List currently active in-memory migration workspaces."""
    with _lock:
        return list(_active_workspaces.keys())


def find_workspace_db(migration_id: str) -> Optional[duckdb.DuckDBPyConnection]:
    """Look up an active workspace without recreating wiped state."""
    with _lock:
        return _active_workspaces.get(migration_id)
