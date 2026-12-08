"""Unit tests for cross-domain validation rules XD_001..XD_004 and XD_SKIPPED."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
import json
from uuid import uuid4

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.domains import RuleContext, ordered_packs
from app.domains.cross_domain import CROSS_DOMAIN_RULES
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.dedup import run_customer_deduplication
from app.services.ingestion import ingest_synthetic_bundle
from app.services.router import build_three_tier_review_queue
from app.services.rule_engine import run_deterministic_rules
from app.synthetic.evaluator import evaluate_migration


def _ctx(mid: str) -> RuleContext:
    return RuleContext(
        migration_id=mid,
        settings=settings,
        pack_configs={p.name: p.load_configs() for p in ordered_packs()},
    )


def _seed_clean_base(conn) -> None:
    conn.execute(
        """
        INSERT INTO vehicles (vin, model_year, make, model, unified_customer_id)
        VALUES
            ('1HGCM82633A004352', 2024, 'Honda', 'Accord', NULL),
            ('1FTFW1ET5DFC10312', 2022, 'Ford', 'F-150', NULL)
        """
    )
    conn.execute(
        """
        INSERT INTO inventory_units (
            stock_number, vin, new_used, status, acquired_date,
            vehicle_cost, floor_plan_lender, floor_plan_balance
        ) VALUES
            ('STK-N1', '1HGCM82633A004352', 'NEW', 'AVAILABLE', DATE '2026-01-10', 30000.00, 'Ally', 25000.00),
            ('STK-U1', '1FTFW1ET5DFC10312', 'USED', 'IN_RECON', DATE '2026-01-12', 18000.00, 'Chase', 10000.00)
        """
    )
    conn.execute(
        """
        INSERT INTO gl_journals (journal_entry_id, entry_date, total_debits, total_credits, is_balanced)
        VALUES ('J-1', DATE '2026-01-15', 35000.00, 35000.00, TRUE)
        """
    )
    conn.execute(
        """
        INSERT INTO gl_journal_lines (gl_line_id, journal_entry_id, account_code, account_name, debit_amount, credit_amount)
        VALUES
            ('GL-1', 'J-1', '1210', 'New Vehicle Inventory', 30000.00, 0.00),
            ('GL-2', 'J-1', '1220', 'Used Vehicle Inventory', 18000.00, 0.00),
            ('GL-3', 'J-1', '2100', 'Floor Plan Payable', 0.00, 35000.00)
        """
    )


def _insert_findings_and_route(conn, mid: str, findings) -> list[dict]:
    for f in findings:
        conn.execute(
            """
            INSERT INTO validation_findings (
                finding_id, migration_id, rule_id, severity, tier, touches_money,
                entity_table, record_ref, legacy_value, expected_value, delta_amount, message,
                domain, related_domains
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                f.finding_id,
                mid,
                f.rule_id,
                str(f.severity),
                int(f.tier),
                bool(f.touches_money),
                f.entity_table,
                f.record_ref,
                f.legacy_value,
                f.expected_value,
                f.delta_amount,
                f.message,
                f.domain,
                json.dumps(list(f.related_domains)),
            ],
        )
    conn.execute("UPDATE migrations SET current_step = 5 WHERE migration_id = ?", [mid])
    build_three_tier_review_queue(conn, mid)
    rows = conn.execute(
        """
        SELECT rule_id, domain, related_domains, legacy_payload_json, proposed_payload_json
        FROM review_queue WHERE migration_id = ?
        """,
        [mid],
    ).fetchall()
    return [
        {
            "rule_id": r[0],
            "domain": r[1],
            "related_domains": json.loads(r[2]) if r[2] else [],
            "legacy": json.loads(r[3]),
            "proposed": json.loads(r[4]),
        }
        for r in rows
    ]


def test_xd_001_missing_master_vin_positive_negative_and_review_card():
    mid = f"xd001_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    rule = next(r for r in CROSS_DOMAIN_RULES if r.rule_id == "XD_001")
    try:
        _seed_clean_base(conn)
        assert rule.run(conn, mid, _ctx(mid)) == []

        conn.execute(
            """
            INSERT INTO inventory_units (stock_number, vin, new_used, status, mileage, vehicle_cost, floor_plan_balance)
            VALUES ('STK-MISS', '2HGFC2F59HH500001', 'USED', 'AVAILABLE', 14200, 19500.00, 0.00)
            """
        )
        findings = rule.run(conn, mid, _ctx(mid))
        assert len(findings) == 1
        f = findings[0]
        assert f.rule_id == "XD_001"
        assert int(f.tier) == 2
        assert f.related_domains == ("inventory", "core")
        assert f.record_ref == "STK-MISS"

        cards = _insert_findings_and_route(conn, mid, findings)
        assert len(cards) == 1
        assert cards[0]["related_domains"] == ["inventory", "core"]
        assert cards[0]["legacy"]["inventory_unit"]["vin"] == "2HGFC2F59HH500001"
        assert cards[0]["proposed"]["proposed_vehicle"]["action"] == "CREATE_MASTER_VEHICLE"
    finally:
        close_workspace_db(mid)


def test_xd_002_inventory_vs_gl_balance_positive_negative_near_miss_and_review_card():
    mid = f"xd002_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    rule = next(r for r in CROSS_DOMAIN_RULES if r.rule_id == "XD_002")
    try:
        _seed_clean_base(conn)
        # SOLD & WHOLESALED units must be excluded from in-stock inventory comparison
        conn.execute(
            """
            INSERT INTO inventory_units (stock_number, vin, new_used, status, vehicle_cost, floor_plan_balance)
            VALUES ('STK-SOLD', '1HGCM82633A004353', 'NEW', 'SOLD', 22000.00, 0.00)
            """
        )
        assert rule.run(conn, mid, _ctx(mid)) == []

        # $0.01 near miss on NEW inventory (30000.00 vs GL 29999.99) and -$0.01 on USED (18000.00 vs GL 18000.01)
        conn.execute("UPDATE gl_journal_lines SET debit_amount = 29999.99 WHERE gl_line_id = 'GL-1'")
        conn.execute("UPDATE gl_journal_lines SET debit_amount = 18000.01 WHERE gl_line_id = 'GL-2'")
        findings = rule.run(conn, mid, _ctx(mid))
        assert len(findings) == 2
        by_ref = {f.record_ref: f for f in findings}
        assert by_ref["INV_GL_NEW"].delta_amount == Decimal("0.01")
        assert by_ref["INV_GL_USED"].delta_amount == Decimal("-0.01")
        assert all(int(f.tier) == 3 and f.touches_money for f in findings)
        assert all(f.related_domains == ("inventory", "accounting") for f in findings)

        cards = _insert_findings_and_route(conn, mid, findings)
        new_card = next(c for c in cards if c["proposed"]["record_id"] == "INV_GL_NEW")
        assert new_card["proposed"]["inventory_total"] == "30000.00"
        assert new_card["proposed"]["gl_balance"] == "29999.99"
        assert new_card["proposed"]["top_inventory_units"][0]["stock_number"] == "STK-N1"
        assert new_card["proposed"]["top_journal_entries"][0]["account_code"] == "1210"
    finally:
        close_workspace_db(mid)


def test_xd_003_floor_plan_vs_gl_payable_positive_negative_near_miss_and_review_card():
    mid = f"xd003_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    rule = next(r for r in CROSS_DOMAIN_RULES if r.rule_id == "XD_003")
    try:
        _seed_clean_base(conn)
        assert rule.run(conn, mid, _ctx(mid)) == []

        # $0.01 near miss: inventory floor plan 35000.00 vs GL credit-normal 34999.99
        conn.execute("UPDATE gl_journal_lines SET credit_amount = 34999.99 WHERE gl_line_id = 'GL-3'")
        findings = rule.run(conn, mid, _ctx(mid))
        assert len(findings) == 1
        f = findings[0]
        assert f.rule_id == "XD_003"
        assert int(f.tier) == 3 and f.touches_money is True
        assert f.delta_amount == Decimal("0.01")
        assert f.related_domains == ("inventory", "accounting")

        cards = _insert_findings_and_route(conn, mid, findings)
        assert cards[0]["proposed"]["inventory_floor_plan_total"] == "35000.00"
        assert cards[0]["proposed"]["gl_floor_plan_balance"] == "34999.99"
        assert cards[0]["proposed"]["top_floor_plan_units"][0]["stock_number"] == "STK-N1"
        assert cards[0]["proposed"]["top_journal_entries"][0]["account_code"] == "2100"
    finally:
        close_workspace_db(mid)


def test_xd_004_customer_owned_available_stock_and_hard_negatives():
    mid = f"xd004_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    rule = next(r for r in CROSS_DOMAIN_RULES if r.rule_id == "XD_004")
    try:
        conn.execute(
            """
            INSERT INTO vehicles (vin, model_year, make, model, unified_customer_id)
            VALUES
                ('1HGCM82633A004352', 2024, 'Honda', 'Accord', 'CUST-1'),
                ('1FTFW1ET5DFC10312', 2023, 'Ford', 'F-150', 'CUST-2'),
                ('5NPEB4AC9DH500003', 2022, 'Hyundai', 'Sonata', NULL),
                ('1FA6P8CF8G5200004', 2021, 'Ford', 'Mustang', 'CUST-4'),
                ('3FA6P0HD4GR100005', 2020, 'Ford', 'Fusion', 'CUST-5')
            """
        )
        conn.execute(
            """
            INSERT INTO inventory_units (stock_number, vin, new_used, status, acquired_date, vehicle_cost, floor_plan_balance)
            VALUES
                ('STK-BAD-AVL', '1HGCM82633A004352', 'USED', 'AVAILABLE', DATE '2026-01-10', 20000.00, 0.00),
                ('STK-BAD-REC', '1FTFW1ET5DFC10312', 'USED', 'IN_RECON', DATE '2026-01-12', 25000.00, 0.00),
                ('STK-INTERNAL', '5NPEB4AC9DH500003', 'USED', 'IN_RECON', DATE '2026-01-15', 15000.00, 0.00),
                ('STK-TRADEIN', '1FA6P8CF8G5200004', 'USED', 'AVAILABLE', DATE '2026-03-01', 21000.00, 0.00),
                ('STK-SOLD-OK', '3FA6P0HD4GR100005', 'USED', 'SOLD', DATE '2026-01-05', 16000.00, 0.00)
            """
        )
        conn.execute(
            """
            INSERT INTO repair_orders (ro_id, legacy_customer_id, unified_customer_id, vin, status, ro_open_date, ro_total)
            VALUES
                ('RO-1', 'S-1', 'CUST-1', '1HGCM82633A004352', 'CLOSED', DATE '2026-02-01', 250.00),
                ('RO-2', 'S-2', 'CUST-2', '1FTFW1ET5DFC10312', 'OPEN', DATE '2026-02-05', 400.00),
                ('RO-3', NULL, NULL, '5NPEB4AC9DH500003', 'OPEN', DATE '2026-02-10', 180.00),
                ('RO-4', 'S-4', 'CUST-4', '1FA6P8CF8G5200004', 'CLOSED', DATE '2026-01-20', 300.00),
                ('RO-5', 'S-5', 'CUST-5', '3FA6P0HD4GR100005', 'CLOSED', DATE '2026-02-15', 190.00)
            """
        )
        findings = rule.run(conn, mid, _ctx(mid))
        assert {f.record_ref for f in findings} == {"STK-BAD-AVL", "STK-BAD-REC"}
        assert all(int(f.tier) == 3 and f.related_domains == ("inventory", "core", "service") for f in findings)

        cards = _insert_findings_and_route(conn, mid, findings)
        assert len(cards) == 2
        assert all(c["proposed"]["customer_repair_orders"] for c in cards)
    finally:
        close_workspace_db(mid)


def test_xd_skipped_recorded_as_info_never_silent_and_not_routed_to_review_queue():
    mid = f"xdskip_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    try:
        # With no inventory/GL/RO rows loaded, all 4 XD rules record XD_SKIPPED INFO findings
        result = run_deterministic_rules(conn, mid)
        skipped = [f for f in result["findings"] if f["rule_id"] == "XD_SKIPPED"]
        assert {f["record_ref"] for f in skipped} == {"XD_001", "XD_002", "XD_003", "XD_004"}
        assert all(f["severity"] == "INFO" and f["tier"] == 1 for f in skipped)

        conn.execute("UPDATE migrations SET current_step = 5 WHERE migration_id = ?", [mid])
        build_three_tier_review_queue(conn, mid)
        routed_skipped = conn.execute(
            "SELECT COUNT(*) FROM review_queue WHERE migration_id = ? AND rule_id = 'XD_SKIPPED'",
            [mid],
        ).fetchone()[0]
        assert routed_skipped == 0
    finally:
        close_workspace_db(mid)


def test_synthetic_bundle_cross_domain_faults_near_miss_and_hard_negatives(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    mid = f"xd_synth_{uuid4().hex[:8]}"
    conn = get_workspace_db(mid)
    try:
        ingest_synthetic_bundle(mid)
        asyncio.run(run_ai_mapping_all_tables(conn, mid))
        conn.execute("UPDATE mapping_proposals SET status = 'confirmed' WHERE migration_id = ?", [mid])
        run_deterministic_rules(conn, mid)
        run_customer_deduplication(conn, mid)
        build_three_tier_review_queue(conn, mid)

        rows = conn.execute(
            """
            SELECT rule_id, record_ref, tier, CAST(delta_amount AS VARCHAR), touches_money
            FROM validation_findings
            WHERE migration_id = ? AND domain = 'cross_domain' AND severity <> 'INFO'
            ORDER BY rule_id, record_ref
            """,
            [mid],
        ).fetchall()
        by_rule: dict[str, list[tuple]] = {}
        for r in rows:
            by_rule.setdefault(r[0], []).append(r)

        assert {r[1] for r in by_rule["XD_001"]} == {"STK-2010", "STK-2011"}
        xd2 = {r[1]: Decimal(r[3]) for r in by_rule["XD_002"]}
        assert xd2 == {"INV_GL_NEW": Decimal("1250.00"), "INV_GL_USED": Decimal("0.01")}
        assert [(r[1], Decimal(r[3])) for r in by_rule["XD_003"]] == [("INV_GL_FLOOR_PLAN", Decimal("500.00"))]
        assert {r[1] for r in by_rule["XD_004"]} == {"STK-2012", "STK-2013"}

        # Hard negatives STK-2014 (IN_RECON internal RO) and STK-2015 (trade-in prior RO) are present and unflagged.
        hn_stocks = {
            r[0]
            for r in conn.execute(
                "SELECT stock_number FROM inventory_units WHERE stock_number IN ('STK-2014', 'STK-2015')"
            ).fetchall()
        }
        assert hn_stocks == {"STK-2014", "STK-2015"}
        hn_ro_flags = conn.execute(
            """
            SELECT COUNT(*) FROM actionable_validation_findings
            WHERE migration_id = ? AND record_ref IN ('RO-8202', 'RO-8203')
            """,
            [mid],
        ).fetchone()[0]
        assert hn_ro_flags == 0

        evaluation = evaluate_migration(conn, mid)
        xd_metrics = evaluation["fault_detection"]["by_domain"]["cross_domain"]
        assert xd_metrics["recall"] == 1.0
        assert xd_metrics["precision"] == 1.0
        assert evaluation["fault_detection"]["xd_hard_negative_controls"] == {"total": 2, "passed": 2}
    finally:
        close_workspace_db(mid)
