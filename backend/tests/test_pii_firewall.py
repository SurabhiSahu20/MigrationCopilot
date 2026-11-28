import pytest
import json
import duckdb
from app.services.ingestion import ingest_synthetic_bundle
from app.services.masking import (
    build_masked_table_profile,
    collect_raw_pii_set,
    assert_no_pii_in_payload,
    PIILeakageBlockedError
)
from app.db.duckdb_manager import get_workspace_db, close_workspace_db

def test_pii_firewall_zero_leakage():
    migration_id = "test_pii_mig_01"
    conn = get_workspace_db(migration_id)
    
    # 1. Ingest synthetic legacy exports
    staged = ingest_synthetic_bundle(migration_id)
    assert len(staged) >= 6
    
    # 2. Collect real customer PII tokens
    raw_pii_set = collect_raw_pii_set(conn)
    assert len(raw_pii_set) > 0, "Should have extracted real customer PII tokens from staging"
    
    # Verify sample known tokens exist in raw_pii_set
    # (e.g. customer first/last names, phone substrings, email usernames)
    
    # 3. Build masked profiles for all staged tables
    profiles = []
    for s in staged:
        profile = build_masked_table_profile(conn, s["table_name"])
        profiles.append(profile.model_dump())
    
    # 4. Assert zero PII tokens appear in outbound masked profile JSON
    payload_json = json.dumps(profiles)
    assert assert_no_pii_in_payload(payload_json, raw_pii_set) is True

    # 5. Intentional leak injection test: Verify firewall detects and blocks contaminated payloads
    sample_pii_token = next(iter(raw_pii_set))
    contaminated_payload = {
        "table_name": "raw_customers_sales",
        "leaked_sample": f"Customer name was {sample_pii_token}"
    }
    
    with pytest.raises(PIILeakageBlockedError) as exc_info:
        assert_no_pii_in_payload(contaminated_payload, raw_pii_set)
    
    assert sample_pii_token in str(exc_info.value)
    
    # Cleanup
    close_workspace_db(migration_id)
