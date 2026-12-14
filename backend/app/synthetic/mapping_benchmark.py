"""Multi-dialect mapping and downstream evaluation with labelled provenance."""

from collections import defaultdict
from decimal import Decimal
import argparse
import json
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.dedup import run_customer_deduplication
from app.services.ingestion import get_source_classifications, ingest_synthetic_bundle
from app.services.lexical_mapping import lexical_match_table
from app.services.materializer import DATE_FIELDS, INTEGER_FIELDS, MONEY_FIELDS, quote_identifier, transform
from app.services.transforms import NEW_HINT_FIELDS
from app.services.reconciliation import records
from app.services.rule_engine import run_deterministic_rules
from app.synthetic.dialects import DIALECTS, INJECTION_HEADER, generate_dialect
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
        SELECT legacy_table, COUNT(request_hash) FILTER (WHERE NOT skipped_ai_call) AS provider_calls, SUM(input_tokens) AS input_tokens,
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


def _header_detection_summary(conn, mid: str) -> dict:
    """Summarize pure header-vocab detection outcomes per ingested synthetic dialect."""
    rows = get_source_classifications(conn, mid)
    total = len(rows)
    detected = sum(1 for r in rows if r["verdict"] == "DETECTED")
    ambiguous = sum(1 for r in rows if r["verdict"] == "AMBIGUOUS")
    unrecognized = sum(1 for r in rows if r["verdict"] == "UNRECOGNIZED")
    return {
        "total_files": total,
        "detected": detected,
        "ambiguous": ambiguous,
        "unrecognized": unrecognized,
        "detection_rate": round(detected / total, 4) if total else 0.0,
    }


def _dialect_assignments(truth: dict) -> dict[str, str]:
    return {f"{leg}.csv": leg.replace("legacy_", "raw_", 1) for leg in truth["ground_truth_mappings"]}


async def evaluate_mapping(dialect, seed, variant, mode, repeats, input_price=None, output_price=None):
    original = settings.AI_MODE, settings.AI_MAPPING_VARIANT
    settings.AI_MODE = "fuzzy" if variant == "S0" else mode
    settings.AI_MAPPING_VARIANT = "S3" if variant == "S0" else variant
    observations, fingerprints = [], []
    detection_summary = None
    try:
        with TemporaryDirectory(prefix="migration-dialect-") as path:
            truth = generate_dialect(path, dialect, seed)
            assignments = _dialect_assignments(truth)
            for slot in range(repeats):
                mid = f"benchmark-{uuid4().hex}"
                conn = get_workspace_db(mid)
                try:
                    ingest_synthetic_bundle(mid, path, explicit_assignments=assignments)
                    if detection_summary is None:
                        detection_summary = _header_detection_summary(conn, mid)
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
    return {"dataset": dialect, "seed": seed, "system": variant, "header_detection": detection_summary,
            "runs": observations,
            "table_revision_rate": sum(e["revisions"] > 0 for e in events) / len(events) if events else None,
            "table_convergence_rate": sum(e["converged"] for e in events) / len(events) if events else None,
            "all_run_column_stability": stable / len(keys) if keys and len(fingerprints) >= 2 else None}


def evaluate_s4_offline(
    dialects: tuple[str, ...] | list[str] = DIALECTS,
    seeds: tuple[int, ...] | list[int] = (42, 43, 44),
    threshold: float | None = None,
) -> dict:
    """Measure S4 offline lexical coverage and confident-match precision without live AI calls."""
    cutoff = settings.LEXICAL_CONFIDENT_THRESHOLD if threshold is None else threshold
    per_run = []
    total_cols = total_resolved = total_correct = total_tables = total_skipped = total_sent = 0
    for dialect in dialects:
        for seed in seeds:
            mid = f"s4-offline-{dialect}-{seed}-{uuid4().hex[:8]}"
            with TemporaryDirectory(prefix="migration-s4-") as path:
                truth = generate_dialect(path, dialect, seed)
                conn = get_workspace_db(mid)
                try:
                    ingest_synthetic_bundle(mid, path, explicit_assignments=_dialect_assignments(truth))
                    det = _header_detection_summary(conn, mid)
                    run_cols = run_resolved = run_correct = run_tables = run_skipped = run_sent = 0
                    for leg_table, col_map in truth["ground_truth_mappings"].items():
                        raw_table = leg_table.replace("legacy_", "raw_", 1)
                        res = lexical_match_table(raw_table, col_map.keys(), threshold=cutoff, conn=conn)
                        run_tables += 1
                        run_cols += len(col_map)
                        run_resolved += len(res.resolved)
                        run_sent += len(res.unresolved)
                        if not res.unresolved:
                            run_skipped += 1
                        for match in res.resolved:
                            exp_col = col_map[match.legacy_column]
                            exp_target = (
                                None
                                if exp_col == "quarantined"
                                else ("gl_journals" if exp_col == "entry_date" else TARGET_TABLES[leg_table])
                            )
                            if exp_col != "quarantined" and match.target_table == exp_target and match.target_column == exp_col:
                                run_correct += 1
                    per_run.append({
                        "dataset": dialect,
                        "seed": seed,
                        "header_detection": det,
                        "total_columns": run_cols,
                        "lexical_resolved": run_resolved,
                        "columns_sent_to_ai": run_sent,
                        "lexical_coverage": round(run_resolved / run_cols, 4) if run_cols else 0.0,
                        "confident_precision": round(run_correct / run_resolved, 4) if run_resolved else None,
                        "correct_lexical": run_correct,
                        "tables_total": run_tables,
                        "tables_skipped_ai": run_skipped,
                    })
                    total_cols += run_cols
                    total_resolved += run_resolved
                    total_correct += run_correct
                    total_tables += run_tables
                    total_skipped += run_skipped
                    total_sent += run_sent
                finally:
                    close_workspace_db(mid)
    return {
        "variant": "S4",
        "threshold": cutoff,
        "live_measured": False,
        "live_accuracy": None,
        "note": "Offline lexical coverage and confident-match precision only; live S4 AI accuracy is not measured.",
        "overall": {
            "total_columns": total_cols,
            "lexical_resolved": total_resolved,
            "columns_sent_to_ai": total_sent,
            "lexical_coverage": round(total_resolved / total_cols, 4) if total_cols else 0.0,
            "confident_precision": round(total_correct / total_resolved, 4) if total_resolved else None,
            "correct_lexical": total_correct,
            "tables_total": total_tables,
            "tables_skipped_ai": total_skipped,
        },
        "runs": per_run,
    }


def _cli() -> None:
    parser = argparse.ArgumentParser(description="Offline mapping benchmark runner.")
    parser.add_argument("--variant", choices=("S0", "S1", "S2", "S3", "S4"), default="S4")
    parser.add_argument("--dialects", choices=DIALECTS, nargs="+", default=list(DIALECTS))
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44])
    parser.add_argument("--threshold", type=float, default=None)
    args = parser.parse_args()
    if args.variant == "S4":
        print(json.dumps(evaluate_s4_offline(args.dialects, args.seeds, args.threshold), indent=2))
        return
    import asyncio
    results = [asyncio.run(evaluate_mapping(d, s, args.variant, "recorded", 1)) for d in args.dialects for s in args.seeds]
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    _cli()
