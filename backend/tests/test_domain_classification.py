"""Tests for B1 scored header classification and B2 persistence/staging."""

import csv
import json
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, find_workspace_db
from app.main import app
from app.services.ingestion import get_source_classifications
from app.services.upload_classification import (
    CLASSIFICATION_CONFIG,
    Candidate,
    classify_columns,
    header_keys,
    score_headers,
    verdict_from_candidates,
)
from app.synthetic.dialects import generate_dialect
from app.synthetic.mapping_benchmark import evaluate_s4_offline


def _login_specialist(client: TestClient) -> None:
    res = client.post(
        "/api/auth/login",
        json={"role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD},
    )
    assert res.status_code == 200, res.text
    client.headers["X-CSRF-Token"] = res.headers["X-CSRF-Token"]


def _cand(raw_table: str, score: float, domain: str = "core") -> Candidate:
    return Candidate(
        raw_table=raw_table,
        domain=domain,
        score=score,
        matched_id_headers=["ID"],
        matched_required=["REQ"],
        matched_alias_headers=[],
        missing_required=[],
    )


def test_verdict_threshold_and_margin_boundaries():
    assert verdict_from_candidates([]) == "UNRECOGNIZED"

    # Score boundary: 0.599 -> AMBIGUOUS, 0.600 -> DETECTED
    assert verdict_from_candidates([_cand("raw_gl_journals", 0.599, "accounting")]) == "AMBIGUOUS"
    assert verdict_from_candidates([_cand("raw_gl_journals", 0.600, "accounting")]) == "DETECTED"
    assert CLASSIFICATION_CONFIG.detected_min_score == 0.60

    # Margin boundary: 0.149 -> AMBIGUOUS, 0.150 -> DETECTED
    assert (
        verdict_from_candidates([_cand("raw_ro_lines", 0.849, "service"), _cand("raw_repair_orders", 0.700, "service")])
        == "AMBIGUOUS"
    )
    assert (
        verdict_from_candidates([_cand("raw_ro_lines", 0.850, "service"), _cand("raw_repair_orders", 0.700, "service")])
        == "DETECTED"
    )
    assert CLASSIFICATION_CONFIG.detected_min_margin == 0.15


def test_general_tokenization_and_noise_tokens_ignore_filenames():
    # camelCase + hyphens + noise tokens (TBL, FLD, CENTS, numeric position)
    keys = header_keys("tblGlEntry_PostDate_04_Fld")
    assert "GLENTRYPOSTDATE" in keys
    assert "VHID" in header_keys("VhId-17-Export")

    cols = ["roNumber", "open-date", "roStatus", "balanceDue"]
    out = classify_columns(cols)
    assert out.verdict == "DETECTED"
    assert out.detected_raw_table == "raw_repair_orders"


def test_dialect_classification_and_missing_required():
    expected_tables = {
        "legacy_customers_sales.csv": "raw_customers_sales",
        "legacy_customers_service.csv": "raw_customers_service",
        "legacy_customers_accounting.csv": "raw_customers_accounting",
        "legacy_vehicles.csv": "raw_vehicles",
        "legacy_inventory.csv": "raw_inventory",
        "legacy_repair_orders.csv": "raw_repair_orders",
        "legacy_ro_lines.csv": "raw_ro_lines",
        "legacy_gl_journals.csv": "raw_gl_journals",
    }

    with TemporaryDirectory() as tmp:
        # Original (seed42) and Dialect B: every file is DETECTED cleanly by headers alone
        for dialect in ("seed42", "B"):
            sub = f"{tmp}/{dialect}"
            truth = generate_dialect(sub, dialect, 42)
            for fname, target in expected_tables.items():
                with open(f"{sub}/{fname}", newline="", encoding="utf-8") as fh:
                    cols = [c for c in next(csv.reader(fh)) if c != "_raw_row_num"]
                out = classify_columns(cols)
                assert out.verdict == "DETECTED", (dialect, fname, out)
                assert out.detected_raw_table == target
                assert out.score is not None and out.score >= 0.60

        # Dialect A: non-customer files DETECTED; 3 generic-ID customer files AMBIGUOUS across all 3 customer tables
        sub_a = f"{tmp}/A"
        generate_dialect(sub_a, "A", 42)
        for fname, target in expected_tables.items():
            with open(f"{sub_a}/{fname}", newline="", encoding="utf-8") as fh:
                cols = [c for c in next(csv.reader(fh)) if c != "_raw_row_num"]
            out = classify_columns(cols)
            if "customers" in fname:
                assert out.verdict == "AMBIGUOUS"
                assert out.suggested_raw_table == "raw_customers_sales"
                assert [c.raw_table for c in out.candidates] == [
                    "raw_customers_sales",
                    "raw_customers_service",
                    "raw_customers_accounting",
                ]
            else:
                assert out.verdict == "DETECTED"
                assert out.detected_raw_table == target

        # Dialect C: obfuscated headers classify honestly as UNRECOGNIZED
        sub_c = f"{tmp}/C"
        generate_dialect(sub_c, "C", 42)
        for fname in expected_tables:
            with open(f"{sub_c}/{fname}", newline="", encoding="utf-8") as fh:
                cols = [c for c in next(csv.reader(fh)) if c != "_raw_row_num"]
            out = classify_columns(cols)
            assert out.verdict == "UNRECOGNIZED"
            assert out.candidates == []

    # Weak single candidate: GL missing Credit column -> score 0.575 < 0.60 -> AMBIGUOUS with missing_required surfaced
    weak_gl = classify_columns(["JRNL_ID", "DR_AMT"])
    assert weak_gl.verdict == "AMBIGUOUS"
    assert weak_gl.detected_raw_table == "raw_gl_journals"
    assert weak_gl.score == 0.575
    assert any("CREDIT" in group for group in weak_gl.missing_required)

    # Evaluator exposes per-dialect header_detection rates honestly
    eval_report = evaluate_s4_offline(dialects=("seed42", "C"), seeds=(42,))
    by_ds = {r["dataset"]: r["header_detection"] for r in eval_report["runs"]}
    assert by_ds["seed42"]["detection_rate"] == 1.0
    assert by_ds["C"]["detection_rate"] == 0.0


def test_upload_persists_classifications_and_stages_unassigned_without_422():
    # File 1: generic CUST_ID customer export (AMBIGUOUS, 3 candidates), misleadingly named employee_notes.csv
    cust_ambig = b"CUST_ID,FIRST_NAME,LAST_NAME,EMAIL\nC-1,Jane,Doe,jane@example.com\n"
    # File 2: completely unrelated file (UNRECOGNIZED)
    unknown = b"EMP_ID,EMP_NAME,HIRE_DATE,SALARY\nE-1,Alex,2024-01-01,85000\n"
    # File 3: clean vehicles file renamed to totally_unrelated.csv (filename ignored -> DETECTED)
    vehicles = b"VH_ID_17,MOD_YR,VEH_MK,VEH_MDL\n1HGCM82633A004352,2023,Honda,Accord\n"

    with TestClient(app) as client:
        _login_specialist(client)
        res = client.post(
            "/api/upload/files",
            files=[
                ("files", ("employee_notes.csv", cust_ambig, "text/csv")),
                ("files", ("payroll.csv", unknown, "text/csv")),
                ("files", ("totally_unrelated.csv", vehicles, "text/csv")),
            ],
        )
        assert res.status_code == 200, res.text
        body = res.json()
        mid = body["migration_id"]
        try:
            cls_by_file = {c["file_name"]: c for c in body["classifications"]}
            assert cls_by_file["employee_notes.csv"]["verdict"] == "AMBIGUOUS"
            assert cls_by_file["employee_notes.csv"]["staging_table"] == "raw_unassigned_1"
            assert cls_by_file["employee_notes.csv"]["suggested_raw_table"] == "raw_customers_sales"
            assert len(cls_by_file["employee_notes.csv"]["candidates"]) == 3

            assert cls_by_file["payroll.csv"]["verdict"] == "UNRECOGNIZED"
            assert cls_by_file["payroll.csv"]["staging_table"] == "raw_unassigned_2"
            assert cls_by_file["payroll.csv"]["candidates"] == []

            assert cls_by_file["totally_unrelated.csv"]["verdict"] == "DETECTED"
            assert cls_by_file["totally_unrelated.csv"]["staging_table"] == "raw_vehicles"
            assert cls_by_file["totally_unrelated.csv"]["assigned_raw_table"] == "raw_vehicles"

            # Verify DB persistence of source_classifications & domains_confirmed default FALSE
            conn = find_workspace_db(mid)
            persisted = get_source_classifications(conn, mid)
            assert len(persisted) == 3
            raw_evidence = json.loads(
                conn.execute(
                    "SELECT evidence_json FROM source_classifications WHERE migration_id = ? AND file_name = 'employee_notes.csv'",
                    [mid],
                ).fetchone()[0]
            )
            assert [c["raw_table"] for c in raw_evidence["candidates"]] == [
                "raw_customers_sales",
                "raw_customers_service",
                "raw_customers_accounting",
            ]
            assert conn.execute(
                "SELECT domains_confirmed FROM migrations WHERE migration_id = ?",
                [mid],
            ).fetchone() == (False,)
        finally:
            close_workspace_db(mid)


def test_synthetic_upload_runs_header_classification_without_filename_mapping():
    with TestClient(app) as client:
        _login_specialist(client)
        res = client.post("/api/upload/synthetic")
        assert res.status_code == 200, res.text
        body = res.json()
        mid = body["migration_id"]
        try:
            assert len(body["classifications"]) == 8
            assert all(c["verdict"] == "DETECTED" for c in body["classifications"])
            assert all(c["method"] == "header_vocab" for c in body["classifications"])
            assert {c["assigned_raw_table"] for c in body["classifications"]} == {
                "raw_customers_sales",
                "raw_customers_service",
                "raw_customers_accounting",
                "raw_vehicles",
                "raw_inventory",
                "raw_repair_orders",
                "raw_ro_lines",
                "raw_gl_journals",
            }
        finally:
            close_workspace_db(mid)
