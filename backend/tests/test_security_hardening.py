from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from fastapi.testclient import TestClient
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from openpyxl import Workbook
import pytest

from app.auth import encode_password
from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db, list_workspaces
from app.main import app
from app.services.ai_provider import ProviderPolicyError, reserve_workspace_call
from app.services.masking import PIILeakageBlockedError, assert_no_pii_in_payload, collect_raw_pii_set
from app.services.report_generator import spreadsheet_safe
from app.services.upload_classification import classify_columns, parse_upload


def signed_in(client, role="specialist"):
    result = client.post("/api/auth/login", json={"role": role, "password": f"test-fixture-only-{role}"})
    assert result.status_code == 200
    client.headers["X-CSRF-Token"] = result.headers["X-CSRF-Token"]
    return result


def test_provisioned_login_secure_cookie_csrf_and_logout(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "EXPORT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "REPORT_SIGNING_KEY", Ed25519PrivateKey.generate().private_bytes_raw().hex())
    monkeypatch.setattr(settings, "FRONTEND_ORIGIN", "https://testserver")
    password = "unique-controller-credential-for-test"
    account_file = tmp_path / "accounts.json"
    account_file.write_text(json.dumps([{
        "user_id": "a1", "username": "worker", "display_name": "Controller",
        "role": "controller", "password_hash": encode_password(password),
    }]))
    account_file.chmod(0o600)
    monkeypatch.setattr(settings, "AUTH_USERS_FILE", str(account_file))
    with TestClient(app, base_url="https://testserver") as client:
        response = client.post("/api/auth/login", json={"username": "worker", "password": password}, headers={
            "Origin": "https://testserver",
        })
        assert response.status_code == 200
        assert response.json()["role"] == "controller" and "token" not in response.json()
        cookie = response.headers["set-cookie"].lower()
        assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
        headers = {"X-CSRF-Token": response.headers["X-CSRF-Token"]}
        original = response.cookies["session_token"]
        assert client.post("/api/auth/logout").status_code == 403
        assert client.post("/api/auth/logout", headers={**headers, "Origin": "https://example.invalid"}).status_code == 403
        assert client.post("/api/auth/logout", headers=headers).status_code == 200
        assert client.get("/api/auth/me", headers={"Cookie": f"session_token={original}"}).status_code == 401


def test_login_is_rate_limited_and_health_is_minimal(monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_ATTEMPTS_PER_MINUTE", 2)
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "healthy"}
        for expected in (401, 401, 429):
            assert client.post("/api/auth/login", json={"role": "controller", "password": "invalid"}).status_code == expected


def test_reads_never_allocate_a_workspace():
    before = set(list_workspaces())
    with TestClient(app) as client:
        signed_in(client, "viewer")
        for route in ("mapping/{}/", "dedup/{}/clusters", "dedup/{}/lineage"):
            mid = uuid4().hex
            assert client.get(("/api/"+route.format(mid)).rstrip("/")).status_code == 403
        signed_in(client)
        assert client.get("/api/mapping/" + uuid4().hex).status_code == 404
    assert set(list_workspaces()) == before


def test_us_generator_headers_and_atomic_collision(tmp_path):
    root = Path(__file__).resolve().parents[2]
    subprocess.run([sys.executable, str(root / "us_dealer_gen.py"), "--out", str(tmp_path)],
                   check=True, capture_output=True)
    a = tmp_path / "dialect_A"
    b = tmp_path / "dialect_B"
    svc_out = classify_columns(parse_upload((a / "SVCROLN.csv").read_bytes(), "products.csv").columns)
    assert svc_out.verdict == "DETECTED"
    assert svc_out.detected_raw_table == "raw_ro_lines"

    cust_a_out = classify_columns(parse_upload((a / "CUSTMAST.csv").read_bytes(), "whatever.csv").columns)
    assert cust_a_out.verdict == "AMBIGUOUS"
    assert cust_a_out.suggested_raw_table == "raw_customers_sales"
    assert [c.raw_table for c in cust_a_out.candidates] == [
        "raw_customers_sales",
        "raw_customers_service",
        "raw_customers_accounting",
    ]

    cust_b_out = classify_columns(parse_upload((b / "Customers.csv").read_bytes(), "whatever.csv").columns)
    assert cust_b_out.verdict == "AMBIGUOUS"
    assert cust_b_out.suggested_raw_table == "raw_customers_sales"
    assert {c.raw_table for c in cust_b_out.candidates} == {
        "raw_customers_sales",
        "raw_customers_service",
        "raw_customers_accounting",
    }

    assert classify_columns(["PRODUCT_ID", "PRICE"]).verdict == "UNRECOGNIZED"

    before = set(list_workspaces())
    with TestClient(app) as client:
        signed_in(client)
        # Intra-batch collision marks both files ambiguous (staged as raw_unassigned_*) rather than rejecting the batch.
        files = [("files", ("first.csv", (a / "SVCROLN.csv").read_bytes(), "text/csv")),
                 ("files", ("second.csv", (b / "RepairOrderLines.csv").read_bytes(), "text/csv"))]
        collided = client.post("/api/upload/files", files=files)
        assert collided.status_code == 200, collided.text
        try:
            col_cls = collided.json()["classifications"]
            assert all(c["verdict"] == "AMBIGUOUS" and c["collision"] is True for c in col_cls)
            assert {c["staging_table"] for c in col_cls} == {"raw_unassigned_1", "raw_unassigned_2"}
        finally:
            close_workspace_db(collided.json()["migration_id"])

        # Explicit assignment resolves ambiguous CUSTMAST.csv; incremental collision on existing raw_ro_lines still returns 409.
        response = client.post("/api/upload/files", files=files[:1])
        assert response.status_code == 200, response.text
        migration = response.json()["migration_id"]
        try:
            assert response.json()["tables"][0]["table_name"] == "raw_ro_lines"
            assert client.post("/api/upload/files", data={"migration_id": migration}, files=files[1:]).status_code == 409
            cust_explicit = client.post(
                "/api/upload/files",
                data={"migration_id": migration, "assignments": ["raw_customers_sales"]},
                files=[("files", ("CUSTMAST.csv", (a / "CUSTMAST.csv").read_bytes(), "text/csv"))],
            )
            assert cust_explicit.status_code == 200, cust_explicit.text
            cust_cls = [c for c in cust_explicit.json()["classifications"] if c["file_name"] == "CUSTMAST.csv"][0]
            assert cust_cls["verdict"] == "AMBIGUOUS"
            assert cust_cls["method"] == "explicit_assignment"
            assert cust_cls["assigned_raw_table"] == "raw_customers_sales"
        finally:
            close_workspace_db(migration)
    assert set(list_workspaces()) == before


def test_upload_and_workbook_limits(monkeypatch):
    from app.services import upload_classification

    monkeypatch.setattr(upload_classification, "MAX_ROWS", 2)
    monkeypatch.setattr(upload_classification, "MAX_FILE_BYTES", 4 * 1024)
    with TestClient(app) as client:
        signed_in(client)
        assert client.post("/api/upload/files", files={
            "files": ("big.csv", b"x" * (4 * 1024 + 1), "text/csv"),
        }).status_code == 413
        assert client.post("/api/upload/files", files={
            "files": ("rows.csv", b"VIN,MK\na,b\nc,d\ne,f\n", "text/csv"),
        }).status_code == 413
    monkeypatch.setattr(upload_classification, "MAX_FILE_BYTES", 8 * 1024 * 1024)
    workbook = Workbook()
    workbook.active.append(["VIN", "MK"])
    workbook.active["A10"] = "value"
    blob = BytesIO()
    workbook.save(blob)
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as err:
        parse_upload(blob.getvalue(), "sheet.xlsx")
    assert err.value.status_code == 413


def test_excel_formula_escaping_preserves_money_and_short_names():
    assert spreadsheet_safe("first_name", "  @example") == "'  @example"
    assert spreadsheet_safe("phone", "+1555000000") == "'+1555000000"
    assert spreadsheet_safe("line_total", "-0.01") == "-0.01"
    mid = uuid4().hex
    conn = get_workspace_db(mid)
    try:
        conn.execute("CREATE TABLE raw_customers_sales(first_name VARCHAR, last_name VARCHAR)")
        conn.execute("INSERT INTO raw_customers_sales VALUES ('Lee', 'Ng')")
        tokens = collect_raw_pii_set(conn)
        assert {"lee", "ng"} <= tokens
        for name in ("Lee", "Ng"):
            with pytest.raises(PIILeakageBlockedError):
                assert_no_pii_in_payload({"message": f"Record for {name}"}, tokens)
    finally:
        close_workspace_db(mid)


def test_provider_policy_restricts_gemini_and_reserves_calls(monkeypatch):
    monkeypatch.setattr(settings, "AI_MAX_CALLS_PER_MIGRATION", 1)
    mid = uuid4().hex
    conn = get_workspace_db(mid)
    try:
        with pytest.raises(ProviderPolicyError):
            reserve_workspace_call(conn, mid, "gemini", {"mask": "text"}, 100)
        conn.execute("UPDATE migrations SET synthetic_manifest = '{}'")
        reserve_workspace_call(conn, mid, "gemini", {"mask": "text"}, 100)
        with pytest.raises(ProviderPolicyError):
            reserve_workspace_call(conn, mid, "gemini", {"mask": "text"}, 100)
    finally:
        close_workspace_db(mid)


def test_upload_appends_delimited_csv_to_existing_migration(monkeypatch):
    from unittest.mock import AsyncMock
    from app.services.ai_provider import GuardedProvider

    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GEMINI_ALLOW_NON_SYNTHETIC", False)
    with TestClient(app) as client:
        signed_in(client)
        first = client.post("/api/upload/files", data={"assignments": "raw_customers_sales"},
                            files={"files": ("customers.csv", "SLS_CUST_ID;CST_FNAME\r\nS-01;José\r\n".encode("cp1252"), "text/csv")})
        assert first.status_code == 200, first.text
        mid = first.json()["migration_id"]
        try:
            second = client.post("/api/upload/files", data={"migration_id": mid, "assignments": "raw_vehicles"},
                                 files={"files": ("vehicles.csv", b"VIN|MAKE\n1M8GDM9AXKP042788|Test\n", "text/csv")})
            assert second.status_code == 200, second.text
            assert second.json()["migration_id"] == mid
            assert {table["table_name"] for table in second.json()["tables"]} == {"raw_customers_sales", "raw_vehicles"}
            assert client.post(f"/api/domains/{mid}/confirm").status_code == 200
            send = AsyncMock(side_effect=AssertionError("Imported data should stay out of Gemini."))
            monkeypatch.setattr(GuardedProvider, "send", send)
            mapping = client.post(f"/api/mapping/{mid}/run")
            assert mapping.status_code == 200, mapping.text
            assert mapping.json()["mapping_mode"] in {"fallback", "fuzzy"}
            send.assert_not_called()
            assert client.get(f"/api/profile/{mid}").json()["outbound_requests"] == []
        finally:
            close_workspace_db(mid)


def test_opted_in_synthetic_upload_uses_gemini_until_an_unmarked_batch(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.services import gemini_transport

    requests = []

    async def generate(_model, body, _key):
        requests.append(body)
        tool_name = body["toolConfig"]["functionCallingConfig"]["allowedFunctionNames"][0]
        args = {} if tool_name == "get_masked_table_profile" else {
            "legacy_table": "raw_vehicles", "quarantined": [],
            "mappings": [{
                "legacy_table": "raw_vehicles", "legacy_column": "QXZ77",
                "target_table": "vehicles", "target_column": "make",
                "confidence": 0.95, "reasoning": "The synthetic header matches the vehicle make.",
            }],
        }
        block = {
            "type": "tool_use", "name": tool_name, "input": args, "id": f"turn-{len(requests)}",
            "_gemini_part": {"functionCall": {"name": tool_name, "args": args}},
        }
        return [SimpleNamespace(**block)], [block], {"input_tokens": 10, "output_tokens": 3}, "STOP"

    fake = AsyncMock(side_effect=generate)
    monkeypatch.setattr(gemini_transport, "generate", fake)
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-only")
    monkeypatch.setattr(settings, "GEMINI_ALLOW_NON_SYNTHETIC", False)
    with TestClient(app) as client:
        signed_in(client)
        upload = client.post("/api/upload/files", data={"assignments": "raw_vehicles", "synthetic_upload": "true"},
                             files={"files": ("fleet.csv", b"VIN,QXZ77\n1M8GDM9AXKP042788,PrivateCanary\n", "text/csv")})
        assert upload.status_code == 200, upload.text
        mid = upload.json()["migration_id"]
        try:
            assert client.post(f"/api/domains/{mid}/confirm").status_code == 200
            assert client.get(f"/api/migrations/{mid}/status").json()["live_ai_available"]
            mapped = client.post(f"/api/mapping/{mid}/run").json()
            assert mapped["mapping_mode"] == "live"
            assert any(row["legacy_column"] == "QXZ77" and row["reasoning"].startswith("AI suggestion:")
                       for row in mapped["proposals"])
            assert fake.await_count == 2
            assert all("PrivateCanary" not in str(body) and "1M8GDM9AXKP042788" not in str(body) for body in requests)

            more = client.post("/api/upload/files", data={"assignments": "raw_customers_sales", "migration_id": mid},
                               files={"files": ("sales.csv", b"unified_customer_id,customer_deposit\nS-1,0.00\n", "text/csv")})
            assert more.status_code == 200, more.text
            assert client.post(f"/api/domains/{mid}/confirm").status_code == 200
            assert not client.get(f"/api/migrations/{mid}/status").json()["live_ai_available"]
            assert client.post(f"/api/mapping/{mid}/run").json()["mapping_mode"] == "fallback"
            assert fake.await_count == 2
        finally:
            close_workspace_db(mid)


def test_vercel_origin_must_match_the_configured_site(monkeypatch):
    monkeypatch.setattr(settings, "VERCEL_FRONTEND_ORIGIN", "https://migration-demo.vercel.app")
    with TestClient(app) as client:
        payload = {"role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD}
        assert client.post("/api/auth/login", json=payload,
                           headers={"Origin": "https://migration-demo.vercel.app"}).status_code == 200
        assert client.post("/api/auth/login", json=payload,
                           headers={"Origin": "https://other.vercel.app"}).status_code == 403
