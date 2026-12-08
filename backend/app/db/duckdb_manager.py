"""Per-workspace in-memory DuckDB connection manager & schema initializer."""

import duckdb
from fastapi import HTTPException
from app.config import settings
from app.domains import ordered_packs
from typing import Dict, Optional
import threading

_lock = threading.Lock()
_active_workspaces: Dict[str, duckdb.DuckDBPyConnection] = {}

WORKFLOW_SCHEMA_DDL = """
-- Core Workflow & Tracking Tables
CREATE TABLE IF NOT EXISTS migrations (
    migration_id VARCHAR PRIMARY KEY,
    current_step INT NOT NULL DEFAULT 1,
    stale_from_step INT,
    status VARCHAR NOT NULL DEFAULT 'IN_PROGRESS',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    export_downloaded BOOLEAN NOT NULL DEFAULT FALSE,
    synthetic_manifest JSON,
    synthetic_upload BOOLEAN NOT NULL DEFAULT FALSE,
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
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    domain VARCHAR NOT NULL DEFAULT 'core',
    related_domains VARCHAR
);

-- A known orphan needs one review decision even when both passes report it; INFO records stay out of review_queue.
CREATE VIEW IF NOT EXISTS actionable_validation_findings AS
SELECT f.* FROM validation_findings f
WHERE f.severity <> 'INFO'
        AND NOT (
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
    decided_at TIMESTAMP,
    domain VARCHAR NOT NULL DEFAULT 'core',
    related_domains VARCHAR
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

CREATE TABLE IF NOT EXISTS domain_signoffs (
    migration_id VARCHAR NOT NULL,
    domain VARCHAR NOT NULL,
    signed_by_user VARCHAR NOT NULL,
    signed_by_role VARCHAR NOT NULL,
    domain_manifest_sha256 VARCHAR NOT NULL,
    signed_at_utc TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    superseded BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (migration_id, domain, signed_at_utc)
);
"""


def build_schema_ddl() -> str:
    """Assemble workflow DDL plus canonical target DDL for all registered domain packs."""
    pack_ddl = "\n\n".join(p.ddl() for p in ordered_packs() if p.ddl())
    return f"{WORKFLOW_SCHEMA_DDL}\n\n{pack_ddl}" if pack_ddl else WORKFLOW_SCHEMA_DDL


SCHEMA_DDL = build_schema_ddl()


def get_workspace_db(migration_id: str) -> duckdb.DuckDBPyConnection:
    """Get or initialize in-memory DuckDB connection for a given migration."""
    with _lock:
        if migration_id not in _active_workspaces:
            if len(_active_workspaces) >= settings.MAX_ACTIVE_WORKSPACES:
                raise HTTPException(429, "Workspace capacity reached.")
            # Ephemeral in-memory database to prevent customer PII at rest
            conn = duckdb.connect(":memory:", config={"temp_directory": "", "memory_limit": "128MB", "threads": "2"})
            conn.execute(build_schema_ddl())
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
