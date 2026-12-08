"""Validate and stage bounded CSV/XLSX uploads."""

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.auth import DATA_ROLES, require_role
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.models.api import UploadResponse
from app.models.auth import User
from app.services.ingestion import get_staged_tables, ingest_dataframe_to_raw_table, ingest_synthetic_bundle
from app.services.materializer import get_source_targets
from app.services.upload_classification import parse_upload, table_for_upload
from app.services.upload_limits import MAX_FILE_BYTES, MAX_FILES
from app.services.workspace import active_workspace, invalidate_downstream, require_writable_workspace

router = APIRouter(prefix="/api/upload", tags=["Ingestion"])


@router.post("/synthetic", response_model=UploadResponse, response_model_exclude_unset=True)
async def load_synthetic(user: User = Depends(require_role(DATA_ROLES))):
    migration_id = f"MIG-{uuid.uuid4().hex[:12].upper()}"
    try:
        staged = ingest_synthetic_bundle(migration_id)
    except Exception:
        close_workspace_db(migration_id)
        raise
    return {"migration_id": migration_id, "tables": staged, "loaded_by": user.username}


@router.post("/files", response_model=UploadResponse, response_model_exclude_unset=True)
async def upload_files(
    files: list[UploadFile] = File(...),
    migration_id: str | None = Form(None),
    assignments: list[str] = Form(default=[]),
    synthetic_upload: bool = Form(False),
    user: User = Depends(require_role(DATA_ROLES)),
):
    max_files = max(MAX_FILES, len(get_source_targets()))
    if not 1 <= len(files) <= max_files:
        raise HTTPException(413, f"Upload one to {max_files} files per batch.")
    if assignments and len(assignments) != len(files):
        raise HTTPException(422, "Supply one table assignment per file.")
    existing = active_workspace(migration_id) if migration_id else None
    if existing is not None:
        require_writable_workspace(existing, migration_id)
    occupied = {table["table_name"] for table in get_staged_tables(existing)} if existing is not None else set()
    parsed = []
    for index, file in enumerate(files):
        payload = await file.read(MAX_FILE_BYTES + 1)
        filename = file.filename or f"File {index + 1}"
        try:
            frame = parse_upload(payload, filename)
            table = table_for_upload(frame.columns, assignments[index] if assignments else None)
        except HTTPException as error:
            raise HTTPException(error.status_code, f"{filename}: {error.detail}") from None
        if table in occupied:
            raise HTTPException(409, f"Source table {table} is already staged or assigned in this batch.")
        occupied.add(table)
        parsed.append((table, frame))
    mid = migration_id or f"MIG-{uuid.uuid4().hex[:12].upper()}"
    conn = existing if existing is not None else get_workspace_db(mid)
    conn.begin()
    try:
        invalidate_downstream(conn, mid)
        conn.execute("""
            UPDATE migrations SET current_step = 2,
                synthetic_upload = ? AND (? OR synthetic_upload OR synthetic_manifest IS NOT NULL),
                synthetic_manifest = NULL, mapping_benchmark = NULL, mapping_mode = NULL
            WHERE migration_id = ?
        """, [synthetic_upload, migration_id is None, mid])
        conn.execute("DELETE FROM mapping_outbound_requests WHERE migration_id = ?", [mid])
        for table, frame in parsed:
            ingest_dataframe_to_raw_table(conn, frame, table)
        staged = get_staged_tables(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        if existing is None:
            close_workspace_db(mid)
        raise
    return {"migration_id": mid, "tables": staged, "uploaded_by": user.username}
