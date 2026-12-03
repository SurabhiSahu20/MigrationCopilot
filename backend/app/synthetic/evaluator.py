"""Compare a migration's recorded pipeline output with synthetic fixture labels."""

from collections import defaultdict
from itertools import combinations
import json

TARGET_TABLES = {
    "legacy_customers_sales": "customers_unified",
    "legacy_customers_service": "customers_unified",
    "legacy_customers_accounting": "customers_unified",
    "legacy_vehicles": "vehicles",
    "legacy_repair_orders": "repair_orders",
    "legacy_ro_lines": "ro_lines",
    "legacy_gl_journals": "gl_journal_lines",
}
FAULT_LABELS = {
    "invalid_vins": ("RULE_VIN_001", "vehicles", "vin"),
    "odometer_rollbacks": ("RULE_ODO_002", "repair_orders", "ro_num"),
    "broken_ro_totals": ("RULE_RO_003", "repair_orders", "ro_num"),
    "unbalanced_gl_journals": ("RULE_GL_004", "gl_journals", "jrnl_id"),
    "orphaned_open_ros": ("RULE_FK_005_PRE", "repair_orders", "ro_num"),
    "non_iso_dates": ("RULE_TYPE_006", "repair_orders", "ro_num"),
}
TARGETS = {"mapping_accuracy": 0.90, "precision": 0.95, "recall": 1.0, "dedup_f1": 0.90}


class EvaluationUnavailable(ValueError):
    """The workspace does not yet have a comparable synthetic run."""


def classification_metrics(expected, observed):
    true_positives = len(expected & observed)
    false_positives = len(observed - expected)
    false_negatives = len(expected - observed)
    precision = true_positives / len(observed) if observed else 0.0
    recall = true_positives / len(expected) if expected else 0.0
    denominator = 2 * true_positives + false_positives + false_negatives
    return {
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "precision": precision,
        "recall": recall,
        "f1": 2 * true_positives / denominator if denominator else 0.0,
    }


def assess_mapping(ground_truth, mapping_run):
    expected = {}
    for legacy_table, columns in ground_truth.items():
        table_name = f"raw_{legacy_table.removeprefix('legacy_')}"
        for column, target in columns.items():
            if target == "quarantined":
                expected[table_name, column] = None
                continue
            target_table = ("gl_journals" if legacy_table == "legacy_gl_journals" and column == "POST_DT"
                            else TARGET_TABLES[legacy_table])
            expected[table_name, column] = (target_table, target)

    results = defaultdict(list)
    for proposal in mapping_run["proposals"]:
        key = (proposal["legacy_table"], proposal["legacy_column"])
        results[key].append((proposal["target_table"], proposal["target_column"]))
    for quarantine in mapping_run["quarantined"]:
        results[quarantine["legacy_table"], quarantine["legacy_column"]].append(None)

    full_name_split = any(
        row["legacy_table"] == "raw_customers_service" and row["legacy_column"] == "FULL_NM"
        and row["transform_hint"] == "split_full_name" for row in mapping_run["proposals"]
    )

    def correct(key):
        return results.get(key) == [expected[key]] and (
            key != ("raw_customers_service", "FULL_NM") or full_name_split
        )

    correct_count = sum(correct(key) for key in expected)
    unexpected_count = len(results.keys() - expected.keys())
    return {
        "accuracy": correct_count / (len(expected) + unexpected_count),
        "correct_fields": correct_count,
        "expected_fields": len(expected),
        "unexpected_fields": unexpected_count,
        "mismatches": [{"legacy_table": table, "legacy_column": column}
                       for table, column in sorted(expected) if not correct((table, column))],
    }


def assess_findings(conn, migration_id, flaws):
    expected = {
        (rule, table, str(item[key]))
        for category, (rule, table, key) in FAULT_LABELS.items() for item in flaws[category]
    }
    # Pre- and post-dedup validation can report the same missing customer link.
    # Count a newly detected post-dedup orphan independently of the earlier checks.
    observed = set(conn.execute("""
        SELECT f.rule_id, f.entity_table, f.record_ref
        FROM actionable_validation_findings f
        WHERE f.migration_id = ?
    """, [migration_id]).fetchall())
    result = classification_metrics(expected, observed)
    result["by_rule"] = [
        {"rule_id": rule, **classification_metrics(
            {item for item in expected if item[0] == rule},
            {item for item in observed if item[0] == rule},
        )}
        for rule in sorted({item[0] for item in expected | observed})
    ]
    x_vins = {item["vin"] for item in flaws["hard_negative_vins_x"]}
    incorrectly_flagged = {ref for rule, table, ref in observed if rule == "RULE_VIN_001" and table == "vehicles"}
    verified_vins = {vin for (vin,) in conn.execute("SELECT vin FROM vehicles WHERE vin_valid").fetchall()}
    result["check_digit_x_controls"] = {
        "total": len(x_vins), "passed": len((x_vins & verified_vins) - incorrectly_flagged),
    }
    return result


def assess_dedup(conn, flaws):
    expected = {tuple(sorted((pair["source_1"], pair["source_2"])))
                for pair in flaws["duplicate_customer_pairs"]}
    hard_negatives = {tuple(sorted((pair["cust1"], pair["cust2"])))
                      for pair in flaws["hard_negative_customer_pairs"]}
    clusters = defaultdict(set)
    for unified, legacy in conn.execute("SELECT unified_customer_id, legacy_customer_id FROM merge_lineage").fetchall():
        clusters[unified].add(legacy)
    # Score the dedup detector's proposed clusters independently of later controller approval.
    observed = {pair for members in clusters.values() for pair in combinations(sorted(members), 2)}
    result = classification_metrics(expected, observed)
    represented = set().union(*clusters.values())
    result["same_surname_phone_controls"] = {
        "total": len(hard_negatives),
        "passed": sum(first in represented and second in represented for first, second in hard_negatives - observed),
    }
    return result


def evaluate_migration(conn, migration_id):
    step, stale, manifest, mode, mapping_run = conn.execute("""
        SELECT current_step, stale_from_step, synthetic_manifest, mapping_mode, mapping_benchmark
        FROM migrations WHERE migration_id = ?
    """, [migration_id]).fetchone()
    if manifest is None:
        raise EvaluationUnavailable("Load the built-in synthetic bundle to evaluate against its ground truth.")
    if step < 5 or (stale is not None and stale <= 5) or mapping_run is None:
        raise EvaluationUnavailable("Run mapping, validation, and deduplication on the synthetic bundle first.")

    fixture = json.loads(manifest)
    flaws = fixture["injected_flaws"]
    mapping = assess_mapping(fixture["ground_truth_mappings"], json.loads(mapping_run))
    fault = assess_findings(conn, migration_id, flaws)
    dedup = assess_dedup(conn, flaws)
    metrics = {"mapping_accuracy": mapping["accuracy"], "precision": fault["precision"],
               "recall": fault["recall"], "dedup_f1": dedup["f1"]}
    return {
        "migration_id": migration_id,
        "dataset": {"seed": fixture["seed"], "total_records": fixture["total_records"]},
        "mapping_mode": mode,
        **metrics,
        "targets": TARGETS,
        "meets_targets": {metric: score >= TARGETS[metric] for metric, score in metrics.items()},
        "mapping": mapping,
        "fault_detection": fault,
        "deduplication": dedup,
    }
