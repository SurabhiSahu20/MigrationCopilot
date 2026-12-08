"""Per-domain status, signed report sections, and department sign-off enforcement."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException

from app.domains import ordered_packs
from app.domains import pack as get_pack
from app.models.auth import User
from app.services.reconciliation import ZERO, Reconciliation, active_packs, reconcile, records
from app.services.workspace import require_writable_workspace

DOMAIN_MANIFEST_KEYS = ("control_totals", "record_counts", "findings_summary", "decisions")


def pack_has_money_fields(pack: Any) -> bool:
    """Return True if any target table in the domain pack defines an is_money field."""
    return any(f.is_money for target in pack.targets for f in target.fields)


def canonical_json(value: Any) -> bytes:
    """Serialize any JSON-compatible value canonically for SHA-256 hashing."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")


def parse_related_domains(raw: Any) -> list[str]:
    """Safely parse a stored JSON list or iterable of related domain names."""
    if not raw:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(item) for item in raw if item]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return [part.strip() for part in raw.split(",") if part.strip()]
        if isinstance(parsed, list):
            return [str(item) for item in parsed if item]
    return []


def _format_ts(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        ts = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return ts.isoformat()
    return str(value)


def domain_record_counts(conn: Any, pack: Any) -> dict[str, Any]:
    """Return staged source row counts and materialized canonical row counts for one pack."""
    staged = {
        row[0]
        for row in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE starts_with(table_name, 'raw_')"
        ).fetchall()
    }
    sources: dict[str, int] = {}
    for spec in pack.sources:
        sources[spec.raw_table] = (
            conn.execute(f"SELECT COUNT(*) FROM {spec.raw_table}").fetchone()[0]
            if spec.raw_table in staged
            else 0
        )
    targets = {
        target.name: conn.execute(f"SELECT COUNT(*) FROM {target.name}").fetchone()[0]
        for target in pack.targets
    }
    return {
        "sources": sources,
        "targets": targets,
        "total_source_rows": sum(sources.values()),
        "total_target_rows": sum(targets.values()),
    }


def domain_findings_summary(conn: Any, migration_id: str, pack: Any) -> dict[str, int]:
    """Return tier 1/2/3 and info finding counts scoped to one domain pack."""
    tier1 = sum(
        conn.execute(f"SELECT COUNT(*) FROM {target.name} WHERE tier = 1").fetchone()[0]
        for target in pack.targets
        if target.has_tier_column
    )
    rows = conn.execute(
        """
        SELECT severity, tier, COUNT(*)
        FROM validation_findings
        WHERE migration_id = ? AND domain = ?
        GROUP BY severity, tier
        """,
        [migration_id, pack.name],
    ).fetchall()
    tier2 = sum(cnt for sev, tier, cnt in rows if sev != "INFO" and tier == 2)
    tier3 = sum(cnt for sev, tier, cnt in rows if sev != "INFO" and tier == 3)
    info = sum(cnt for sev, _tier, cnt in rows if sev == "INFO")
    return {"tier1": tier1, "tier2": tier2, "tier3": tier3, "info": info, "total": tier2 + tier3}


def active_domain_signoffs(conn: Any, migration_id: str) -> dict[str, dict[str, Any]]:
    """Return active non-superseded domain sign-off stamps keyed by domain name."""
    rows = conn.execute(
        """
        SELECT domain, signed_by_user, signed_by_role, domain_manifest_sha256, signed_at_utc
        FROM domain_signoffs
        WHERE migration_id = ? AND NOT superseded
        ORDER BY signed_at_utc DESC
        """,
        [migration_id],
    ).fetchall()
    result: dict[str, dict[str, Any]] = {}
    for domain, user, role, digest, signed_at in rows:
        if domain not in result:
            result[domain] = {
                "domain": domain,
                "signed_by_user": user,
                "signed_by_role": role,
                "domain_manifest_sha256": digest,
                "signed_at_utc": _format_ts(signed_at),
            }
    return result


def compute_domain_manifest_sha256(section: dict[str, Any]) -> str:
    """Compute SHA-256 hex digest of a domain report section excluding its signoff stamp."""
    payload = {key: section[key] for key in DOMAIN_MANIFEST_KEYS}
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def domain_report_section(
    conn: Any,
    migration_id: str,
    pack: Any,
    reconciliation: Reconciliation,
    *,
    signoff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble one domain pack's section for report preview, signing, and bundle export."""
    decisions = records(
        conn,
        """
        SELECT record_ref, entity_table, rule_id, tier, status, decision_note, reviewer_role, decided_at
        FROM review_queue
        WHERE migration_id = ? AND domain = ? AND status <> 'SUPERSEDED'
        ORDER BY tier DESC, record_ref, rule_id, review_id
        """,
        [migration_id, pack.name],
    )
    for row in decisions:
        row["decided_at"] = _format_ts(row.get("decided_at"))
    return {
        "control_totals": reconciliation.domain_control_totals.get(pack.name, []),
        "unexplained_dollars": str(reconciliation.domain_unexplained.get(pack.name, ZERO)),
        "record_counts": domain_record_counts(conn, pack),
        "findings_summary": domain_findings_summary(conn, migration_id, pack),
        "decisions": decisions,
        "signoff": signoff,
    }


def cross_domain_report_section(conn: Any, migration_id: str) -> dict[str, Any]:
    """Assemble cross-domain findings and review decisions for the signed report."""
    findings = records(
        conn,
        """
        SELECT rule_id, related_domains, severity, tier, touches_money, entity_table,
               record_ref, legacy_value, expected_value, delta_amount, message
        FROM validation_findings
        WHERE migration_id = ? AND domain = 'cross_domain'
        ORDER BY tier DESC, rule_id, entity_table, record_ref
        """,
        [migration_id],
    )
    for row in findings:
        row["related_domains"] = parse_related_domains(row.get("related_domains"))
        row["delta_amount"] = str(row["delta_amount"]) if row.get("delta_amount") is not None else "0.00"

    decisions = records(
        conn,
        """
        SELECT record_ref, entity_table, rule_id, related_domains, tier, status,
               decision_note, reviewer_role, decided_at
        FROM review_queue
        WHERE migration_id = ? AND domain = 'cross_domain' AND status <> 'SUPERSEDED'
        ORDER BY tier DESC, record_ref, rule_id, review_id
        """,
        [migration_id],
    )
    for row in decisions:
        row["related_domains"] = parse_related_domains(row.get("related_domains"))
        row["decided_at"] = _format_ts(row.get("decided_at"))
    return {"findings": findings, "decisions": decisions}


def _cross_domain_overview(
    conn: Any,
    migration_id: str,
    reconciliation: Reconciliation | None,
) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT severity, tier, COUNT(*)
        FROM validation_findings
        WHERE migration_id = ? AND domain = 'cross_domain'
        GROUP BY severity, tier
        """,
        [migration_id],
    ).fetchall()
    tier2 = sum(cnt for sev, tier, cnt in rows if sev != "INFO" and tier == 2)
    tier3 = sum(cnt for sev, tier, cnt in rows if sev != "INFO" and tier == 3)
    info = sum(cnt for sev, _tier, cnt in rows if sev == "INFO")
    pending_t3 = reconciliation.domain_pending_tier3.get("cross_domain", 0) if reconciliation else 0
    return {
        "findings_by_tier": {"tier2": tier2, "tier3": tier3, "info": info},
        "findings_count": tier2 + tier3,
        "skipped_count": info,
        "pending_tier3": pending_t3,
        "can_release": pending_t3 == 0,
    }


def get_domains_overview(conn: Any, migration_id: str, user_role: str) -> dict[str, Any]:
    """Return per-pack status, counts, findings, control totals, and sign-off state."""
    active_names = {pack.name for pack in active_packs(conn, migration_id)}
    current_step, stale_from_step = conn.execute(
        "SELECT current_step, stale_from_step FROM migrations WHERE migration_id = ?",
        [migration_id],
    ).fetchone()
    reconciliation = reconcile(conn, migration_id) if current_step >= 4 else None
    signoffs = active_domain_signoffs(conn, migration_id)

    cards = []
    for pack in ordered_packs():
        is_active = pack.name in active_names
        rc = domain_record_counts(conn, pack)
        rows_loaded = rc["total_source_rows"] or rc["total_target_rows"]
        fs = domain_findings_summary(conn, migration_id, pack)
        pending_t3 = reconciliation.domain_pending_tier3.get(pack.name, 0) if reconciliation else 0
        ct = reconciliation.domain_control_totals.get(pack.name, []) if (reconciliation and is_active) else []
        unexplained = (
            str(reconciliation.domain_unexplained.get(pack.name, ZERO))
            if (reconciliation and is_active)
            else "0.00"
        )
        blockers = reconciliation.domain_blockers.get(pack.name, []) if (reconciliation and is_active) else []
        signoff_row = signoffs.get(pack.name)
        can_sign = bool(
            is_active
            and reconciliation is not None
            and current_step >= 6
            and stale_from_step is None
            and pending_t3 == 0
            and Decimal(unexplained) == ZERO
            and not blockers
        )
        cards.append(
            {
                "name": pack.name,
                "display_name": pack.display_name,
                "depth": pack.depth.value,
                "depends_on": list(pack.depends_on),
                "active": is_active,
                "signoff_roles": list(pack.signoff_roles),
                "can_user_sign": user_role in pack.signoff_roles,
                "has_money_fields": pack_has_money_fields(pack),
                "rows_loaded": rows_loaded,
                "record_counts": rc,
                "findings_by_tier": fs,
                "pending_tier3": pending_t3,
                "control_totals": ct,
                "unexplained_dollars": unexplained,
                "blockers": blockers,
                "can_sign": can_sign,
                "signed": signoff_row is not None,
                "signoff": signoff_row,
            }
        )

    active_cards = [card for card in cards if card["active"]]
    return {
        "migration_id": migration_id,
        "domains": cards,
        "cross_domain": _cross_domain_overview(conn, migration_id, reconciliation),
        "all_active_domains_signed": bool(active_cards) and all(card["signed"] for card in active_cards),
    }


def _next_signoff_timestamp(conn: Any, migration_id: str, domain: str) -> datetime:
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    latest = conn.execute(
        "SELECT MAX(signed_at_utc) FROM domain_signoffs WHERE migration_id = ? AND domain = ?",
        [migration_id, domain],
    ).fetchone()[0]
    if latest is not None and now_naive <= latest:
        return latest + timedelta(microseconds=1)
    return now_naive


def sign_domain(conn: Any, migration_id: str, domain: str, user: User) -> dict[str, Any]:
    """Validate domain readiness and RBAC, then record a domain sign-off stamp."""
    require_writable_workspace(conn, migration_id)
    try:
        pack = get_pack(domain)
    except KeyError as error:
        raise HTTPException(404, f"Unknown domain pack: {domain}") from error

    if user.role not in pack.signoff_roles:
        if pack_has_money_fields(pack):
            raise HTTPException(
                403,
                f"Role '{user.role}' cannot sign off domain '{pack.name}': contains protected money fields and requires {', '.join(pack.signoff_roles)} sign-off.",
            )
        raise HTTPException(
            403,
            f"Role '{user.role}' cannot sign off domain '{pack.name}' (requires {', '.join(pack.signoff_roles)}).",
        )
    if pack.name not in {p.name for p in active_packs(conn, migration_id)}:
        raise HTTPException(409, f"Domain '{pack.name}' has no loaded source or target data.")

    current_step, stale_from_step = conn.execute(
        "SELECT current_step, stale_from_step FROM migrations WHERE migration_id = ?",
        [migration_id],
    ).fetchone()
    if current_step < 6 or stale_from_step is not None:
        raise HTTPException(409, "Complete validation, deduplication, and routing before domain sign-off.")

    reconciliation = reconcile(conn, migration_id)
    pending_t3 = reconciliation.domain_pending_tier3.get(pack.name, 0)
    if pending_t3 > 0:
        raise HTTPException(409, f"Resolve all pending Tier 3 items in domain '{pack.name}' before sign-off.")
    if reconciliation.domain_unexplained.get(pack.name, ZERO) != ZERO:
        raise HTTPException(409, f"Resolve all unexplained dollars in domain '{pack.name}' before sign-off.")
    if reconciliation.domain_blockers.get(pack.name):
        raise HTTPException(409, f"Resolve all blockers in domain '{pack.name}' before sign-off.")

    section = domain_report_section(conn, migration_id, pack, reconciliation, signoff=None)
    manifest_sha = compute_domain_manifest_sha256(section)
    existing = active_domain_signoffs(conn, migration_id).get(pack.name)
    if existing and existing["domain_manifest_sha256"] == manifest_sha:
        return {**existing, "migration_id": migration_id, "display_name": pack.display_name, "superseded": False}

    signed_at_naive = _next_signoff_timestamp(conn, migration_id, pack.name)
    conn.begin()
    try:
        conn.execute(
            "UPDATE domain_signoffs SET superseded = TRUE WHERE migration_id = ? AND domain = ? AND NOT superseded",
            [migration_id, pack.name],
        )
        conn.execute(
            """
            INSERT INTO domain_signoffs (
                migration_id, domain, signed_by_user, signed_by_role,
                domain_manifest_sha256, signed_at_utc, superseded
            ) VALUES (?, ?, ?, ?, ?, ?, FALSE)
            """,
            [migration_id, pack.name, user.username, user.role, manifest_sha, signed_at_naive],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {
        "migration_id": migration_id,
        "domain": pack.name,
        "display_name": pack.display_name,
        "signed_by_user": user.username,
        "signed_by_role": user.role,
        "domain_manifest_sha256": manifest_sha,
        "signed_at_utc": _format_ts(signed_at_naive),
        "superseded": False,
    }


def verify_domain_signoffs_for_release(
    conn: Any,
    migration_id: str,
    reconciliation: Reconciliation,
) -> dict[str, dict[str, Any]]:
    """Enforce zero pending cross-domain Tier 3 and valid active sign-offs for all active packs."""
    if reconciliation.domain_pending_tier3.get("cross_domain", 0) > 0:
        raise HTTPException(409, "Resolve all pending cross-domain Tier 3 blockers before final sign-off.")
    signoffs = active_domain_signoffs(conn, migration_id)
    active = active_packs(conn, migration_id)
    if not active:
        raise HTTPException(409, "No active domains found for final release.")
    unsigned = [pack.name for pack in active if pack.name not in signoffs]
    if unsigned:
        raise HTTPException(
            409,
            f"All active domains must be signed off before final release (unsigned: {', '.join(unsigned)}).",
        )
    for pack in active:
        section = domain_report_section(conn, migration_id, pack, reconciliation, signoff=None)
        if compute_domain_manifest_sha256(section) != signoffs[pack.name]["domain_manifest_sha256"]:
            raise HTTPException(409, f"Domain '{pack.name}' changed since sign-off; re-sign before final release.")
    return {pack.name: signoffs[pack.name] for pack in active}


def supersede_dependent_domain_signoffs(
    conn: Any,
    migration_id: str,
    domain: str,
    *,
    include_dependents: bool = False,
    related_domains: list[str] | None = None,
) -> None:
    """Supersede domain sign-offs affected by a review decision or newly routed findings."""
    targets = set(related_domains or []) if domain == "cross_domain" else {domain}
    if include_dependents and domain != "cross_domain":
        changed = True
        while changed:
            changed = False
            for pack in ordered_packs():
                if pack.name not in targets and any(dep in targets for dep in pack.depends_on):
                    targets.add(pack.name)
                    changed = True
    for dom in sorted(targets):
        conn.execute(
            "UPDATE domain_signoffs SET superseded = TRUE WHERE migration_id = ? AND domain = ? AND NOT superseded",
            [migration_id, dom],
        )
