"""Destroy temporary processing state after explicit download confirmation."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth import require_role
from app.db.duckdb_manager import find_workspace_db
from app.models.api import WipeResponse
from app.models.auth import User
from app.services.workspace import package_path, wipe_workspace

router = APIRouter(prefix="/api/workspace", tags=["Workspace"])


class WipeRequest(BaseModel):
    download_confirmed: Literal[True]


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
