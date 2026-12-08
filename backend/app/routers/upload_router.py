"""Validate and stage bounded CSV/XLSX uploads."""

import os
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.auth import DATA_ROLES, require_role
from app.db.duckdb_manager import check_workspace_quota, close_workspace_db, get_workspace_db
from app.models.api import UploadResponse
from app.models.auth import User
from app.services.ingestion import (
    get_source_classifications,
    get_staged_tables,
    ingest_dataframe_to_raw_table,
    ingest_synthetic_bundle,
    next_unassigned_table_name,
    record_source_classification,
)
from app.services.materializer import get_source_targets
from app.services.upload_classification import (
    ClassificationOutcome,
    classify_columns,
    parse_upload_with_metadata,
)
from app.services.upload_limits import MAX_FILE_BYTES, MAX_FILES
from app.services.workspace import active_workspace, invalidate_downstream, require_writable_workspace

router = APIRouter(prefix="/api/upload", tags=["Ingestion"])


@router.post("/synthetic", response_model=UploadResponse, response_model_exclude_unset=True)
async def load_synthetic(user: User = Depends(require_role(DATA_ROLES))):
    migration_id = f"MIG-{uuid.uuid4().hex[:12].upper()}"
    try:
        staged = ingest_synthetic_bundle(migration_id, owner=user.username)
        conn = get_workspace_db(migration_id, owner=user.username)
        classifications = get_source_classifications(conn, migration_id)
    except Exception:
        close_workspace_db(migration_id)
        raise
    return {
        "migration_id": migration_id,
        "tables": staged,
        "warnings": [],
        "classifications": classifications,
        "loaded_by": user.username,
    }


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
    else:
        check_workspace_quota(user.username)
    occupied = {table["table_name"] for table in get_staged_tables(existing)} if existing is not None else set()
    valid_targets = get_source_targets()

    batch = []
    warnings: list[str] = []
    explicit_occupied = set(occupied)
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
        parsed_file = parse_upload_with_metadata(payload, file.filename or "")
        frame = parsed_file.frame
        warnings.extend(parsed_file.warnings)
        outcome = classify_columns(frame.columns)
        assigned = assignments[index] if assignments else None
        if assigned and assigned != "auto":
            if assigned not in valid_targets:
                raise HTTPException(422, "Unknown table assignment.")
            if assigned in explicit_occupied:
                raise HTTPException(409, f"Source table {assigned} is already staged or assigned in this batch.")
            explicit_occupied.add(assigned)
        elif outcome.verdict == "DETECTED" and outcome.detected_raw_table in occupied:
            raise HTTPException(409, f"Source table {outcome.detected_raw_table} is already staged in this workspace.")
        file_name = os.path.basename(file.filename or "") or f"upload_{index + 1}.csv"
        batch.append((file_name, frame, outcome, assigned))

    auto_counts: dict[str, int] = {}
    for _fn, _frame, outcome, assigned in batch:
        if (not assigned or assigned == "auto") and outcome.verdict == "DETECTED" and outcome.detected_raw_table:
            auto_counts[outcome.detected_raw_table] = auto_counts.get(outcome.detected_raw_table, 0) + 1

    staged_targets = set(occupied)
    resolved_batch = []
    for file_name, frame, outcome, assigned in batch:
        if assigned and assigned != "auto":
            staging_table = assigned
            assigned_raw_table = assigned
            method = "explicit_assignment"
            effective_outcome = outcome
        else:
            is_collision = (
                outcome.verdict == "DETECTED"
                and outcome.detected_raw_table is not None
                and auto_counts.get(outcome.detected_raw_table, 0) > 1
            )
            if is_collision:
                effective_outcome = ClassificationOutcome(
                    verdict="AMBIGUOUS",
                    detected_raw_table=outcome.detected_raw_table,
                    detected_domain=outcome.detected_domain,
                    score=outcome.score,
                    candidates=outcome.candidates,
                    suggested_raw_table=outcome.suggested_raw_table,
                    missing_required=outcome.missing_required,
                    collision=True,
                )
                staging_table = next_unassigned_table_name(staged_targets)
                assigned_raw_table = None
            elif outcome.verdict == "DETECTED" and outcome.detected_raw_table:
                effective_outcome = outcome
                staging_table = outcome.detected_raw_table
                assigned_raw_table = outcome.detected_raw_table
            else:
                effective_outcome = outcome
                staging_table = next_unassigned_table_name(staged_targets)
                assigned_raw_table = None
            method = "header_vocab"
        staged_targets.add(staging_table)
        resolved_batch.append((file_name, frame, effective_outcome, staging_table, assigned_raw_table, method))

    mid = migration_id or f"MIG-{uuid.uuid4().hex[:12].upper()}"
    conn = existing if existing is not None else get_workspace_db(mid, owner=user.username)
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
        conn.execute(
            """
            UPDATE migrations
            SET current_step = 2,
                synthetic_manifest = NULL,
                mapping_benchmark = NULL,
                mapping_mode = NULL,
                domains_confirmed = FALSE,
                active_domains = NULL,
                domains_confirmed_by = NULL,
                domains_confirmed_at = NULL
            WHERE migration_id = ?
            """,
            [mid],
        )
        conn.execute("DELETE FROM mapping_outbound_requests WHERE migration_id = ?", [mid])
        staged = []
        for file_name, frame, effective_outcome, staging_table, assigned_raw_table, method in resolved_batch:
            res = ingest_dataframe_to_raw_table(conn, frame, staging_table)
            staged.append(res)
            record_source_classification(
                conn,
                mid,
                file_name=file_name,
                staging_table=staging_table,
                outcome=effective_outcome,
                assigned_raw_table=assigned_raw_table,
                method=method,
                row_count=res["row_count"],
            )
        classifications = get_source_classifications(conn, mid)
        conn.commit()
    except Exception:
        conn.rollback()
        if existing is None:
            close_workspace_db(mid)
        raise
    return {
        "migration_id": mid,
        "tables": staged,
        "warnings": warnings,
        "classifications": classifications,
        "uploaded_by": user.username,
    }
