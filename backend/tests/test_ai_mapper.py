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


@pytest.mark.asyncio
async def test_interactive_mapping_auto_confirms_only_non_money_above_sixty(monkeypatch):
    from app.config import settings
    from app.models.mapping import TableMappingResponse
    from app.services import ai_mapper
    from app.services.materializer import approved_projection

    migration_id = "MIG-MAPPING-CONFIDENCE"
    source = "raw_customers_sales"
    target = "customers_unified"
    columns = [
        ("CUSTOMER_KEY", "unified_customer_id", 0.61),
        ("FIRST", "first_name", 0.60),
        ("LAST", "last_name", 0.59),
        ("DEPOSIT", "customer_deposit", 0.99),
    ]

    async def map_table(_conn, _migration, _table, _tokens, **_options):
        proposal = TableMappingResponse.model_validate({
            "legacy_table": source,
            "mappings": [
                {"legacy_table": source, "legacy_column": column, "target_table": target,
                 "target_column": field, "confidence": score, "reasoning": "AI suggestion: test mapping."}
                for column, field, score in columns
            ],
            "quarantined": [{"legacy_table": source, "legacy_column": "EXTRA",
                             "reason": "No supported target.", "sample_pattern": "TEXT"}],
        })
        return proposal, False, {column: "ai" for column, _, _ in columns}

    monkeypatch.setattr(ai_mapper, "map_single_table_with_sources", map_table)
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    conn = get_workspace_db(migration_id)
    try:
        conn.execute("""
            CREATE TABLE raw_customers_sales (
                CUSTOMER_KEY VARCHAR, FIRST VARCHAR, LAST VARCHAR, DEPOSIT VARCHAR, EXTRA VARCHAR
            )
        """)
        conn.execute("UPDATE migrations SET domains_confirmed = TRUE, active_domains = '[\"core\"]'")
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            login = await client.post("/api/auth/login", json={
                "role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD,
            })
            assert login.status_code == 200, login.text
            client.headers["X-CSRF-Token"] = login.headers["X-CSRF-Token"]
            route = f"/api/mapping/{migration_id}"
            run = await client.post(f"{route}/run")
            assert run.status_code == 200, run.text
            reload = await client.get(route)
            assert reload.status_code == 200, reload.text

        for result in (run.json(), reload.json()):
            proposals = {p["legacy_column"]: p for p in result["proposals"]}
            assert {column: p["status"] for column, p in proposals.items()} == {
                "CUSTOMER_KEY": "confirmed", "FIRST": "needs_review",
                "LAST": "needs_review", "DEPOSIT": "needs_review",
            }
            assert proposals["DEPOSIT"]["requires_explicit_confirmation"]
            assert [q["legacy_column"] for q in result["quarantined"]] == ["EXTRA"]

        assert approved_projection(conn, migration_id)[1][source] == {
            "unified_customer_id": ("CUSTOMER_KEY", "none"),
        }
        assert conn.execute("""
            SELECT record_ref FROM reconciliation_ledger
            WHERE migration_id = ? AND action = 'AUTO_CONFIRMED_MAPPING'
        """, [migration_id]).fetchall() == [("CUSTOMER_KEY -> customers_unified.unified_customer_id (none)",)]
    finally:
        close_workspace_db(migration_id)
