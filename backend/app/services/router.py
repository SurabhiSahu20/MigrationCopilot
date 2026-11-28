"""Three-Tier Deterministic Router categorizing validation and dedup findings into review queues."""

import json
import uuid
from decimal import Decimal
from typing import Dict, List, Any
import duckdb

def build_three_tier_review_queue(conn: duckdb.DuckDBPyConnection, migration_id: str) -> Dict[str, Any]:
    """Route all records into Tier 1 (Auto-Apply), Tier 2 (One-Click), and Tier 3 (Blocked Human Queue)."""
    
    # Clear existing review queue for this migration to avoid duplication
    conn.execute("DELETE FROM review_queue WHERE migration_id = ?", [migration_id])
    
    tier1_items = []
    tier2_items = []
    tier3_items = []

    # 1. ROUTE VALIDATION FINDINGS
    findings = conn.execute("""
        SELECT 
            finding_id, rule_id, severity, tier, touches_money,
            entity_table, record_ref, legacy_value, expected_value,
            delta_amount, message
        FROM validation_findings
        WHERE migration_id = ?
    """, [migration_id]).fetchall()

    for f in findings:
        f_id, r_id, sev, tier, touches_money, tbl, ref, leg_val, exp_val, delta, msg = f
        
        delta_dec = Decimal(str(delta or 0.0))
        item_type = "FINANCIAL_DISCREPANCY" if touches_money else ("DATA_INTEGRITY" if tier == 3 else "DATE_NORMALIZATION")
        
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
            "delta": float(delta_dec),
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
                    "labor": float(l[4]),
                    "parts": float(l[5]),
                    "total": float(l[6])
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
                    "debit": float(g[3]),
                    "credit": float(g[4]),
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
            json.dumps(proposed_payload), float(delta_dec), "PENDING"
        ])
        
        queue_item = {
            "review_id": rev_id,
            "tier": tier,
            "item_type": item_type,
            "entity_table": tbl,
            "record_ref": ref,
            "rule_id": r_id,
            "touches_money": touches_money,
            "dollar_delta": float(delta_dec)
        }
        if tier == 3:
            tier3_items.append(queue_item)
        else:
            tier2_items.append(queue_item)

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
        dep_dec = Decimal(str(dep or 0.0))
        bal_dec = Decimal(str(bal or 0.0))
        touches_money = (dep_dec > Decimal("0.00")) or (bal_dec > Decimal("0.00"))
        
        # Errata §1.3 & §2.3: deposits or balance forces merge to Tier 3 human review
        tier = 3 if touches_money else (2 if score >= 90.0 else 3)
        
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
            "sources": legacy_sources,
            "combined_deposit": float(dep_dec),
            "combined_balance": float(bal_dec)
        }
        proposed_payload = {
            "entity": "customers_unified",
            "unified_id": uid,
            "canonical_name": f"{fname} {lname}".strip(),
            "email": em,
            "phone": ph,
            "address": addr,
            "customer_deposit": float(dep_dec),
            "balance_due": float(bal_dec),
            "departments": depts,
            "match_score": round(float(score), 2)
        }
        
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
            float(money_delta), "PENDING"
        ])
        
        queue_item = {
            "review_id": rev_id,
            "tier": tier,
            "item_type": "CUSTOMER_DEDUP",
            "entity_table": "customers_unified",
            "record_ref": uid,
            "rule_id": "RULE_MONEY_007" if touches_money else None,
            "touches_money": touches_money,
            "dollar_delta": float(money_delta)
        }
        if tier == 3:
            tier3_items.append(queue_item)
        else:
            tier2_items.append(queue_item)

    # 3. LOG TIER 1 AUTO-APPLIED CLEAN ROWS
    # Clean singletons and clean vehicles/ROs/GLs log directly to reconciliation_ledger
    conn.execute("DELETE FROM reconciliation_ledger WHERE migration_id = ? AND tier = 1", [migration_id])
    
    clean_ro_rows = conn.execute("""
        SELECT ro_id, ro_total
        FROM repair_orders
        WHERE tier = 1 AND status != 'VOID'
    """).fetchall()
    
    for r_id, tot in clean_ro_rows:
        conn.execute("""
            INSERT INTO reconciliation_ledger (
                ledger_id, migration_id, entity_table, record_ref, tier,
                action, legacy_amount, verified_amount, variance_amount, actor
            ) VALUES (?, ?, ?, ?, 1, 'AUTO_APPLY_STAGING', ?, ?, 0.00, 'SYSTEM_DETERMINISTIC')
        """, [f"ledg_{uuid.uuid4().hex[:10]}", migration_id, "repair_orders", r_id, float(tot), float(tot)])

    # Compute live unexplained dollars from pending Tier 3 items touching money
    unexplained = conn.execute("""
        SELECT COALESCE(SUM(ABS(dollar_delta)), 0.0)
        FROM review_queue
        WHERE migration_id = ? AND tier = 3 AND status = 'PENDING' AND touches_money = TRUE
    """, [migration_id]).fetchone()[0]

    conn.execute("UPDATE migrations SET current_step = 6 WHERE migration_id = ?", [migration_id])

    return {
        "migration_id": migration_id,
        "tier1_auto_applied_count": len(clean_ro_rows),
        "tier2_queue_count": len(tier2_items),
        "tier3_queue_count": len(tier3_items),
        "unexplained_dollars": float(unexplained)
    }
