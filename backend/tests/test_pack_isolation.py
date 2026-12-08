"""Isolation proof and end-to-end verification for the Inventory domain pack."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import random
import subprocess
from uuid import uuid4

import pandas as pd

from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.domains import ordered_packs, pack
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.ingestion import ingest_dataframe_to_raw_table
from app.services.masking import collect_raw_pii_set
from app.services.reconciliation import reconcile
from app.services.router import build_three_tier_review_queue
from app.services.rule_engine import run_deterministic_rules
from app.services.upload_classification import classify_columns
from app.synthetic.generator import generate_valid_vin

REPO_ROOT = Path(__file__).resolve().parents[2]


def _phase3_changed_files() -> list[str]:
    sha = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "log", "--grep=^Phase 3:", "-n", "1", "--format=%H"],
        text=True,
    ).strip()
    if sha:
        files = subprocess.check_output(
            ["git", "-C", str(REPO_ROOT), "diff-tree", "--no-commit-id", "--name-only", "-r", sha],
            text=True,
        ).splitlines()
        return [f.replace("\\", "/") for f in files if f.strip()]

    status = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
        text=True,
    ).splitlines()
    dirty = []
    for line in status:
        if not line.strip():
            continue
        path = line[3:].strip().split(" -> ")[-1].replace("\\", "/")
        if path.startswith("backend/"):
            dirty.append(path)
    assert dirty, "Expected uncommitted Phase 3 files or a 'Phase 3:' commit in git history."
    return dirty


def test_inventory_pack_registered_and_isolated():
    inv = pack("inventory")
    assert inv.depends_on == ("core",)
    order = [p.name for p in ordered_packs()]
    assert order.index("core") < order.index("inventory")

    fields = inv.targets[0].field_map()
    assert fields["vehicle_cost"].is_money is True
    assert fields["floor_plan_balance"].is_money is True
    assert fields["asking_price"].is_money is False

    changed = _phase3_changed_files()
    assert changed, "Expected Phase 3 changes to be present."
    forbidden = [
        p for p in changed if p.startswith("backend/app/services/") or p.startswith("backend/app/db/")
    ]
    assert not forbidden, f"Phase 3 touched core engine files: {forbidden}"


def _valid_vins(count: int) -> list[str]:
    rng = random.Random(101)
    return [generate_valid_vin(rng) for _ in range(count)]


def _map_inventory(conn, mid: str, *, confirm_asking_price: bool = True) -> None:
    import asyncio

    asyncio.run(run_ai_mapping_all_tables(conn, mid))
    if confirm_asking_price:
        conn.execute(
            "UPDATE mapping_proposals SET status = 'confirmed' WHERE migration_id = ?",
            [mid],
        )
    else:
        conn.execute(
            "UPDATE mapping_proposals SET status = 'confirmed' WHERE migration_id = ? AND target_column <> 'asking_price'",
            [mid],
        )


def test_inventory_pack_rules_status_and_non_gated_asking_price():
    mid = f"inv_rules_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    vins = _valid_vins(9)
    future = (date.today() + timedelta(days=10)).isoformat()
    try:
        columns = [
            "STK_NO", "VIN_17", "N_U", "STAT_CD", "ACQ_DT", "SOLD_DT",
            "ODOM", "COST_AMT", "LIST_PR", "FP_LNDR", "FP_BAL",
        ]
        out = classify_columns(columns)
        assert out.verdict == "DETECTED"
        assert out.detected_raw_table == "raw_inventory"

        rows = [
            # Clean IN_RECON
            ["STK-100", vins[0], "USED", "INRC", "2026-01-10", "", "12000", "20000.00", "23995.00", "Ally", "15000.00"],
            # Duplicate stock (INV_001)
            ["STK-101", vins[1], "NEW", "AVL", "2026-01-12", "", "10", "30000.00", "33500.00", "Chase", "25000.00"],
            ["STK-101", vins[1], "NEW", "AVL", "2026-01-12", "", "10", "30000.00", "33500.00", "Chase", "25000.00"],
            # Invalid VIN (INV_002)
            ["STK-102", "1HGCM82633A00435Z", "USED", "HLD", "2026-01-15", "", "25000", "18000.00", "21000.00", "", "0.00"],
            # Negative cost + unparseable floor plan (INV_003)
            ["STK-103", vins[2], "USED", "AVL", "2026-01-16", "", "30000", "-500.00", "19000.00", "Ally", "bad_amt"],
            # SOLD without sold_date (INV_004)
            ["STK-104", vins[3], "USED", "S", "2026-01-20", "", "40000", "15000.00", "17500.00", "", "0.00"],
            # sold_date < acquired_date (INV_004)
            ["STK-105", vins[4], "CPO", "SOLD", "2026-02-10", "2026-02-01", "15000", "22000.00", "24500.00", "", "0.00"],
            # floor_plan_balance > 0 without lender AND > vehicle_cost (INV_005)
            ["STK-106", vins[5], "NEW", "AVL", "2026-01-22", "", "15", "20000.00", "23000.00", "", "22500.00"],
            # Future acquired_date (INV_006)
            ["STK-107", vins[6], "DEMO", "ACQ", future, "", "500", "28000.00", "31000.00", "Ally", "20000.00"],
            # Unknown status code (INV_STATUS_UNMAPPED)
            ["STK-108", vins[7], "USED", "ZZZ", "2026-01-25", "", "32000", "16000.00", "18995.00", "", "0.00"],
        ]
        ingest_dataframe_to_raw_table(conn, pd.DataFrame(rows, columns=columns), "raw_inventory")
        assert vins[0].lower() in collect_raw_pii_set(conn)

        # Leave asking_price unconfirmed to prove it is not human-gated
        _map_inventory(conn, mid, confirm_asking_price=False)
        result = run_deterministic_rules(conn, mid)
        by_rule = {}
        for f in result["findings"]:
            by_rule.setdefault(f["rule_id"], []).append(f)

        assert {
            "INV_001", "INV_002", "INV_003", "INV_004", "INV_005", "INV_006", "INV_STATUS_UNMAPPED"
        } <= set(by_rule)
        assert all(f["domain"] == "inventory" for f in result["findings"] if f["rule_id"] != "XD_SKIPPED")
        assert by_rule["INV_001"][0]["tier"] == 3
        assert by_rule["INV_002"][0]["tier"] == 3
        assert by_rule["INV_003"][0]["tier"] == 3 and by_rule["INV_003"][0]["touches_money"] is True
        assert len(by_rule["INV_004"]) == 2 and all(f["tier"] == 2 for f in by_rule["INV_004"])
        assert len(by_rule["INV_005"]) == 2 and all(f["tier"] == 3 and f["touches_money"] for f in by_rule["INV_005"])
        assert by_rule["INV_006"][0]["tier"] == 2
        assert by_rule["INV_STATUS_UNMAPPED"][0]["tier"] == 2

        status_row = conn.execute(
            "SELECT status, raw_status FROM inventory_units WHERE stock_number = 'STK-108'"
        ).fetchone()
        assert status_row == ("ZZZ", "ZZZ")
        recon_row = conn.execute(
            "SELECT status, raw_status FROM inventory_units WHERE stock_number = 'STK-100'"
        ).fetchone()
        assert recon_row == ("IN_RECON", "INRC")

        build_three_tier_review_queue(conn, mid)
        rec = reconcile(conn, mid)
        assert not any(
            b["code"] == "UNAPPROVED_MONEY_COLUMNS" and b.get("field") == "LIST_PR"
            for b in rec.blockers
        )
    finally:
        close_workspace_db(mid)


def test_inventory_control_totals_exclude_sold_and_wholesaled():
    mid = f"inv_totals_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    vins = _valid_vins(4)
    try:
        columns = [
            "STK_NO", "VIN_17", "N_U", "STAT_CD", "ACQ_DT", "SOLD_DT",
            "ODOM", "COST_AMT", "LIST_PR", "FP_LNDR", "FP_BAL",
        ]
        rows = [
            ["STK-201", vins[0], "NEW", "AVL", "2026-01-10", "", "10", "30000.00", "33995.00", "Ally", "25000.00"],
            ["STK-202", vins[1], "USED", "INRC", "2026-01-12", "", "22000", "15000.00", "17995.00", "Chase", "10000.00"],
            ["STK-203", vins[2], "USED", "S", "2026-01-05", "2026-01-20", "31000", "12000.00", "14500.00", "", "0.00"],
            ["STK-204", vins[3], "USED", "WHL", "2026-01-06", "2026-01-22", "60000", "8000.00", "9500.00", "", "0.00"],
        ]
        ingest_dataframe_to_raw_table(conn, pd.DataFrame(rows, columns=columns), "raw_inventory")
        _map_inventory(conn, mid, confirm_asking_price=True)
        run_deterministic_rules(conn, mid)
        build_three_tier_review_queue(conn, mid)
        rec = reconcile(conn, mid)
        assert not rec.blockers
        assert rec.unexplained_dollars == Decimal("0.00")

        totals = {item["field"]: item for item in rec.control_totals}
        assert set(totals) == {"inventory_cost", "floor_plan_total"}
        # SOLD (12000) and WHOLESALED (8000) excluded from inventory_cost -> 30000 + 15000 = 45000.00
        assert totals["inventory_cost"]["legacy_total"] == "45000.00"
        assert totals["inventory_cost"]["verified_total"] == "45000.00"
        assert totals["floor_plan_total"]["legacy_total"] == "35000.00"
        assert totals["floor_plan_total"]["verified_total"] == "35000.00"
        # Snapshot depth: SOLD and WHOLESALED rows remain exported in inventory_units
        assert len(rec.package["inventory_units"][1]) == 4
    finally:
        close_workspace_db(mid)
