"""Compare a migration's recorded pipeline output with synthetic fixture labels."""

from collections import defaultdict
from itertools import combinations
import json

from app.domains import ordered_packs
from app.domains.cross_domain import CROSS_DOMAIN_RULES

TARGET_TABLES = {
    "legacy_customers_sales": "customers_unified",
    "legacy_customers_service": "customers_unified",
    "legacy_customers_accounting": "customers_unified",
    "legacy_vehicles": "vehicles",
    "legacy_inventory": "inventory_units",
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
    "inventory_duplicate_stocks": ("INV_001", "inventory_units", "stock_number"),
    "inventory_invalid_vins": ("INV_002", "inventory_units", "stock_number"),
    "inventory_negative_costs": ("INV_003", "inventory_units", "stock_number"),
    "inventory_missing_sold_dates": ("INV_004", "inventory_units", "stock_number"),
    "inventory_floor_plan_over_cost": ("INV_005", "inventory_units", "stock_number"),
    "inventory_unmapped_statuses": ("INV_STATUS_UNMAPPED", "inventory_units", "stock_number"),
    "xd_missing_master_vins": ("XD_001", "inventory_units", "stock_number"),
    "xd_inventory_gl_mismatches": ("XD_002", "inventory_units", "record_ref"),
    "xd_floor_plan_gl_mismatches": ("XD_003", "inventory_units", "record_ref"),
    "xd_customer_owned_available": ("XD_004", "inventory_units", "stock_number"),
}
TARGETS = {"mapping_accuracy": 0.90, "precision": 0.95, "recall": 1.0, "dedup_f1": 0.90}


def _rule_domains() -> dict[str, str]:
    mapping = {
        rule.rule_id: pack.name
        for pack in ordered_packs()
        for rule in pack.rules
    }
    for rule in CROSS_DOMAIN_RULES:
        mapping[rule.rule_id] = "cross_domain"
    mapping.update({
        "RULE_FK_005_CLOSED": "service",
        "RULE_FK_005_POST": "service",
        "XD_SKIPPED": "cross_domain",
    })
    return mapping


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
        for category, (rule, table, key) in FAULT_LABELS.items() for item in flaws.get(category, [])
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
    rule_domains = _rule_domains()
    domain_order = [p.name for p in ordered_packs()] + ["cross_domain"]
    present_domains = {rule_domains.get(item[0], "core") for item in expected | observed}
    result["by_domain"] = {
        dom: classification_metrics(
            {item for item in expected if rule_domains.get(item[0], "core") == dom},
            {item for item in observed if rule_domains.get(item[0], "core") == dom},
        )
        for dom in domain_order
        if dom in present_domains
    }
    result["cross_domain"] = result["by_domain"].get(
        "cross_domain", classification_metrics(set(), set())
    )
    x_vins = {item["vin"] for item in flaws["hard_negative_vins_x"]}
    incorrectly_flagged = {ref for rule, table, ref in observed if rule == "RULE_VIN_001" and table == "vehicles"}
    verified_vins = {vin for (vin,) in conn.execute("SELECT vin FROM vehicles WHERE vin_valid").fetchall()}
    result["check_digit_x_controls"] = {
        "total": len(x_vins), "passed": len((x_vins & verified_vins) - incorrectly_flagged),
    }
    xd_hn = {item["stock_number"] for item in flaws.get("xd_hard_negatives", [])}
    xd004_flagged = {ref for rule, table, ref in observed if rule == "XD_004" and table == "inventory_units"}
    present_inv = {stk for (stk,) in conn.execute("SELECT stock_number FROM inventory_units").fetchall()}
    result["xd_hard_negative_controls"] = {
        "total": len(xd_hn), "passed": len((xd_hn & present_inv) - xd004_flagged),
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
