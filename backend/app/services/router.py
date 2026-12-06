"""Three-Tier Deterministic Router categorizing validation and dedup findings into review queues."""

import json
import uuid
from decimal import Decimal
from typing import Dict, List, Any
import duckdb
from app.services.reconciliation import log_void_orders, reconcile

def build_three_tier_review_queue(conn: duckdb.DuckDBPyConnection, migration_id: str) -> Dict[str, Any]:
    """Route all records into Tier 1 (Auto-Apply), Tier 2 (One-Click), and Tier 3 (Blocked Human Queue)."""
    
    # Keep reviewed decisions and skip already-routed findings on retries.
    routed = set(conn.execute("""
        SELECT entity_table, record_ref, rule_id FROM review_queue
        WHERE migration_id = ? AND status <> 'SUPERSEDED'
    """, [migration_id]).fetchall())

    # 1. ROUTE VALIDATION FINDINGS
    findings = conn.execute("""
        SELECT 
            finding_id, rule_id, severity, tier, touches_money,
            entity_table, record_ref, legacy_value, expected_value,
            delta_amount, message
        FROM actionable_validation_findings f
        WHERE f.migration_id = ?
    """, [migration_id]).fetchall()

    for f in findings:
        f_id, r_id, sev, tier, touches_money, tbl, ref, leg_val, exp_val, delta, msg = f
        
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
            "message": msg
        }
        proposed_payload = {
            "entity": tbl,
            "record_id": ref,
            "expected_value": exp_val,
            "delta": str(delta_dec),
            "historical_order": r_id in {"RULE_FK_005_CLOSED", "RULE_FK_005_POST"} and tier == 2,
            "rule_id": r_id
        }

        # If it's a broken RO total, fetch detailed line items for side-by-side diff
        if r_id == "RULE_RO_003":
            lines = conn.execute("""
                SELECT ro_line_id, line_number, op_code, description, labor_amount, parts_amount, line_total
                FROM ro_lines
                WHERE ro_id = ?
                ORDER BY line_number
            """, [ref]).fetchall()
            
            line_details = [
                {
                    "line_id": l[0],
                    "line_num": l[1],
                    "op_code": l[2],
                    "desc": l[3],
                    "labor": str(l[4]) if l[4] is not None else None,
                    "parts": str(l[5]) if l[5] is not None else None,
                    "total": str(l[6]) if l[6] is not None else None
                }
                for l in lines
            ]
            legacy_payload["header_total"] = leg_val
            proposed_payload["line_items"] = line_details
            proposed_payload["calculated_sum"] = exp_val

        # If it's an unbalanced GL, fetch lines
        if r_id == "RULE_GL_004":
            gl_lines = conn.execute("""
                SELECT gl_line_id, account_code, account_name, debit_amount, credit_amount, memo
                FROM gl_journal_lines
                WHERE journal_entry_id = ?
            """, [ref]).fetchall()
            
            gl_details = [
                {
                    "line_id": g[0],
                    "account": f"{g[1]} - {g[2]}",
                    "debit": str(g[3]) if g[3] is not None else None,
                    "credit": str(g[4]) if g[4] is not None else None,
                    "memo": g[5]
                }
                for g in gl_lines
            ]
            proposed_payload["journal_lines"] = gl_details

        rev_id = f"rev_{uuid.uuid4().hex[:10]}"
        conn.execute("""
            INSERT INTO review_queue (
                review_id, migration_id, tier, item_type, entity_table,
                record_ref, rule_id, touches_money, legacy_payload_json,
                proposed_payload_json, dollar_delta, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            rev_id, migration_id, tier, item_type, tbl,
            ref, r_id, touches_money, json.dumps(legacy_payload),
            json.dumps(proposed_payload), delta_dec, "PENDING"
        ])
        


    # 2. ROUTE CUSTOMER DEDUPLICATION MERGES
    # Fetch clusters with >1 members
    clusters = conn.execute("""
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
    """).fetchall()

    for c in clusters:
        uid, fname, lname, em, ph, addr, dep, bal, depts, c_tier, score = c
        if any((("customers_unified", uid, rule) in routed)
               for rule in (None, "RULE_MONEY_007")):
            continue
        dep_dec = dep if dep is not None else Decimal("0.00")
        bal_dec = bal if bal is not None else Decimal("0.00")
        touches_money = bool(dep_dec or bal_dec) or dep is None or bal is None
        
        # Errata §1.3 & §2.3: deposits or balance forces merge to Tier 3 human review
        tier = max(c_tier, 3 if touches_money else (2 if score >= 90.0 else 3))
        touches_money = touches_money or (c_tier == 3 and bool(dep_dec or bal_dec))
        
        # Fetch members
        members = conn.execute("""
            SELECT legacy_source_table, legacy_customer_id, match_score
            FROM merge_lineage
            WHERE unified_customer_id = ?
        """, [uid]).fetchall()
        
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
            "combined_balance": str(bal_dec)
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
            "match_score": round(float(score), 2)
        }
        
        advice = conn.execute("SELECT advice_json FROM duplicate_advice WHERE migration_id = ? AND cluster_id = ?",
                              [migration_id, uid]).fetchone()
        if advice:
            proposed_payload["duplicate_advice"] = json.loads(advice[0])
        rev_id = f"rev_{uuid.uuid4().hex[:10]}"
        money_delta = dep_dec + bal_dec
        
        conn.execute("""
            INSERT INTO review_queue (
                review_id, migration_id, tier, item_type, entity_table,
                record_ref, rule_id, touches_money, legacy_payload_json,
                proposed_payload_json, dollar_delta, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            rev_id, migration_id, tier, "CUSTOMER_DEDUP", "customers_unified",
            uid, "RULE_MONEY_007" if touches_money else None, touches_money,
            json.dumps(legacy_payload), json.dumps(proposed_payload),
            money_delta, "PENDING"
        ])
        


    # 3. LOG TIER 1 AUTO-APPLIED CLEAN ROWS
    # Clean singletons and clean vehicles/ROs/GLs log directly to reconciliation_ledger
    
    clean_ro_rows = conn.execute("""
        SELECT ro_id, ro_total
        FROM repair_orders
        WHERE tier = 1 AND status != 'VOID'
          AND NOT EXISTS (
              SELECT 1 FROM reconciliation_ledger l
              WHERE l.migration_id = ? AND NOT l.superseded AND l.entity_table = 'repair_orders'
                AND l.record_ref = repair_orders.ro_id AND l.action = 'AUTO_APPLY_STAGING'
          )
    """, [migration_id]).fetchall()
    
    for r_id, tot in clean_ro_rows:
        conn.execute("""
            INSERT INTO reconciliation_ledger (
                ledger_id, migration_id, entity_table, record_ref, tier,
                action, legacy_amount, verified_amount, variance_amount, actor
            ) VALUES (?, ?, ?, ?, 1, 'AUTO_APPLY_STAGING', ?, ?, 0.00, 'SYSTEM_DETERMINISTIC')
        """, [f"ledg_{uuid.uuid4().hex[:10]}", migration_id, "repair_orders", r_id, tot, tot])

    log_void_orders(conn, migration_id)

    conn.execute("UPDATE migrations SET current_step = 6, stale_from_step = NULL WHERE migration_id = ?", [migration_id])

    auto_applied = conn.execute("""
        SELECT COUNT(*) FROM reconciliation_ledger
        WHERE migration_id = ? AND NOT superseded AND action = 'AUTO_APPLY_STAGING'
    """, [migration_id]).fetchone()[0]
    counts = dict(conn.execute("""
        SELECT tier, COUNT(*) FROM review_queue WHERE migration_id = ? AND status = 'PENDING'
        GROUP BY tier
    """, [migration_id]).fetchall())
    return {
        "migration_id": migration_id,
        "tier1_auto_applied_count": auto_applied,
        "tier2_queue_count": counts.get(2, 0),
        "tier3_queue_count": counts.get(3, 0),
        "unexplained_dollars": str(reconcile(conn, migration_id).unexplained_dollars)
    }
