"""Ingestion service loading CSV/XLSX legacy DMS exports into in-memory DuckDB raw_* tables."""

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

def ingest_synthetic_bundle(migration_id: str, bundle_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """Generate (if needed) and load the full synthetic dataset into the workspace DuckDB."""
    default_dir = bundle_dir is None
    if not bundle_dir:
        bundle_dir = os.path.join(os.path.dirname(__file__), "..", "..", "synthetic_exports")
    
    # Generate bundle if missing or stale (missing legacy_inventory.csv)
    if not os.path.exists(os.path.join(bundle_dir, "ground_truth_manifest.json")) or (
        default_dir and not os.path.exists(os.path.join(bundle_dir, "legacy_inventory.csv"))
    ):
        generate_synthetic_bundle(bundle_dir, seed=42)
    
    conn = get_workspace_db(migration_id)
    files = [
        "legacy_customers_sales.csv",
        "legacy_customers_service.csv",
        "legacy_customers_accounting.csv",
        "legacy_vehicles.csv",
        "legacy_inventory.csv",
        "legacy_repair_orders.csv",
        "legacy_ro_lines.csv",
        "legacy_gl_journals.csv",
    ]
    
    staged_results = []
    for f in files:
        f_path = os.path.join(bundle_dir, f)
        if os.path.exists(f_path):
            raw_table = map_filename_to_raw_table(f)
            with open(f_path, "rb") as file_handle:
                res = ingest_csv_content(conn, file_handle.read(), raw_table)
                staged_results.append(res)
    
    # Bind the evaluation labels to the synthetic inputs loaded in this workspace.
    with open(os.path.join(bundle_dir, "ground_truth_manifest.json"), encoding="utf-8") as fixture:
        manifest = json.load(fixture)
    loaded = {table["table_name"]: table for table in staged_results}
    complete = len(loaded) == len(manifest["tables"]) and all(
        (stage := loaded.get(map_filename_to_raw_table(name))) is not None
        and stage["row_count"] == table["row_count"] and stage["columns"] == table["columns"]
        for name, table in manifest["tables"].items()
    )
    conn.execute("""
        UPDATE migrations SET current_step = 2, synthetic_manifest = ?,
            mapping_benchmark = NULL, mapping_mode = NULL WHERE migration_id = ?
    """, [json.dumps(manifest) if complete else None, migration_id])
    return staged_results
