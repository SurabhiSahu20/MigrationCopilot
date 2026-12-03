from conftest import confirm_fixture_mappings
import os
import json
import pytest
from app.db.duckdb_manager import get_workspace_db, close_workspace_db
from app.services.ingestion import ingest_synthetic_bundle
from app.services.dedup import run_customer_deduplication

def test_customer_deduplication_f1_score():
    migration_id = "test_dedup_mig_01"
    conn = get_workspace_db(migration_id)
    
    # 1. Ingest synthetic data
    ingest_synthetic_bundle(migration_id)
    confirm_fixture_mappings(conn, migration_id)
    
    # 2. Run deduplication
    result = run_customer_deduplication(conn, migration_id)
    assert result["total_unified_customers"] > 0
    assert result["clusters_formed"] > 0

    # 3. Read ground truth duplicate pairs from manifest
    manifest_path = os.path.join(os.path.dirname(__file__), "..", "synthetic_exports", "ground_truth_manifest.json")
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    
    ground_truth_pairs = set()
    for p in manifest["injected_flaws"]["duplicate_customer_pairs"]:
        pair = tuple(sorted([p["source_1"], p["source_2"]]))
        ground_truth_pairs.add(pair)
        
    hard_negatives = set()
    for hn in manifest["injected_flaws"]["hard_negative_customer_pairs"]:
        hard_negatives.add(tuple(sorted([hn["cust1"], hn["cust2"]])))

    # 4. Extract predicted pairs from merge_lineage
    lineage_rows = conn.execute("""
        SELECT unified_customer_id, legacy_customer_id
        FROM merge_lineage
    """).fetchall()
    
    clusters = {}
    for uid, lid in lineage_rows:
        clusters.setdefault(uid, []).append(lid)
        
    predicted_pairs = set()
    for uid, members in clusters.items():
        if len(members) > 1:
            for i in range(len(members)):
                for j in range(i + 1, len(members)):
                    pair = tuple(sorted([members[i], members[j]]))
                    predicted_pairs.add(pair)

    # 5. Compute Precision, Recall, F1
    true_positives = len(predicted_pairs & ground_truth_pairs)
    false_positives = len(predicted_pairs - ground_truth_pairs)
    false_negatives = len(ground_truth_pairs - predicted_pairs)

    precision = true_positives / (true_positives + false_positives) if (true_positives + false_positives) > 0 else 0.0
    recall = true_positives / (true_positives + false_negatives) if (true_positives + false_negatives) > 0 else 0.0
    f1 = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0

    print(f"\nDedup Benchmark: TP={true_positives}, FP={false_positives}, FN={false_negatives}")
    print(f"Precision: {precision:.4f}, Recall: {recall:.4f}, F1: {f1:.4f}")

    assert f1 >= 0.90, f"F1 score {f1:.4f} is below target threshold 0.90"
    
    # 6. Verify hard negatives were NOT merged
    for hn in hard_negatives:
        assert hn not in predicted_pairs, f"Hard negative pair {hn} was improperly merged!"

    # 7. Verify deposit-bearing merges are forced to Tier 3
    t3_money_clusters = conn.execute("""
        SELECT COUNT(*)
        FROM customers_unified
        WHERE (customer_deposit > 0 OR balance_due > 0) AND tier != 3
    """).fetchone()[0]
    assert t3_money_clusters == 0, "Any customer record with deposit or balance must be forced to Tier 3 per RULE_MONEY_007"

    # 8. Step-Order check: Verify repair orders received unified_customer_id
    linked_ros = conn.execute("""
        SELECT COUNT(*)
        FROM repair_orders
        WHERE unified_customer_id IS NOT NULL
    """).fetchone()[0]
    assert linked_ros > 0, "Repair orders must have unified_customer_id populated post-dedup"

    close_workspace_db(migration_id)
