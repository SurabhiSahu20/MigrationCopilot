"""Domain classification review, rule-plan preview, and mandatory gate confirmation."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any
import uuid

from fastapi import HTTPException

from app.domains import ordered_packs
from app.domains.base import DomainPack
from app.domains.cross_domain.rules import CROSS_DOMAIN_RULES
from app.models.auth import User
from app.services.domain_signoff import pack_has_money_fields
from app.services.ingestion import get_source_classifications
from app.services.materializer import get_source_targets, quote_identifier
from app.services.upload_classification import evaluate_required_groups, header_keys
from app.services.workspace import invalidate_downstream, require_writable_workspace

EXCLUDED_SOURCE_MARKER = "__excluded__"


def _packs_by_name() -> dict[str, DomainPack]:
    return {pack.name: pack for pack in ordered_packs()}


def _raw_table_to_domain() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for pack in ordered_packs():
        for spec in pack.sources:
            mapping[spec.raw_table] = pack.name
    return mapping


def _format_ts(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        utc_ts = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return utc_ts.isoformat()
    return str(value)


def _missing_required_for_table(conn: Any, table_name: str, raw_table: str) -> list[str]:
    domain_name = _raw_table_to_domain().get(raw_table)
    if not domain_name:
        return []
    pack = _packs_by_name().get(domain_name)
    if pack is None:
        return []
    rule = pack.load_vocab().get("sources", {}).get(raw_table)
    if not isinstance(rule, dict):
        return []
    cols = [
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
            [table_name],
        ).fetchall()
    ]
    col_keys = [(col, header_keys(col)) for col in cols]
    _, missing_req, _ = evaluate_required_groups(col_keys, rule)
    return missing_req


def _missing_required_warning(raw_table: str, file_name: str, missing_item: str, pack: DomainPack) -> str:
    text = missing_item.lower()
    if raw_table == "raw_gl_journals":
        if "credit" in text or "debit" in text:
            return (
                f"File '{file_name}' assigned to '{raw_table}' is missing required column "
                f"({missing_item}): RULE_GL_004 will flag every journal as unbalanced."
            )
        return (
            f"File '{file_name}' assigned to '{raw_table}' is missing required column "
            f"({missing_item}): RULE_TYPE_006 and RULE_GL_004 may flag records."
        )
    if raw_table in ("raw_repair_orders", "raw_ro_lines"):
        return (
            f"File '{file_name}' assigned to '{raw_table}' is missing required column "
            f"({missing_item}): RULE_RO_003 and RULE_TYPE_001 may flag records."
        )
    if raw_table == "raw_vehicles":
        return (
            f"File '{file_name}' assigned to '{raw_table}' is missing required column "
            f"({missing_item}): RULE_FMT_002 and RULE_FK_001 may flag records."
        )
    if raw_table == "raw_inventory":
        return (
            f"File '{file_name}' assigned to '{raw_table}' is missing required column "
            f"({missing_item}): RULE_INV_001 and cross-domain rules (XD_001..XD_004) may flag records."
        )
    if raw_table.startswith("raw_customers_"):
        return (
            f"File '{file_name}' assigned to '{raw_table}' is missing required column "
            f"({missing_item}): RULE_FMT_001 and customer deduplication may be affected."
        )
    rule_ids = ", ".join(r.rule_id for r in pack.rules) or "domain validation rules"
    return (
        f"File '{file_name}' assigned to '{raw_table}' is missing required column "
        f"({missing_item}): {rule_ids} may flag records."
    )


def _available_targets_metadata() -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for pack in ordered_packs():
        for spec in pack.sources:
            items.append(
                {
                    "raw_table": spec.raw_table,
                    "domain": pack.name,
                    "display_name": pack.display_name,
                    "target_table": spec.target_table,
                }
            )
    return items


def build_rule_plan(conn: Any, migration_id: str) -> dict[str, Any]:
    """Compute which domain packs, rules, cross-domain checks, and warnings follow from assigned sources."""
    classifications = get_source_classifications(conn, migration_id)
    existing_raw = {
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE starts_with(table_name, 'raw_')"
        ).fetchall()
    }
    active_files = [c for c in classifications if c.get("assigned_raw_table") != EXCLUDED_SOURCE_MARKER]
    assigned_tables = {
        str(c["assigned_raw_table"])
        for c in active_files
        if c.get("assigned_raw_table") and str(c["assigned_raw_table"]) in existing_raw
    }
    raw_to_domain = _raw_table_to_domain()
    packs_by_name = _packs_by_name()

    direct_domains = {raw_to_domain[t] for t in assigned_tables if t in raw_to_domain}
    active_domains = [pack.name for pack in ordered_packs() if pack.name in direct_domains]
    active_set = set(active_domains)

    domain_entries: list[dict[str, Any]] = []
    active_rule_count = 0
    for pack in ordered_packs():
        matched_tables = sorted(spec.raw_table for spec in pack.sources if spec.raw_table in assigned_tables)
        is_active = pack.name in active_set
        all_rule_ids = [rule.rule_id for rule in pack.rules]
        reason = "source_assigned" if is_active else "not_present"
        if is_active:
            active_rule_count += len(all_rule_ids)
        domain_entries.append(
            {
                "domain": pack.name,
                "display_name": pack.display_name,
                "active": is_active,
                "reason": reason,
                "assigned_tables": matched_tables,
                "rule_ids": all_rule_ids if is_active else [],
                "skipped_rule_ids": [] if is_active else all_rule_ids,
                "control_totals": [ct.metric for ct in pack.control_totals] if is_active else [],
                "signoff_roles": list(pack.signoff_roles),
                "requires_money_approval": pack_has_money_fields(pack),
            }
        )

    cross_domain_entries: list[dict[str, Any]] = []
    active_cross_count = 0
    for rule in CROSS_DOMAIN_RULES:
        related = list(getattr(rule, "related_domains", ()))
        will_run = bool(related) and set(related).issubset(active_set)
        if will_run:
            active_cross_count += 1
            xd_reason = "all_related_domains_active"
        else:
            missing_domains = [d for d in related if d not in active_set]
            xd_reason = f"inactive_domains: {', '.join(missing_domains)}"
        cross_domain_entries.append(
            {
                "rule_id": rule.rule_id,
                "related_domains": related,
                "will_run": will_run,
                "reason": xd_reason,
            }
        )

    warnings: list[str] = []
    seen_warnings: set[str] = set()
    for item in active_files:
        raw_table = item.get("assigned_raw_table")
        if not raw_table or raw_table not in raw_to_domain:
            continue
        pack = packs_by_name[raw_to_domain[raw_table]]
        for missing_col in item.get("missing_required") or []:
            msg = _missing_required_warning(raw_table, item["file_name"], missing_col, pack)
            if msg not in seen_warnings:
                seen_warnings.add(msg)
                warnings.append(msg)

    for pack in ordered_packs():
        if pack.name not in active_set:
            continue
        for dep in pack.depends_on:
            if dep not in active_set:
                msg = (
                    f"Domain '{pack.name}' depends on '{dep}', which has no assigned source files; "
                    f"cross-domain or reference checks involving '{dep}' may skip or flag records."
                )
                if msg not in seen_warnings:
                    seen_warnings.add(msg)
                    warnings.append(msg)

    return {
        "active_domains": active_domains,
        "domains": domain_entries,
        "cross_domain_rules": cross_domain_entries,
        "warnings": warnings,
        "total_active_rules": active_rule_count,
        "total_active_cross_domain_rules": active_cross_count,
    }


def _clear_stale_table_artifacts(conn: Any, migration_id: str, table_names: list[str | None]) -> None:
    targets = sorted({str(t) for t in table_names if t and str(t).startswith("raw_")})
    if not targets:
        return
    placeholders = ", ".join("?" for _ in targets)
    params: list[Any] = [migration_id, *targets]
    conn.execute(
        f"DELETE FROM mapping_proposals WHERE migration_id = ? AND legacy_table IN ({placeholders})",
        params,
    )
    conn.execute(
        f"DELETE FROM mapping_outbound_requests WHERE migration_id = ? AND legacy_table IN ({placeholders})",
        params,
    )
    conn.execute(
        f"DELETE FROM quarantined_columns WHERE migration_id = ? AND legacy_table IN ({placeholders})",
        params,
    )


def _reset_confirmation_state(conn: Any, migration_id: str, *, invalidate: bool = True) -> None:
    if invalidate:
        invalidate_downstream(conn, migration_id)
    row = conn.execute(
        "SELECT current_step, stale_from_step FROM migrations WHERE migration_id = ?",
        [migration_id],
    ).fetchone()
    old_step = int(row[0]) if row and row[0] is not None else 1
    old_stale = row[1] if row else None
    new_step = min(old_step, 2) if invalidate else old_step
    new_stale = (
        min(old_stale, 3) if old_stale is not None else 3
    ) if (invalidate and old_step >= 3) else old_stale
    conn.execute(
        """
        UPDATE migrations
        SET domains_confirmed = FALSE,
            active_domains = NULL,
            domains_confirmed_by = NULL,
            domains_confirmed_at = NULL,
            current_step = ?,
            stale_from_step = ?
        WHERE migration_id = ?
        """,
        [new_step, new_stale, migration_id],
    )


def get_classification_state(conn: Any, migration_id: str) -> dict[str, Any]:
    """Return classification evidence, excluded files, confirmation flags, and dry-run rule plan."""
    row = conn.execute(
        """
        SELECT domains_confirmed, active_domains, domains_confirmed_by, domains_confirmed_at
        FROM migrations
        WHERE migration_id = ?
        """,
        [migration_id],
    ).fetchone()
    if not row:
        raise HTTPException(404, f"Migration '{migration_id}' not found.")

    domains_confirmed = bool(row[0])
    stored_active = json.loads(row[1]) if isinstance(row[1], str) else (row[1] or [])
    confirmed_by = row[2]
    confirmed_at = _format_ts(row[3])

    all_classifications = get_source_classifications(conn, migration_id)
    active_files: list[dict[str, Any]] = []
    excluded_files: list[dict[str, Any]] = []
    for item in all_classifications:
        if item.get("assigned_raw_table") == EXCLUDED_SOURCE_MARKER:
            excluded_files.append(
                {
                    "classification_id": item["classification_id"],
                    "file_name": item["file_name"],
                    "detected_raw_table": item.get("detected_raw_table"),
                    "detected_domain": item.get("detected_domain"),
                    "row_count": item["row_count"],
                    "exclude_reason": item.get("exclude_reason"),
                }
            )
        else:
            active_files.append(item)

    unassigned_count = sum(1 for item in active_files if not item.get("assigned_raw_table"))
    collision_count = sum(
        1 for item in active_files if item.get("collision") and not item.get("assigned_raw_table")
    )
    can_confirm = len(active_files) > 0 and unassigned_count == 0
    rule_plan = build_rule_plan(conn, migration_id)

    return {
        "migration_id": migration_id,
        "domains_confirmed": domains_confirmed,
        "active_domains": [str(d) for d in stored_active] if domains_confirmed else [],
        "domains_confirmed_by": confirmed_by,
        "domains_confirmed_at": confirmed_at,
        "can_confirm": can_confirm,
        "unassigned_count": unassigned_count,
        "collision_count": collision_count,
        "files": active_files,
        "excluded_files": excluded_files,
        "available_targets": _available_targets_metadata(),
        "rule_plan": rule_plan,
    }


def reassign_classification(
    conn: Any,
    migration_id: str,
    classification_id: str,
    *,
    raw_table: str,
    reason: str | None,
    user: User,
) -> dict[str, Any]:
    """Assign a staged source file to a raw_* table or exclude it, invalidating downstream state."""
    require_writable_workspace(conn, migration_id)
    valid_targets = get_source_targets()
    if raw_table != "exclude" and raw_table not in valid_targets:
        raise HTTPException(422, f"Unknown source table '{raw_table}'.")

    row = conn.execute(
        """
        SELECT file_name, staging_table, assigned_raw_table, evidence_json
        FROM source_classifications
        WHERE migration_id = ? AND classification_id = ?
        """,
        [migration_id, classification_id],
    ).fetchone()
    if not row:
        raise HTTPException(404, f"Classification '{classification_id}' not found.")

    file_name, current_staging, current_assigned, raw_evidence = row
    evidence = json.loads(raw_evidence) if isinstance(raw_evidence, str) else (raw_evidence or {})

    if raw_table == "exclude":
        if current_assigned == EXCLUDED_SOURCE_MARKER:
            return get_classification_state(conn, migration_id)
        conn.begin()
        try:
            # Supersede existing downstream ledger rows before appending EXCLUDED_SOURCE_FILE.
            _reset_confirmation_state(conn, migration_id, invalidate=True)
            _clear_stale_table_artifacts(conn, migration_id, [current_staging, current_assigned])
            if current_staging and str(current_staging).startswith("raw_"):
                conn.execute(f"DROP TABLE IF EXISTS {quote_identifier(str(current_staging))}")
            evidence["collision"] = False
            if reason:
                evidence["exclude_reason"] = reason
            conn.execute(
                """
                UPDATE source_classifications
                SET assigned_raw_table = ?,
                    staging_table = ?,
                    method = 'human_override',
                    evidence_json = CAST(? AS JSON)
                WHERE migration_id = ? AND classification_id = ?
                """,
                [
                    EXCLUDED_SOURCE_MARKER,
                    EXCLUDED_SOURCE_MARKER,
                    json.dumps(evidence),
                    migration_id,
                    classification_id,
                ],
            )
            conn.execute(
                """
                INSERT INTO reconciliation_ledger (
                    ledger_id, review_id, migration_id, entity_table, record_ref,
                    tier, action, legacy_amount, verified_amount, variance_amount,
                    actor, superseded
                ) VALUES (?, NULL, ?, ?, ?, 0, 'EXCLUDED_SOURCE_FILE', 0.00, 0.00, 0.00, ?, FALSE)
                """,
                [
                    f"led_{uuid.uuid4().hex[:12]}",
                    migration_id,
                    current_assigned or current_staging or "unassigned",
                    f"{file_name}: {reason}" if reason else file_name,
                    user.username,
                ],
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return get_classification_state(conn, migration_id)

    if current_assigned == EXCLUDED_SOURCE_MARKER:
        raise HTTPException(409, "Excluded source file cannot be reassigned; re-upload the file to include it.")

    conflict = conn.execute(
        """
        SELECT classification_id, file_name
        FROM source_classifications
        WHERE migration_id = ?
          AND classification_id <> ?
          AND (assigned_raw_table = ? OR staging_table = ?)
        """,
        [migration_id, classification_id, raw_table, raw_table],
    ).fetchone()
    if conflict:
        raise HTTPException(409, f"Source table '{raw_table}' is already assigned to '{conflict[1]}'.")

    if raw_table != current_staging:
        table_exists = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?",
            [raw_table],
        ).fetchone()[0]
        if table_exists:
            raise HTTPException(409, f"Source table '{raw_table}' already exists in this workspace.")

    conn.begin()
    try:
        _reset_confirmation_state(conn, migration_id, invalidate=True)
        if raw_table != current_staging:
            _clear_stale_table_artifacts(conn, migration_id, [current_staging, current_assigned, raw_table])
            conn.execute(
                f"ALTER TABLE {quote_identifier(str(current_staging))} RENAME TO {quote_identifier(raw_table)}"
            )
        evidence["collision"] = False
        evidence["missing_required"] = _missing_required_for_table(conn, raw_table, raw_table)
        conn.execute(
            """
            UPDATE source_classifications
            SET assigned_raw_table = ?,
                staging_table = ?,
                method = 'human_override',
                evidence_json = CAST(? AS JSON)
            WHERE migration_id = ? AND classification_id = ?
            """,
            [raw_table, raw_table, json.dumps(evidence), migration_id, classification_id],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_classification_state(conn, migration_id)


def confirm_domains(conn: Any, migration_id: str, user: User) -> dict[str, Any]:
    """Lock in the domain set after verifying every active file is assigned, and log audit entry."""
    require_writable_workspace(conn, migration_id)
    state = get_classification_state(conn, migration_id)
    if not state["files"]:
        raise HTTPException(409, "At least one active source file is required before confirming domains.")
    if not state["can_confirm"]:
        raise HTTPException(
            409,
            f"Assign or exclude all unassigned source files before confirming domains ({state['unassigned_count']} remaining).",
        )

    plan = state["rule_plan"]
    active_domains = plan["active_domains"]
    confirmed_at = datetime.now(timezone.utc).replace(tzinfo=None)

    conn.begin()
    try:
        conn.execute(
            """
            UPDATE migrations
            SET domains_confirmed = TRUE,
                active_domains = CAST(? AS JSON),
                domains_confirmed_by = ?,
                domains_confirmed_at = ?
            WHERE migration_id = ?
            """,
            [json.dumps(active_domains), user.username, confirmed_at, migration_id],
        )
        conn.execute(
            """
            INSERT INTO reconciliation_ledger (
                ledger_id, review_id, migration_id, entity_table, record_ref,
                tier, action, legacy_amount, verified_amount, variance_amount,
                actor, superseded
            ) VALUES (?, NULL, ?, 'domains', ?, 0, 'DOMAINS_CONFIRMED', 0.00, 0.00, 0.00, ?, FALSE)
            """,
            [
                f"led_{uuid.uuid4().hex[:12]}",
                migration_id,
                ", ".join(active_domains),
                user.username,
            ],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {
        "migration_id": migration_id,
        "domains_confirmed": True,
        "active_domains": active_domains,
        "domains_confirmed_by": user.username,
        "domains_confirmed_at": _format_ts(confirmed_at),
        "warnings": plan["warnings"],
        "rule_plan": plan,
    }


def unconfirm_domains(conn: Any, migration_id: str, user: User) -> dict[str, Any]:
    """Re-open domain assignments and confirmation for edits without dropping staged files."""
    _ = user
    require_writable_workspace(conn, migration_id)
    conn.begin()
    try:
        conn.execute("UPDATE domain_signoffs SET superseded = TRUE WHERE migration_id = ?", [migration_id])
        _reset_confirmation_state(conn, migration_id, invalidate=False)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_classification_state(conn, migration_id)
