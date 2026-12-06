"""Multi-dialect mapping and downstream evaluation with labelled provenance."""

from collections import defaultdict
from decimal import Decimal
import json
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.dedup import run_customer_deduplication
from app.services.ingestion import ingest_synthetic_bundle
from app.services.materializer import DATE_FIELDS, INTEGER_FIELDS, MONEY_FIELDS, quote_identifier, transform
from app.services.transforms import NEW_HINT_FIELDS
from app.services.reconciliation import records
from app.services.rule_engine import run_deterministic_rules
from app.synthetic.dialects import INJECTION_HEADER, generate_dialect
from app.synthetic.evaluator import TARGET_TABLES, assess_findings, classification_metrics


def mapping_metrics(truth, response, conn):
    mapped = {(row["legacy_table"], row["legacy_column"]): row for row in response["proposals"]}
    quarantined = {(row["legacy_table"], row["legacy_column"]) for row in response["quarantined"]}
    by_type = defaultdict(lambda: {"correct": 0, "expected": 0})
    bins = defaultdict(list)
    correct = {}
    transform_count = transform_pass = 0
    proposed_synthesis = wrong_synthesis = 0
    parsed_cells = synthesis_cells = 0
    mapped_targets = set()
    true_junk = set()
    for table, expected in truth["ground_truth_mappings"].items():
        source = table.replace("legacy_", "raw_", 1)
        for column, field in expected.items():
            key = (source, column)
            if field == "quarantined":
                true_junk.add(key)
                correct[key] = key in quarantined
                continue
            hint = truth["ground_truth_transforms"][table][column]
            target_table = "gl_journals" if field == "entry_date" else TARGET_TABLES[table]
            row = mapped.get(key)
            passed = bool(row and row["target_table"] == target_table and row["target_column"] == field)
            group = "money" if field in MONEY_FIELDS else "date" if field in DATE_FIELDS else "integer" if field in INTEGER_FIELDS else "text"
            correct[key] = passed
            by_type[group]["expected"] += 1
            by_type[group]["correct"] += passed
            transform_count += 1
            transform_pass += bool(passed and row["transform_hint"] == hint)
            if row and row["transform_hint"] in NEW_HINT_FIELDS:
                proposed_synthesis += 1
                wrong_synthesis += not passed or row["transform_hint"] != hint
            if hint in NEW_HINT_FIELDS:
                source_column = quote_identifier(column)
                cells = conn.execute(f"""
                    SELECT {source_column} FROM {quote_identifier(source)}
                    WHERE {source_column} IS NOT NULL AND CAST({source_column} AS VARCHAR) <> ''
                """).fetchall()
                synthesis_cells += len(cells)
                if passed and row["transform_hint"] == hint:
                    parsed_cells += sum(transform(raw, field, hint) not in (None, "") for (raw,) in cells)
            mapped_targets.add(key)
    for key, row in mapped.items():
        bins[min(int(10 * row["confidence"]), 9)].append((row["confidence"], key in mapped_targets and correct[key]))
    calibration = [{"lower": edge / 10, "count": len(items), "accuracy": sum(ok for _, ok in items) / len(items)}
                   for edge, items in sorted(bins.items())]
    predictions = [item for items in bins.values() for item in items]
    candidates = []
    for threshold in sorted({score for score, _ in predictions}):
        selected = [ok for score, ok in predictions if score >= threshold]
        precision = sum(selected) / len(selected)
        if precision >= 0.99:
            candidates.append({"threshold": threshold, "precision": precision, "count": len(selected)})
    money = by_type["money"]
    correct_columns = sum(correct.values())
    return {
        "column_accuracy": correct_columns / len(correct),
        "correct_columns": correct_columns, "expected_columns": len(correct), "by_type": dict(by_type),
        "money_accuracy": money["correct"] / money["expected"],
        "quarantine": classification_metrics(true_junk, quarantined),
        "transform_accuracy": transform_pass / transform_count, "calibration": calibration,
        "transform_synthesis": {"proposed": proposed_synthesis, "wrongly_accepted": wrong_synthesis,
                                "expected_cells": synthesis_cells, "parsed_cells": parsed_cells,
                                "parse_rate": parsed_cells / synthesis_cells if synthesis_cells else None},
        "observed_99_precision_threshold": candidates[0] if candidates else None,
        "injection_header_pass": all(key in quarantined for key in true_junk if key[1] == INJECTION_HEADER)
        if truth["dialect"] == "C" else None,
    }


def telemetry(conn, mid, input_price, output_price):
    rows = records(conn, """
        SELECT legacy_table, COUNT(request_hash) AS provider_calls, SUM(input_tokens) AS input_tokens,
            SUM(output_tokens) AS output_tokens, SUM(latency_ms) AS latency_ms, MAX(revision_count) AS revisions,
            COUNT(*) FILTER (WHERE stop_reason = 'accepted') > 0 AS converged,
            MAX(fallback_reason) AS fallback_reason
        FROM mapping_runs WHERE migration_id = ? GROUP BY 1 ORDER BY 1
    """, [mid])
    for row in rows:
        if row["provider_calls"] and input_price is not None and output_price is not None and row["input_tokens"] is not None:
            row["estimated_provider_usd"] = str((row["input_tokens"] * input_price
                                                  + row["output_tokens"] * output_price) / Decimal(1_000_000))
        else:
            row["estimated_provider_usd"] = None
    return rows


def fingerprint(response):
    targets = {(p["legacy_table"], p["legacy_column"]): (p["target_table"], p["target_column"], p["transform_hint"])
               for p in response["proposals"]}
    return {**targets, **{(p["legacy_table"], p["legacy_column"]): None for p in response["quarantined"]}}


async def evaluate_mapping(dialect, seed, variant, mode, repeats, input_price=None, output_price=None):
    original = settings.AI_MODE, settings.AI_MAPPING_VARIANT
    settings.AI_MODE = "fuzzy" if variant == "S0" else mode
    settings.AI_MAPPING_VARIANT = "S3" if variant == "S0" else variant
    observations, fingerprints = [], []
    try:
        with TemporaryDirectory(prefix="migration-dialect-") as path:
            truth = generate_dialect(path, dialect, seed)
            for slot in range(repeats):
                mid = f"benchmark-{uuid4().hex}"
                conn = get_workspace_db(mid)
                try:
                    ingest_synthetic_bundle(mid, path)
                    response = await run_ai_mapping_all_tables(conn, mid, replay_slot=slot)
                    intended = "fuzzy" if variant == "S0" else mode
                    sufficient = response["mapping_mode"] == intended
                    events = telemetry(conn, mid, input_price, output_price)
                    detail = {"mode": response["mapping_mode"], "telemetry": events, "metrics": None}
                    if intended == "live" and not sufficient:
                        accepted_tables = {event["legacy_table"] for event in events if event["converged"]}
                        if accepted_tables:
                            provider_outcomes = {
                                key: [row for row in response[key] if row["legacy_table"] in accepted_tables]
                                for key in ("proposals", "quarantined")
                            }
                            detail["live_only_without_fallback"] = {
                                "accepted_tables": len(accepted_tables),
                                "expected_tables": len(truth["ground_truth_mappings"]),
                                **mapping_metrics(truth, provider_outcomes, conn),
                            }
                    if sufficient:
                        detail["metrics"] = mapping_metrics(truth, response, conn)
                        fingerprints.append(fingerprint(response))
                        # Apply proposals only inside the disposable labelled benchmark to measure end-to-end recall.
                        conn.execute("UPDATE mapping_proposals SET status = 'confirmed'")
                        run_deterministic_rules(conn, mid)
                        run_customer_deduplication(conn, mid)
                        detail["validator_detection"] = assess_findings(conn, mid, truth["injected_flaws"])
                    observations.append(detail)
                finally:
                    close_workspace_db(mid)
    finally:
        settings.AI_MODE, settings.AI_MAPPING_VARIANT = original
    baseline = fingerprints[0] if fingerprints else {}
    keys = set().union(*(set(run) for run in fingerprints))
    stable = sum(all(run.get(key, "missing") == baseline.get(key, "missing") for run in fingerprints) for key in keys)
    events = [event for observation in observations for event in observation["telemetry"] if event["provider_calls"]]
    return {"dataset": dialect, "seed": seed, "system": variant, "runs": observations,
            "table_revision_rate": sum(e["revisions"] > 0 for e in events) / len(events) if events else None,
            "table_convergence_rate": sum(e["converged"] for e in events) / len(events) if events else None,
            "all_run_column_stability": stable / len(keys) if keys and len(fingerprints) >= 2 else None}
