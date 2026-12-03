"""Upload and Ingestion API endpoints for legacy CSV/XLSX files and synthetic test bundles."""

import uuid
from typing import List, Optional
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException, status
from app.auth import require_role
from app.models.api import UploadResponse
from app.models.auth import User
from app.db.duckdb_manager import get_workspace_db
from app.services.workspace import active_workspace, invalidate_downstream, require_writable_workspace
from app.services.ingestion import (
    ingest_synthetic_bundle,
    ingest_csv_content,
    ingest_excel_content,
    map_filename_to_raw_table,
    get_staged_tables
)

router = APIRouter(prefix="/api/upload", tags=["Ingestion"])

@router.post("/synthetic", response_model=UploadResponse, response_model_exclude_unset=True)
async def load_synthetic(
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Load the 680-row flaw-injected synthetic legacy DMS bundle into in-memory DuckDB."""
    migration_id = f"MIG-{uuid.uuid4().hex[:8].upper()}"
    staged = ingest_synthetic_bundle(migration_id)
    return {
        "migration_id": migration_id,
        "tables": staged,
        "loaded_by": user.username
    }

@router.post("/files", response_model=UploadResponse, response_model_exclude_unset=True)
async def upload_files(
    files: List[UploadFile] = File(...),
    migration_id: Optional[str] = Form(None),
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Ingest uploaded CSV/XLSX spreadsheets into in-memory DuckDB raw_* tables."""
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")
    
    mid = migration_id or f"MIG-{uuid.uuid4().hex[:8].upper()}"
    conn = active_workspace(mid) if migration_id else get_workspace_db(mid)
    require_writable_workspace(conn, mid)
    invalidate_downstream(conn, mid)
    conn.execute("""
        UPDATE migrations SET current_step = 2, synthetic_manifest = NULL,
            mapping_benchmark = NULL, mapping_mode = NULL WHERE migration_id = ?
    """, [mid])
    
    conn.execute("DELETE FROM mapping_outbound_requests WHERE migration_id = ?", [mid])
    staged_results = []
    for file in files:
        content = await file.read()
        fname = file.filename or "unknown.csv"
        raw_table = map_filename_to_raw_table(fname)
        
        if fname.endswith(".csv"):
            res = ingest_csv_content(conn, content, raw_table)
            staged_results.append(res)
        elif fname.endswith((".xlsx", ".xls")):
            res = ingest_excel_content(conn, content, raw_table)
            staged_results.append(res)
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file format '{fname}'. Only CSV and XLSX are supported."
            )
    
    return {
        "migration_id": mid,
        "tables": staged_results,
        "uploaded_by": user.username
    }
