"""Migration session status and navigation tracking endpoints."""

import json

from fastapi import APIRouter, Depends, HTTPException
from app.auth import get_current_user
from app.config import settings
from app.services.ai_provider import live_available, workspace_can_use_provider
from app.models.api import MigrationStatus
from app.models.auth import User
from app.db.duckdb_manager import find_workspace_db
from app.services.reconciliation import reconcile

router = APIRouter(prefix="/api/migrations", tags=["Migrations"])

@router.get("/{migration_id}/status", response_model=MigrationStatus, response_model_exclude_unset=True)
async def get_migration_status(
    migration_id: str,
    user: User = Depends(get_current_user)
):
    """Retrieve live status, stepper position, and unexplained dollars for top bar."""
    conn = find_workspace_db(migration_id)
    if conn is None:
        raise HTTPException(404, "Migration not found")
    row = conn.execute(
        """
        SELECT current_step, stale_from_step, status, domains_confirmed, active_domains
        FROM migrations WHERE migration_id = ?
        """,
        [migration_id]
    ).fetchone()
    
    if not row:
        raise HTTPException(status_code=404, detail="Migration not found")
    
    current_step, stale_from_step, status_str, raw_confirmed, raw_domains = row
    domains_confirmed = bool(raw_confirmed)
    if isinstance(raw_domains, str):
        active_domains = [str(d) for d in json.loads(raw_domains)]
    elif isinstance(raw_domains, list):
        active_domains = [str(d) for d in raw_domains]
    else:
        active_domains = []
    
    reconciliation = reconcile(conn, migration_id) if current_step >= 6 else None

    return {
        "migration_id": migration_id,
        "current_step": current_step,
        "stale_from_step": stale_from_step,
        "status": status_str,
        "unexplained_dollars": str(reconciliation.unexplained_dollars) if reconciliation else "0.00",
        "unexplained_dollars_decimal": str(reconciliation.unexplained_dollars) if reconciliation else "0.00",
        "tier3_pending_count": reconciliation.tier3_pending_count if reconciliation else 0,
        "privacy_wall_active": True,
        "live_ai_available": settings.AI_MODE == "live" and live_available() and workspace_can_use_provider(conn, migration_id),
        "ai_provider": settings.AI_PROVIDER,
        "domains_confirmed": domains_confirmed,
        "active_domains": active_domains if domains_confirmed else [],
    }
