from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, find_workspace_db
from app.main import app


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


def test_b4_gates_status_and_confirm_unconfirm_flow(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    ro_csv = (
        b"RO_NUMBER,RO_VIN,RO_OPEN_DATE,LABOR_AMT,PARTS_AMT,TOTAL_AMT\n"
        b"RO-100,1HGCM82633A004352,2026-01-05,100.00,50.00,150.00\n"
    )
    with TestClient(app) as client:
        _login(client, "specialist")
        up = client.post(
            "/api/upload/files",
            files=[("files", ("service_ros.csv", ro_csv, "text/csv"))],
        )
        assert up.status_code == 200, up.text
        mid = up.json()["migration_id"]
        try:
            st_before = client.get(f"/api/migrations/{mid}/status")
            assert st_before.status_code == 200
            assert st_before.json()["domains_confirmed"] is False
            assert st_before.json()["active_domains"] == []

            cls_resp = client.get(f"/api/domains/{mid}/classification")
            assert cls_resp.status_code == 200
            cls_data = cls_resp.json()
            assert cls_data["domains_confirmed"] is False
            assert cls_data["can_confirm"] is True
            assert cls_data["unassigned_count"] == 0
            assert len(cls_data["available_targets"]) >= 7

            # service depends on core, which has no uploaded files -> only service is active and a dependency warning is shown.
            plan = cls_data["rule_plan"]
            assert plan["active_domains"] == ["service"]
            by_dom = {d["domain"]: d for d in plan["domains"]}
            assert by_dom["service"]["active"] is True
            assert by_dom["service"]["reason"] == "source_assigned"
            assert by_dom["core"]["active"] is False
            assert by_dom["core"]["reason"] == "not_present"
            assert by_dom["accounting"]["active"] is False
            assert by_dom["accounting"]["rule_ids"] == []
            assert len(by_dom["accounting"]["skipped_rule_ids"]) > 0
            assert all(not xd["will_run"] for xd in plan["cross_domain_rules"])
            assert any("core" in w and "service" in w for w in plan["warnings"])

            # Viewer cannot mutate or confirm/unconfirm domains.
            _login(client, "viewer")
            cid = cls_data["files"][0]["classification_id"]
            assert (
                client.patch(
                    f"/api/domains/{mid}/classification/{cid}",
                    json={"raw_table": "raw_repair_orders"},
                ).status_code
                == 403
            )
            assert client.post(f"/api/domains/{mid}/confirm").status_code == 403
            assert client.post(f"/api/domains/{mid}/unconfirm").status_code == 403

            # All downstream endpoints return 409 "Confirm domains first." before confirm.
            _login(client, "specialist")
            gated = [
                ("GET", f"/api/profile/{mid}"),
                ("POST", f"/api/mapping/{mid}/run"),
                ("GET", f"/api/mapping/{mid}"),
                ("POST", f"/api/validation/{mid}/run"),
                ("GET", f"/api/validation/{mid}/findings"),
                ("POST", f"/api/dedup/{mid}/run"),
                ("GET", f"/api/dedup/{mid}/clusters"),
                ("GET", f"/api/dedup/{mid}/lineage"),
                ("POST", f"/api/routing/{mid}/run"),
            ]
            for method, url in gated:
                res = client.request(method, url)
                assert res.status_code == 409, f"{method} {url} -> {res.status_code} {res.text}"
                assert res.json()["detail"] == "Confirm domains first."

            # Confirm domains and verify status, ledger row, and unblocking.
            conf = client.post(f"/api/domains/{mid}/confirm")
            assert conf.status_code == 200, conf.text
            conf_data = conf.json()
            assert conf_data["domains_confirmed"] is True
            assert conf_data["active_domains"] == ["service"]
            assert conf_data["domains_confirmed_by"]
            assert conf_data["domains_confirmed_at"]
            assert any("core" in w for w in conf_data["warnings"])

            conn = find_workspace_db(mid)
            ledger_row = conn.execute(
                """
                SELECT entity_table, record_ref, tier, action, superseded
                FROM reconciliation_ledger
                WHERE migration_id = ? AND action = 'DOMAINS_CONFIRMED'
                """,
                [mid],
            ).fetchone()
            assert ledger_row == ("domains", "service", 0, "DOMAINS_CONFIRMED", False)

            st_after = client.get(f"/api/migrations/{mid}/status")
            assert st_after.status_code == 200
            assert st_after.json()["domains_confirmed"] is True
            assert st_after.json()["active_domains"] == ["service"]
            assert client.get(f"/api/profile/{mid}").status_code == 200

            # Unconfirm re-gates downstream routes while preserving staged files.
            unconf = client.post(f"/api/domains/{mid}/unconfirm")
            assert unconf.status_code == 200
            assert unconf.json()["domains_confirmed"] is False
            assert unconf.json()["active_domains"] == []
            assert len(unconf.json()["files"]) == 1
            assert client.get(f"/api/profile/{mid}").status_code == 409
            st_unconf = client.get(f"/api/migrations/{mid}/status").json()
            assert st_unconf["domains_confirmed"] is False
            assert st_unconf["active_domains"] == []
        finally:
            close_workspace_db(mid)


def test_classification_reassign_exclude_gl_warning_and_blockers():
    ambiguous_cust = b"CUSTNO,FNAME,LNAME,EMAIL\n1,Ada,Lovelace,ada@example.com\n"
    gl_no_credit = b"JRN_ID,POST_DATE,ACCT_NO,DEBIT_AMT\nJE-1,2026-01-10,4020,250.00\n"
    vehicles_csv = b"VIN,MAKE,MODEL,YEAR\n1HGCM82633A004352,Honda,Accord,2020\n"

    with TestClient(app) as client:
        _login(client, "controller")
        up = client.post(
            "/api/upload/files",
            files=[
                ("files", ("cust.csv", ambiguous_cust, "text/csv")),
                ("files", ("gl.csv", gl_no_credit, "text/csv")),
                ("files", ("veh.csv", vehicles_csv, "text/csv")),
            ],
        )
        assert up.status_code == 200, up.text
        mid = up.json()["migration_id"]
        conn = find_workspace_db(mid)
        try:
            state = client.get(f"/api/domains/{mid}/classification").json()
            assert state["can_confirm"] is False
            # cust.csv is ambiguous; gl.csv missing CREDIT -> weak (<0.60) -> AMBIGUOUS; veh.csv -> DETECTED.
            assert state["unassigned_count"] == 2
            assert client.post(f"/api/domains/{mid}/confirm").status_code == 409

            by_name = {f["file_name"]: f for f in state["files"]}
            cust_cls = by_name["cust.csv"]
            gl_cls = by_name["gl.csv"]
            veh_cls = by_name["veh.csv"]

            # Unknown target returns 422; occupied target returns 409.
            assert (
                client.patch(
                    f"/api/domains/{mid}/classification/{cust_cls['classification_id']}",
                    json={"raw_table": "raw_does_not_exist"},
                ).status_code
                == 422
            )
            assert (
                client.patch(
                    f"/api/domains/{mid}/classification/{cust_cls['classification_id']}",
                    json={"raw_table": "raw_vehicles"},
                ).status_code
                == 409
            )

            # Assign ambiguous cust.csv -> raw_customers_sales (renames DuckDB table).
            assigned_cust = client.patch(
                f"/api/domains/{mid}/classification/{cust_cls['classification_id']}",
                json={"raw_table": "raw_customers_sales"},
            )
            assert assigned_cust.status_code == 200, assigned_cust.text
            cust_updated = {f["file_name"]: f for f in assigned_cust.json()["files"]}["cust.csv"]
            assert cust_updated["assigned_raw_table"] == "raw_customers_sales"
            assert cust_updated["staging_table"] == "raw_customers_sales"
            assert cust_updated["method"] == "human_override"
            assert cust_updated["collision"] is False
            tables_now = {
                r[0]
                for r in conn.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'raw_%'"
                ).fetchall()
            }
            assert "raw_customers_sales" in tables_now
            assert cust_cls["staging_table"] not in tables_now

            # Assign GL missing credit -> keeps missing_required and surfaces RULE_GL_004 warning on confirm.
            assigned_gl = client.patch(
                f"/api/domains/{mid}/classification/{gl_cls['classification_id']}",
                json={"raw_table": "raw_gl_journals"},
            )
            assert assigned_gl.status_code == 200, assigned_gl.text
            gl_updated = {f["file_name"]: f for f in assigned_gl.json()["files"]}["gl.csv"]
            assert gl_updated["assigned_raw_table"] == "raw_gl_journals"
            assert any("CREDIT" in item for item in gl_updated["missing_required"])

            # Exclude veh.csv with reason -> dropped from DuckDB, moved to excluded_files, logged in ledger.
            excluded = client.patch(
                f"/api/domains/{mid}/classification/{veh_cls['classification_id']}",
                json={"raw_table": "exclude", "reason": "Duplicate legacy extract"},
            )
            assert excluded.status_code == 200, excluded.text
            ex_state = excluded.json()
            assert [f["file_name"] for f in ex_state["excluded_files"]] == ["veh.csv"]
            assert ex_state["excluded_files"][0]["exclude_reason"] == "Duplicate legacy extract"
            assert "veh.csv" not in {f["file_name"] for f in ex_state["files"]}
            tables_after_ex = {
                r[0]
                for r in conn.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'raw_%'"
                ).fetchall()
            }
            assert "raw_vehicles" not in tables_after_ex
            ex_ledger = conn.execute(
                """
                SELECT entity_table, record_ref, action, superseded
                FROM reconciliation_ledger
                WHERE migration_id = ? AND action = 'EXCLUDED_SOURCE_FILE'
                """,
                [mid],
            ).fetchone()
            assert ex_ledger == ("raw_vehicles", "veh.csv: Duplicate legacy extract", "EXCLUDED_SOURCE_FILE", False)

            # Confirm succeeds and emits RULE_GL_004 warning for missing credit column.
            confirmed = client.post(f"/api/domains/{mid}/confirm")
            assert confirmed.status_code == 200, confirmed.text
            assert any("RULE_GL_004" in w for w in confirmed.json()["warnings"])

            # Excluding all remaining files causes confirm -> 409 (no active files).
            for f in ex_state["files"]:
                assert (
                    client.patch(
                        f"/api/domains/{mid}/classification/{f['classification_id']}",
                        json={"raw_table": "exclude"},
                    ).status_code
                    == 200
                )
            empty_conf = client.post(f"/api/domains/{mid}/confirm")
            assert empty_conf.status_code == 409
        finally:
            close_workspace_db(mid)


def test_reassign_and_upload_invalidate_confirmation_and_supersede_signoffs(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    ro_csv = (
        b"RO_NUMBER,RO_VIN,RO_OPEN_DATE,LABOR_AMT,PARTS_AMT,TOTAL_AMT\n"
        b"RO-100,1HGCM82633A004352,2026-01-05,100.00,50.00,150.00\n"
    )
    veh_csv = b"VIN,MAKE,MODEL,YEAR\n1HGCM82633A004352,Honda,Accord,2020\n"

    with TestClient(app) as client:
        _login(client, "controller")
        up = client.post(
            "/api/upload/files",
            files=[("files", ("service_ros.csv", ro_csv, "text/csv"))],
        )
        assert up.status_code == 200, up.text
        mid = up.json()["migration_id"]
        conn = find_workspace_db(mid)
        try:
            assert client.post(f"/api/domains/{mid}/confirm").status_code == 200
            assert client.post(f"/api/mapping/{mid}/run").status_code == 200
            # Simulate a completed step >= 3 plus an active domain sign-off.
            conn.execute(
                """
                INSERT INTO domain_signoffs (
                    migration_id, domain, signed_by_user, signed_by_role,
                    domain_manifest_sha256, superseded
                ) VALUES (?, 'core', 'controller', 'controller', 'abc123', FALSE)
                """,
                [mid],
            )
            cls_id = client.get(f"/api/domains/{mid}/classification").json()["files"][0]["classification_id"]

            # Reassign/exclude after step 3 invalidates confirmation, sets stale_from_step, and supersedes signoffs.
            ex = client.patch(
                f"/api/domains/{mid}/classification/{cls_id}",
                json={"raw_table": "exclude", "reason": "Replace extract"},
            )
            assert ex.status_code == 200
            assert ex.json()["domains_confirmed"] is False
            row = conn.execute(
                "SELECT domains_confirmed, current_step, stale_from_step FROM migrations WHERE migration_id = ?",
                [mid],
            ).fetchone()
            assert bool(row[0]) is False
            assert row[1] <= 2
            assert row[2] == 3
            sup = conn.execute(
                "SELECT superseded FROM domain_signoffs WHERE migration_id = ? AND domain = 'core'",
                [mid],
            ).fetchone()
            assert sup == (True,)

            # New upload also resets confirmation + supersedes signoffs.
            up2 = client.post(
                "/api/upload/files",
                data={"migration_id": mid},
                files=[("files", ("veh.csv", veh_csv, "text/csv"))],
            )
            assert up2.status_code == 200, up2.text
            assert client.post(f"/api/domains/{mid}/confirm").status_code == 200
            conn.execute(
                """
                INSERT INTO domain_signoffs (
                    migration_id, domain, signed_by_user, signed_by_role,
                    domain_manifest_sha256, superseded
                ) VALUES (?, 'core', 'controller', 'controller', 'def456', FALSE)
                """,
                [mid],
            )
            up3 = client.post(
                "/api/upload/files",
                data={"migration_id": mid},
                files=[("files", ("service_ros.csv", ro_csv, "text/csv"))],
            )
            assert up3.status_code == 200
            st = client.get(f"/api/migrations/{mid}/status").json()
            assert st["domains_confirmed"] is False
            assert st["active_domains"] == []
            assert (
                conn.execute(
                    "SELECT COUNT(*) FROM domain_signoffs WHERE migration_id = ? AND NOT superseded",
                    [mid],
                ).fetchone()[0]
                == 0
            )
        finally:
            close_workspace_db(mid)
