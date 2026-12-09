"""Destroy temporary processing state after explicit download confirmation."""

import re
from typing import Literal, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from pydantic import BaseModel

from app.auth import DATA_ROLES, require_role
from app.db.duckdb_manager import find_workspace_db, list_user_workspaces, purge_workspace, sweep_idle_workspaces
from app.models.api import WipeResponse
from app.models.auth import User
from app.services.workspace import package_path, wipe_workspace

router = APIRouter(prefix="/api/workspace", tags=["Workspace"])


class WipeRequest(BaseModel):
    download_confirmed: Literal[True]


class AdminPurgeRequest(BaseModel):
    migration_id: Optional[str] = None
    idle_only: bool = True


class AdminPurgeResponse(BaseModel):
    status: Literal["purged"]
    purged_count: int


@router.get("/mine")
def own_workspaces(response: Response, user: User = Depends(require_role(DATA_ROLES))) -> list[str]:
    """Return the signed-in account's resumable migration IDs, most recent first."""
    response.headers["Cache-Control"] = "no-store"
    return list_user_workspaces(user.username)


@router.post("/admin/purge", response_model=AdminPurgeResponse)
async def admin_purge_workspaces(
    request: AdminPurgeRequest = Body(default_factory=AdminPurgeRequest),
    user: User = Depends(require_role(["admin"])),
):
    """Admin-only cleanup of idle workspaces or one workspace by ID without disclosing other IDs."""
    if request.migration_id is not None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", request.migration_id):
            raise HTTPException(404, "Workspace not found.")
        outcome = purge_workspace(request.migration_id)
        if outcome == "not_found":
            raise HTTPException(404, "Workspace not found.")
        if outcome == "busy":
            raise HTTPException(409, "Workspace is currently active and cannot be purged.")
        return {"status": "purged", "purged_count": 1}
    purged = sweep_idle_workspaces()
    return {"status": "purged", "purged_count": len(purged)}


@router.post("/{migration_id}/wipe", response_model=WipeResponse, response_model_exclude_unset=True)
async def wipe(
    migration_id: str,
    request: WipeRequest,
    user: User = Depends(require_role(["controller", "admin"])),
):
    conn = find_workspace_db(migration_id)
    if conn is None:
        if not package_path(migration_id).is_file():
            raise HTTPException(404, "Migration not found.")
        return {"migration_id": migration_id, "status": "WIPED"}
    downloaded = conn.execute("SELECT export_downloaded FROM migrations").fetchone()[0]
    if not downloaded or not package_path(migration_id).is_file():
        raise HTTPException(409, "Download the signed bundle before wiping temporary state.")
    wipe_workspace(migration_id)
    return {"migration_id": migration_id, "status": "WIPED"}
