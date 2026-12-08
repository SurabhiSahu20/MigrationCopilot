"""Three-Tier Deterministic Router categorizing validation and dedup findings into review queues."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any, Dict
import duckdb

from app.domains import ordered_packs
from app.domains.cross_domain import enrich_cross_domain_review
from app.services.domain_signoff import parse_related_domains, supersede_dependent_domain_signoffs
from app.services.reconciliation import log_void_orders, reconcile


def build_three_tier_review_queue(conn: duckdb.DuckDBPyConnection, migration_id: str) -> Dict[str, Any]:
    """Route all records into Tier 1 (Auto-Apply), Tier 2 (One-Click), and Tier 3 (Blocked Human Queue)."""
    packs = ordered_packs()
    newly_routed_domains: set[str] = set()

    # Keep reviewed decisions and skip already-routed findings on retries.
    routed = set(
        conn.execute(
            """
            SELECT entity_table, record_ref, rule_id FROM review_queue
            WHERE migration_id = ? AND status <> 'SUPERSEDED'
            """,
            [migration_id],
        ).fetchall()
    )

    # 1. ROUTE VALIDATION FINDINGS
    findings = conn.execute(
        """
        SELECT
            finding_id, rule_id, domain, related_domains, severity, tier, touches_money,
            entity_table, record_ref, legacy_value, expected_value,
            delta_amount, message
        FROM actionable_validation_findings f
        WHERE f.migration_id = ?
        """,
        [migration_id],
    ).fetchall()

    for f in findings:
        _f_id, r_id, domain, related_domains, _sev, tier, touches_money, tbl, ref, leg_val, exp_val, delta, msg = f

        delta_dec = delta if delta is not None else Decimal("0.00")
        item_type = "FINANCIAL_DISCREPANCY" if touches_money else "DATA_INTEGRITY"
        if r_id == "RULE_TYPE_006" and tier == 2:
            item_type = "DATE_NORMALIZATION"

        if (tbl, ref, r_id) in routed:
            continue

        legacy_payload = {
            "entity": tbl,
            "record_id": ref,
            "legacy_value": leg_val,
            "rule_id": r_id,
            "message": msg,
        }
        proposed_payload = {
            "entity": tbl,
            "record_id": ref,
            "expected_value": exp_val,
            "delta": str(delta_dec),
            "historical_order": r_id in {"RULE_FK_005_CLOSED", "RULE_FK_005_POST"} and tier == 2,
            "rule_id": r_id,
        }

        for pack in packs:
            if pack.review_enricher is not None:
                pack.review_enricher(conn, r_id, ref, legacy_payload, proposed_payload)
        enrich_cross_domain_review(conn, r_id, ref, legacy_payload, proposed_payload)

        rev_id = f"rev_{uuid.uuid4().hex[:10]}"
        conn.execute(
            """
            INSERT INTO review_queue (
                review_id, migration_id, tier, item_type, domain, related_domains, entity_table,
                record_ref, rule_id, touches_money, legacy_payload_json,
                proposed_payload_json, dollar_delta, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                rev_id,
                migration_id,
                tier,
                item_type,
                domain or "core",
                related_domains,
                tbl,
                ref,
                r_id,
                touches_money,
                json.dumps(legacy_payload),
                json.dumps(proposed_payload),
                delta_dec,
                "PENDING",
            ],
        )
        item_domain = domain or "core"
        if item_domain == "cross_domain":
            newly_routed_domains.update(parse_related_domains(related_domains))
        else:
            newly_routed_domains.add(item_domain)

    # 2. ROUTE CUSTOMER DEDUPLICATION MERGES
    clusters = conn.execute(
        """
        SELECT
            u.unified_customer_id,
            u.first_name,
            u.last_name,
            u.email,
            u.phone,
            u.address,
            u.customer_deposit,
            u.balance_due,
            u.source_departments,
            u.tier,
            AVG(ml.match_score) as avg_score
        FROM customers_unified u
        JOIN merge_lineage ml ON u.unified_customer_id = ml.unified_customer_id
        GROUP BY u.unified_customer_id, u.first_name, u.last_name, u.email, u.phone, u.address, u.customer_deposit, u.balance_due, u.source_departments, u.tier
        HAVING COUNT(ml.lineage_id) > 1
        """
    ).fetchall()

    for c in clusters:
        uid, fname, lname, em, ph, addr, dep, bal, depts, c_tier, score = c
        if any((("customers_unified", uid, rule) in routed) for rule in (None, "RULE_MONEY_007")):
            continue
        dep_dec = dep if dep is not None else Decimal("0.00")
        bal_dec = bal if bal is not None else Decimal("0.00")
        touches_money = bool(dep_dec or bal_dec) or dep is None or bal is None

        tier = max(c_tier, 3 if touches_money else (2 if score >= 90.0 else 3))
        touches_money = touches_money or (c_tier == 3 and bool(dep_dec or bal_dec))

        members = conn.execute(
            """
            SELECT legacy_source_table, legacy_customer_id, match_score
            FROM merge_lineage
            WHERE unified_customer_id = ?
            """,
            [uid],
        ).fetchall()

        legacy_sources = [
            {"source": m[0], "legacy_id": m[1], "score": float(m[2])}
            for m in members
        ]

        legacy_payload = {
            "entity": "customers_unified",
            "unified_id": uid,
            "message": "The matching rules grouped these customer records into one proposed customer profile.",
            "sources": legacy_sources,
            "combined_deposit": str(dep_dec),
            "combined_balance": str(bal_dec),
        }
        proposed_payload = {
            "entity": "customers_unified",
            "unified_id": uid,
            "canonical_name": f"{fname} {lname}".strip(),
            "email": em,
            "phone": ph,
            "address": addr,
            "customer_deposit": str(dep_dec),
            "balance_due": str(bal_dec),
            "departments": depts,
            "match_score": round(float(score), 2),
        }

        advice = conn.execute(
            "SELECT advice_json FROM duplicate_advice WHERE migration_id = ? AND cluster_id = ? ORDER BY rowid",
            [migration_id, uid],
        ).fetchall()
        if advice:
            entries = [json.loads(payload) for (payload,) in advice]
            proposed_payload["duplicate_advice"] = [
                entry for payload in entries for entry in (payload if isinstance(payload, list) else [payload])
            ]
        rev_id = f"rev_{uuid.uuid4().hex[:10]}"
        money_delta = dep_dec + bal_dec

        conn.execute(
            """
            INSERT INTO review_queue (
                review_id, migration_id, tier, item_type, domain, related_domains, entity_table,
                record_ref, rule_id, touches_money, legacy_payload_json,
                proposed_payload_json, dollar_delta, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                rev_id,
                migration_id,
                tier,
                "CUSTOMER_DEDUP",
                "core",
                None,
                "customers_unified",
                uid,
                "RULE_MONEY_007" if touches_money else None,
                touches_money,
                json.dumps(legacy_payload),
                json.dumps(proposed_payload),
                money_delta,
                "PENDING",
            ],
        )
        newly_routed_domains.add("core")

    # 3. LOG TIER 1 AUTO-APPLIED CLEAN ROWS
    clean_ro_rows = conn.execute(
        """
        SELECT ro_id, ro_total
        FROM repair_orders
        WHERE tier = 1 AND status != 'VOID'
          AND NOT EXISTS (
              SELECT 1 FROM reconciliation_ledger l
              WHERE l.migration_id = ? AND NOT l.superseded AND l.entity_table = 'repair_orders'
                AND l.record_ref = repair_orders.ro_id AND l.action = 'AUTO_APPLY_STAGING'
          )
        """,
        [migration_id],
    ).fetchall()

    for r_id, tot in clean_ro_rows:
        conn.execute(
            """
            INSERT INTO reconciliation_ledger (
                ledger_id, migration_id, entity_table, record_ref, tier,
                action, legacy_amount, verified_amount, variance_amount, actor
            ) VALUES (?, ?, ?, ?, 1, 'AUTO_APPLY_STAGING', ?, ?, 0.00, 'SYSTEM_DETERMINISTIC')
            """,
            [f"ledg_{uuid.uuid4().hex[:10]}", migration_id, "repair_orders", r_id, tot, tot],
        )

    log_void_orders(conn, migration_id)
    for routed_domain in sorted(newly_routed_domains):
        supersede_dependent_domain_signoffs(conn, migration_id, routed_domain, include_dependents=True)

    conn.execute(
        "UPDATE migrations SET current_step = 6, stale_from_step = NULL WHERE migration_id = ?",
        [migration_id],
    )

    auto_applied = conn.execute(
        """
        SELECT COUNT(*) FROM reconciliation_ledger
        WHERE migration_id = ? AND NOT superseded AND action = 'AUTO_APPLY_STAGING'
        """,
        [migration_id],
    ).fetchone()[0]
    counts = dict(
        conn.execute(
            """
            SELECT tier, COUNT(*) FROM review_queue WHERE migration_id = ? AND status = 'PENDING'
            GROUP BY tier
            """,
            [migration_id],
        ).fetchall()
    )
    return {
        "migration_id": migration_id,
        "tier1_auto_applied_count": auto_applied,
        "tier2_queue_count": counts.get(2, 0),
        "tier3_queue_count": counts.get(3, 0),
        "unexplained_dollars": str(reconcile(conn, migration_id).unexplained_dollars),
    }
