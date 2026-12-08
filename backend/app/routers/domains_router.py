"""Domain pack status overview and department-level sign-off endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, StringConstraints

from app.auth import DATA_ROLES, get_current_user, require_role
from app.models.api import (
    ConfirmDomainsResponse,
    DomainClassificationResponse,
    DomainSignoffResponse,
    DomainsOverviewResponse,
)
from app.models.auth import User
from app.services.domain_plan import (
    confirm_domains,
    get_classification_state,
    reassign_classification,
    unconfirm_domains,
)
from app.services.domain_signoff import get_domains_overview, sign_domain
from app.services.workspace import active_workspace

router = APIRouter(prefix="/api/domains", tags=["Domains"])


class DomainSignoffRequest(BaseModel):
    attested: Literal[True] = True
    signer_name: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] = None


class ReassignClassificationRequest(BaseModel):
    raw_table: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    reason: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)] = None


@router.get(
    "/{migration_id}/classification",
    response_model=DomainClassificationResponse,
    response_model_exclude_unset=True,
)
async def get_domain_classification(migration_id: str, user: User = Depends(get_current_user)):
    """Return file classification evidence, collisions, excluded files, and rule-plan preview."""
    _ = user
    conn = active_workspace(migration_id)
    return get_classification_state(conn, migration_id)


@router.patch(
    "/{migration_id}/classification/{classification_id}",
    response_model=DomainClassificationResponse,
    response_model_exclude_unset=True,
)
async def patch_domain_classification(
    migration_id: str,
    classification_id: str,
    request: ReassignClassificationRequest,
    user: User = Depends(require_role(DATA_ROLES)),
):
    """Assign a source file to a canonical raw_* table or exclude it from the migration."""
    conn = active_workspace(migration_id)
    return reassign_classification(
        conn,
        migration_id,
        classification_id,
        raw_table=request.raw_table,
        reason=request.reason,
        user=user,
    )


@router.post(
    "/{migration_id}/confirm",
    response_model=ConfirmDomainsResponse,
    response_model_exclude_unset=True,
)
async def confirm_migration_domains(
    migration_id: str,
    user: User = Depends(require_role(DATA_ROLES)),
):
    """Confirm detected domains to unlock downstream profiling, mapping, and validation."""
    conn = active_workspace(migration_id)
    return confirm_domains(conn, migration_id, user)


@router.post(
    "/{migration_id}/unconfirm",
    response_model=DomainClassificationResponse,
    response_model_exclude_unset=True,
)
async def unconfirm_migration_domains(
    migration_id: str,
    user: User = Depends(require_role(DATA_ROLES)),
):
    """Unlock domain confirmation for edits without dropping staged files."""
    conn = active_workspace(migration_id)
    return unconfirm_domains(conn, migration_id, user)


@router.get("/{migration_id}", response_model=DomainsOverviewResponse, response_model_exclude_unset=True)
async def list_domains(migration_id: str, user: User = Depends(get_current_user)):
    """Return per-pack row counts, findings by tier, control totals, and sign-off status."""
    conn = active_workspace(migration_id)
    return get_domains_overview(conn, migration_id, user.role)


@router.post("/{migration_id}/{domain}/signoff", response_model=DomainSignoffResponse, response_model_exclude_unset=True)
async def signoff_domain(
    migration_id: str,
    domain: str,
    request: DomainSignoffRequest | None = Body(default=None),
    user: User = Depends(get_current_user),
):
    """Sign off one domain pack if the user role is authorized and the domain has no blockers."""
    _ = request
    conn = active_workspace(migration_id)
    return sign_domain(conn, migration_id, domain, user)
