"""Read-only reconciliation preview and immutable controller sign-off."""

import json
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from typing import Annotated, Literal
from uuid import uuid4
from zipfile import ZipFile

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.background import BackgroundTask
from pydantic import BaseModel, StringConstraints

from app.auth import RELEASE_ROLES, Session, check_csrf, current_session, get_current_user, require_role
from app.config import configured_key
from app.services.export_crypto import signing_key as load_signing_key
from app.db.duckdb_manager import find_workspace_db
from app.models.api import ReportPreview, ReportSignoff
from app.models.auth import User
from app.services.reconciliation import active_packs, reconcile
from app.services.domain_signoff import (
    domain_findings_summary,
    domain_record_counts,
    verify_domain_signoffs_for_release,
)
from app.services.report_generator import ATTESTATION, REPORT_JSON, REPORT_PDF, create_bundle, report_sections
from app.services.workspace import active_workspace, package_path, publish_package, read_package
from app.synthetic.evaluator import EvaluationUnavailable, evaluate_migration

router = APIRouter(tags=["Reconciliation Report"])


class SignoffRequest(BaseModel):
    controller_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    attested: Literal[True]


def signed_report(path):
    with ZipFile(BytesIO(read_package(path))) as archive:
        return json.loads(archive.read(REPORT_JSON))


def stamp_response(report):
    stamp = report["signoff"]
    download = f'/api/export/{stamp["migration_id"]}/download'
    return {
        **stamp, "sha256_hash": stamp["manifest_sha256"],
        "download_urls": {"bundle": download, "pdf": f"{download}?artifact=pdf", "json": f"{download}?artifact=json"},
    }


def _viewer_domains(conn, migration_id: str, reconciliation, raw_domains: dict | None) -> dict:
    if raw_domains:
        return {
            name: {
                "control_totals": section.get("control_totals", []),
                "unexplained_dollars": section.get("unexplained_dollars", "0.00"),
                "record_counts": section.get("record_counts", {"sources": {}, "targets": {}, "total_source_rows": 0, "total_target_rows": 0}),
                "findings_summary": section.get("findings_summary", {"tier1": 0, "tier2": 0, "tier3": 0, "info": 0, "total": 0}),
                "decisions": [],
                "signoff": None,
            }
            for name, section in raw_domains.items()
        }
    if conn is None or reconciliation is None:
        return {}
    return {
        pack.name: {
            "control_totals": reconciliation.domain_control_totals.get(pack.name, []),
            "unexplained_dollars": str(reconciliation.domain_unexplained.get(pack.name, Decimal("0.00"))),
            "record_counts": domain_record_counts(conn, pack),
            "findings_summary": domain_findings_summary(conn, migration_id, pack),
            "decisions": [],
            "signoff": None,
        }
        for pack in active_packs(conn, migration_id)
    }


@router.get("/api/report/{migration_id}/preview", response_model=ReportPreview, response_model_exclude_unset=True)
async def preview(migration_id: str, user: User = Depends(get_current_user)):
    path = package_path(migration_id)
    reconciliation = None
    conn = None
    if path.is_file():
        report = signed_report(path)
        conn = find_workspace_db(migration_id)
        downloaded = conn.execute("SELECT export_downloaded FROM migrations").fetchone()[0] if conn else True
        result = {**report, "signoff": stamp_response(report), "downloaded": downloaded, "wiped": conn is None}
    else:
        conn = active_workspace(migration_id)
        reconciliation = reconcile(conn, migration_id)
        result = (report_sections(conn, migration_id, reconciliation) if user.role != "viewer"
                  else {"control_totals": reconciliation.summary()})
        result.update(signoff=None, downloaded=False, wiped=False)
    if user.role == "viewer":
        return {"control_totals": {**result["control_totals"], "blockers": [
                    {"code": row["code"]} for row in result["control_totals"]["blockers"]]},
                "merge_lineage": [], "quarantined_fields_and_exceptions": {
                    "quarantined_fields": [], "decisions": [], "financial_exclusions": [], "void_order_count": 0,
                },
                "domains": _viewer_domains(conn, migration_id, reconciliation, result.get("domains")),
                "cross_domain": {"findings": [], "decisions": []},
                "signoff": None, "downloaded": False, "wiped": result["wiped"], "summary_only": True}
    return result


@router.post("/api/export/{migration_id}/signoff", response_model=ReportSignoff, response_model_exclude_unset=True)
async def signoff(
    migration_id: str,
    request: SignoffRequest,
    user: User = Depends(require_role(["controller", "admin"])),
):
    path = package_path(migration_id)
    already_signed = path.is_file()
    if not already_signed:
        conn = active_workspace(migration_id)
        reconciliation = reconcile(conn, migration_id)
        if not reconciliation.summary()["can_release"]:
            if (reconciliation.domain_pending_tier3.get("cross_domain", 0) == 0
                    and not reconciliation.blockers
                    and reconciliation.tier3_pending_count == 0
                    and reconciliation.unexplained_dollars == Decimal("0.00")
                    and reconciliation.unsigned_domains):
                raise HTTPException(
                    409,
                    f"Sign off all active domains before final release ({', '.join(reconciliation.unsigned_domains)}).",
                )
            raise HTTPException(409, "Resolve all reconciliation differences and Tier 3 blockers before sign-off.")
        verify_domain_signoffs_for_release(conn, migration_id, reconciliation)
    try:
        configured_key("SESSION_SECRET_KEY")
        signing_key = configured_key("REPORT_SIGNING_KEY")
        load_signing_key(signing_key)
    except ValueError as error:
        raise HTTPException(503, str(error)) from error
    if already_signed:
        return stamp_response(signed_report(path))

    report = report_sections(conn, migration_id, reconciliation, include_custom_values=True)
    try:
        evaluation = evaluate_migration(conn, migration_id)
    except EvaluationUnavailable:
        pass
    else:
        report["quarantined_fields_and_exceptions"]["evaluation"] = evaluation
    signed_at = datetime.now(timezone.utc)
    identity = {
        "signature_algorithm": "ed25519",
        "signoff_id": str(uuid4()), "migration_id": migration_id, "controller_name": request.controller_name,
        "signed_by_user": user.username, "signed_by_role": user.role, "attestation_text": ATTESTATION,
        "signed_at_utc": signed_at.isoformat(),
    }
    report["quarantined_fields_and_exceptions"]["release_attestation"] = identity
    report["signoff"] = dict(identity)
    archive = create_bundle(report, reconciliation.package, signing_key)
    stamp = report["signoff"]
    conn.begin()
    try:
        conn.execute("""
            INSERT INTO signoff_records (
                signoff_id, migration_id, manifest_sha256, signature_hex, signed_by_user, signed_by_role,
                attestation_text, total_legacy_dollars, total_verified_dollars, unexplained_dollars, signed_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [identity["signoff_id"], migration_id, stamp["manifest_sha256"], stamp["signature_hex"],
              user.username, user.role, ATTESTATION,
              sum(Decimal(row["legacy_total"]) for row in reconciliation.control_totals),
              sum(Decimal(row["verified_total"]) for row in reconciliation.control_totals),
              reconciliation.unexplained_dollars, signed_at.replace(tzinfo=None)])
        conn.execute("UPDATE migrations SET status = 'SIGNED', current_step = 7 WHERE migration_id = ?", [migration_id])
        publish_package(migration_id, archive)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return stamp_response(report)


@router.get("/api/export/{migration_id}/download")
async def download(
    migration_id: str,
    request: Request,
    artifact: Literal["bundle", "pdf", "json"] = "bundle",
    user: User = Depends(require_role(RELEASE_ROLES)),
    session: Session = Depends(current_session),
):
    check_csrf(request, session)
    path = package_path(migration_id)
    if not path.is_file():
        active_workspace(migration_id)
        raise HTTPException(409, "A controller must sign off before download.")

    data = read_package(path)
    if artifact == "bundle":
        async def mark_downloaded():
            conn = find_workspace_db(migration_id)
            if conn:
                conn.execute("UPDATE migrations SET export_downloaded = TRUE WHERE migration_id = ?", [migration_id])
        return Response(data, media_type="application/zip", background=BackgroundTask(mark_downloaded),
                        headers={"Content-Disposition": f'attachment; filename="{migration_id}_migration_package.zip"',
                                 "Cache-Control": "no-store"})

    name = REPORT_PDF if artifact == "pdf" else REPORT_JSON
    with ZipFile(BytesIO(data)) as archive:
        content = archive.read(name)
    return Response(content, media_type="application/pdf" if artifact == "pdf" else "application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
