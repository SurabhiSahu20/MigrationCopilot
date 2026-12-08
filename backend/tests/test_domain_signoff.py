import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, find_workspace_db
from app.domains import ordered_packs
from app.main import app
from app.services.ingestion import ingest_dataframe_to_raw_table
from app.services.report_generator import REPORT_JSON, verify_bundle

SIGNOFF = {"controller_name": "Sarah Jenkins", "attested": True}
NOTE = "Verified domain reconciliation records."
TESTS_DIR = Path(__file__).resolve().parent
VERIFY_SCRIPT = TESTS_DIR.parent / "scripts" / "verify_report.py"


def login(client, role):
    passwords = {
        "controller": settings.DEMO_CONTROLLER_PASSWORD,
        "specialist": settings.DEMO_SPECIALIST_PASSWORD,
        "admin": settings.DEMO_ADMIN_PASSWORD,
        "viewer": settings.DEMO_VIEWER_PASSWORD,
    }
    response = client.post("/api/auth/login", json={"role": role, "password": passwords[role]})
    assert response.status_code == 200, response.text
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
        try:
            yield client, migration_id, find_workspace_db(migration_id)
        finally:
            close_workspace_db(migration_id)


def run_pipeline(client, migration_id, *, confirm_all_proposals=False):
    confirm_domains_res = client.post(f"/api/domains/{migration_id}/confirm")
    assert confirm_domains_res.status_code == 200, confirm_domains_res.text
    for step in ("mapping", "validation", "dedup", "routing"):
        response = client.post(f"/api/{step}/{migration_id}/run")
        assert response.status_code == 200, response.text
        if step == "mapping":
            assert client.post(f"/api/mapping/{migration_id}/confirm-all").status_code == 200
            if confirm_all_proposals:
                proposals = client.get(f"/api/mapping/{migration_id}").json()["proposals"]
                for proposal in proposals:
                    if proposal["status"] != "confirmed":
                        patch = client.patch(
                            f'/api/mapping/{migration_id}/proposal/{proposal["proposal_id"]}',
                            json={"status": "confirmed"},
                        )
                        assert patch.status_code == 200, patch.text


def decide_tier3(client, migration_id, conn, *, domain=None):
    url = f"/api/review/{migration_id}/queue?tier=3"
    if domain:
        url += f"&domain={domain}"
    queue = client.get(url).json()
    for item in queue["items"]:
        if item["rule_id"] == "UNPARSEABLE_AMOUNT":
            continue
        decision = {"decision": "REJECTED", "note": NOTE}
        if item["rule_id"] == "RULE_GL_004":
            debit, credit = conn.execute(
                "SELECT SUM(debit_amount), SUM(credit_amount) FROM gl_journal_lines WHERE journal_entry_id = ?",
                [item["record_ref"]],
            ).fetchone()
            decision.update(
                decision="APPROVED",
                action_type="CONTROLLER_CORRECTING_ENTRY",
                account_code="4020",
                resolved_amount=str(abs(debit - credit)),
            )
        response = client.post(f'/api/review/{item["review_id"]}/decide', json=decision)
        assert response.status_code == 200, response.text


def test_domains_overview_after_upload_and_after_pipeline(migration):
    client, mid, _ = migration

    initial = client.get(f"/api/domains/{mid}")
    assert initial.status_code == 200, initial.text
    payload = initial.json()
    by_name = {d["name"]: d for d in payload["domains"]}
    assert {"core", "service", "accounting", "inventory"} <= set(by_name)
    assert all(by_name[k]["active"] for k in ("core", "service", "accounting", "inventory"))
    assert by_name["core"]["rows_loaded"] > 0
    assert by_name["inventory"]["rows_loaded"] == 140
    assert not payload["all_active_domains_signed"]
    assert payload["cross_domain"]["findings_count"] == 0

    run_pipeline(client, mid)
    after = client.get(f"/api/domains/{mid}").json()
    after_by_name = {d["name"]: d for d in after["domains"]}
    assert after_by_name["accounting"]["pending_tier3"] > 0
    assert len(after_by_name["accounting"]["control_totals"]) == 2
    assert len(after_by_name["inventory"]["control_totals"]) == 2
    assert after["cross_domain"]["skipped_count"] == 0
    assert after["cross_domain"]["findings_count"] == 7

    # Dropping raw_inventory on a separate workspace verifies inactive domain + XD_SKIPPED reporting.
    with TestClient(app) as client2:
        login(client2, "controller")
        mid2 = client2.post("/api/upload/synthetic").json()["migration_id"]
        conn2 = find_workspace_db(mid2)
        try:
            conn2.execute("DROP TABLE raw_inventory")
            overview2 = client2.get(f"/api/domains/{mid2}").json()
            assert not next(d for d in overview2["domains"] if d["name"] == "inventory")["active"]
            run_pipeline(client2, mid2)
            after2 = client2.get(f"/api/domains/{mid2}").json()
            assert after2["cross_domain"]["skipped_count"] == 4
        finally:
            close_workspace_db(mid2)


def test_all_registered_money_packs_require_controller_or_admin_signoff():
    for pack in ordered_packs():
        has_money = any(f.is_money for target in pack.targets for f in target.fields)
        if has_money:
            assert "specialist" not in pack.signoff_roles, (
                f"Pack '{pack.name}' carries protected money fields and must not list 'specialist' in signoff_roles."
            )
            assert set(pack.signoff_roles) <= {"controller", "admin"}


def test_domain_signoff_rejects_unauthorized_roles_and_allows_configured_roles(migration):
    client, mid, conn = migration
    run_pipeline(client, mid)
    decide_tier3(client, mid, conn)

    assert client.post(f"/api/domains/{mid}/unknown/signoff", json={"attested": True}).status_code == 404

    login(client, "viewer")
    for dom in ("core", "service", "accounting", "inventory"):
        assert client.post(f"/api/domains/{mid}/{dom}/signoff", json={"attested": True}).status_code == 403

    login(client, "specialist")
    for dom in ("core", "service", "accounting", "inventory"):
        resp = client.post(f"/api/domains/{mid}/{dom}/signoff", json={"attested": True})
        assert resp.status_code == 403
        assert "protected money fields" in resp.json()["detail"].lower()

    login(client, "controller")
    for dom in ("core", "service", "inventory", "accounting"):
        resp = client.post(f"/api/domains/{mid}/{dom}/signoff", json={"attested": True})
        assert resp.status_code == 200, resp.text

    with TestClient(app) as client2:
        login(client2, "controller")
        mid2 = client2.post("/api/upload/synthetic").json()["migration_id"]
        conn2 = find_workspace_db(mid2)
        try:
            conn2.execute("DROP TABLE raw_inventory")
            run_pipeline(client2, mid2)
            decide_tier3(client2, mid2, conn2)
            assert client2.post(f"/api/domains/{mid2}/inventory/signoff", json={"attested": True}).status_code == 409
        finally:
            close_workspace_db(mid2)


def test_domain_signoff_blocked_by_own_tier3_not_other_domains(migration):
    client, mid, conn = migration
    run_pipeline(client, mid)

    # Resolve only accounting Tier 3 items; core, service, and inventory stay pending.
    assert client.post(f"/api/domains/{mid}/accounting/signoff", json={"attested": True}).status_code == 409
    decide_tier3(client, mid, conn, domain="accounting")
    assert client.post(f"/api/domains/{mid}/core/signoff", json={"attested": True}).status_code == 409
    assert client.post(f"/api/domains/{mid}/service/signoff", json={"attested": True}).status_code == 409
    assert client.post(f"/api/domains/{mid}/inventory/signoff", json={"attested": True}).status_code == 409
    acct_sign = client.post(f"/api/domains/{mid}/accounting/signoff", json={"attested": True})
    assert acct_sign.status_code == 200, acct_sign.text

    # Separate migration: resolve only service Tier 3 items while core & accounting are still pending.
    with TestClient(app) as client2:
        login(client2, "controller")
        mid2 = client2.post("/api/upload/synthetic").json()["migration_id"]
        conn2 = find_workspace_db(mid2)
        try:
            run_pipeline(client2, mid2)
            decide_tier3(client2, mid2, conn2, domain="service")
            assert client2.post(f"/api/domains/{mid2}/core/signoff", json={"attested": True}).status_code == 409
            assert client2.post(f"/api/domains/{mid2}/accounting/signoff", json={"attested": True}).status_code == 409
            svc_sign = client2.post(f"/api/domains/{mid2}/service/signoff", json={"attested": True})
            assert svc_sign.status_code == 200, svc_sign.text
        finally:
            close_workspace_db(mid2)

    # Separate migration: resolve only inventory Tier 3 items while accounting remains pending.
    with TestClient(app) as client3:
        login(client3, "controller")
        mid3 = client3.post("/api/upload/synthetic").json()["migration_id"]
        conn3 = find_workspace_db(mid3)
        try:
            run_pipeline(client3, mid3)
            assert client3.post(f"/api/domains/{mid3}/inventory/signoff", json={"attested": True}).status_code == 409
            decide_tier3(client3, mid3, conn3, domain="inventory")
            assert client3.post(f"/api/domains/{mid3}/accounting/signoff", json={"attested": True}).status_code == 409
            login(client3, "specialist")
            assert client3.post(f"/api/domains/{mid3}/inventory/signoff", json={"attested": True}).status_code == 403
            login(client3, "controller")
            inv_sign = client3.post(f"/api/domains/{mid3}/inventory/signoff", json={"attested": True})
            assert inv_sign.status_code == 200, inv_sign.text
        finally:
            close_workspace_db(mid3)


def test_final_signoff_requires_all_active_domains_and_zero_cross_domain_tier3_and_verifies_bundle(migration, tmp_path):
    client, mid, conn = migration
    run_pipeline(client, mid)
    decide_tier3(client, mid, conn)

    # Zero unexplained dollars and zero pending Tier 3, yet final sign-off blocked while domains unsigned.
    preview = client.get(f"/api/report/{mid}/preview").json()
    assert not preview["control_totals"]["can_release"]
    assert set(preview["control_totals"]["unsigned_domains"]) == {"core", "service", "accounting", "inventory"}
    assert client.post(f"/api/export/{mid}/signoff", json=SIGNOFF).status_code == 409

    # Signing only core, service & inventory still blocks final sign-off.
    assert client.post(f"/api/domains/{mid}/core/signoff", json={"attested": True}).status_code == 200
    assert client.post(f"/api/domains/{mid}/service/signoff", json={"attested": True}).status_code == 200
    assert client.post(f"/api/domains/{mid}/inventory/signoff", json={"attested": True}).status_code == 200
    assert client.post(f"/api/export/{mid}/signoff", json=SIGNOFF).status_code == 409

    # Sign accounting, then inject a pending cross-domain Tier 3 item -> still blocked.
    assert client.post(f"/api/domains/{mid}/accounting/signoff", json={"attested": True}).status_code == 200
    conn.execute(
        """
        INSERT INTO review_queue (
            review_id, migration_id, tier, item_type, domain, related_domains, entity_table,
            record_ref, rule_id, touches_money, legacy_payload_json, proposed_payload_json
        ) VALUES ('xd-pending', ?, 3, 'FINANCIAL_DISCREPANCY', 'cross_domain', '["inventory","accounting"]',
                  'inventory_units', 'NEW', 'XD_002', TRUE, '{}', '{}')
        """,
        [mid],
    )
    assert client.post(f"/api/export/{mid}/signoff", json=SIGNOFF).status_code == 409
    conn.execute("DELETE FROM review_queue WHERE review_id = 'xd-pending'")

    final = client.post(f"/api/export/{mid}/signoff", json=SIGNOFF)
    assert final.status_code == 200, final.text

    bundle_bytes = client.get(f"/api/export/{mid}/download").content
    public_key = (
        Ed25519PrivateKey.from_private_bytes(bytes.fromhex(settings.REPORT_SIGNING_KEY))
        .public_key()
        .public_bytes_raw()
        .hex()
    )
    assert verify_bundle(BytesIO(bundle_bytes), public_key)

    with ZipFile(BytesIO(bundle_bytes)) as archive:
        report = json.loads(archive.read(REPORT_JSON))
        assert {"core", "service", "accounting", "inventory"} <= set(report["domains"])
        for dom in ("core", "service", "accounting", "inventory"):
            sec = report["domains"][dom]
            assert {"control_totals", "record_counts", "findings_summary", "decisions", "signoff"} <= set(sec)
            assert sec["signoff"]["domain"] == dom
        assert {"findings", "decisions"} <= set(report["cross_domain"])

        # Tampering inside domains or cross_domain invalidates bundle verification.
        for mutator_name in ("domains", "cross_domain"):
            tampered = BytesIO()
            with ZipFile(tampered, "w") as out_zip:
                for member in archive.namelist():
                    data = archive.read(member)
                    if member == REPORT_JSON:
                        parsed = json.loads(data)
                        if mutator_name == "domains":
                            parsed["domains"]["core"]["unexplained_dollars"] = "99.00"
                        else:
                            parsed["cross_domain"]["findings"].append({"rule_id": "TAMPERED"})
                        data = json.dumps(parsed).encode("utf-8")
                    out_zip.writestr(member, data)
            assert not verify_bundle(tampered, public_key)

    # CLI verify_report.py exits 0 on valid archive and 1 on tampered archive.
    valid_zip = tmp_path / "valid.zip"
    tampered_zip = tmp_path / "tampered.zip"
    valid_zip.write_bytes(bundle_bytes)
    with ZipFile(BytesIO(bundle_bytes)) as src, ZipFile(tampered_zip, "w") as dst:
        for member in src.namelist():
            data = src.read(member)
            if member == REPORT_JSON:
                parsed = json.loads(data)
                parsed["domains"]["accounting"]["decisions"].append({"tampered": True})
                data = json.dumps(parsed).encode("utf-8")
            dst.writestr(member, data)

    env = {**os.environ, "REPORT_VERIFY_KEY": public_key}
    missing_env = tmp_path / "empty.env"
    ok_proc = subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT), str(valid_zip), "--env-file", str(missing_env)],
        capture_output=True,
        text=True,
        env=env,
    )
    assert ok_proc.returncode == 0, ok_proc.stderr
    bad_proc = subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT), str(tampered_zip), "--env-file", str(missing_env)],
        capture_output=True,
        text=True,
        env=env,
    )
    assert bad_proc.returncode == 1


def test_rerunning_validation_supersedes_domain_signoffs(migration):
    client, mid, conn = migration
    run_pipeline(client, mid)
    decide_tier3(client, mid, conn)

    for dom in ("core", "service", "accounting", "inventory"):
        assert client.post(f"/api/domains/{mid}/{dom}/signoff", json={"attested": True}).status_code == 200
    assert client.get(f"/api/domains/{mid}").json()["all_active_domains_signed"] is True

    rerun = client.post(f"/api/validation/{mid}/run")
    assert rerun.status_code == 200, rerun.text

    active_rows = conn.execute(
        "SELECT COUNT(*) FROM domain_signoffs WHERE migration_id = ? AND NOT superseded",
        [mid],
    ).fetchone()[0]
    superseded_rows = conn.execute(
        "SELECT COUNT(*) FROM domain_signoffs WHERE migration_id = ? AND superseded",
        [mid],
    ).fetchone()[0]
    assert active_rows == 0
    assert superseded_rows == 4

    overview = client.get(f"/api/domains/{mid}").json()
    assert not overview["all_active_domains_signed"]
    assert all(not d["signed"] for d in overview["domains"] if d["active"])
    assert client.post(f"/api/export/{mid}/signoff", json=SIGNOFF).status_code == 409
