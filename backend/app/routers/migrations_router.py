"""Migration session status and navigation tracking endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from app.auth import get_current_user
from app.models.auth import User
from app.db.duckdb_manager import get_workspace_db, list_workspaces

router = APIRouter(prefix="/api/migrations", tags=["Migrations"])

@router.get("/{migration_id}/status")
async def get_migration_status(
    migration_id: str,
    user: User = Depends(get_current_user)
):
    """Retrieve live status, stepper position, and unexplained dollars for top bar."""
    if migration_id not in list_workspaces():
        raise HTTPException(404, "Migration not found")
    conn = get_workspace_db(migration_id)
    row = conn.execute(
        "SELECT current_step, stale_from_step, status FROM migrations WHERE migration_id = ?",
        [migration_id]
    ).fetchone()
    
    if not row:
        raise HTTPException(status_code=404, detail="Migration not found")
    
    current_step, stale_from_step, status_str = row
    
    # Count pending Tier 3 items
    t3_pending = conn.execute(
        "SELECT COUNT(*) FROM review_queue WHERE migration_id = ? AND tier = 3 AND status = 'PENDING'",
        [migration_id]
    ).fetchone()[0]
    
    # Calculate unexplained dollars from review queue delta or ledger
    unexplained = conn.execute(
        "SELECT COALESCE(SUM(ABS(dollar_delta)), 0.0) FROM review_queue WHERE migration_id = ? AND status = 'PENDING' AND touches_money = TRUE",
        [migration_id]
    ).fetchone()[0]
    
    return {
        "migration_id": migration_id,
        "current_step": current_step,
        "stale_from_step": stale_from_step,
        "status": status_str,
        "unexplained_dollars": float(unexplained),
        "tier3_pending_count": t3_pending,
        "privacy_wall_active": True
    }
