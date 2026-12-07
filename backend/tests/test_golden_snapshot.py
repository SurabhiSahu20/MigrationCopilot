from collections import defaultdict
from decimal import Decimal
import itertools
import json
from pathlib import Path
import sys

_TESTS_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _TESTS_DIR.parent
for _path in (_BACKEND_DIR, _TESTS_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from conftest import confirm_fixture_mappings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.services.dedup import run_customer_deduplication
from app.services.ingestion import ingest_synthetic_bundle
from app.services.reconciliation import reconcile
from app.services.router import build_three_tier_review_queue
from app.services.rule_engine import run_deterministic_rules

GOLDEN_PATH = _TESTS_DIR / "golden" / "seed42.json"


def capture_seed42_snapshot() -> dict:
    """Run the full seed-42 cached pipeline and return deterministic golden outputs."""
    migration_id = "golden_seed42"
    close_workspace_db(migration_id)
    conn = get_workspace_db(migration_id)
    try:
        ingest_synthetic_bundle(migration_id)
        confirm_fixture_mappings(conn, migration_id)
        run_deterministic_rules(conn, migration_id)
        run_customer_deduplication(conn, migration_id)
        routing = build_three_tier_review_queue(conn, migration_id)
        rec = reconcile(conn, migration_id)

        findings = sorted(
            [
                rule_id,
                entity_table,
                record_ref,
                int(tier),
                f"{Decimal(delta_amount or 0):.2f}",
            ]
            for rule_id, entity_table, record_ref, tier, delta_amount in conn.execute(
                """
                SELECT rule_id, entity_table, record_ref, tier, delta_amount
                FROM validation_findings
                WHERE migration_id = ? AND severity <> 'INFO'
                """,
                [migration_id],
            ).fetchall()
        )

        clusters = defaultdict(list)
        for uid, src_table, legacy_id in conn.execute(
            """
            SELECT unified_customer_id, legacy_source_table, legacy_customer_id
            FROM merge_lineage
            """
        ).fetchall():
            clusters[uid].append(f"{src_table}:{legacy_id}")

        merge_lineage_pairs = sorted(
            [a, b]
            for members in clusters.values()
            for a, b in itertools.combinations(sorted(members), 2)
        )

        routed_tier_counts = {
            "tier1": int(routing["tier1_auto_applied_count"]),
            "tier2": int(routing["tier2_queue_count"]),
            "tier3": int(routing["tier3_queue_count"]),
        }

        return {
            "findings": findings,
            "control_totals": rec.control_totals,
            "merge_lineage_pairs": merge_lineage_pairs,
            "routed_tier_counts": routed_tier_counts,
        }
    finally:
        close_workspace_db(migration_id)


def test_seed42_golden_snapshot():
    expected = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    actual = capture_seed42_snapshot()
    assert actual["findings"] == expected["findings"]
    assert actual["control_totals"] == expected["control_totals"]
    assert actual["merge_lineage_pairs"] == expected["merge_lineage_pairs"]
    assert actual["routed_tier_counts"] == expected["routed_tier_counts"]


if __name__ == "__main__":
    GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_PATH.write_text(json.dumps(capture_seed42_snapshot(), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {GOLDEN_PATH}")
