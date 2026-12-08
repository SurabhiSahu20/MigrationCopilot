"""Deterministic Rule Engine API endpoints."""

from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query
from app.auth import DATA_ROLES, require_role
from app.models.api import ValidationResponse
from app.models.auth import User
from app.services.domain_signoff import parse_related_domains
from app.services.workspace import active_workspace, invalidate_downstream, require_domains_confirmed, require_writable_workspace
from app.services.rule_engine import run_deterministic_rules, validation_summary
from app.services.materializer import approved_projection

router = APIRouter(prefix="/api/validation", tags=["Validation Engine"])

@router.post("/{migration_id}/run", response_model=ValidationResponse, response_model_exclude_unset=True)
async def run_validation(
    migration_id: str,
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Execute 100% row scan across all deterministic validation rules."""
    conn = active_workspace(migration_id)
    require_writable_workspace(conn, migration_id)
    require_domains_confirmed(conn, migration_id)
    if conn.execute("SELECT current_step FROM migrations").fetchone()[0] < 3:
        raise HTTPException(409, "Run mapping before validation.")
    # Check if raw tables exist
    raw_count = conn.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_name LIKE 'raw_%'").fetchone()[0]
    if raw_count == 0:
        raise HTTPException(status_code=400, detail="No staged legacy tables found. Please ingest files first.")
    
    _, bindings, _ = approved_projection(conn, migration_id)
    if not bindings:
        raise HTTPException(409, "Confirm column mappings before running the Rule Engine.")
    invalidate_downstream(conn, migration_id)
    return run_deterministic_rules(conn, migration_id)

@router.get("/{migration_id}/findings", response_model=ValidationResponse, response_model_exclude_unset=True)
async def get_findings(
    migration_id: str,
    tier: Optional[int] = Query(None, description="Filter by tier (2 or 3)"),
    rule_id: Optional[str] = Query(None, description="Filter by rule ID"),
    domain: Optional[str] = Query(None, description="Filter by domain pack name"),
    user: User = Depends(require_role(DATA_ROLES))
):
    """Retrieve deterministic rule findings with optional tier, rule, and domain filtering."""
    conn = active_workspace(migration_id)
    require_domains_confirmed(conn, migration_id)
    step, stale = conn.execute("SELECT current_step, stale_from_step FROM migrations").fetchone()
    if stale == 4:
        raise HTTPException(409, "Re-run validation to view current findings.")
    if step < 4:
        raise HTTPException(409, "Run the Rule Engine to see tier counts.")
    query = """
        SELECT finding_id, migration_id, rule_id, domain, related_domains, severity, tier, touches_money,
               entity_table, record_ref, legacy_value, expected_value, delta_amount, message, created_at
        FROM validation_findings WHERE migration_id = ?
    """
    params = [migration_id]
    
    if tier is not None:
        query += " AND tier = ?"
        params.append(tier)
    if rule_id is not None:
        query += " AND rule_id = ?"
        params.append(rule_id)
    if domain is not None:
        query += " AND (domain = ? OR related_domains LIKE ?)"
        params.extend([domain, f'%"{domain}"%'])
        
    query += " ORDER BY tier DESC, touches_money DESC, created_at ASC"
    
    rows = conn.execute(query, params).fetchall()
    findings = []
    for r in rows:
        findings.append({
            "finding_id": r[0],
            "migration_id": r[1],
            "rule_id": r[2],
            "domain": r[3] or "core",
            "related_domains": parse_related_domains(r[4]),
            "severity": r[5],
            "tier": r[6],
            "touches_money": r[7],
            "entity_table": r[8],
            "record_ref": r[9],
            "legacy_value": r[10],
            "expected_value": r[11],
            "delta_amount": str(r[12]) if r[12] is not None else "0.00",
            "message": r[13],
            "created_at": str(r[14])
        })
    
    return {
        "migration_id": migration_id,
        "count": len(findings),
        "summary": validation_summary(conn, migration_id),
        "findings": findings
    }
