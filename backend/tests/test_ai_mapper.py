import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.db.duckdb_manager import get_workspace_db, close_workspace_db
from app.services.ingestion import ingest_synthetic_bundle
from app.services.ai_mapper import run_ai_mapping_all_tables

@pytest.mark.asyncio
async def test_ai_mapper_and_quarantine():
    migration_id = "test_mapper_mig_01"
    conn = get_workspace_db(migration_id)
    ingest_synthetic_bundle(migration_id)
    
    # 1. Run AI mapping
    result = await run_ai_mapping_all_tables(conn, migration_id)
    assert result["total_mapped"] > 0
    assert result["total_quarantined"] >= 2
    
    # 2. Verify unrecognized columns are placed in quarantined_columns
    quarantined_cols = [q["legacy_column"] for q in result["quarantined"]]
    assert "LEGACY_FLAG_X" in quarantined_cols
    assert "OLD_BAY_NOTE_99" in quarantined_cols

    # 3. Test through FastAPI endpoints with specialist role
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        login_res = await client.post("/api/auth/login", json={
            "role": "specialist",
            "password": "test-fixture-only-specialist"
        })
        cookies = login_res.cookies
        client.headers["X-CSRF-Token"] = login_res.headers["X-CSRF-Token"]

        confirm_domains_res = await client.post(f"/api/domains/{migration_id}/confirm", cookies=cookies)
        assert confirm_domains_res.status_code == 200

        # Get mappings
        get_res = await client.get(f"/api/mapping/{migration_id}", cookies=cookies)
        assert get_res.status_code == 200
        get_data = get_res.json()
        assert len(get_data["proposals"]) > 0
        assert len(get_data["quarantined"]) >= 2

        # Confirm all high-confidence
        confirm_res = await client.post(f"/api/mapping/{migration_id}/confirm-all", cookies=cookies)
        assert confirm_res.status_code == 200
        assert confirm_res.json()["status"] == "confirmed_all_high_confidence"

        # Resolve quarantined column
        q_item = get_data["quarantined"][0]
        resolve_res = await client.patch(
            f"/api/mapping/{migration_id}/quarantine/{q_item['quarantine_id']}",
            json={"action": "PRESERVE_QUARANTINED"},
            cookies=cookies
        )
        assert resolve_res.status_code == 200
        assert resolve_res.json()["action"] == "PRESERVE_QUARANTINED"

    close_workspace_db(migration_id)
