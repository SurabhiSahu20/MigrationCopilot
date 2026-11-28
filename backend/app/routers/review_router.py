"""Controller Review Queue endpoints with strict RBAC enforcement and audit trail logging."""

import json
import uuid
from decimal import Decimal
from typing import Optional, List
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.auth import get_current_user
from app.models.auth import User
from app.db.duckdb_manager import get_workspace_db
from app.services.router import build_three_tier_review_queue

router = APIRouter(tags=["Review Queue"])

class DecideRequest(BaseModel):
    review_id: str
    decision: str # "APPROVED" | "REJECTED"
    decision_note: str = Field(min_length=5, description="Mandatory audit explanation for review action")
    resolved_amount: Optional[float] = None
    action_type: Optional[str] = None # "ACCEPT_CALCULATED" | "CONTROLLER_CORRECTING_ENTRY" | "HOLD_FOR_SOURCE_CORRECTION"

@router.post("/api/routing/{migration_id}/run")
async def run_routing(
    migration_id: str,
    user: User = Depends(get_current_user)
):
    """Execute 3-tier deterministic routing on validation and dedup findings."""
    conn = get_workspace_db(migration_id)
    result = build_three_tier_review_queue(conn, migration_id)
    return result

@router.get("/api/review/{migration_id}/queue")
async def get_review_queue(
    migration_id: str,
    tier: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    user: User = Depends(get_current_user)
):
    """Retrieve items in the review queue with optional tier and status filters."""
    conn = get_workspace_db(migration_id)
    
    # Auto-initialize review queue if empty
    queue_count = conn.execute("SELECT COUNT(*) FROM review_queue WHERE migration_id = ?", [migration_id]).fetchone()[0]
    if queue_count == 0:
        build_three_tier_review_queue(conn, migration_id)
        
    query = """
        SELECT 
            review_id, migration_id, tier, item_type, entity_table,
            record_ref, rule_id, touches_money, legacy_payload_json,
            proposed_payload_json, dollar_delta, status, reviewer_id,
            reviewer_role, decision, decision_note, decided_at
        FROM review_queue
        WHERE migration_id = ?
    """
    params = [migration_id]
    if tier is not None:
        query += " AND tier = ?"
        params.append(tier)
    if status_filter:
        query += " AND status = ?"
        params.append(status_filter)
        
    query += " ORDER BY tier DESC, touches_money DESC, dollar_delta DESC"
    
    rows = conn.execute(query, params).fetchall()
    items = []
    for r in rows:
        items.append({
            "review_id": r[0],
            "migration_id": r[1],
            "tier": r[2],
            "item_type": r[3],
            "entity_table": r[4],
            "record_ref": r[5],
            "rule_id": r[6],
            "touches_money": r[7],
            "legacy_payload": json.loads(r[8]),
            "proposed_payload": json.loads(r[9]),
            "dollar_delta": float(r[10] or 0.0),
            "status": r[11],
            "reviewer_id": r[12],
            "reviewer_role": r[13],
            "decision": r[14],
            "decision_note": r[15],
            "decided_at": str(r[16]) if r[16] else None
        })
        
    # Calculate live unexplained dollars from pending Tier 3 items
    unexplained = conn.execute("""
        SELECT COALESCE(SUM(ABS(dollar_delta)), 0.0)
        FROM review_queue
        WHERE migration_id = ? AND tier = 3 AND status = 'PENDING' AND touches_money = TRUE
    """, [migration_id]).fetchone()[0]

    tier3_pending = conn.execute("""
        SELECT COUNT(*)
        FROM review_queue
        WHERE migration_id = ? AND tier = 3 AND status = 'PENDING'
    """, [migration_id]).fetchone()[0]

    return {
        "migration_id": migration_id,
        "count": len(items),
        "unexplained_dollars": float(unexplained),
        "tier3_pending_count": tier3_pending,
        "items": items
    }

@router.post("/api/review/{migration_id}/decide")
async def decide_review_item(
    migration_id: str,
    req: DecideRequest,
    user: User = Depends(get_current_user)
):
    """Execute approval or rejection on a review queue item with strict role guard."""
    conn = get_workspace_db(migration_id)
    
    item = conn.execute("""
        SELECT tier, item_type, entity_table, record_ref, rule_id, touches_money, dollar_delta, status, legacy_payload_json, proposed_payload_json
        FROM review_queue
        WHERE review_id = ? AND migration_id = ?
    """, [req.review_id, migration_id]).fetchone()
    
    if not item:
        raise HTTPException(status_code=404, detail="Review item not found.")
        
    tier, item_type, entity_table, record_ref, rule_id, touches_money, dollar_delta, current_status, leg_json, prop_json = item
    
    # STRICT RBAC CHECK:
    # Specialist can ONLY approve non-financial Tier 2 items.
    # Tier 3 or ANY touches_money item REQUIRES Controller or Admin!
    if touches_money or tier == 3:
        if user.role not in ["controller", "admin"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Requires Dealership Controller approval (RULE_MONEY_007). Specialists cannot approve financial discrepancies or Tier 3 items."
            )

    delta_dec = Decimal(str(dollar_delta or 0.0))
    
    if req.decision == "APPROVED":
        # Handle broken RO total approval
        if rule_id == "RULE_RO_003" and entity_table == "repair_orders":
            prop_data = json.loads(prop_json)
            new_amount = req.resolved_amount if req.resolved_amount is not None else float(prop_data.get("calculated_sum", 0.0))
            
            # Fetch legacy amount
            legacy_tot = conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = ?", [record_ref]).fetchone()[0]
            variance = Decimal(str(legacy_tot)) - Decimal(str(new_amount))
            
            # Update repair order total
            conn.execute("""
                UPDATE repair_orders
                SET ro_total = ?, tier = 1
                WHERE ro_id = ?
            """, [new_amount, record_ref])
            
            # Log in ledger
            conn.execute("""
                INSERT INTO reconciliation_ledger (
                    ledger_id, migration_id, entity_table, record_ref, tier,
                    action, legacy_amount, verified_amount, variance_amount, actor
                ) VALUES (?, ?, ?, ?, 3, 'APPROVED_WITH_ADJUSTMENT', ?, ?, ?, ?)
            """, [
                f"ledg_{uuid.uuid4().hex[:10]}", migration_id, entity_table,
                record_ref, float(legacy_tot), float(new_amount), float(variance), user.username
            ])

        # Handle unbalanced GL entry approval
        elif rule_id == "RULE_GL_004" and entity_table == "gl_journals":
            if req.action_type == "CONTROLLER_CORRECTING_ENTRY":
                # Add balancing offset line
                conn.execute("""
                    INSERT INTO gl_journal_lines (
                        gl_line_id, journal_entry_id, account_code, account_name,
                        memo, debit_amount, credit_amount
                    ) VALUES (?, ?, '9999', 'Controller Clearing Account', ?, 0.00, ?)
                """, [f"GL-ADJ-{uuid.uuid4().hex[:6]}", record_ref, req.decision_note, float(delta_dec)])
                
                conn.execute("""
                    UPDATE gl_journals
                    SET is_balanced = TRUE, tier = 1
                    WHERE journal_entry_id = ?
                """, [record_ref])
            elif req.action_type == "HOLD_FOR_SOURCE_CORRECTION":
                conn.execute("""
                    INSERT INTO reconciliation_ledger (
                        ledger_id, migration_id, entity_table, record_ref, tier,
                        action, legacy_amount, verified_amount, variance_amount, actor
                    ) VALUES (?, ?, ?, ?, 3, 'EXCLUDED_BY_CONTROLLER', ?, 0.00, ?, ?)
                """, [
                    f"ledg_{uuid.uuid4().hex[:10]}", migration_id, entity_table,
                    record_ref, float(delta_dec), float(delta_dec), user.username
                ])
                
        # Handle customer dedup approval
        elif item_type == "CUSTOMER_DEDUP":
            conn.execute("""
                UPDATE customers_unified SET tier = 1 WHERE unified_customer_id = ?
            """, [record_ref])
            conn.execute("""
                UPDATE merge_lineage SET status = 'APPROVED', approved_by = ? WHERE unified_customer_id = ?
            """, [user.username, record_ref])
            
        # Handle date normalization
        elif rule_id == "RULE_TYPE_006":
            prop_data = json.loads(prop_json)
            exp_date = prop_data.get("expected_value")
            conn.execute("""
                UPDATE repair_orders 
                SET ro_open_date = TRY_CAST(? AS DATE), tier = 1
                WHERE ro_id = ?
            """, [exp_date, record_ref])

    elif req.decision == "REJECTED":
        # Per Errata §1.3: Reject logs EXCLUDED_BY_CONTROLLER in reconciliation_ledger
        conn.execute("""
            INSERT INTO reconciliation_ledger (
                ledger_id, migration_id, entity_table, record_ref, tier,
                action, legacy_amount, verified_amount, variance_amount, actor
            ) VALUES (?, ?, ?, ?, ?, 'EXCLUDED_BY_CONTROLLER', ?, 0.00, ?, ?)
        """, [
            f"ledg_{uuid.uuid4().hex[:10]}", migration_id, entity_table,
            record_ref, tier, float(delta_dec), float(delta_dec), user.username
        ])

    # Update review queue status
    conn.execute("""
        UPDATE review_queue
        SET status = ?, reviewer_id = ?, reviewer_role = ?, decision = ?, decision_note = ?, decided_at = CURRENT_TIMESTAMP
        WHERE review_id = ? AND migration_id = ?
    """, [req.decision, user.user_id, user.role, req.decision, req.decision_note, req.review_id, migration_id])

    # Recalculate unexplained dollars
    new_unexplained = conn.execute("""
        SELECT COALESCE(SUM(ABS(dollar_delta)), 0.0)
        FROM review_queue
        WHERE migration_id = ? AND tier = 3 AND status = 'PENDING' AND touches_money = TRUE
    """, [migration_id]).fetchone()[0]

    return {
        "status": "success",
        "review_id": req.review_id,
        "decision": req.decision,
        "reviewer": user.username,
        "unexplained_dollars": float(new_unexplained)
    }
