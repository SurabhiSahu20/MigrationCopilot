"""Read-only evaluation of completed synthetic pipeline stages."""

from fastapi import APIRouter, Depends, HTTPException

from app.auth import get_current_user
from app.models.api import EvaluationResult
from app.models.auth import User
from app.db.duckdb_manager import find_workspace_db
from app.routers.report_router import signed_report
from app.services.workspace import package_path
from app.synthetic.evaluator import EvaluationUnavailable, evaluate_migration

router = APIRouter(prefix="/api/evaluate", tags=["Evaluation"])


@router.get("/{migration_id}", response_model=EvaluationResult, response_model_exclude_unset=True)
async def evaluate(migration_id: str, user: User = Depends(get_current_user)):
    conn = find_workspace_db(migration_id)
    if conn is None:
        path = package_path(migration_id)
        if not path.is_file():
            raise HTTPException(404, "Migration not found.")
        evaluation = signed_report(path)["quarantined_fields_and_exceptions"].get("evaluation")
        if evaluation is None:
            raise HTTPException(409, "This signed archive does not include synthetic benchmark results.")
        return evaluation
    try:
        return evaluate_migration(conn, migration_id)
    except EvaluationUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
