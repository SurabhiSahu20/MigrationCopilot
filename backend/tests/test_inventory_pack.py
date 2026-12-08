"""End-to-end synthetic Inventory pack tests across faults and dialects."""

from __future__ import annotations

import asyncio
import csv
from decimal import Decimal
import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.main import app
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.dedup import run_customer_deduplication
from app.services.ingestion import ingest_synthetic_bundle
from app.services.materializer import approved_projection, materialize_raw_to_canonical
from app.services.reconciliation import source_money
from app.services.rule_engine import run_deterministic_rules
from app.synthetic.dialects import DIALECTS, generate_dialect
from app.synthetic.evaluator import TARGET_TABLES, evaluate_migration


def test_synthetic_inventory_all_injected_faults_and_100_percent_recall(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    mid = f"inv_pack_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    try:
        ingest_synthetic_bundle(mid)
        asyncio.run(run_ai_mapping_all_tables(conn, mid))
        conn.execute("UPDATE mapping_proposals SET status = 'confirmed' WHERE migration_id = ?", [mid])
        res = run_deterministic_rules(conn, mid)
        run_customer_deduplication(conn, mid)

        inv_findings = [f for f in res["findings"] if f["domain"] == "inventory"]
        by_rule: dict[str, list[dict]] = {}
        for item in inv_findings:
            by_rule.setdefault(item["rule_id"], []).append(item)

        assert [f["record_ref"] for f in by_rule["INV_001"]] == ["STK-2001"]
        assert {f["record_ref"] for f in by_rule["INV_002"]} == {"STK-2002", "STK-2003", "STK-2004"}
        assert {f["record_ref"] for f in by_rule["INV_STATUS_UNMAPPED"]} == {"STK-2005", "STK-2006"}
        assert [f["record_ref"] for f in by_rule["INV_003"]] == ["STK-2007"]
        assert Decimal(by_rule["INV_003"][0]["delta_amount"]) == Decimal("-1500.00")
        assert [f["record_ref"] for f in by_rule["INV_005"]] == ["STK-2008"]
        assert Decimal(by_rule["INV_005"][0]["delta_amount"]) == Decimal("2500.00")
        assert [f["record_ref"] for f in by_rule["INV_004"]] == ["STK-2009"]

        # Unknown status codes preserve raw_status on inventory_units.
        raw_statuses = dict(
            conn.execute(
                "SELECT stock_number, raw_status FROM inventory_units WHERE stock_number IN ('STK-2005', 'STK-2006')"
            ).fetchall()
        )
        assert raw_statuses == {"STK-2005": "ZZX", "STK-2006": "PEND9"}

        evaluation = evaluate_migration(conn, mid)
        inv_metrics = evaluation["fault_detection"]["by_domain"]["inventory"]
        assert inv_metrics["recall"] == 1.0
        assert inv_metrics["precision"] == 1.0
        assert inv_metrics["false_negatives"] == 0
        assert inv_metrics["false_positives"] == 0
    finally:
        close_workspace_db(mid)


@pytest.mark.parametrize("dialect", DIALECTS)
def test_inventory_generated_in_all_dialects(tmp_path, dialect):
    mid = f"inv_dialect_{dialect}_{uuid4().hex[:6]}"
    conn = get_workspace_db(mid)
    try:
        truth = generate_dialect(tmp_path, dialect, 42)
        csv_path = Path(tmp_path) / "legacy_inventory.csv"
        assert csv_path.is_file()
        with csv_path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == 140
        assert len(truth["ground_truth_mappings"]["legacy_inventory"]) == 11

        explicit = {f"{leg}.csv": leg.replace("legacy_", "raw_", 1) for leg in truth["ground_truth_mappings"]}
        ingest_synthetic_bundle(mid, str(tmp_path), explicit_assignments=explicit)
        inv_col_cnt = conn.execute(
            "SELECT COUNT(*) FROM information_schema.columns WHERE table_name = 'raw_inventory'"
        ).fetchone()[0]
        assert inv_col_cnt >= 12  # _raw_row_num + 11 mapped columns

        for legacy, fields in truth["ground_truth_mappings"].items():
            table = legacy.replace("legacy_", "raw_", 1)
            for idx, (source, target_col) in enumerate(fields.items()):
                if target_col == "quarantined":
                    continue
                target_table = "gl_journals" if target_col == "entry_date" else TARGET_TABLES[legacy]
                hint = truth["ground_truth_transforms"][legacy][source]
                conn.execute(
                    """
                    INSERT INTO mapping_proposals
                        (proposal_id, migration_id, legacy_table, legacy_column, target_table, target_column,
                         confidence, reasoning, transform_hint, status)
                    VALUES (?, ?, ?, ?, ?, ?, 1, 'Dialect truth label', ?, 'confirmed')
                    """,
                    [f"{table}-{idx}", mid, table, source, target_table, target_col, hint],
                )
        _, _, errors = approved_projection(conn, mid)
        assert not errors
        materialize_raw_to_canonical(conn, mid)
        _, blockers, _ = source_money(conn, mid)
        assert not blockers
        assert conn.execute("SELECT COUNT(*) FROM inventory_units").fetchone()[0] == 139
    finally:
        close_workspace_db(mid)
