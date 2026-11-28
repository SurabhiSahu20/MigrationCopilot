import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.db.duckdb_manager import get_workspace_db, close_workspace_db
from app.services.ingestion import ingest_synthetic_bundle
from app.services.rule_engine import run_deterministic_rules
from app.services.dedup import run_customer_deduplication
from app.services.router import build_three_tier_review_queue

@pytest.mark.asyncio
async def test_review_queue_rbac_and_decisions():
    migration_id = "test_rbac_mig_01"
    conn = get_workspace_db(migration_id)
    
    # Setup state
    ingest_synthetic_bundle(migration_id)
    run_deterministic_rules(conn, migration_id)
    run_customer_deduplication(conn, migration_id)
    build_three_tier_review_queue(conn, migration_id)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Login as specialist
        spec_login = await client.post("/api/auth/login", json={
            "role": "specialist",
            "password": "specialist123"
        })
        spec_cookies = spec_login.cookies

        # Fetch queue
        queue_res = await client.get(f"/api/review/{migration_id}/queue", cookies=spec_cookies)
        assert queue_res.status_code == 200
        queue_data = queue_res.json()
        items = queue_data["items"]
        assert len(items) > 0

        # Find a money-touching Tier 3 item (e.g. broken RO)
        t3_money_item = next(i for i in items if i["tier"] == 3 and i["touches_money"])
        
        # 2. Assert Specialist is BLOCKED with HTTP 403 on financial items
        spec_decide = await client.post(
            f"/api/review/{migration_id}/decide",
            json={
                "review_id": t3_money_item["review_id"],
                "decision": "APPROVED",
                "decision_note": "Specialist trying to approve money"
            },
            cookies=spec_cookies
        )
        assert spec_decide.status_code == 403
        assert "RULE_MONEY_007" in spec_decide.json()["detail"]

        # 3. Find a non-financial Tier 2 item
        t2_item = next(i for i in items if i["tier"] == 2 and not i["touches_money"])
        
        # Specialist CAN approve non-financial Tier 2
        spec_t2_res = await client.post(
            f"/api/review/{migration_id}/decide",
            json={
                "review_id": t2_item["review_id"],
                "decision": "APPROVED",
                "decision_note": "Specialist verified date normalization"
            },
            cookies=spec_cookies
        )
        assert spec_t2_res.status_code == 200
        assert spec_t2_res.json()["status"] == "success"

        # 4. Login as Controller
        ctrl_login = await client.post("/api/auth/login", json={
            "role": "controller",
            "password": "controller123"
        })
        ctrl_cookies = ctrl_login.cookies

        # Controller CAN approve financial Tier 3 item
        initial_unexplained = queue_data["unexplained_dollars"]
        ctrl_decide = await client.post(
            f"/api/review/{migration_id}/decide",
            json={
                "review_id": t3_money_item["review_id"],
                "decision": "APPROVED",
                "decision_note": "Verified voided tire fee line in DMS archive; accepting calculated line sum",
                "action_type": "ACCEPT_CALCULATED"
            },
            cookies=ctrl_cookies
        )
        assert ctrl_decide.status_code == 200
        assert ctrl_decide.json()["unexplained_dollars"] < initial_unexplained

        # 5. Reject action: verify EXCLUDED_BY_CONTROLLER is recorded in ledger
        another_t3 = next(i for i in items if i["tier"] == 3 and i["review_id"] != t3_money_item["review_id"])
        reject_res = await client.post(
            f"/api/review/{migration_id}/decide",
            json={
                "review_id": another_t3["review_id"],
                "decision": "REJECTED",
                "decision_note": "Duplicate legacy entry rejected and excluded from export"
            },
            cookies=ctrl_cookies
        )
        assert reject_res.status_code == 200
        
        ledger_count = conn.execute("""
            SELECT COUNT(*) FROM reconciliation_ledger
            WHERE migration_id = ? AND action = 'EXCLUDED_BY_CONTROLLER'
        """, [migration_id]).fetchone()[0]
        assert ledger_count > 0, "Rejection must record EXCLUDED_BY_CONTROLLER in ledger"

    close_workspace_db(migration_id)
