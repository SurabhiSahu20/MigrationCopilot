import json

from fastapi.testclient import TestClient
import pytest

from conftest import confirm_api_mappings

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, find_workspace_db
from app.main import app


@pytest.fixture
def synthetic_migration(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    with TestClient(app) as client:
        request = {"role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD}
        signed_in = client.post("/api/auth/login", json=request)
        assert signed_in.status_code == 200
        client.headers["X-CSRF-Token"] = signed_in.headers["X-CSRF-Token"]
        migration_id = client.post("/api/upload/synthetic").json()["migration_id"]
        assert client.post(f"/api/domains/{migration_id}/confirm").status_code == 200
        try:
            yield client, migration_id
        finally:
            close_workspace_db(migration_id)


def run_benchmark_pipeline(client, migration_id):
    for stage in ("mapping", "validation", "dedup"):
        response = client.post(f"/api/{stage}/{migration_id}/run")
        assert response.status_code == 200, response.text
        if stage == "mapping":
            confirm_api_mappings(client, migration_id)


def test_synthetic_benchmark_matches_ground_truth(synthetic_migration):
    client, mid = synthetic_migration
    endpoint = f"/api/evaluate/{mid}"
    assert client.get(endpoint).status_code == 409
    assert client.post(f"/api/validation/{mid}/run").status_code == 409
    result = client.post(f"/api/mapping/{mid}/run")
    assert result.status_code == 200, result.text
    proposals = result.json()["proposals"]
    assert any(p["status"] == "confirmed" for p in proposals)
    assert all(p["status"] == "needs_review" for p in proposals if p["requires_explicit_confirmation"])
    assert client.get(f"/api/validation/{mid}/findings").status_code == 409
    run_benchmark_pipeline(client, mid)
    result = client.get(endpoint).json()
    assert result["dataset"] == {"seed": 42, "total_records": 968}
    assert result["mapping_mode"] == "cached"
    assert all(result["meets_targets"].values())
    assert result["mapping"]["correct_fields"] == result["mapping"]["expected_fields"] == 66
    assert result["fault_detection"]["true_positives"] == 57
    assert result["fault_detection"]["check_digit_x_controls"] == {"total": 5, "passed": 5}
    assert result["fault_detection"]["xd_hard_negative_controls"] == {"total": 2, "passed": 2}
    assert {"core", "inventory", "service", "accounting", "cross_domain"} <= set(result["fault_detection"]["by_domain"])
    assert all(m["recall"] == 1.0 and m["precision"] == 1.0 for m in result["fault_detection"]["by_domain"].values())
    assert result["deduplication"]["true_positives"] == 45
    assert result["deduplication"]["same_surname_phone_controls"] == {"total": 1, "passed": 1}
    assert result["fault_detection"]["false_negatives"] == result["deduplication"]["false_positives"] == 0
    assert client.get(f"/api/mapping/{mid}").json()["ai_fallback_mode"] is True

    overwritten = client.post(
        "/api/upload/files", data={"migration_id": mid},
        files={"files": ("legacy_vehicles.csv", b"VH_ID_17,MOD_YR\nTEST,2020\n", "text/csv")},
    )
    assert overwritten.status_code == 409
    assert client.get(endpoint).status_code == 200
    client.cookies.clear()
    assert client.get(endpoint).status_code == 401


def test_evaluation_detects_wrong_output_without_crediting_manual_remaps(synthetic_migration):
    client, mid = synthetic_migration
    run_benchmark_pipeline(client, mid)
    conn = find_workspace_db(mid)
    endpoint = f"/api/evaluate/{mid}"

    # Edits to the working mapping do not rewrite the original proposal benchmark.
    conn.execute("UPDATE mapping_proposals SET target_column = 'last_name' WHERE legacy_column = 'CST_FNAME'")
    assert client.get(endpoint).json()["mapping_accuracy"] == 1.0

    recorded = json.loads(conn.execute("SELECT mapping_benchmark FROM migrations").fetchone()[0])
    for proposal in recorded["proposals"]:
        if proposal["legacy_column"] == "POST_DT":
            proposal["target_table"] = "gl_journal_lines"
        if proposal["legacy_column"] == "FULL_NM":
            proposal["transform_hint"] = "none"
    conn.execute("UPDATE migrations SET mapping_benchmark = ?", [json.dumps(recorded)])

    fixture = json.loads(conn.execute("SELECT synthetic_manifest FROM migrations").fetchone()[0])
    false_positive = fixture["injected_flaws"]["hard_negative_vins_x"][0]["vin"]
    false_negative = fixture["injected_flaws"]["invalid_vins"][0]["vin"]
    conn.execute("""
        UPDATE validation_findings SET record_ref = ? WHERE rule_id = 'RULE_VIN_001' AND record_ref = ?
    """, [false_positive, false_negative])
    conn.execute("""
        UPDATE merge_lineage SET unified_customer_id =
            (SELECT unified_customer_id FROM merge_lineage WHERE legacy_customer_id = 'S-0051')
        WHERE legacy_customer_id = 'V-0051'
    """)

    degraded = client.get(endpoint).json()
    assert degraded["mapping_accuracy"] == pytest.approx(64 / 66)
    assert degraded["precision"] == degraded["recall"] == pytest.approx(56 / 57)
    assert not degraded["meets_targets"]["recall"]
    assert degraded["fault_detection"]["false_positives"] == degraded["fault_detection"]["false_negatives"] == 1
    assert degraded["fault_detection"]["check_digit_x_controls"]["passed"] == 4
    assert degraded["dedup_f1"] == pytest.approx(90 / 91)
    assert degraded["deduplication"]["same_surname_phone_controls"]["passed"] == 0

    conn.execute("DELETE FROM merge_lineage WHERE legacy_customer_id = 'S-0051'")
    conn.execute("DELETE FROM vehicles WHERE vin = ?", [fixture["injected_flaws"]["hard_negative_vins_x"][1]["vin"]])
    missing_controls = client.get(endpoint).json()
    assert missing_controls["fault_detection"]["check_digit_x_controls"]["passed"] == 3
    assert missing_controls["deduplication"]["same_surname_phone_controls"]["passed"] == 0
