from conftest import approve_fixture_mappings
import pytest
from decimal import Decimal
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
    await approve_fixture_mappings(conn, migration_id)
    run_deterministic_rules(conn, migration_id)
    run_customer_deduplication(conn, migration_id)
    build_three_tier_review_queue(conn, migration_id)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Login as specialist
        spec_login = await client.post("/api/auth/login", json={
            "role": "specialist",
            "password": "test-fixture-only-specialist"
        })
        spec_cookies = spec_login.cookies
        client.headers["X-CSRF-Token"] = spec_login.headers["X-CSRF-Token"]

        confirm_dom = await client.post(f"/api/domains/{migration_id}/confirm", cookies=spec_cookies)
        assert confirm_dom.status_code == 200

        # Fetch queue
        queue_res = await client.get(f"/api/review/{migration_id}/queue", cookies=spec_cookies)
        assert queue_res.status_code == 200
        queue_data = queue_res.json()
        items = queue_data["items"]
        assert len(items) > 0
        assert len(queue_data["auto_applied"]) > 0

        # Find a money-touching Tier 3 item (e.g. broken RO)
        t3_money_item = next(i for i in items if i["rule_id"] == "RULE_RO_003"
                             and i["proposed_payload"]["line_items"])
        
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
        t2_item = next(i for i in items if i["tier"] == 2 and i["rule_id"] == "RULE_TYPE_006")
        assert t2_item["item_type"] == "DATE_NORMALIZATION"
        t2_reject = next(i for i in items if i["tier"] == 2 and i["review_id"] != t2_item["review_id"])
        reject_url = f"/api/review/{t2_reject['review_id']}/decide"
        assert (await client.post(reject_url, json={"decision": "REJECTED", "note": "Exclude source record"})).status_code == 403
        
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
            "password": "test-fixture-only-controller"
        })
        ctrl_cookies = ctrl_login.cookies
        client.headers["X-CSRF-Token"] = ctrl_login.headers["X-CSRF-Token"]

        decide_url = f"/api/review/{migration_id}/decide"
        missing_link = next(i for i in items if i["tier"] == 3 and i["rule_id"] == "RULE_FK_005_PRE")
        invalid_approval = await client.post(decide_url, json={
            "review_id": missing_link["review_id"], "decision": "APPROVED", "note": "Checked original repair order",
        }, cookies=ctrl_cookies)
        assert invalid_approval.status_code == 422
        assert conn.execute("SELECT status FROM review_queue WHERE review_id = ?",
                            [missing_link["review_id"]]).fetchone() == ("PENDING",)
        missing_note = await client.post(decide_url, json={
            "review_id": t3_money_item["review_id"], "decision": "APPROVED",
            "decision_note": "     ",
        }, cookies=ctrl_cookies)
        assert missing_note.status_code == 422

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
        assert Decimal(ctrl_decide.json()["unexplained_dollars"]) < Decimal(initial_unexplained)

        status_res = await client.get(f"/api/migrations/{migration_id}/status", cookies=ctrl_cookies)
        assert status_res.json()["unexplained_dollars"] == ctrl_decide.json()["unexplained_dollars"]
        duplicate = await client.post(decide_url, json={
            "review_id": t3_money_item["review_id"], "decision": "APPROVED",
            "decision_note": "Duplicate decision",
        }, cookies=ctrl_cookies)
        assert duplicate.status_code == 409

        gl_item = next(i for i in items if i["rule_id"] == "RULE_GL_004")
        gl_ref = gl_item["record_ref"]
        before = conn.execute("""
            SELECT SUM(debit_amount), SUM(credit_amount) FROM gl_journal_lines
            WHERE journal_entry_id = ?
        """, [gl_ref]).fetchone()
        gl_data = {
            "review_id": gl_item["review_id"], "decision": "APPROVED",
            "decision_note": "Controller verified the clearing offset",
            "action_type": "CONTROLLER_CORRECTING_ENTRY", "account_code": "4020",
        }
        invalid = await client.post(decide_url, json={
            **gl_data, "resolved_amount": "0.00",
        }, cookies=ctrl_cookies)
        assert invalid.status_code == 422
        corrected = await client.post(f"/api/review/{gl_item['review_id']}/decide", json={
            "decision": "APPROVED", "note": gl_data["decision_note"],
            "action_type": gl_data["action_type"], "account_code": gl_data["account_code"],
            "resolved_amount": str(abs(before[0] - before[1])),
        }, cookies=ctrl_cookies)
        assert corrected.status_code == 200
        after = conn.execute("""
            SELECT SUM(debit_amount), SUM(credit_amount) FROM gl_journal_lines
            WHERE journal_entry_id = ?
        """, [gl_ref]).fetchone()
        assert after[0] == after[1] == max(before)
        assert conn.execute("""
            SELECT account_code FROM gl_journal_lines WHERE journal_entry_id = ? AND memo = ?
        """, [gl_ref, gl_data["decision_note"]]).fetchone() == ("4020",)
        assert conn.execute("""
            SELECT variance_amount FROM reconciliation_ledger
            WHERE record_ref = ? AND action = 'APPROVED_WITH_ADJUSTMENT'
        """, [gl_ref]).fetchone() == (-abs(before[0] - before[1]),)

        rerouted = await client.post(f"/api/routing/{migration_id}/run", cookies=ctrl_cookies)
        assert rerouted.status_code == 200
        assert rerouted.json()["unexplained_dollars"] == corrected.json()["unexplained_dollars"]
        assert rerouted.json()["tier1_auto_applied_count"] == len(queue_data["auto_applied"])

        assert (await client.post(reject_url, json={"decision": "REJECTED", "note": " "})).status_code == 422
        rejected = await client.post(reject_url, json={"decision": "REJECTED", "note": "Confirmed exclusion with dealership"})
        assert rejected.status_code == 200
        assert conn.execute("SELECT action FROM reconciliation_ledger WHERE review_id = ?",
                            [t2_reject["review_id"]]).fetchone() == ("EXCLUDED_BY_CONTROLLER",)

        # 5. Reject action: verify EXCLUDED_BY_CONTROLLER is recorded in ledger
        another_t3 = next(i for i in items if i["tier"] == 3 and i["review_id"] not in {t3_money_item["review_id"], gl_item["review_id"]})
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
