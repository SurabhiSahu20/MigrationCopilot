import json
from decimal import Decimal
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from conftest import confirm_api_mappings

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, find_workspace_db
from app.main import app
from app.services.reconciliation import source_money
from app.services.report_generator import REPORT_JSON, REPORT_PDF, verify_bundle

SIGNOFF = {"controller_name": "Sarah Jenkins", "attested": True}
NOTE = "Checked original synthetic source records."


def login(client, role):
    passwords = {"controller": settings.DEMO_CONTROLLER_PASSWORD,
                 "specialist": settings.DEMO_SPECIALIST_PASSWORD, "viewer": "test-fixture-only-viewer"}
    response = client.post("/api/auth/login", json={"role": role, "password": passwords[role]})
    assert response.status_code == 200
    client.headers["X-CSRF-Token"] = response.headers["X-CSRF-Token"]


@pytest.fixture
def migration(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "TEMP_WORKSPACE_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(settings, "EXPORT_DIR", str(tmp_path / "exports"))
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(settings, "REPORT_SIGNING_KEY", key.private_bytes_raw().hex())
    monkeypatch.setattr(settings, "EXPORT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    with TestClient(app) as client:
        login(client, "controller")
        migration_id = client.post("/api/upload/synthetic").json()["migration_id"]
        assert client.post(f"/api/domains/{migration_id}/confirm").status_code == 200
        try:
            yield client, migration_id, find_workspace_db(migration_id)
        finally:
            close_workspace_db(migration_id)


def run_pipeline(client, migration_id):
    for step in ("mapping", "validation", "dedup", "routing"):
        response = client.post(f"/api/{step}/{migration_id}/run")
        assert response.status_code == 200, response.text
        if step == "mapping":
            confirm_api_mappings(client, migration_id)


def decide_tier3(client, migration_id, conn, *, correct_gl=False):
    queue = client.get(f"/api/review/{migration_id}/queue?tier=3").json()
    for item in queue["items"]:
        if item["rule_id"] == "UNPARSEABLE_AMOUNT":
            continue
        decision = {"decision": "REJECTED", "note": NOTE}
        if correct_gl and item["rule_id"] == "RULE_GL_004":
            debit, credit = conn.execute("""
                SELECT SUM(debit_amount), SUM(credit_amount) FROM gl_journal_lines WHERE journal_entry_id = ?
            """, [item["record_ref"]]).fetchone()
            decision.update(decision="APPROVED", action_type="CONTROLLER_CORRECTING_ENTRY",
                            account_code="4020", resolved_amount=str(abs(debit - credit)))
        response = client.post(f'/api/review/{item["review_id"]}/decide', json=decision)
        assert response.status_code == 200, response.text


def sign_active_domains(client, migration_id):
    overview = client.get(f"/api/domains/{migration_id}")
    assert overview.status_code == 200, overview.text
    for domain in overview.json()["domains"]:
        if domain["active"]:
            resp = client.post(f'/api/domains/{migration_id}/{domain["name"]}/signoff', json={"attested": True})
            assert resp.status_code == 200, resp.text


def test_release_signing_and_confirmed_wipe(migration, tmp_path):
    client, mid, conn = migration
    mapping = client.post(f"/api/mapping/{mid}/run").json()
    column = next(row for row in mapping["quarantined"] if row["legacy_column"] == "LEGACY_FLAG_X")
    resolve = f'/api/mapping/{mid}/quarantine/{column["quarantine_id"]}'
    assert client.patch(resolve, json={"action": "MAPPED_CUSTOM", "custom_column": "ro_total"}).status_code == 422
    assert client.patch(resolve, json={"action": "MAPPED_CUSTOM", "custom_column": "migration_flag"}).status_code == 200
    run_pipeline(client, mid)
    preserved = client.get(f"/api/mapping/{mid}").json()["quarantined"]
    assert any(row["quarantine_id"] == column["quarantine_id"] and row["resolved_target"] == "migration_flag"
               for row in preserved)
    sign = f"/api/export/{mid}/signoff"
    download = f"/api/export/{mid}/download"
    wipe = f"/api/workspace/{mid}/wipe"
    preview = f"/api/report/{mid}/preview"

    assert client.post(sign, json=SIGNOFF).status_code == 409
    assert client.get(download).status_code == 409
    assert client.post(wipe, json={"download_confirmed": True}).status_code == 409
    login(client, "specialist")
    assert client.post(sign, json=SIGNOFF).status_code == 403
    assert client.post(wipe, json={"download_confirmed": True}).status_code == 403
    login(client, "controller")

    findings = client.get(f"/api/validation/{mid}/findings").json()["findings"]
    penny_rules = {f["rule_id"] for f in findings if abs(Decimal(f["delta_amount"])) == Decimal("0.01")}
    assert {"RULE_RO_003", "RULE_GL_004"} <= penny_rules
    queue = client.get(f"/api/review/{mid}/queue?tier=3").json()["items"]
    penny = next(item for item in queue if item["rule_id"] == "RULE_GL_004" and item["dollar_delta"] == "0.01")
    response = client.post(f'/api/review/{penny["review_id"]}/decide', json={
        "decision": "APPROVED", "note": NOTE, "action_type": "CONTROLLER_CORRECTING_ENTRY",
        "account_code": "4020", "resolved_amount": 0.01,
    })
    assert response.status_code == 422
    decide_tier3(client, mid, conn, correct_gl=True)
    assert conn.execute("""
        SELECT a.amount FROM reconciliation_adjustments a JOIN reconciliation_ledger l USING (ledger_id)
        WHERE l.record_ref = ? AND a.money_field = 'gl_credits'
    """, [penny["record_ref"]]).fetchone() == (Decimal("-0.01"),)
    summary = client.get(preview).json()["control_totals"]
    assert not summary["can_release"]
    assert set(summary["unsigned_domains"]) == {"core", "service", "accounting", "inventory"}
    assert client.post(sign, json=SIGNOFF).status_code == 409
    sign_active_domains(client, mid)
    summary = client.get(preview).json()["control_totals"]
    assert summary["can_release"]
    assert summary["unsigned_domains"] == []
    assert summary["unexplained_dollars"] == "0.00"
    totals = {row["field"]: row for row in summary["control_totals"]}
    assert len(totals) == 8
    assert Decimal(totals["gl_credits"]["approved_adjustments"]) != 0
    assert Decimal(totals["ro_line_total"]["explicitly_excluded_dollars"]) > 0
    assert client.get(f"/api/migrations/{mid}/status").json()["unexplained_dollars"] == "0.00"

    # A non-financial pending item still blocks a fully balanced migration.
    conn.execute("""
        INSERT INTO review_queue
            (review_id, migration_id, tier, item_type, entity_table, record_ref, legacy_payload_json, proposed_payload_json)
        VALUES ('additional-pending', ?, 3, 'DATA_INTEGRITY', 'vehicles', 'UNKNOWN', '{}', '{}')
    """, [mid])
    summary = client.get(preview).json()["control_totals"]
    assert summary["unexplained_dollars"] == "0.00" and summary["tier3_pending_count"] == 1
    assert client.post(sign, json=SIGNOFF).status_code == 409
    conn.execute("DELETE FROM review_queue WHERE review_id = 'additional-pending'")

    signed = client.post(sign, json=SIGNOFF)
    assert signed.status_code == 200, signed.text
    assert conn.execute("SELECT COUNT(*) FROM signoff_records").fetchone() == (1,)
    assert client.post(sign, json=SIGNOFF).json() == signed.json()
    assert client.post(f"/api/validation/{mid}/run").status_code == 409
    assert client.post(wipe, json={"download_confirmed": True}).status_code == 409
    assert client.get(f"{download}?artifact=pdf").content.startswith(b"%PDF")
    assert client.post(wipe, json={"download_confirmed": True}).status_code == 409

    login(client, "viewer")
    assert client.get(download).status_code == 403
    assert conn.execute("SELECT export_downloaded FROM migrations").fetchone() == (False,)
    view = client.get(preview).json()
    assert view["summary_only"] and not view["merge_lineage"] and view["signoff"] is None
    assert client.get(f"/api/dedup/{mid}/clusters").status_code == 403
    assert client.get(f"/api/dedup/{mid}/lineage").status_code == 403
    login(client, "controller")
    bundle = client.get(download)
    assert bundle.status_code == 200
    with ZipFile(BytesIO(bundle.content)) as archive:
        report = json.loads(archive.read(REPORT_JSON))
        custom = next(row for row in report["quarantined_fields_and_exceptions"]["quarantined_fields"]
                      if row["resolution_status"] == "MAPPED_CUSTOM")
        assert custom["resolved_target"] == "migration_flag"
        expected = conn.execute("SELECT _raw_row_num, LEGACY_FLAG_X FROM raw_customers_sales ORDER BY rowid").fetchall()
        assert [(row["source_row"], row["value"]) for row in custom["custom_values"]] == expected
    stored = tmp_path / "exports" / mid / "migration_package.zip.fernet"
    assert stored.read_bytes() != bundle.content and not stored.read_bytes().startswith(b"PK")
    public_key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(settings.REPORT_SIGNING_KEY)).public_key().public_bytes_raw().hex()
    assert verify_bundle(BytesIO(bundle.content), public_key)
    assert not verify_bundle(BytesIO(bundle.content), "wrong key")
    with ZipFile(BytesIO(bundle.content)) as archive:
        assert len(archive.namelist()) == 9
        report = json.loads(archive.read(REPORT_JSON))
        assert report["signoff"]["signature_hex"] == signed.json()["signature_hex"]
        assert report["quarantined_fields_and_exceptions"]["void_order_count"] == 5
        assert "VOID" not in archive.read("star_package/repair_orders.csv").decode()
        for member in (REPORT_PDF, REPORT_JSON, "star_package/repair_orders.csv"):
            changed = BytesIO()
            with ZipFile(changed, "w") as rewritten:
                for name in archive.namelist():
                    data = archive.read(name)
                    if name == member:
                        if name == REPORT_JSON:
                            parsed = json.loads(data)
                            parsed["control_totals"]["unexplained_dollars"] = "1.00"
                            data = json.dumps(parsed).encode()
                        else:
                            data += b"altered"
                    rewritten.writestr(name, data)
            assert not verify_bundle(changed, public_key)

    login(client, "controller")
    temp_workspace = tmp_path / "temp" / mid
    temp_workspace.mkdir(parents=True)
    (temp_workspace / "disposable_fixture").write_text("temporary")
    assert client.post(wipe, json={"download_confirmed": False}).status_code == 422
    assert client.post(wipe, json={"download_confirmed": True}).json()["status"] == "WIPED"
    assert not temp_workspace.exists()
    assert find_workspace_db(mid) is None
    assert client.get(f"/api/migrations/{mid}/status").status_code == 404
    assert client.get(download).content == bundle.content
    assert client.get(preview).json()["wiped"]
    benchmark = client.get(f"/api/evaluate/{mid}")
    assert benchmark.status_code == 200
    assert benchmark.json()["mapping_mode"] == "cached"
    assert benchmark.json()["dedup_f1"] >= 0.90


def test_unparseable_and_orphaned_source_amounts_block_release(migration):
    client, mid, conn = migration
    conn.execute("UPDATE raw_ro_lines SET LBR_AMT = 'unknown' WHERE _raw_row_num = '1'")
    conn.execute("UPDATE raw_ro_lines SET RO_NUM_FK = 'missing-ro' WHERE _raw_row_num = '2'")
    run_pipeline(client, mid)
    queue = client.get(f"/api/review/{mid}/queue?tier=3").json()["items"]
    assert any(item["rule_id"] == "UNPARSEABLE_AMOUNT" for item in queue)
    assert any(item["entity_table"] == "ro_lines" and item["rule_id"] == "RULE_FK_005_PRE" for item in queue)
    decide_tier3(client, mid, conn)
    summary = client.get(f"/api/report/{mid}/preview").json()["control_totals"]
    assert [blocker["code"] for blocker in summary["blockers"]] == ["UNPARSEABLE_AMOUNT"]
    assert client.post(f"/api/export/{mid}/signoff", json=SIGNOFF).status_code == 409


def test_opposite_unexplained_changes_cannot_net_to_zero(migration):
    client, mid, conn = migration
    run_pipeline(client, mid)
    decide_tier3(client, mid, conn)
    ids = conn.execute("SELECT unified_customer_id FROM customers_unified WHERE tier = 1 ORDER BY unified_customer_id LIMIT 2").fetchall()
    for (ref,), delta in zip(ids, (Decimal("0.01"), Decimal("-0.01"))):
        conn.execute("UPDATE customers_unified SET balance_due = balance_due + ? WHERE unified_customer_id = ?", [delta, ref])
    summary = client.get(f"/api/report/{mid}/preview").json()["control_totals"]
    assert summary["tier3_pending_count"] == 0
    assert summary["unexplained_dollars"] == "0.02"
    assert client.post(f"/api/export/{mid}/signoff", json=SIGNOFF).status_code == 409


def test_mapping_edit_supersedes_decisions_and_requires_pipeline_rerun(migration):
    client, mid, conn = migration
    run_pipeline(client, mid)
    old_item = next(item for item in client.get(f"/api/review/{mid}/queue?tier=3").json()["items"]
                    if item["rule_id"] == "RULE_RO_003")
    decision_path = f'/api/review/{old_item["review_id"]}/decide'
    decision = {"decision": "REJECTED", "note": NOTE}
    assert client.post(decision_path, json=decision).status_code == 200
    proposal_id = conn.execute("""
        SELECT proposal_id FROM mapping_proposals WHERE legacy_column = 'CST_FNAME'
    """).fetchone()[0]
    mapping = f"/api/mapping/{mid}/proposal/{proposal_id}"
    status = f"/api/migrations/{mid}/status"
    assert client.patch(mapping, json={"status": "confirmed"}).status_code == 200
    assert client.get(status).json()["stale_from_step"] is None
    assert client.patch(mapping, json={"status": "needs_review"}).status_code == 200
    assert client.get(status).json()["stale_from_step"] == 4
    assert client.get(f"/api/validation/{mid}/findings").status_code == 409
    assert client.post(f"/api/export/{mid}/signoff", json=SIGNOFF).status_code == 409
    assert client.post(f"/api/routing/{mid}/run").status_code == 409
    assert conn.execute("SELECT decision, status FROM review_queue WHERE review_id = ?",
                        [old_item["review_id"]]).fetchone() == ("REJECTED", "SUPERSEDED")
    assert conn.execute("SELECT COUNT(*) FROM reconciliation_ledger WHERE NOT superseded").fetchone() == (0,)
    assert client.patch(mapping, json={"status": "confirmed"}).status_code == 200
    for step, stale in (("validation", 5), ("dedup", 6), ("routing", None)):
        assert client.post(f"/api/{step}/{mid}/run").status_code == 200
        assert client.get(status).json()["stale_from_step"] == stale
    assert client.post(decision_path, json=decision).status_code == 409
    new_items = client.get(f"/api/review/{mid}/queue?tier=3").json()["items"]
    assert any(item["record_ref"] == old_item["record_ref"] and item["status"] == "PENDING"
               and item["review_id"] != old_item["review_id"] for item in new_items)


def test_closed_post_dedup_finding_and_negative_balance(migration):
    client, mid, conn = migration
    conn.execute("UPDATE raw_repair_orders SET CUST_REF = 'S-NOT-STAGED' WHERE RO_STAT = 'CLOSED'")
    conn.execute("UPDATE raw_customers_sales SET DEP_BAL_AMT = '-0.01' WHERE SLS_CUST_ID = 'S-0001'")
    run_pipeline(client, mid)
    findings = client.get(f"/api/validation/{mid}/findings?rule_id=RULE_FK_005_POST").json()["findings"]
    assert {finding["tier"] for finding in findings} == {2, 3}
    assert {(finding["record_ref"], finding["tier"]) for finding in findings} == set(conn.execute("""
        SELECT ro_id, CASE WHEN status = 'OPEN' THEN 3 ELSE 2 END
        FROM repair_orders LEFT JOIN customers_unified USING (unified_customer_id)
        WHERE customers_unified.unified_customer_id IS NULL
    """).fetchall())
    money = client.get(f"/api/validation/{mid}/findings?rule_id=RULE_MONEY_007").json()["findings"]
    assert any(finding["delta_amount"] == "-0.01" and finding["touches_money"] for finding in money)
    preview = client.get(f"/api/report/{mid}/preview").json()
    assert not preview["control_totals"]["can_release"]
    assert any(blocker["code"] == "NEGATIVE_MONEY_BALANCE" for blocker in preview["control_totals"]["blockers"])


@pytest.mark.parametrize("key_name", ["REPORT_SIGNING_KEY", "SESSION_SECRET_KEY"])
@pytest.mark.parametrize("use_retired_default", [False, True])
def test_signoff_rejects_missing_or_default_key(migration, monkeypatch, key_name, use_retired_default):
    client, mid, conn = migration
    value = "demo_" + key_name.lower() + "_legacy" if use_retired_default else ""
    if key_name == "REPORT_SIGNING_KEY":
        with monkeypatch.context() as invalid:
            invalid.setattr(settings, key_name, value)
            assert client.post(f"/api/export/{mid}/signoff", json=SIGNOFF).status_code == 409
        run_pipeline(client, mid)
        decide_tier3(client, mid, conn)
        sign_active_domains(client, mid)
    monkeypatch.setattr(settings, key_name, value)
    response = client.post(f"/api/export/{mid}/signoff", json=SIGNOFF)
    assert response.status_code == 503
    assert key_name in response.json()["detail"]


def test_demo_mode_disables_login_and_previous_session(migration, monkeypatch):
    client, _, _ = migration
    assert client.get("/api/auth/me").status_code == 200
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    assert client.get("/api/auth/me").status_code == 401
    for role, password in (("controller", settings.DEMO_CONTROLLER_PASSWORD), ("viewer", "test-fixture-only-viewer")):
        assert client.post("/api/auth/login", json={"role": role, "password": password}).status_code == 503


def test_investigation_and_preview_leave_workspace_unchanged(migration):
    client, mid, conn = migration
    mapping = client.post(f"/api/mapping/{mid}/run").json()
    money = next(row for row in mapping["proposals"] if row["requires_explicit_confirmation"])
    assert client.post(f"/api/mapping/{mid}/confirm-all").status_code == 200
    proposals = client.get(f"/api/mapping/{mid}").json()["proposals"]
    assert all(row["status"] == "needs_review" for row in proposals if row["requires_explicit_confirmation"])
    preview = client.get(f'/api/mapping/{mid}/proposal/{money["proposal_id"]}/preview')
    assert preview.status_code == 200, preview.text
    assert preview.json()["sampled"] > 0
    assert any(blocker["code"] == "UNAPPROVED_MONEY_COLUMNS" for blocker in source_money(conn, mid)[1])
    confirm_api_mappings(client, mid)
    for step in ("validation", "dedup", "routing"):
        result = client.post(f"/api/{step}/{mid}/run")
        assert result.status_code == 200, result.text

    result = client.post(f"/api/review/{mid}/investigate?domain=service")
    assert result.status_code == 200, result.text
    group = next(group for group in result.json()["groups"] if group["rule"] == "RULE_RO_003")
    assert group["count"] > 1
    assert any("raw_repair_orders." in source for source in group["source_fields"])
    queue = client.get(f"/api/review/{mid}/queue?tier=3").json()["items"]
    order = next(item for item in queue if item["rule_id"] == "RULE_RO_003" and item["proposed_payload"].get("line_items"))
    before = conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = ?", [order["record_ref"]]).fetchone()
    ledger_count = conn.execute("SELECT COUNT(*) FROM reconciliation_ledger").fetchone()
    url = f'/api/review/{mid}/{order["review_id"]}/preview'
    response = client.post(url, json={"decision": "APPROVED"})
    assert response.status_code == 200, response.text
    impact = response.json()
    assert impact["outcome"] == "APPROVED_WITH_ADJUSTMENT"
    assert impact["tier3_after"] == impact["tier3_before"] - 1
    assert any(row["rule"] == "RULE_RO_003" and row["effect"] == "resolved" for row in impact["findings"])
    assert any(row["field"] == "ro_total" and row["before"] != row["after"] for row in impact["amounts"])
    assert conn.execute("SELECT COUNT(*) FROM reconciliation_ledger").fetchone() == ledger_count
    assert conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = ?", [order["record_ref"]]).fetchone() == before
    assert conn.execute("SELECT status FROM review_queue WHERE review_id = ?", [order["review_id"]]).fetchone() == ("PENDING",)
    login(client, "specialist")
    assert client.post(url, json={"decision": "APPROVED"}).status_code == 403
    assert client.post(f"/api/review/{mid}/investigate").status_code == 403


def test_dedup_advice_shows_conflicting_suffix_without_merging(migration):
    client, mid, conn = migration
    conn.execute("""
        INSERT INTO raw_customers_sales VALUES
        (10001, 'S-TEST', 'Test', 'Sample Jr', 'pair@example.invalid', '5555121234', '1 Test Street', '0', ''),
        (10002, 'S-TEST-CLEAN', 'Test', 'Sample', 'pair@example.invalid', '5555121234', '1 Test Street', '0', '')
    """)
    run_pipeline(client, mid)
    response = client.get(f"/api/dedup/{mid}/clusters")
    assert response.status_code == 200, response.text
    pair = next(pair for pair in response.json()["advice"]
                if {pair["first_id"], pair["second_id"]} == {"S-TEST", "S-TEST-CLEAN"})
    assert pair["evidence"]["address_exact"] and pair["evidence"]["suffix_mismatch"]
    assert pair["recommendation"]["decision"] == "keep_separate"
    assert pair["source"] == "guard"
    assert pair["proposed_cluster"] is None
    rows = conn.execute("""
        SELECT DISTINCT unified_customer_id FROM merge_lineage
        WHERE legacy_customer_id IN ('S-TEST', 'S-TEST-CLEAN')
    """).fetchall()
    assert len(rows) == 2
