"""Read-only evaluation of completed synthetic pipeline stages."""

from fastapi import APIRouter, Depends, HTTPException

from app.auth import get_current_user
from app.models.auth import User
from app.services.workspace import active_workspace
from app.synthetic.evaluator import EvaluationUnavailable, evaluate_migration

router = APIRouter(prefix="/api/evaluate", tags=["Evaluation"])


@router.get("/{migration_id}")
async def evaluate(migration_id: str, user: User = Depends(get_current_user)):
    conn = active_workspace(migration_id)
    try:
        return evaluate_migration(conn, migration_id)
    except EvaluationUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
