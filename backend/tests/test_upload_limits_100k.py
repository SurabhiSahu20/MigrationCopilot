"""Tests for 100k row cap, MAX_CELLS, XLSX zip-bomb ratio check, and DuckDB memory_limit."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.main import app
from app.services import upload_limits
from app.services.upload_classification import parse_upload


def _login_specialist(client: TestClient) -> None:
    res = client.post(
        "/api/auth/login",
        json={"role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD},
    )
    assert res.status_code == 200, res.text
    client.headers["X-CSRF-Token"] = res.headers["X-CSRF-Token"]


def test_upload_limits_constants():
    assert upload_limits.MAX_ROWS == 100_000
    assert upload_limits.MAX_CELLS == 3_000_000
    assert upload_limits.MAX_FILE_BYTES == 32 * 1024 * 1024
    assert upload_limits.MAX_UPLOAD_BYTES == 64 * 1024 * 1024
    assert settings.DUCKDB_MEMORY_LIMIT == "384MB"


def test_100k_rows_accepted_and_100001_rows_rejected_with_413():
    header = "VH_ID_17,MOD_YR\n"
    row = "1HGCM82633A004352,2024\n"

    # 100,000 rows accepted
    ok_payload = (header + row * 100_000).encode("utf-8")
    frame = parse_upload(ok_payload, "vehicles_100k.csv")
    assert len(frame) == 100_000

    # 100,001 rows rejected with 413 at API level
    over_payload = (header + row * 100_001).encode("utf-8")
    with TestClient(app) as client:
        _login_specialist(client)
        res = client.post(
            "/api/upload/files",
            files={"files": ("vehicles_over.csv", over_payload, "text/csv")},
            data={"assignments": ["raw_vehicles"]},
        )
        assert res.status_code == 413


def test_max_cells_enforced_413():
    # 100 columns * 30,001 rows = 3,000,100 cells > 3,000,000 (while rows <= 100,000 and cols <= 128)
    cols = ",".join(f"C{i}" for i in range(100))
    row = ",".join("1" for _ in range(100)) + "\n"
    payload = (cols + "\n" + row * 30_001).encode("utf-8")
    with pytest.raises(HTTPException) as exc:
        parse_upload(payload, "wide.csv")
    assert exc.value.status_code == 413
    assert "cell" in exc.value.detail.lower()


def test_xlsx_zip_bomb_compression_ratio_rejected_413():
    # Create an archive with a single >1 MiB entry of repeated zeros (~1000x compression ratio)
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"0" * (2 * 1024 * 1024))
    with pytest.raises(HTTPException) as exc:
        parse_upload(buf.getvalue(), "bomb.xlsx")
    assert exc.value.status_code == 413
    assert "compression" in exc.value.detail.lower()


def test_duckdb_memory_limit_setting_applied(monkeypatch):
    monkeypatch.setattr(settings, "DUCKDB_MEMORY_LIMIT", "256MB")
    mid = "MIG-MEM-SETTING-CHECK"
    conn = get_workspace_db(mid)
    try:
        val = conn.execute("SELECT value FROM duckdb_settings() WHERE name = 'memory_limit'").fetchone()[0]
        assert "256" in val or "244" in val  # DuckDB reports MiB/MB equivalent (~244.1 MiB for 256MB SI)
    finally:
        close_workspace_db(mid)
