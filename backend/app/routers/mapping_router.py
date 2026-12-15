"""AI Column Mapping endpoints supporting proposal review, remapping, and quarantine resolution."""

from typing import Literal, Optional
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query
from app.auth import DATA_ROLES, require_role
from app.models.api import MappingTransformPreview, MappingResponse, StatusResponse
from app.models.auth import User
from app.services.workspace import active_workspace, invalidate_downstream, require_domains_confirmed, require_writable_workspace
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.column_suggester import ColumnSuggestion, suggest_custom_column
from app.services.materializer import (
    get_decimal_fields, get_money_fields, get_target_tables, projected_field, quote_identifier, transform,
)

router = APIRouter(prefix="/api/mapping", tags=["AI Mapping"])

class UpdateProposalRequest(BaseModel):
    target_table: Optional[str] = None
    target_column: Optional[str] = None
    status: Optional[str] = "confirmed"

class ResolveQuarantineRequest(BaseModel):
    action: Literal["MAPPED_MANUALLY", "MAPPED_CUSTOM", "PRESERVE_QUARANTINED"]
    target_table: Optional[str] = None
    target_column: Optional[str] = None
    custom_column: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,62}$")

@router.post("/{migration_id}/run", response_model=MappingResponse, response_model_exclude_unset=True)
async def run_mapping(
    migration_id: str,
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Trigger provider tool-use agent (or fallback) to map all staged legacy tables."""
    conn = active_workspace(migration_id)
    require_writable_workspace(conn, migration_id)
    require_domains_confirmed(conn, migration_id)
    raw_count = conn.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_name LIKE 'raw_%'").fetchone()[0]
    if raw_count == 0:
        raise HTTPException(status_code=400, detail="No staged tables found. Please ingest files first.")
    
    result = await run_ai_mapping_all_tables(
        conn, migration_id, hybrid=True, auto_confirm=True, cache_account_id=user.user_id,
    )
    return result

@router.get("/{migration_id}", response_model=MappingResponse, response_model_exclude_unset=True)
async def get_mappings(
    migration_id: str,
    table: Optional[str] = Query(None),
    user: User = Depends(require_role(DATA_ROLES))
):
    """Retrieve mapping proposals and quarantined columns for the active migration."""
    conn = active_workspace(migration_id)
    require_domains_confirmed(conn, migration_id)
    
    prop_query = "SELECT proposal_id, legacy_table, legacy_column, target_table, target_column, confidence, reasoning, transform_hint, COALESCE(source, 'ai'), status FROM mapping_proposals WHERE migration_id = ?"
    params = [migration_id]
    if table:
        prop_query += " AND legacy_table = ?"
        params.append(table)
    prop_query += " ORDER BY legacy_table, legacy_column"
    
    proposals = []
    money_fields = get_money_fields() | get_decimal_fields()
    for r in conn.execute(prop_query, params).fetchall():
        proposals.append({
            "proposal_id": r[0],
            "legacy_table": r[1],
            "legacy_column": r[2],
            "target_table": r[3],
            "target_column": r[4],
            "confidence": float(r[5]),
            "reasoning": r[6],
            "transform_hint": r[7],
            "requires_explicit_confirmation": projected_field(r[1], r[3], r[4]) in money_fields,
            "source": r[8],
            "status": r[9]
        })
        
    quar_query = "SELECT quarantine_id, legacy_table, legacy_column, reason, sample_pattern, null_rate, resolution_status, resolved_target FROM quarantined_columns WHERE migration_id = ?"
    q_params = [migration_id]
    if table:
        quar_query += " AND legacy_table = ?"
        q_params.append(table)
    quar_query += " ORDER BY legacy_table, legacy_column"
    
    quarantined = []
    for r in conn.execute(quar_query, q_params).fetchall():
        quarantined.append({
            "quarantine_id": r[0],
            "legacy_table": r[1],
            "legacy_column": r[2],
            "reason": r[3],
            "sample_pattern": r[4],
            "null_rate": float(r[5]),
            "resolution_status": r[6],
            "resolved_target": r[7]
        })
        
    row = conn.execute("SELECT mapping_mode FROM migrations WHERE migration_id = ?", [migration_id]).fetchone()
    mapping_mode = row[0] if row else None
    return {
        "migration_id": migration_id,
        "mapping_mode": mapping_mode,
        "ai_fallback_mode": mapping_mode in {"cached", "fuzzy", "fallback", "mixed"},
        "proposals": proposals,
        "quarantined": quarantined,
        "count_mapped": len(proposals),
        "count_quarantined": len(quarantined)
    }

@router.get("/{migration_id}/proposal/{proposal_id}/preview", response_model=MappingTransformPreview)
async def preview_mapping(migration_id: str, proposal_id: str, user: User = Depends(require_role(DATA_ROLES))):
    conn = active_workspace(migration_id)
    row = conn.execute("""
        SELECT legacy_table, legacy_column, target_table, target_column, transform_hint
        FROM mapping_proposals WHERE migration_id = ? AND proposal_id = ?
    """, [migration_id, proposal_id]).fetchone()
    if row is None:
        raise HTTPException(404, "Mapping proposal not found.")
    table, column, target, field, hint = row
    projected = projected_field(table, target, field)
    if projected is None:
        raise HTTPException(422, "Unsupported destination for this source table.")
    name = quote_identifier(column)
    samples = conn.execute(f"""
        SELECT {name} FROM {quote_identifier(table)}
        WHERE {name} IS NOT NULL AND trim(CAST({name} AS VARCHAR)) <> ''
        ORDER BY _raw_row_num LIMIT 25
    """).fetchall()
    failed = changed = 0
    targets = [field]
    split_hint = {"split_full_name": "split_last_name", "split_last_first": "split_comma_surname"}.get(hint)
    if split_hint:
        targets.append("last_name")
    for (raw,) in samples:
        value = transform(raw, projected, hint)
        if value is None or value == "" or (split_hint and not transform(raw, "last_name", split_hint)):
            failed += 1
        elif split_hint or str(value) != str(raw):
            changed += 1
    return MappingTransformPreview(targets=targets, sampled=len(samples), changed=changed, failed=failed)


@router.patch("/{migration_id}/proposal/{proposal_id}", response_model=StatusResponse, response_model_exclude_unset=True)
async def update_proposal(
    migration_id: str,
    proposal_id: str,
    req: UpdateProposalRequest,
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Confirm or manually remap a column proposal."""
    conn = active_workspace(migration_id)
    require_writable_workspace(conn, migration_id)
    require_domains_confirmed(conn, migration_id)
    proposal = conn.execute("""
        SELECT legacy_table, target_table, target_column, status FROM mapping_proposals
        WHERE migration_id = ? AND proposal_id = ?
    """, [migration_id, proposal_id]).fetchone()
    if proposal is None:
        raise HTTPException(404, "Mapping proposal not found.")
    if not projected_field(proposal[0], req.target_table or proposal[1], req.target_column or proposal[2]):
        raise HTTPException(422, "Unsupported destination for this source table.")
    values = (req.target_table or proposal[1], req.target_column or proposal[2],
              req.status or proposal[3])
    if values != (proposal[1], proposal[2], proposal[3]):
        conn.execute("""
            UPDATE mapping_proposals SET target_table = ?, target_column = ?, status = ?
            WHERE proposal_id = ? AND migration_id = ?
        """, [*values, proposal_id, migration_id])
        invalidate_downstream(conn, migration_id)
    return {"status": "updated", "proposal_id": proposal_id}

@router.patch("/{migration_id}/quarantine/{quarantine_id}", response_model=StatusResponse, response_model_exclude_unset=True)
async def resolve_quarantine(
    migration_id: str,
    quarantine_id: str,
    req: ResolveQuarantineRequest,
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Resolve a quarantined column with a STAR field, custom name, or preservation."""
    conn = active_workspace(migration_id)
    require_writable_workspace(conn, migration_id)
    require_domains_confirmed(conn, migration_id)
    record = conn.execute("""
        SELECT legacy_table, resolution_status, resolved_target FROM quarantined_columns WHERE migration_id = ? AND quarantine_id = ?
    """, [migration_id, quarantine_id]).fetchone()
    if record is None:
        raise HTTPException(404, "Quarantined column not found.")
    resolved_target = None
    if req.action == "MAPPED_MANUALLY":
        if not projected_field(record[0], req.target_table, req.target_column):
            raise HTTPException(422, "Unsupported destination for this source table.")
        resolved_target = f"{req.target_table}.{req.target_column}"
    elif req.action == "MAPPED_CUSTOM":
        reserved = {field.name for table in get_target_tables().values() for field in table.fields}
        if not req.custom_column or req.custom_column in reserved or req.custom_column in {"source_row", "legacy_column"}:
            raise HTTPException(422, "Enter a custom name that is different from existing STAR fields and metadata columns.")
        if conn.execute("""
            SELECT 1 FROM quarantined_columns WHERE migration_id = ? AND legacy_table = ?
              AND resolution_status = 'MAPPED_CUSTOM' AND resolved_target = ? AND quarantine_id <> ?
        """, [migration_id, record[0], req.custom_column, quarantine_id]).fetchone():
            raise HTTPException(409, "This custom column name is already used for that source table.")
        resolved_target = req.custom_column

    if (req.action, resolved_target) != record[1:]:
        conn.execute("""
            UPDATE quarantined_columns SET resolution_status = ?, resolved_target = ?
            WHERE quarantine_id = ? AND migration_id = ?
        """, [req.action, resolved_target, quarantine_id, migration_id])
        invalidate_downstream(conn, migration_id)
    return {"status": "resolved", "quarantine_id": quarantine_id, "action": req.action}

@router.post("/{migration_id}/confirm-all", response_model=StatusResponse, response_model_exclude_unset=True)
async def confirm_all_high_confidence(
    migration_id: str,
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Confirm high-confidence proposals eligible for bulk review."""
    conn = active_workspace(migration_id)
    require_writable_workspace(conn, migration_id)
    require_domains_confirmed(conn, migration_id)
    rows = conn.execute("""
        SELECT proposal_id, legacy_table, target_table, target_column FROM mapping_proposals
        WHERE migration_id = ? AND status = 'proposed_high_confidence' AND confidence >= 0.85
    """, [migration_id]).fetchall()
    money_fields = get_money_fields() | get_decimal_fields()
    eligible = [proposal for proposal, source, target, field in rows
                if projected_field(source, target, field) not in money_fields]
    if eligible:
        conn.execute("""
            UPDATE mapping_proposals SET status = 'confirmed' WHERE proposal_id IN (SELECT unnest(?))
        """, [eligible])
        invalidate_downstream(conn, migration_id)
    return {"status": "confirmed_all_high_confidence"}


@router.post("/{migration_id}/quarantine/{quarantine_id}/suggest", response_model=ColumnSuggestion)
async def suggest_quarantine_column(
    migration_id: str,
    quarantine_id: str,
    user: User = Depends(require_role(["specialist", "controller", "admin"])),
):
    """Suggest a custom column name and metadata for a quarantined column (read-only)."""
    conn = active_workspace(migration_id)
    require_domains_confirmed(conn, migration_id)
    exists = conn.execute(
        "SELECT 1 FROM quarantined_columns WHERE migration_id = ? AND quarantine_id = ?",
        [migration_id, quarantine_id],
    ).fetchone()
    if exists is None:
        raise HTTPException(404, "Quarantined column not found.")
    return await suggest_custom_column(conn, migration_id, quarantine_id)
