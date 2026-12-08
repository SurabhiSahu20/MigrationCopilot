import asyncio
from decimal import Decimal
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
import pandas as pd

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, find_workspace_db, get_workspace_db
from app.main import app
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.domain_signoff import get_domains_overview
from app.services.ingestion import ingest_dataframe_to_raw_table
from app.services.reconciliation import active_packs, reconcile
from app.services.report_generator import REPORT_JSON, REPORT_PDF, verify_bundle


def _login(client: TestClient, role: str) -> None:
    passwords = {
        "controller": settings.DEMO_CONTROLLER_PASSWORD,
        "specialist": settings.DEMO_SPECIALIST_PASSWORD,
        "admin": settings.DEMO_ADMIN_PASSWORD,
        "viewer": settings.DEMO_VIEWER_PASSWORD,
    }
    resp = client.post("/api/auth/login", json={"role": role, "password": passwords[role]})
    assert resp.status_code == 200, resp.text
    client.headers["X-CSRF-Token"] = resp.headers["X-CSRF-Token"]


def _confirm_all_proposals(client: TestClient, migration_id: str) -> None:
    assert client.post(f"/api/mapping/{migration_id}/confirm-all").status_code == 200
    proposals = client.get(f"/api/mapping/{migration_id}").json()["proposals"]
    for prop in proposals:
        if prop["status"] != "confirmed":
            patch = client.patch(
                f"/api/mapping/{migration_id}/proposal/{prop['proposal_id']}",
                json={"status": "confirmed"},
            )
            assert patch.status_code == 200, patch.text


def test_empty_workspace_has_no_active_domains_and_cannot_release():
    mid = f"empty_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    try:
        assert active_packs(conn, mid) == []
        overview = get_domains_overview(conn, mid, "controller")
        assert overview["all_active_domains_signed"] is False
        assert all(not card["active"] for card in overview["domains"])

        rec = reconcile(conn, mid)
        assert rec.active_domains == []
        assert {"code": "NO_ACTIVE_DOMAINS"} in rec.blockers
        assert rec.summary()["can_release"] is False
    finally:
        close_workspace_db(mid)


def test_accounting_only_end_to_end_signed_release(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "TEMP_WORKSPACE_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(settings, "EXPORT_DIR", str(tmp_path / "exports"))
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(settings, "REPORT_SIGNING_KEY", key.private_bytes_raw().hex())
    fernet_key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "EXPORT_ENCRYPTION_KEY", fernet_key)
    monkeypatch.setattr(settings, "AI_MODE", "fuzzy")

    gl_csv = (
        b"GL_LINE_ID,JOURNAL_ENTRY_ID,ENTRY_DATE,ACCOUNT_CODE,ACCOUNT_NAME,MEMO,DEBIT_AMOUNT,CREDIT_AMOUNT\n"
        b"L1,JE-100,2026-01-15,1010,Cash,Customer receipt,250.00,0.00\n"
        b"L2,JE-100,2026-01-15,4020,Service Revenue,Customer receipt,0.00,250.00\n"
    )

    with TestClient(app) as client:
        _login(client, "controller")
        up = client.post(
            "/api/upload/files",
            files=[("files", ("gl_export.csv", gl_csv, "text/csv"))],
        )
        assert up.status_code == 200, up.text
        mid = up.json()["migration_id"]
        try:
            conf = client.post(f"/api/domains/{mid}/confirm")
            assert conf.status_code == 200, conf.text
            assert conf.json()["active_domains"] == ["accounting"]

            prof = client.get(f"/api/profile/{mid}")
            assert prof.status_code == 200
            assert [t["table_name"] for t in prof.json()["tables"]] == ["raw_gl_journals"]

            mapped = client.post(f"/api/mapping/{mid}/run")
            assert mapped.status_code == 200, mapped.text
            assert {p["legacy_table"] for p in mapped.json()["proposals"]} == {"raw_gl_journals"}
            for q in mapped.json()["quarantined"]:
                if q["legacy_column"] == "JOURNAL_ENTRY_ID":
                    r = client.patch(
                        f"/api/mapping/{mid}/quarantine/{q['quarantine_id']}",
                        json={
                            "action": "MAPPED_MANUALLY",
                            "target_table": "gl_journal_lines",
                            "target_column": "journal_entry_id",
                        },
                    )
                    assert r.status_code == 200, r.text
            _confirm_all_proposals(client, mid)

            val = client.post(f"/api/validation/{mid}/run")
            assert val.status_code == 200, val.text
            findings = val.json()["findings"]
            non_xd = [f for f in findings if f["domain"] != "cross_domain"]
            assert all(f["domain"] == "accounting" for f in non_xd)
            xd_skipped = [f for f in findings if f["rule_id"] == "XD_SKIPPED"]
            assert len(xd_skipped) == 4
            assert all(f["severity"] == "INFO" for f in xd_skipped)

            dedup = client.post(f"/api/dedup/{mid}/run")
            assert dedup.status_code == 200, dedup.text
            assert dedup.json()["total_source_records"] == 0
            assert dedup.json()["total_unified_customers"] == 0

            routed = client.post(f"/api/routing/{mid}/run")
            assert routed.status_code == 200, routed.text
            assert routed.json()["unexplained_dollars"] == "0.00"

            overview = client.get(f"/api/domains/{mid}").json()
            assert [d["name"] for d in overview["domains"] if d["active"]] == ["accounting"]
            assert overview["cross_domain"]["skipped_count"] == 4
            assert overview["cross_domain"]["findings_count"] == 0

            sign_acct = client.post(
                f"/api/domains/{mid}/accounting/signoff",
                json={"attested": True},
            )
            assert sign_acct.status_code == 200, sign_acct.text
            assert client.post(
                f"/api/domains/{mid}/core/signoff",
                json={"attested": True},
            ).status_code == 409

            preview = client.get(f"/api/report/{mid}/preview").json()
            rec = preview["control_totals"]
            assert [ct["field"] for ct in rec["control_totals"]] == ["gl_debits", "gl_credits"]
            assert rec["can_release"] is True

            final = client.post(
                f"/api/export/{mid}/signoff",
                json={"controller_name": "Jane Doe", "attested": True},
            )
            assert final.status_code == 200, final.text

            bundle_res = client.get(f"/api/export/{mid}/download")
            assert bundle_res.status_code == 200
            assert verify_bundle(BytesIO(bundle_res.content), key.public_key().public_bytes_raw().hex())

            with ZipFile(BytesIO(bundle_res.content)) as zf:
                names = set(zf.namelist())
                assert names == {
                    "star_package/gl_journals.csv",
                    "star_package/gl_journal_lines.csv",
                    REPORT_JSON,
                    REPORT_PDF,
                }
                import json

                report = json.loads(zf.read(REPORT_JSON))
                assert set(report["domains"]) == {"accounting"}
        finally:
            close_workspace_db(mid)


def test_core_and_service_partial_migration_scopes_pipeline(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODE", "fuzzy")
    cust_csv = (
        b"SLS_CUST_ID,FIRST_NAME,LAST_NAME,EMAIL,PHONE,ADDRESS\n"
        b"S-1,Ada,Lovelace,ada@example.com,555-123-4567,10 Analytical Way\n"
    )
    veh_csv = (
        b"VIN,MODEL_YEAR,MAKE,MODEL,CURRENT_ODOMETER\n"
        b"1HGCM82633A004352,2020,Honda,Accord,15000\n"
    )
    ro_csv = (
        b"RO_ID,LEGACY_CUSTOMER_ID,VIN,STATUS,RO_OPEN_DATE,ODOMETER_READING,RO_TOTAL,BALANCE_DUE\n"
        b"RO-1,S-1,1HGCM82633A004352,CLOSED,2026-01-05,15000,150.00,0.00\n"
    )
    lines_csv = (
        b"RO_LINE_ID,RO_ID,LINE_NUMBER,OP_CODE,DESCRIPTION,LABOR_AMOUNT,PARTS_AMOUNT,LINE_TOTAL\n"
        b"ROL-1,RO-1,1,OIL,Oil change,100.00,50.00,150.00\n"
    )

    with TestClient(app) as client:
        _login(client, "controller")
        up = client.post(
            "/api/upload/files",
            files=[
                ("files", ("cust_sales.csv", cust_csv, "text/csv")),
                ("files", ("vehicles.csv", veh_csv, "text/csv")),
                ("files", ("ros.csv", ro_csv, "text/csv")),
                ("files", ("ro_lines.csv", lines_csv, "text/csv")),
            ],
        )
        assert up.status_code == 200, up.text
        mid = up.json()["migration_id"]
        try:
            conf = client.post(f"/api/domains/{mid}/confirm")
            assert conf.status_code == 200, conf.text
            assert conf.json()["active_domains"] == ["core", "service"]

            mapped = client.post(f"/api/mapping/{mid}/run")
            assert mapped.status_code == 200, mapped.text
            assert {p["legacy_table"] for p in mapped.json()["proposals"]} == {
                "raw_customers_sales",
                "raw_vehicles",
                "raw_repair_orders",
                "raw_ro_lines",
            }
            _confirm_all_proposals(client, mid)

            val = client.post(f"/api/validation/{mid}/run")
            assert val.status_code == 200, val.text
            findings = val.json()["findings"]
            domains_with_real_findings = {f["domain"] for f in findings if f["domain"] != "cross_domain"}
            assert domains_with_real_findings <= {"core", "service"}
            assert len([f for f in findings if f["rule_id"] == "XD_SKIPPED"]) == 4

            assert client.post(f"/api/dedup/{mid}/run").status_code == 200
            assert client.post(f"/api/routing/{mid}/run").status_code == 200

            preview = client.get(f"/api/report/{mid}/preview").json()
            rec = preview["control_totals"]
            metrics = {ct["field"] for ct in rec["control_totals"]}
            assert "gl_debits" not in metrics
            assert "gl_credits" not in metrics
            assert "inventory_cost" not in metrics
            assert "floor_plan_total" not in metrics
            assert "ro_total" in metrics
            assert set(rec["unsigned_domains"]) == {"core", "service"}
        finally:
            close_workspace_db(mid)


def test_inventory_only_migration_warns_core_dependency_and_scopes_totals(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODE", "fuzzy")
    inv_csv = (
        b"STK_NO,VIN_17,NEW_USED,STATUS,ACQUIRED_DATE,MILEAGE,VEHICLE_COST,ASKING_PRICE,FLOOR_PLAN_LENDER,FLOOR_PLAN_BALANCE\n"
        b"STK-1,1HGCM82633A004352,USED,AVAILABLE,2026-01-10,12000,20000.00,23500.00,Ally,15000.00\n"
    )

    with TestClient(app) as client:
        _login(client, "controller")
        up = client.post(
            "/api/upload/files",
            files=[("files", ("inv.csv", inv_csv, "text/csv"))],
        )
        assert up.status_code == 200, up.text
        mid = up.json()["migration_id"]
        try:
            conf = client.post(f"/api/domains/{mid}/confirm")
            assert conf.status_code == 200, conf.text
            assert conf.json()["active_domains"] == ["inventory"]
            assert any("core" in w for w in conf.json()["warnings"])

            assert client.post(f"/api/mapping/{mid}/run").status_code == 200
            _confirm_all_proposals(client, mid)
            assert client.post(f"/api/validation/{mid}/run").status_code == 200
            dedup = client.post(f"/api/dedup/{mid}/run")
            assert dedup.status_code == 200, dedup.text
            assert dedup.json()["total_source_records"] == 0
            assert client.post(f"/api/routing/{mid}/run").status_code == 200

            preview = client.get(f"/api/report/{mid}/preview").json()
            rec = preview["control_totals"]
            assert [ct["field"] for ct in rec["control_totals"]] == ["inventory_cost", "floor_plan_total"]
            assert rec["unexplained_dollars"] == "0.00"
        finally:
            close_workspace_db(mid)


def test_ai_mapper_skips_unassigned_and_inactive_tables(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODE", "fuzzy")
    mid = f"scope_map_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    try:
        ingest_dataframe_to_raw_table(
            conn,
            pd.DataFrame([{"STK_NO": "STK-1", "VIN": "1HGCM82633A004352"}]),
            "raw_inventory",
        )
        ingest_dataframe_to_raw_table(
            conn,
            pd.DataFrame([{"JRNL_ID": "JE-1", "DEBIT_AMOUNT": "10.00", "CREDIT_AMOUNT": "10.00"}]),
            "raw_gl_journals",
        )
        ingest_dataframe_to_raw_table(
            conn,
            pd.DataFrame([{"COL_1": "x", "COL_2": "y"}]),
            "raw_unassigned_1",
        )
        conn.execute(
            "UPDATE migrations SET domains_confirmed = TRUE, active_domains = '[\"inventory\"]' WHERE migration_id = ?",
            [mid],
        )

        result = asyncio.run(run_ai_mapping_all_tables(conn, mid))
        mapped_tables = {p["legacy_table"] for p in result["proposals"]} | {
            q["legacy_table"] for q in result["quarantined"]
        }
        assert mapped_tables == {"raw_inventory"}
    finally:
        close_workspace_db(mid)
