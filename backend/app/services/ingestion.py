"""Ingestion service loading CSV/XLSX legacy DMS exports into in-memory DuckDB raw_* tables."""

from dataclasses import asdict
import os
import json
import re
import csv
import io
import uuid
from typing import Dict, List, Any, Optional
import pandas as pd
import duckdb
from app.db.duckdb_manager import get_workspace_db
from app.synthetic.generator import generate_synthetic_bundle
from app.services.materializer import quote_identifier
from app.services.upload_classification import (
    ClassificationOutcome,
    classify_columns,
    parse_upload_with_metadata,
)
from fastapi import HTTPException

def sanitize_identifier(name: str) -> str:
    """Sanitize table and column names to safe SQL identifiers."""
    cleaned = re.sub(r'[^A-Za-z0-9_]', '_', name.strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"col_{cleaned}"
    return cleaned

def map_filename_to_raw_table(filename: str) -> str:
    """Map legacy filename to standardized raw_* table name."""
    lower = filename.lower()
    if "sales" in lower and "cust" in lower:
        return "raw_customers_sales"
    elif "serv" in lower and "cust" in lower:
        return "raw_customers_service"
    elif "acct" in lower or "accounting" in lower:
        return "raw_customers_accounting"
    elif "veh" in lower:
        return "raw_vehicles"
    elif "inv" in lower:
        return "raw_inventory"
    elif "line" in lower:
        return "raw_ro_lines"
    elif "repair" in lower or "ro" in lower:
        return "raw_repair_orders"
    elif "gl" in lower or "journal" in lower:
        return "raw_gl_journals"
    else:
        base = os.path.splitext(os.path.basename(filename))[0]
        return f"raw_{sanitize_identifier(base)}"

def ingest_dataframe_to_raw_table(
    conn: duckdb.DuckDBPyConnection,
    df: pd.DataFrame,
    table_name: str
) -> Dict[str, Any]:
    """Ingest a pandas DataFrame into a DuckDB raw_* table as all VARCHAR columns with _raw_row_num."""
    # Ensure all columns are string/varchar to prevent parse drop at raw ingest time
    sanitized_cols = [sanitize_identifier(col) for col in df.columns]
    if len({column.lower() for column in sanitized_cols}) != len(sanitized_cols):
        raise HTTPException(422, "Column names collide after normalization.")
    df.columns = sanitized_cols
    
    # Fill NaN with empty string and cast everything to str
    df_str = df.fillna("").astype(str)
    
    # If _raw_row_num is not present, add it
    if "_raw_row_num" not in df_str.columns:
        df_str.insert(0, "_raw_row_num", [str(i + 1) for i in range(len(df_str))])
    
    table = quote_identifier(table_name)
    conn.register("df_temp", df_str)
    try:
        cols = ", ".join(f"CAST({quote_identifier(col)} AS VARCHAR) AS {quote_identifier(col)}"
                         for col in df_str.columns)
        conn.execute(f"CREATE TABLE {table} AS SELECT {cols} FROM df_temp")
    finally:
        conn.unregister("df_temp")

    row_count = conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
    return {
        "table_name": table_name,
        "row_count": row_count,
        "columns": list(df_str.columns)
    }

def ingest_csv_content(
    conn: duckdb.DuckDBPyConnection,
    content: bytes,
    table_name: str
) -> Dict[str, Any]:
    """Ingest CSV bytes into a raw_* DuckDB table."""
    text_stream = io.StringIO(content.decode("utf-8", errors="replace"))
    df = pd.read_csv(text_stream, dtype=str)
    return ingest_dataframe_to_raw_table(conn, df, table_name)

def ingest_excel_content(
    conn: duckdb.DuckDBPyConnection,
    content: bytes,
    table_name: str
) -> Dict[str, Any]:
    """Ingest XLSX bytes into a raw_* DuckDB table."""
    excel_stream = io.BytesIO(content)
    df = pd.read_excel(excel_stream, dtype=str)
    return ingest_dataframe_to_raw_table(conn, df, table_name)

def get_staged_tables(conn: duckdb.DuckDBPyConnection) -> List[Dict[str, Any]]:
    """Retrieve metadata for all staged raw_* tables."""
    tables_result = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'raw_%' ORDER BY table_name"
    ).fetchall()
    
    staged = []
    for (t_name,) in tables_result:
        row_count = conn.execute(f'SELECT COUNT(*) FROM "{t_name}"').fetchone()[0]
        cols = [c[0] for c in conn.execute(f'SELECT column_name FROM information_schema.columns WHERE table_name = ?', [t_name]).fetchall()]
        staged.append({
            "table_name": t_name,
            "row_count": row_count,
            "columns": cols
        })
    return staged

def next_unassigned_table_name(occupied: set[str]) -> str:
    """Return the next unused raw_unassigned_<n> staging table name."""
    index = 1
    while f"raw_unassigned_{index}" in occupied:
        index += 1
    return f"raw_unassigned_{index}"


def record_source_classification(
    conn: duckdb.DuckDBPyConnection,
    migration_id: str,
    *,
    file_name: str,
    staging_table: str,
    outcome: ClassificationOutcome,
    assigned_raw_table: Optional[str],
    method: str,
    row_count: int,
) -> Dict[str, Any]:
    """Persist a file's classification verdict, full sorted candidates, and assignment."""
    classification_id = f"cls_{uuid.uuid4().hex[:12]}"
    candidates_payload = [asdict(cand) for cand in outcome.candidates]
    evidence = {
        "candidates": candidates_payload,
        "suggested_raw_table": outcome.suggested_raw_table,
        "missing_required": list(outcome.missing_required),
        "collision": outcome.collision,
    }
    conn.execute(
        """
        INSERT INTO source_classifications (
            classification_id, migration_id, file_name, staging_table,
            detected_raw_table, detected_domain, score, verdict,
            evidence_json, assigned_raw_table, method, row_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON), ?, ?, ?)
        """,
        [
            classification_id,
            migration_id,
            file_name,
            staging_table,
            outcome.detected_raw_table,
            outcome.detected_domain,
            outcome.score,
            outcome.verdict,
            json.dumps(evidence),
            assigned_raw_table,
            method,
            int(row_count),
        ],
    )
    return {
        "classification_id": classification_id,
        "migration_id": migration_id,
        "file_name": file_name,
        "staging_table": staging_table,
        "detected_raw_table": outcome.detected_raw_table,
        "detected_domain": outcome.detected_domain,
        "score": outcome.score,
        "verdict": outcome.verdict,
        "candidates": candidates_payload,
        "suggested_raw_table": outcome.suggested_raw_table,
        "missing_required": list(outcome.missing_required),
        "collision": outcome.collision,
        "assigned_raw_table": assigned_raw_table,
        "method": method,
        "row_count": int(row_count),
    }


def get_source_classifications(conn: duckdb.DuckDBPyConnection, migration_id: str) -> List[Dict[str, Any]]:
    """Retrieve persisted source_classifications rows for a migration."""
    rows = conn.execute(
        """
        SELECT classification_id, migration_id, file_name, staging_table,
               detected_raw_table, detected_domain, score, verdict,
               evidence_json, assigned_raw_table, method, row_count
        FROM source_classifications
        WHERE migration_id = ?
        ORDER BY created_at, classification_id
        """,
        [migration_id],
    ).fetchall()
    result: List[Dict[str, Any]] = []
    for row in rows:
        evidence = json.loads(row[8]) if isinstance(row[8], str) else (row[8] or {})
        result.append(
            {
                "classification_id": row[0],
                "migration_id": row[1],
                "file_name": row[2],
                "staging_table": row[3],
                "detected_raw_table": row[4],
                "detected_domain": row[5],
                "score": float(row[6]) if row[6] is not None else None,
                "verdict": row[7],
                "candidates": evidence.get("candidates", []),
                "suggested_raw_table": evidence.get("suggested_raw_table"),
                "missing_required": evidence.get("missing_required", []),
                "collision": bool(evidence.get("collision", False)),
                "exclude_reason": evidence.get("exclude_reason"),
                "assigned_raw_table": row[9],
                "method": row[10],
                "row_count": int(row[11]),
            }
        )
    return result


def ingest_synthetic_bundle(
    migration_id: str,
    bundle_dir: Optional[str] = None,
    *,
    owner: Optional[str] = None,
    explicit_assignments: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Generate (if needed), classify by headers only, and stage synthetic CSVs into DuckDB."""
    default_dir = bundle_dir is None
    if not bundle_dir:
        bundle_dir = os.path.join(os.path.dirname(__file__), "..", "..", "synthetic_exports")

    # Generate bundle if missing or stale (missing legacy_inventory.csv)
    if not os.path.exists(os.path.join(bundle_dir, "ground_truth_manifest.json")) or (
        default_dir and not os.path.exists(os.path.join(bundle_dir, "legacy_inventory.csv"))
    ):
        generate_synthetic_bundle(bundle_dir, seed=42)

    conn = get_workspace_db(migration_id, owner=owner)
    files = sorted(
        f for f in os.listdir(bundle_dir) if f.lower().endswith(".csv")
    )

    parsed_files: List[tuple[str, pd.DataFrame, ClassificationOutcome]] = []
    for f in files:
        f_path = os.path.join(bundle_dir, f)
        with open(f_path, "rb") as file_handle:
            parsed = parse_upload_with_metadata(file_handle.read(), f)
        frame = parsed.frame
        if "_raw_row_num" in frame.columns:
            # Preserve exact column list if present; score headers ignoring filename.
            header_cols = [c for c in frame.columns if c != "_raw_row_num"]
        else:
            header_cols = list(frame.columns)
        outcome = classify_columns(header_cols)
        parsed_files.append((f, frame, outcome))

    # Flag intra-batch auto-detect collisions as AMBIGUOUS (needs review)
    auto_counts: Dict[str, int] = {}
    for f, _frame, outcome in parsed_files:
        if not (explicit_assignments and f in explicit_assignments):
            if outcome.verdict == "DETECTED" and outcome.detected_raw_table:
                auto_counts[outcome.detected_raw_table] = auto_counts.get(outcome.detected_raw_table, 0) + 1

    conn.execute("DELETE FROM source_classifications WHERE migration_id = ?", [migration_id])
    occupied: set[str] = set()
    staged_results: List[Dict[str, Any]] = []
    staged_by_file: Dict[str, Dict[str, Any]] = {}

    for f, frame, outcome in parsed_files:
        assigned_explicit = explicit_assignments.get(f) if explicit_assignments else None
        is_collision = (
            assigned_explicit is None
            and outcome.verdict == "DETECTED"
            and outcome.detected_raw_table is not None
            and auto_counts.get(outcome.detected_raw_table, 0) > 1
        )
        effective_outcome = (
            ClassificationOutcome(
                verdict="AMBIGUOUS",
                detected_raw_table=outcome.detected_raw_table,
                detected_domain=outcome.detected_domain,
                score=outcome.score,
                candidates=outcome.candidates,
                suggested_raw_table=outcome.suggested_raw_table,
                missing_required=outcome.missing_required,
                collision=True,
            )
            if is_collision
            else outcome
        )

        if assigned_explicit is not None:
            staging_table = assigned_explicit
            assigned_raw_table = assigned_explicit
            method = "explicit_assignment"
        elif effective_outcome.verdict == "DETECTED" and effective_outcome.detected_raw_table:
            staging_table = effective_outcome.detected_raw_table
            assigned_raw_table = effective_outcome.detected_raw_table
            method = "header_vocab"
        else:
            staging_table = next_unassigned_table_name(occupied)
            assigned_raw_table = None
            method = "header_vocab"

        occupied.add(staging_table)
        res = ingest_dataframe_to_raw_table(conn, frame, staging_table)
        record_source_classification(
            conn,
            migration_id,
            file_name=f,
            staging_table=staging_table,
            outcome=effective_outcome,
            assigned_raw_table=assigned_raw_table,
            method=method,
            row_count=res["row_count"],
        )
        staged_results.append(res)
        staged_by_file[f] = res

    # Bind the evaluation labels to the synthetic inputs loaded in this workspace.
    with open(os.path.join(bundle_dir, "ground_truth_manifest.json"), encoding="utf-8") as fixture:
        manifest = json.load(fixture)
    complete = len(staged_by_file) == len(manifest["tables"]) and all(
        (stage := staged_by_file.get(name)) is not None
        and stage["row_count"] == table["row_count"]
        and stage["columns"] == table["columns"]
        for name, table in manifest["tables"].items()
    )
    conn.execute(
        """
        UPDATE migrations
        SET current_step = 2,
            synthetic_manifest = ?,
            mapping_benchmark = NULL,
            mapping_mode = NULL,
            domains_confirmed = FALSE,
            active_domains = NULL,
            domains_confirmed_by = NULL,
            domains_confirmed_at = NULL
        WHERE migration_id = ?
        """,
        [json.dumps(manifest) if complete else None, migration_id],
    )
    return staged_results
