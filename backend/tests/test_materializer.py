from conftest import confirm_fixture_mappings

from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.services.dedup import run_customer_deduplication
from app.services.ingestion import ingest_synthetic_bundle
from app.services.materializer import quote_identifier
from app.services.reconciliation import reconcile
from app.services.router import build_three_tier_review_queue
from app.services.rule_engine import run_deterministic_rules


def test_renamed_reordered_fields_preserve_pipeline_results():
    def pipeline(mid, renamed):
        ingest_synthetic_bundle(mid)
        conn = get_workspace_db(mid)
        try:
            confirm_fixture_mappings(conn, mid)
            if renamed:
                columns = conn.execute("""
                    SELECT table_name, list(column_name ORDER BY ordinal_position DESC)
                    FROM information_schema.columns WHERE starts_with(table_name, 'raw_') GROUP BY table_name
                """).fetchall()
                for table, names in columns:
                    select = []
                    for name in names:
                        alias = "other_" + name
                        select.append(f'{quote_identifier(name)} AS {quote_identifier(alias)}')
                        for relation in ("mapping_proposals", "quarantined_columns"):
                            conn.execute(f"UPDATE {relation} SET legacy_column = ? WHERE legacy_table = ? AND legacy_column = ?",
                                         [alias, table, name])
                    conn.execute(f'CREATE OR REPLACE TABLE {quote_identifier(table)} AS SELECT {", ".join(select)} FROM {quote_identifier(table)}')
                conn.execute("""
                    UPDATE raw_repair_orders SET other_RO_AMT_TOT = '$' || other_RO_AMT_TOT;
                    UPDATE mapping_proposals SET transform_hint = 'strip_currency' WHERE legacy_column = 'other_RO_AMT_TOT';
                    DELETE FROM mapping_proposals WHERE legacy_column = 'other_BAL_OWED';
                """)
                conn.execute("""
                    INSERT INTO quarantined_columns (quarantine_id, migration_id, legacy_table, legacy_column, reason,
                        sample_pattern, resolution_status, resolved_target)
                    VALUES ('manual', ?, 'raw_repair_orders', 'other_BAL_OWED', 'Verified by specialist',
                        'decimal', 'MAPPED_MANUALLY', 'repair_orders.balance_due')
                """, [mid])
            run_deterministic_rules(conn, mid)
            findings = conn.execute("""
                SELECT rule_id, entity_table, record_ref, delta_amount, expected_value
                FROM validation_findings ORDER BY ALL
            """).fetchall()
            run_customer_deduplication(conn, mid)
            clusters = conn.execute("""
                SELECT unified_customer_id, legacy_customer_id, legacy_source_table, match_score
                FROM merge_lineage ORDER BY ALL
            """).fetchall()
            build_three_tier_review_queue(conn, mid)
            report = reconcile(conn, mid)
            assert not report.blockers
            return findings, clusters, report.control_totals
        finally:
            close_workspace_db(mid)

    assert pipeline("projection_original", False) == pipeline("projection_renamed", True)


def test_unapproved_money_remains_a_release_blocker():
    mid = "projection_unapproved"
    ingest_synthetic_bundle(mid)
    conn = get_workspace_db(mid)
    try:
        confirm_fixture_mappings(conn, mid)
        conn.execute("UPDATE mapping_proposals SET status = 'needs_review' WHERE target_column = 'ro_total'")
        run_deterministic_rules(conn, mid)
        assert conn.execute("SELECT COUNT(ro_total) FROM repair_orders").fetchone() == (0,)
        assert not reconcile(conn, mid).summary()["can_release"]
        assert any(item["code"] == "UNAPPROVED_MONEY_COLUMNS" for item in reconcile(conn, mid).blockers)
    finally:
        close_workspace_db(mid)
