"""Domain pack status overview and department-level sign-off endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, StringConstraints

from app.auth import get_current_user
from app.models.api import DomainSignoffResponse, DomainsOverviewResponse
from app.models.auth import User
from app.services.domain_signoff import get_domains_overview, sign_domain
from app.services.workspace import active_workspace

router = APIRouter(prefix="/api/domains", tags=["Domains"])


class DomainSignoffRequest(BaseModel):
    attested: Literal[True] = True
    signer_name: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] = None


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
