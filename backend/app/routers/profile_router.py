"""Metadata profiling and pre-flight PII firewall inspection endpoints."""

import json
from fastapi import APIRouter, Depends, HTTPException
from app.auth import DATA_ROLES, require_role
from app.models.api import ProfileResponse
from app.models.auth import User
from app.services.workspace import active_workspace, require_domains_confirmed
from app.services.ingestion import get_staged_tables
from app.services.reconciliation import active_packs, records
from app.services.masking import (
    build_masked_table_profile,
    collect_raw_pii_set,
    assert_no_pii_in_payload,
    PIILeakageBlockedError
)

router = APIRouter(prefix="/api/profile", tags=["Profiling & Masking"])

@router.get("/{migration_id}", response_model=ProfileResponse, response_model_exclude_unset=True)
async def get_profile(
    migration_id: str,
    user: User = Depends(require_role(DATA_ROLES))
):
    """Generate allowlist-only masked column profiles and verify zero outbound PII."""
    conn = active_workspace(migration_id)
    require_domains_confirmed(conn, migration_id)
    allowed_raw = {spec.raw_table for pack in active_packs(conn, migration_id) for spec in pack.sources}
    staged = [s for s in get_staged_tables(conn) if s["table_name"] in allowed_raw]
    if not staged:
        raise HTTPException(
            status_code=404,
            detail=f"No staged raw tables found for migration '{migration_id}'. Ingest files first."
        )
    
    raw_pii_set = collect_raw_pii_set(conn)
    
    table_profiles = []
    for s in staged:
        prof = build_masked_table_profile(conn, s["table_name"])
        table_profiles.append(prof.model_dump())
    
    # Pre-flight PII Firewall assertion
    payload_json = json.dumps(table_profiles)
    try:
        assert_no_pii_in_payload(payload_json, raw_pii_set)
        firewall_passed = True
    except PIILeakageBlockedError as e:
        raise HTTPException(
            status_code=500,
            detail=f"PII Firewall Violation: {str(e)}"
        )
    
    outbound = [
        {"legacy_table": table, "turn": turn, "request": json.loads(request)}
        for table, turn, request in conn.execute("""
            SELECT legacy_table, turn, request_json FROM mapping_outbound_requests
            WHERE migration_id = ? ORDER BY legacy_table, turn
        """, [migration_id]).fetchall()
    ]
    return {
        "migration_id": migration_id,
        "outbound_requests": outbound,
        "mapping_runs": records(conn, """
            SELECT legacy_table, mode, turn, revision_count, request_hash, input_tokens, output_tokens,
                latency_ms, stop_reason, fallback_reason, error_class,
                lexical_resolved_count, ai_resolved_count, columns_sent_to_ai, skipped_ai_call
            FROM mapping_runs
            WHERE migration_id = ? ORDER BY legacy_table, turn, request_hash NULLS LAST
        """, [migration_id]),
        "tables": table_profiles,
        "pii_firewall_verified": firewall_passed,
        "raw_pii_tokens_guarded": len(raw_pii_set),
        "inspected_by": user.username,
        "outbound_ai_payload_preview": table_profiles
    }
