"""Deterministic Rule Engine orchestrating registered domain and cross-domain rules."""

from __future__ import annotations

from decimal import Decimal
import json
from typing import Any, Dict, List
import duckdb

from app.config import settings
from app.domains import Finding, RuleContext, ordered_packs
from app.domains.base import Severity, Tier
from app.domains.cross_domain import CROSS_DOMAIN_RULES
from app.services.materializer import materialize_raw_to_canonical
from app.services.reconciliation import active_packs, financial_source_findings


def _tiered_primary_keys() -> dict[str, str]:
    """Return {table_name: primary_key} for canonical tables that carry a tier column."""
    return {
        target.name: target.primary_key
        for pack in ordered_packs()
        for target in pack.targets
        if target.has_tier_column
    }


def apply_tiers(conn: duckdb.DuckDBPyConnection, findings: list[Finding]) -> None:
    """Update entity row tier = 3 in one central pass for all Tier 3 findings."""
    pk_by_table = _tiered_primary_keys()
    for finding in findings:
        if int(finding.tier) != 3:
            continue
        pk = pk_by_table.get(finding.entity_table)
        if pk:
            conn.execute(
                f"UPDATE {finding.entity_table} SET tier = 3 WHERE {pk} = ?",
                [finding.record_ref],
            )


def _as_finding(item: Finding | dict[str, Any]) -> Finding:
    if isinstance(item, Finding):
        return item
    return Finding(
        rule_id=item["rule_id"],
        domain=item.get("domain", "core"),
        tier=item["tier"],
        severity=item["severity"],
        touches_money=bool(item["touches_money"]),
        entity_table=item["entity_table"],
        record_ref=item["record_ref"],
        message=item["message"],
        legacy_value=item.get("legacy_value"),
        expected_value=item.get("expected_value"),
        delta_amount=item.get("delta_amount"),
        related_domains=tuple(item.get("related_domains") or ()),
        finding_id=item["finding_id"],
    )


def run_deterministic_rules(conn: duckdb.DuckDBPyConnection, migration_id: str) -> Dict[str, Any]:
    """Execute active domain pack rules in dependency order, then eligible cross-domain rules."""
    packs = active_packs(conn, migration_id)
    active_names = {p.name for p in packs}
    materialize_raw_to_canonical(conn, migration_id, packs=packs)

    conn.execute("DELETE FROM validation_findings WHERE migration_id = ?", [migration_id])
    conn.execute("UPDATE domain_signoffs SET superseded = TRUE WHERE migration_id = ?", [migration_id])

    ctx = RuleContext(
        migration_id=migration_id,
        settings=settings,
        pack_configs={p.name: p.load_configs() for p in packs},
    )
    existing_tables = {
        row[0]
        for row in conn.execute("SELECT table_name FROM information_schema.tables").fetchall()
    }

    all_findings: list[Finding] = []
    for pack in packs:
        for rule in pack.rules:
            if set(rule.requires) <= existing_tables:
                all_findings.extend(_as_finding(f) for f in rule.run(conn, migration_id, ctx))

    all_findings.extend(_as_finding(f) for f in financial_source_findings(conn, migration_id))

    for rule in CROSS_DOMAIN_RULES:
        related = tuple(getattr(rule, "related_domains", ()))
        missing_domains = [d for d in related if d not in active_names]
        if missing_domains:
            all_findings.append(
                Finding(
                    rule_id="XD_SKIPPED",
                    domain="cross_domain",
                    tier=Tier.AUTO,
                    severity=Severity.INFO,
                    touches_money=False,
                    entity_table="cross_domain",
                    record_ref=rule.rule_id,
                    related_domains=related,
                    legacy_value=", ".join(missing_domains),
                    expected_value="Active related domains",
                    delta_amount=Decimal("0.00"),
                    message=f"Skipped {rule.rule_id}: inactive domain(s) ({', '.join(missing_domains)}).",
                )
            )
            continue
        all_findings.extend(_as_finding(f) for f in rule.run(conn, migration_id, ctx))

    apply_tiers(conn, all_findings)

    for finding in all_findings:
        related_json = json.dumps(list(finding.related_domains)) if finding.related_domains else None
        conn.execute(
            """
            INSERT INTO validation_findings (
                finding_id, migration_id, rule_id, domain, related_domains, severity, tier,
                touches_money, entity_table, record_ref, legacy_value,
                expected_value, delta_amount, message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                finding.finding_id,
                migration_id,
                finding.rule_id,
                finding.domain,
                related_json,
                str(finding.severity),
                int(finding.tier),
                bool(finding.touches_money),
                finding.entity_table,
                finding.record_ref,
                finding.legacy_value,
                finding.expected_value,
                finding.delta_amount,
                finding.message,
            ],
        )

    conn.execute(
        "UPDATE migrations SET current_step = 4, stale_from_step = CASE WHEN stale_from_step IS NOT NULL THEN 5 END WHERE migration_id = ?",
        [migration_id],
    )

    serialized = [
        {**f.to_dict(migration_id), "delta_amount": str(f.delta_amount)}
        for f in all_findings
    ]
    return {
        "migration_id": migration_id,
        "summary": validation_summary(conn, migration_id),
        "findings": serialized,
    }


def validation_summary(conn: duckdb.DuckDBPyConnection, migration_id: str) -> Dict[str, Any]:
    """Summarize Tier 1 clean rows and validation finding counts for active packs."""
    packs = active_packs(conn, migration_id)
    materialized_targets = {
        spec.target_table for p in packs for spec in p.sources if spec.materialize
    } | {
        extra for p in packs for spec in p.sources for extra in spec.extra_targets
    }
    tiered_tables = [
        target.name
        for p in packs
        for target in p.targets
        if target.has_tier_column and target.name in materialized_targets
    ]
    tier1_clean = sum(
        conn.execute(f"SELECT COUNT(*) FROM {table} WHERE tier = 1").fetchone()[0]
        for table in tiered_tables
    )
    total, tier2, tier3, amount = conn.execute(
        """
        SELECT COUNT(*), COUNT(*) FILTER (WHERE tier = 2), COUNT(*) FILTER (WHERE tier = 3),
               COALESCE(SUM(ABS(delta_amount)) FILTER (WHERE touches_money), 0.00)
        FROM validation_findings WHERE migration_id = ?
        """,
        [migration_id],
    ).fetchone()
    return {
        "tier1_clean_records": tier1_clean,
        "tier2_warning_count": tier2,
        "tier3_critical_count": tier3,
        "total_findings": total,
        "unexplained_dollars": str(amount),
    }
