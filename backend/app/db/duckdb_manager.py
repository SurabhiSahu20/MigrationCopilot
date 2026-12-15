"""Per-workspace in-memory DuckDB connection manager & schema initializer."""

from contextlib import contextmanager
import duckdb
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Callable, Dict, Literal, Optional
from fastapi import HTTPException
from app.config import settings
from app.domains import ordered_packs

_lock = threading.Lock()
_active_workspaces: Dict[str, duckdb.DuckDBPyConnection] = {}
_workspace_meta: Dict[str, Dict[str, Any]] = {}
_clock: Callable[[], float] = time.monotonic


def set_workspace_clock(clock: Optional[Callable[[], float]]) -> None:
    """Override the monotonic workspace access clock (intended for tests)."""
    global _clock
    with _lock:
        _clock = clock or time.monotonic


def _remove_temp_workspace_dir(migration_id: str) -> None:
    """Remove temporary directory for a migration without touching exports."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", migration_id):
        return
    temp_root = Path(settings.TEMP_WORKSPACE_DIR).resolve()
    export_root = Path(settings.EXPORT_DIR).resolve()
    temporary = temp_root / migration_id
    if temporary.is_symlink():
        return
    if temporary.is_relative_to(export_root) or export_root.is_relative_to(temporary):
        return
    if temporary.exists():
        shutil.rmtree(temporary, ignore_errors=True)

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
    ai_reserved_usd DECIMAL(24, 12) NOT NULL DEFAULT 0,
    domains_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    active_domains JSON,
    domains_confirmed_by VARCHAR,
    domains_confirmed_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS source_classifications (
    classification_id VARCHAR PRIMARY KEY,
    migration_id VARCHAR NOT NULL,
    file_name VARCHAR NOT NULL,
    staging_table VARCHAR NOT NULL,
    detected_raw_table VARCHAR,
    detected_domain VARCHAR,
    score DOUBLE,
    verdict VARCHAR NOT NULL,
    evidence_json JSON NOT NULL,
    assigned_raw_table VARCHAR,
    method VARCHAR NOT NULL,
    row_count INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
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
    source VARCHAR NOT NULL DEFAULT 'ai',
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
    error_class VARCHAR,
    lexical_resolved_count INT DEFAULT 0,
    ai_resolved_count INT DEFAULT 0,
    columns_sent_to_ai INT DEFAULT 0,
    skipped_ai_call BOOLEAN DEFAULT FALSE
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

CREATE TABLE IF NOT EXISTS column_suggestions (
    quarantine_id VARCHAR PRIMARY KEY,
    migration_id VARCHAR NOT NULL,
    suggestion_json JSON NOT NULL,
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


def _sweep_idle_locked(now: Optional[float] = None) -> list[tuple[str, duckdb.DuckDBPyConnection]]:
    """Pop idle workspaces whose in_use == 0 and idle duration >= TTL (caller holds _lock)."""
    current = _clock() if now is None else now
    ttl = settings.WORKSPACE_IDLE_TTL_SECONDS
    expired_ids = [
        mid
        for mid, meta in _workspace_meta.items()
        if meta.get("in_use", 0) == 0 and (current - meta.get("last_accessed", current)) >= ttl
    ]
    evicted: list[tuple[str, duckdb.DuckDBPyConnection]] = []
    for mid in expired_ids:
        _workspace_meta.pop(mid, None)
        conn = _active_workspaces.pop(mid, None)
        if conn is not None:
            evicted.append((mid, conn))
    return evicted


def _finalize_evictions(evicted: list[tuple[str, duckdb.DuckDBPyConnection]]) -> list[str]:
    """Close evicted DuckDB connections and delete temp workspace dirs (never exports)."""
    ids: list[str] = []
    for mid, conn in evicted:
        try:
            conn.close()
        except Exception:
            pass
        _remove_temp_workspace_dir(mid)
        ids.append(mid)
    return ids


def sweep_idle_workspaces(now: Optional[float] = None) -> list[str]:
    """Evict all idle workspaces past WORKSPACE_IDLE_TTL_SECONDS without disturbing active requests."""
    with _lock:
        evicted = _sweep_idle_locked(now)
    return _finalize_evictions(evicted)


def acquire_workspace(migration_id: str) -> bool:
    """Mark an active workspace in-flight so background sweep cannot evict it mid-request."""
    with _lock:
        if migration_id not in _active_workspaces:
            return False
        meta = _workspace_meta.setdefault(migration_id, {"owner": None, "last_accessed": _clock(), "in_use": 0})
        meta["in_use"] = meta.get("in_use", 0) + 1
        meta["last_accessed"] = _clock()
        return True


def release_workspace(migration_id: str) -> None:
    """Release an in-flight request reference and refresh last_accessed."""
    with _lock:
        meta = _workspace_meta.get(migration_id)
        if meta is not None:
            meta["in_use"] = max(0, meta.get("in_use", 0) - 1)
            meta["last_accessed"] = _clock()


@contextmanager
def workspace_in_use(migration_id: str):
    """Context manager guaranteeing a workspace cannot be evicted during an active operation."""
    acquired = acquire_workspace(migration_id)
    try:
        yield
    finally:
        if acquired:
            release_workspace(migration_id)


def get_workspace_meta(migration_id: str) -> Optional[Dict[str, Any]]:
    """Return a shallow copy of workspace lifecycle metadata, if active."""
    with _lock:
        meta = _workspace_meta.get(migration_id)
        return dict(meta) if meta is not None else None


def check_workspace_quota(owner: Optional[str]) -> None:
    """Sweep idle workspaces first and raise HTTP 429 if user or global cap is exceeded."""
    with _lock:
        evicted = _sweep_idle_locked()
    _finalize_evictions(evicted)
    with _lock:
        if owner is not None:
            owned = sum(1 for meta in _workspace_meta.values() if meta.get("owner") == owner)
            if owned >= settings.MAX_WORKSPACES_PER_USER:
                raise HTTPException(
                    429,
                    f"Per-user workspace quota reached ({settings.MAX_WORKSPACES_PER_USER} active workspaces). Resume an existing migration or wait for an idle workspace to expire.",
                )
        if len(_active_workspaces) >= settings.MAX_ACTIVE_WORKSPACES:
            raise HTTPException(429, "Workspace capacity reached. Try again later.")


def get_workspace_db(migration_id: str, *, owner: Optional[str] = None) -> duckdb.DuckDBPyConnection:
    """Get or initialize in-memory DuckDB connection for a given migration."""
    with _lock:
        if migration_id in _active_workspaces:
            meta = _workspace_meta.setdefault(migration_id, {"owner": owner, "last_accessed": _clock(), "in_use": 0})
            meta["last_accessed"] = _clock()
            return _active_workspaces[migration_id]
        evicted = _sweep_idle_locked()
    _finalize_evictions(evicted)

    with _lock:
        if migration_id in _active_workspaces:
            meta = _workspace_meta.setdefault(migration_id, {"owner": owner, "last_accessed": _clock(), "in_use": 0})
            meta["last_accessed"] = _clock()
            return _active_workspaces[migration_id]
        if owner is not None:
            owned = sum(1 for meta in _workspace_meta.values() if meta.get("owner") == owner)
            if owned >= settings.MAX_WORKSPACES_PER_USER:
                raise HTTPException(
                    429,
                    f"Per-user workspace quota reached ({settings.MAX_WORKSPACES_PER_USER} active workspaces). Resume an existing migration or wait for an idle workspace to expire.",
                )
        if len(_active_workspaces) >= settings.MAX_ACTIVE_WORKSPACES:
            raise HTTPException(429, "Workspace capacity reached. Try again later.")
        # Ephemeral in-memory database to prevent customer PII at rest
        conn = duckdb.connect(
            ":memory:",
            config={"temp_directory": "", "memory_limit": settings.DUCKDB_MEMORY_LIMIT, "threads": "2"},
        )
        conn.execute(build_schema_ddl())
        conn.execute("INSERT OR REPLACE INTO migrations (migration_id, current_step) VALUES (?, 1)", [migration_id])
        _active_workspaces[migration_id] = conn
        _workspace_meta[migration_id] = {"owner": owner, "last_accessed": _clock(), "in_use": 0}
        return conn


def purge_workspace(migration_id: str) -> Literal["purged", "not_found", "busy"]:
    """Evict a specific workspace by ID if idle/unused (preserves encrypted exports)."""
    with _lock:
        if migration_id not in _active_workspaces:
            return "not_found"
        meta = _workspace_meta.get(migration_id, {})
        if meta.get("in_use", 0) > 0:
            return "busy"
        _workspace_meta.pop(migration_id, None)
        conn = _active_workspaces.pop(migration_id)
    _finalize_evictions([(migration_id, conn)])
    return "purged"


def close_workspace_db(migration_id: str) -> bool:
    """Close and wipe in-memory DuckDB workspace."""
    with _lock:
        _workspace_meta.pop(migration_id, None)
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


def list_user_workspaces(owner: str) -> list[str]:
    """List one user's resumable workspaces without extending their lifetime."""
    with _lock:
        cutoff = _clock() - settings.WORKSPACE_IDLE_TTL_SECONDS
        candidates = [
            (migration_id, meta["last_accessed"])
            for migration_id, meta in _workspace_meta.items()
            if meta["owner"] == owner and (meta["in_use"] or meta["last_accessed"] > cutoff)
        ]
    return [migration_id for migration_id, _ in sorted(candidates, key=lambda item: item[1], reverse=True)]


def find_workspace_db(migration_id: str) -> Optional[duckdb.DuckDBPyConnection]:
    """Look up an active workspace without recreating wiped state, refreshing last_accessed."""
    with _lock:
        conn = _active_workspaces.get(migration_id)
        if conn is not None:
            meta = _workspace_meta.setdefault(migration_id, {"owner": None, "last_accessed": _clock(), "in_use": 0})
            meta["last_accessed"] = _clock()
        return conn
