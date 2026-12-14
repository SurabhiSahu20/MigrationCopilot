"""Tests for workspace idle TTL eviction, access refresh, quotas, and admin purge."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.duckdb_manager import (
    close_workspace_db,
    find_workspace_db,
    get_workspace_db,
    get_workspace_meta,
    list_workspaces,
    set_workspace_clock,
    sweep_idle_workspaces,
    workspace_in_use,
)
from app.main import app


def _login(client: TestClient, role: str) -> None:
    passwords = {
        "controller": settings.DEMO_CONTROLLER_PASSWORD,
        "specialist": settings.DEMO_SPECIALIST_PASSWORD,
        "admin": settings.DEMO_ADMIN_PASSWORD,
        "viewer": settings.DEMO_VIEWER_PASSWORD,
    }
    res = client.post("/api/auth/login", json={"role": role, "password": passwords[role]})
    assert res.status_code == 200, res.text
    client.headers["X-CSRF-Token"] = res.headers["X-CSRF-Token"]


@pytest.fixture
def clean_workspaces(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "TEMP_WORKSPACE_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(settings, "EXPORT_DIR", str(tmp_path / "exports"))
    monkeypatch.setattr(settings, "WORKSPACE_IDLE_TTL_SECONDS", 600)
    monkeypatch.setattr(settings, "MAX_WORKSPACES_PER_USER", 3)
    monkeypatch.setattr(settings, "MAX_ACTIVE_WORKSPACES", 12)
    monkeypatch.setattr(settings, "AI_MODE", "cached")

    now = [1000.0]
    set_workspace_clock(lambda: now[0])
    for mid in list_workspaces():
        close_workspace_db(mid)
    try:
        yield now, tmp_path
    finally:
        for mid in list_workspaces():
            close_workspace_db(mid)
        set_workspace_clock(None)


def test_idle_workspace_evicted_after_ttl_preserves_exports(clean_workspaces):
    now, tmp_path = clean_workspaces
    mid = "MIG-IDLE-TEST"
    get_workspace_db(mid, owner="specialist")
    # Simulate temp dir and encrypted export
    temp_dir = Path(settings.TEMP_WORKSPACE_DIR) / mid
    temp_dir.mkdir(parents=True)
    (temp_dir / "scratch.txt").write_text("temp")
    export_file = Path(settings.EXPORT_DIR) / mid / "migration_package.zip.fernet"
    export_file.parent.mkdir(parents=True)
    export_file.write_bytes(b"encrypted-bundle")

    # Not idle yet at +599s
    now[0] = 1599.0
    assert sweep_idle_workspaces() == []
    assert find_workspace_db(mid) is not None  # refreshes last_accessed -> 1599.0

    # Active workspace refreshed: NOT evicted at 1600.0s (would have expired without refresh!)
    now[0] = 1600.0
    assert sweep_idle_workspaces() == []
    assert find_workspace_db(mid) is not None  # refreshes to 1600.0

    # Mid-request in-use guard: even past TTL, in_use > 0 prevents eviction
    now[0] = 2500.0
    with workspace_in_use(mid):
        assert sweep_idle_workspaces() == []

    # After release, 600s idle -> evicted, temp dir removed, encrypted export preserved!
    now[0] = 3200.0
    evicted = sweep_idle_workspaces()
    assert evicted == [mid]
    assert find_workspace_db(mid) is None
    assert not temp_dir.exists()
    assert export_file.is_file()


def test_list_own_workspaces_can_recover_from_quota_without_touching_ttl(clean_workspaces, monkeypatch):
    now, _ = clean_workspaces
    monkeypatch.setattr(settings, "MAX_WORKSPACES_PER_USER", 1)
    with TestClient(app) as specialist, TestClient(app) as controller:
        assert specialist.get("/api/workspace/mine").status_code == 401
        _login(specialist, "specialist")
        _login(controller, "controller")
        own = "MIG-SPECIALIST-RESUME"
        other = "MIG-CONTROLLER-PRIVATE"
        get_workspace_db(own, owner="alex_specialist")
        get_workspace_db(other, owner="sarah_controller")

        now[0] += 599
        assert specialist.post("/api/upload/synthetic").status_code == 429
        response = specialist.get("/api/workspace/mine")
        assert response.json() == [own]
        assert response.headers["Cache-Control"] == "no-store"
        assert controller.get("/api/workspace/mine").json() == [other]

        now[0] += 1
        assert specialist.get("/api/workspace/mine").json() == []
        assert get_workspace_meta(own)["last_accessed"] == now[0] - 600


def test_per_user_quota_and_controller_isolation(clean_workspaces):
    now, _ = clean_workspaces
    with TestClient(app) as spec_client, TestClient(app) as ctrl_client:
        _login(spec_client, "specialist")
        _login(ctrl_client, "controller")

        spec_mids = []
        for _ in range(3):
            resp = spec_client.post("/api/upload/synthetic")
            assert resp.status_code == 200, resp.text
            spec_mids.append(resp.json()["migration_id"])

        # Metadata records creating username
        assert get_workspace_meta(spec_mids[0])["owner"] == "alex_specialist"

        # 4th workspace for specialist hits per-user quota (429)
        fourth = spec_client.post("/api/upload/synthetic")
        assert fourth.status_code == 429
        assert "quota" in fourth.json()["detail"].lower()

        # File upload also respects per-user quota (429)
        csv_bytes = b"VH_ID_17,MOD_YR\n1HGCM82633A004352,2022\n"
        fourth_upload = spec_client.post(
            "/api/upload/files",
            files={"files": ("legacy_vehicles.csv", csv_bytes, "text/csv")},
        )
        assert fourth_upload.status_code == 429

        # Controller is unaffected and can still create workspaces!
        ctrl_resp = ctrl_client.post("/api/upload/synthetic")
        assert ctrl_resp.status_code == 200, ctrl_resp.text
        ctrl_mid = ctrl_resp.json()["migration_id"]
        assert get_workspace_meta(ctrl_mid)["owner"] == "sarah_controller"

        # If specialist's oldest workspace goes idle past TTL, new creation sweeps it and succeeds
        now[0] += 700.0
        # Keep controller workspace fresh
        assert find_workspace_db(ctrl_mid) is not None
        now[0] += 601.0  # specialist's 3 are idle >= 1301 >= 600, wait ctrl is at +601 so keep only 2 spec + refresh 1
        # Actually all 3 specialist workspaces expired when clock jumped -> sweep frees them all
        fifth = spec_client.post("/api/upload/synthetic")
        assert fifth.status_code == 200, fifth.text


def test_global_cap_sweeps_idle_before_rejecting(clean_workspaces, monkeypatch):
    now, _ = clean_workspaces
    monkeypatch.setattr(settings, "MAX_ACTIVE_WORKSPACES", 2)
    monkeypatch.setattr(settings, "MAX_WORKSPACES_PER_USER", 5)

    get_workspace_db("MIG-G1", owner="alice")
    get_workspace_db("MIG-G2", owner="bob")

    # Active capacity reached for carol before TTL
    with pytest.raises(Exception) as exc_info:
        get_workspace_db("MIG-G3", owner="carol")
    assert exc_info.value.status_code == 429

    # Advance past TTL -> G1 & G2 swept on next creation
    now[0] += 601.0
    conn = get_workspace_db("MIG-G3", owner="carol")
    assert conn is not None
    assert set(list_workspaces()) == {"MIG-G3"}


def test_admin_purge_rbac_csrf_and_no_id_disclosure(clean_workspaces):
    now, _ = clean_workspaces
    with TestClient(app) as client:
        _login(client, "specialist")
        mid = client.post("/api/upload/synthetic").json()["migration_id"]
        spec_mid_2 = "MIG-OTHER-USER-SECRET"
        get_workspace_db(spec_mid_2, owner="controller")

        # Specialist, controller, and viewer get 403
        for role in ("specialist", "controller", "viewer"):
            _login(client, role)
            resp = client.post("/api/workspace/admin/purge", json={})
            assert resp.status_code == 403
            resp_by_id = client.post("/api/workspace/admin/purge", json={"migration_id": mid})
            assert resp_by_id.status_code == 403

        # Admin CSRF check
        _login(client, "admin")
        csrf = client.headers.pop("X-CSRF-Token")
        no_csrf = client.post("/api/workspace/admin/purge", json={})
        assert no_csrf.status_code == 403
        client.headers["X-CSRF-Token"] = csrf

        # Unknown ID 404 never reveals active workspace IDs
        missing = client.post("/api/workspace/admin/purge", json={"migration_id": "MIG-DOES-NOT-EXIST"})
        assert missing.status_code == 404
        assert spec_mid_2 not in missing.text
        assert mid not in missing.text

        # Purge single workspace by ID
        single = client.post("/api/workspace/admin/purge", json={"migration_id": mid})
        assert single.status_code == 200
        assert single.json() == {"status": "purged", "purged_count": 1}
        assert find_workspace_db(mid) is None
        # Still 404 on second purge of expired workspace -> triggers expired state
        assert client.get(f"/api/migrations/{mid}/status").status_code == 404

        # Purge remaining idle workspace via TTL sweep
        now[0] += 700.0
        idle_purge = client.post("/api/workspace/admin/purge", json={})
        assert idle_purge.status_code == 200
        assert idle_purge.json() == {"status": "purged", "purged_count": 1}
        assert find_workspace_db(spec_mid_2) is None
