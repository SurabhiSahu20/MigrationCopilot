"""AI Column Mapping endpoints supporting proposal review, remapping, and quarantine resolution."""

from typing import Literal, Optional, List
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query
from app.auth import DATA_ROLES, require_role
from app.models.api import MappingResponse, StatusResponse
from app.models.auth import User
from app.services.workspace import active_workspace, invalidate_downstream, require_domains_confirmed, require_writable_workspace
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.materializer import get_money_fields, projected_field

router = APIRouter(prefix="/api/mapping", tags=["AI Mapping"])

class UpdateProposalRequest(BaseModel):
    target_table: Optional[str] = None
    target_column: Optional[str] = None
    status: Optional[str] = "confirmed"

class ResolveQuarantineRequest(BaseModel):
    action: Literal["MAPPED_MANUALLY", "PRESERVE_QUARANTINED"]
    target_table: Optional[str] = None
    target_column: Optional[str] = None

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
    
    invalidate_downstream(conn, migration_id)
    result = await run_ai_mapping_all_tables(conn, migration_id)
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
    """Resolve a quarantined column: either assign a STAR target or preserve in audit pack."""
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
    """One-click approval of all proposals with confidence >= 0.85."""
    conn = active_workspace(migration_id)
    require_writable_workspace(conn, migration_id)
    require_domains_confirmed(conn, migration_id)
    money_fields = sorted(get_money_fields())
    placeholders = ", ".join("?" for _ in money_fields)
    money_clause = f"AND NOT (COALESCE(source, 'ai') = 'ai' AND target_column IN ({placeholders}))" if money_fields else ""
    changed = conn.execute(f"""
        UPDATE mapping_proposals
        SET status = 'confirmed'
        WHERE migration_id = ? AND confidence >= 0.85 AND status <> 'confirmed' {money_clause}
        RETURNING proposal_id
    """, [migration_id, *money_fields]).fetchall()
    if changed:
        invalidate_downstream(conn, migration_id)
    return {"status": "confirmed_all_high_confidence"}
