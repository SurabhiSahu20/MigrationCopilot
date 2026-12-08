import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app

@pytest.mark.asyncio
async def test_synthetic_ingest_and_profile_flow():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Login as specialist
        login_res = await client.post("/api/auth/login", json={
            "role": "specialist",
            "password": "test-fixture-only-specialist"
        })
        assert login_res.status_code == 200
        client.headers["X-CSRF-Token"] = login_res.headers["X-CSRF-Token"]
        cookies = login_res.cookies

        # 2. Ingest synthetic bundle
        ingest_res = await client.post("/api/upload/synthetic", cookies=cookies)
        assert ingest_res.status_code == 200
        ingest_data = ingest_res.json()
        assert "migration_id" in ingest_data
        assert len(ingest_data["tables"]) >= 6
        migration_id = ingest_data["migration_id"]

        confirm_res = await client.post(f"/api/domains/{migration_id}/confirm", cookies=cookies)
        assert confirm_res.status_code == 200

        # 3. Fetch profile and verify PII firewall pass
        profile_res = await client.get(f"/api/profile/{migration_id}", cookies=cookies)
        assert profile_res.status_code == 200
        prof_data = profile_res.json()
        assert prof_data["pii_firewall_verified"] is True
        assert prof_data["raw_pii_tokens_guarded"] > 0
        assert len(prof_data["tables"]) >= 6

        # Check sample column profile
        sales_table = next(t for t in prof_data["tables"] if t["table_name"] == "raw_customers_sales")
        fname_col = next(c for c in sales_table["columns"] if c["column_name"] == "CST_FNAME")
        assert any("MASKED_NAME" in p for p in fname_col["masked_sample_patterns"])

        # 4. Check migration status
        status_res = await client.get(f"/api/migrations/{migration_id}/status", cookies=cookies)
        assert status_res.status_code == 200
        status_data = status_res.json()
        assert status_data["current_step"] == 2
        assert status_data["privacy_wall_active"] is True
