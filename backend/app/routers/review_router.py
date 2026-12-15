"""Controller Review Queue endpoints with strict RBAC enforcement and audit trail logging."""

import json
import uuid
from decimal import Decimal
from typing import Literal, Optional
from pydantic import AliasChoices, BaseModel, Field, field_validator
from fastapi import APIRouter, Depends, HTTPException, Query
from app.auth import DATA_ROLES, require_role
from app.models.api import ReviewDecisionResponse, ReviewQueueResponse, RoutingResponse
from app.models.auth import User
from app.db.duckdb_manager import find_workspace_db, list_workspaces
from app.services.domain_signoff import parse_related_domains, supersede_dependent_domain_signoffs
from app.services.reconciliation import reconcile, record_amounts
from app.services.validators.financials import validate_gl_journals, validate_ro_line_sums
from app.services.workspace import active_workspace, require_writable_workspace
from app.services.workspace import active_workspace, require_domains_confirmed, require_writable_workspace
from app.services.router import build_three_tier_review_queue
from app.services.exception_investigator import Investigation, investigate
from app.services.note_drafter import DecisionNoteDraft, DraftNoteRequest, draft_decision_note
from app.services.reviewer_assist import ReviewAssistance, suggest_review

router = APIRouter(tags=["Review Queue"])

class ReviewDecision(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    decision_note: str = Field(default="", max_length=2000, validation_alias=AliasChoices("note", "decision_note"))
    resolved_amount: Optional[Decimal] = Field(default=None, max_digits=12, decimal_places=2)
    account_code: Optional[str] = Field(default=None, max_length=32)
    action_type: Optional[str] = None # "ACCEPT_CALCULATED" | "CONTROLLER_CORRECTING_ENTRY" | "HOLD_FOR_SOURCE_CORRECTION"

    @field_validator("resolved_amount", mode="before", json_schema_input_type=str | None)
    @classmethod
    def amount_is_decimal_string(cls, value):
        if value is not None and not isinstance(value, (str, Decimal)):
            raise ValueError("Send the resolved amount as a decimal string.")
        return value


class DecideRequest(ReviewDecision):
    review_id: str


class PreviewAmount(BaseModel):
    field: str
    metric: str
    before: str
    after: str


class PreviewFinding(BaseModel):
    rule: str
    record_ref: str
    effect: Literal["resolved", "introduced", "changed"]
    before_variance: str | None = None
    after_variance: str | None = None


class DecisionPreview(BaseModel):
    review_id: str
    outcome: str
    record_ref: str
    tier3_before: int
    tier3_after: int
    amounts: list[PreviewAmount]
    findings: list[PreviewFinding]


@router.post("/api/routing/{migration_id}/run", response_model=RoutingResponse, response_model_exclude_unset=True)
async def run_routing(
    migration_id: str,
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Execute 3-tier deterministic routing on validation and dedup findings."""
    conn = active_workspace(migration_id)
    require_writable_workspace(conn, migration_id)
    require_domains_confirmed(conn, migration_id)
    step = conn.execute("SELECT current_step FROM migrations").fetchone()[0]
    if step < 5:
        raise HTTPException(409, "Complete validation and deduplication before routing.")
    conn.begin()
    try:
        result = build_three_tier_review_queue(conn, migration_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return result

@router.get("/api/review/{migration_id}/queue", response_model=ReviewQueueResponse, response_model_exclude_unset=True)
async def get_review_queue(
    migration_id: str,
    tier: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    domain: Optional[str] = Query(None),
    user: User = Depends(require_role(DATA_ROLES))
):
    """Retrieve items in the review queue with optional tier, status, and domain filters."""
    conn = active_workspace(migration_id)

    auto_applied = conn.execute("""
        SELECT record_ref, entity_table, legacy_amount, verified_amount
        FROM reconciliation_ledger
        WHERE migration_id = ? AND NOT superseded AND tier = 1 AND action = 'AUTO_APPLY_STAGING'
        ORDER BY record_ref
    """, [migration_id]).fetchall()

    query = """
        SELECT 
            review_id, migration_id, tier, item_type, domain, related_domains, entity_table,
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
    else:
        query += " AND status <> 'SUPERSEDED'"
    if domain:
        query += " AND (domain = ? OR related_domains LIKE ?)"
        params.extend([domain, f'%"{domain}"%'])
        
    query += " ORDER BY tier DESC, touches_money DESC, dollar_delta DESC"
    
    rows = conn.execute(query, params).fetchall()
    items = []
    for r in rows:
        items.append({
            "review_id": r[0],
            "migration_id": r[1],
            "tier": r[2],
            "item_type": r[3],
            "domain": r[4] or "core",
            "related_domains": parse_related_domains(r[5]),
            "entity_table": r[6],
            "record_ref": r[7],
            "rule_id": r[8],
            "touches_money": r[9],
            "legacy_payload": json.loads(r[10]),
            "proposed_payload": json.loads(r[11]),
            "dollar_delta": str(r[12]) if r[12] is not None else "0.00",
            "status": r[13],
            "reviewer_id": r[14],
            "reviewer_role": r[15],
            "decision": r[16],
            "decision_note": r[17],
            "decided_at": str(r[18]) if r[18] else None
        })
        
    reconciliation = reconcile(conn, migration_id)
    return {
        "migration_id": migration_id,
        "count": len(items),
        "unexplained_dollars": str(reconciliation.unexplained_dollars),
        "tier3_pending_count": reconciliation.tier3_pending_count,
        "items": items,
        "auto_applied": [
            {"record_ref": ref, "entity_table": table, "legacy_amount": str(legacy),
             "verified_amount": str(verified)}
            for ref, table, legacy, verified in auto_applied
        ]
    }

@router.post("/api/review/{migration_id}/{review_id}/assist", response_model=ReviewAssistance)
async def assist_review(
    migration_id: str, review_id: str,
    user: User = Depends(require_role(["specialist", "controller", "admin"])),
):
    conn = active_workspace(migration_id)
    row = conn.execute("""
        SELECT entity_table, record_ref, rule_id, tier, touches_money
        FROM review_queue WHERE migration_id = ? AND review_id = ? AND status = 'PENDING'
    """, [migration_id, review_id]).fetchone()
    if row is None:
        raise HTTPException(404, "Pending review item not found.")
    prior = conn.execute("SELECT advice_json FROM review_assistance_runs WHERE review_id = ?", [review_id]).fetchone()
    if prior is not None:
        if prior[0] is None:
            raise HTTPException(409, "Guidance is already being prepared.")
        return ReviewAssistance.model_validate_json(prior[0])
    conn.execute("""
        INSERT INTO review_assistance_runs (review_id, migration_id, resolution, source, numbers_grounded)
        VALUES (?, ?, 'pending', 'pending', FALSE)
    """, [review_id, migration_id])
    try:
        advice = await suggest_review(conn, *row, migration_id=migration_id)
        conn.execute("""
            UPDATE review_assistance_runs SET resolution = ?, source = ?, numbers_grounded = ?, advice_json = ?
            WHERE review_id = ?
        """, [advice.resolution, advice.source, advice.numbers_grounded, advice.model_dump_json(), review_id])
        return advice
    except BaseException:
        conn.execute("DELETE FROM review_assistance_runs WHERE review_id = ? AND advice_json IS NULL", [review_id])
        raise


@router.post("/api/review/{migration_id}/investigate", response_model=Investigation)
async def investigate_queue(
    migration_id: str, domain: str | None = Query(None),
    user: User = Depends(require_role(["controller", "admin"])),
):
    conn = active_workspace(migration_id)
    if conn.execute("SELECT current_step FROM migrations").fetchone()[0] < 6:
        raise HTTPException(409, "Complete routing before investigating exceptions.")
    return await investigate(conn, migration_id, domain)


@router.post("/api/review/{migration_id}/{review_id}/draft-note", response_model=DecisionNoteDraft)
async def draft_review_note(
    migration_id: str,
    review_id: str,
    req: DraftNoteRequest,
    user: User = Depends(require_role(["specialist", "controller", "admin"])),
):
    """Draft a read-only audit decision note for a pending review item."""
    conn = active_workspace(migration_id)
    row = conn.execute("""
        SELECT item_type, entity_table, record_ref, rule_id, tier, touches_money
        FROM review_queue
        WHERE migration_id = ? AND review_id = ? AND status = 'PENDING'
    """, [migration_id, review_id]).fetchone()
    if row is None:
        raise HTTPException(404, "Pending review item not found.")
    item_type, entity_table, record_ref, rule_id, tier, touches_money = row
    return await draft_decision_note(
        conn,
        migration_id,
        review_id,
        item_type=item_type,
        table=entity_table,
        ref=record_ref,
        rule=rule_id,
        tier=tier,
        touches_money=bool(touches_money),
        decision=req.decision,
        action_type=req.action_type,
    )


@router.post("/api/review/{migration_id}/{review_id}/preview", response_model=DecisionPreview)
async def preview_review(
    migration_id: str, review_id: str, req: ReviewDecision,
    user: User = Depends(require_role(["controller", "admin"])),
):
    conn = active_workspace(migration_id).cursor()
    try:
        return apply_review(conn, migration_id, review_id, req, user, preview=True)
    finally:
        conn.close()


# The previous route used a migration ID at the same path. Accept its
# explicit review_id body and keep older API clients working.
@router.post("/api/review/{review_id}/decide", response_model=ReviewDecisionResponse, response_model_exclude_unset=True)
async def decide_review_item(
    review_id: str,
    req: DecideRequest | ReviewDecision,
    user: User = Depends(require_role(["specialist", "controller", "admin"])),
):
    """Apply and audit one review decision atomically."""
    if isinstance(req, DecideRequest):
        if review_id not in list_workspaces():
            raise HTTPException(404, "Migration not found.")
        return apply_review(active_workspace(review_id), review_id, req.review_id, req, user)
    for migration_id in list_workspaces():
        conn = find_workspace_db(migration_id)
        if conn and conn.execute("SELECT 1 FROM review_queue WHERE review_id = ?", [review_id]).fetchone():
            return apply_review(conn, migration_id, review_id, req, user)
    raise HTTPException(404, "Review item not found.")


def apply_review(conn, migration_id, review_id, req, user, *, preview=False):
    require_writable_workspace(conn, migration_id)
    item = conn.execute("""
        SELECT tier, item_type, domain, related_domains, entity_table, record_ref, rule_id, touches_money,
               dollar_delta, status, proposed_payload_json
        FROM review_queue WHERE review_id = ? AND migration_id = ?
    """, [review_id, migration_id]).fetchone()
    if not item:
        raise HTTPException(404, "Review item not found.")

    tier, item_type, item_domain, related_domains, table, ref, rule, touches_money, _, state, proposal = item
    if (touches_money or tier == 3) and user.role not in ("controller", "admin"):
        raise HTTPException(403, "Requires Dealership Controller approval (RULE_MONEY_007).")
    if conn.execute("SELECT current_step FROM migrations").fetchone()[0] < 6:
        raise HTTPException(409, "Routing is out of date. Re-run the pipeline before reviewing.")
    if rule == "UNPARSEABLE_AMOUNT" or (rule == "RULE_MONEY_007" and table.startswith("raw_")):
        raise HTTPException(409, "Correct the invalid amount in the source before release.")
    if req.decision == "REJECTED" and user.role == "specialist":
        raise HTTPException(403, "Controller approval is required to exclude a source record.")
    if state == "SUPERSEDED":
        raise HTTPException(409, "This review item was superseded. Review the new queue.")
    if state != "PENDING":
        raise HTTPException(409, "This review item has already been decided.")

    note = "Decision preview" if preview else req.decision_note.strip()
    if (tier == 3 or touches_money or req.decision == "REJECTED") and len(note) < 5:
        raise HTTPException(422, "Enter a decision note of at least five characters.")

    conn.begin()
    try:
        if preview:
            previous_reconciliation = reconcile(conn, migration_id)
            before_findings = scoped_financial_findings(conn, migration_id, req, rule, ref)
        before = record_amounts(conn, table, ref)
        legacy_amount, verified_amount, action = apply_decision(
            conn, req, item_type, table, ref, rule, json.loads(proposal), note, user.username
        )
        ledger_id = str(uuid.uuid4())
        conn.execute("""
            INSERT INTO reconciliation_ledger (
                ledger_id, review_id, migration_id, entity_table, record_ref, tier,
                action, legacy_amount, verified_amount, variance_amount, actor
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [ledger_id, review_id, migration_id, table, ref, tier, action,
              legacy_amount, verified_amount, legacy_amount - verified_amount if legacy_amount is not None else None, user.username])
        if action == "APPROVED_WITH_ADJUSTMENT":
            after = record_amounts(conn, table, ref)
            for field, amount in before.items():
                if amount != after[field]:
                    conn.execute("INSERT INTO reconciliation_adjustments VALUES (?, ?, ?)",
                                 [ledger_id, field, amount - after[field]])
        conn.execute("""
            UPDATE review_queue
            SET status = ?, reviewer_id = ?, reviewer_role = ?, decision = ?,
                decision_note = ?, decided_at = CURRENT_TIMESTAMP
            WHERE review_id = ? AND migration_id = ?
        """, [req.decision, user.user_id, user.role, req.decision, note, review_id, migration_id])
        supersede_dependent_domain_signoffs(
            conn,
            migration_id,
            item_domain or "core",
            include_dependents=(req.decision == "REJECTED" or action == "APPROVED_WITH_ADJUSTMENT"),
            related_domains=parse_related_domains(related_domains),
        )
        if preview:
            after_findings = scoped_financial_findings(conn, migration_id, req, rule, ref)
            result = summarize_preview(previous_reconciliation, reconcile(conn, migration_id), review_id, ref, action,
                                       before_findings, after_findings)
        else:
            conn.commit()
    except BaseException:
        conn.rollback()
        raise

    if preview:
        conn.rollback()
        return result

    unexplained = reconcile(conn, migration_id).unexplained_dollars
    return {"status": "success", "review_id": review_id, "decision": req.decision,
            "reviewer": user.username, "unexplained_dollars": str(unexplained)}


def scoped_financial_findings(conn, migration_id, req, rule, ref):
    if req.decision != "APPROVED":
        return {}
    findings = []
    if rule == "RULE_RO_003":
        findings = validate_ro_line_sums(conn, migration_id, order_id=ref, update_totals=False)
    elif rule == "RULE_RO_008":
        parent = conn.execute("SELECT ro_id FROM ro_lines WHERE ro_line_id = ?", [ref]).fetchone()
        if parent:
            findings = validate_ro_line_sums(conn, migration_id, order_id=parent[0], update_totals=False)
    elif rule == "RULE_GL_004" and req.action_type == "CONTROLLER_CORRECTING_ENTRY":
        findings = validate_gl_journals(conn, migration_id, journal_id=ref, update_totals=False)
    return {(finding["rule_id"], finding["record_ref"]): finding["delta_amount"] for finding in findings}


def summarize_preview(before, after, review_id, ref, action, before_findings, after_findings):
    original = {row["field"]: row for row in before.control_totals}
    amounts = [
        PreviewAmount(field=row["field"], metric=metric, before=original[row["field"]][metric], after=value)
        for row in after.control_totals for metric, value in row.items()
        if metric != "field" and Decimal(original[row["field"]][metric]) != Decimal(value)
    ]
    amounts.insert(0, PreviewAmount(field="Migration", metric="unexplained_dollars",
                                    before=str(before.unexplained_dollars), after=str(after.unexplained_dollars)))
    findings = []
    for key in sorted(before_findings.keys() | after_findings.keys()):
        previous, projected = before_findings.get(key), after_findings.get(key)
        if previous != projected:
            findings.append(PreviewFinding(
                rule=key[0], record_ref=key[1],
                effect="introduced" if previous is None else "resolved" if projected is None else "changed",
                before_variance=str(previous) if previous is not None else None,
                after_variance=str(projected) if projected is not None else None,
            ))
    return DecisionPreview(review_id=review_id, record_ref=ref, outcome=action, tier3_before=before.tier3_pending_count,
                           tier3_after=after.tier3_pending_count, amounts=amounts, findings=findings)


def apply_decision(conn, req, item_type, table, ref, rule, proposed, note, actor):
    zero = Decimal("0.00")
    if req.decision == "REJECTED" or (
        rule == "RULE_GL_004" and req.action_type == "HOLD_FOR_SOURCE_CORRECTION"
    ):
        amount = zero
        if item_type == "CUSTOMER_DEDUP":
            conn.execute("UPDATE merge_lineage SET status = 'REJECTED', approved_by = ? WHERE unified_customer_id = ?", [actor, ref])
            amount = sum((Decimal(str(proposed[key])) for key in ("customer_deposit", "balance_due")), zero)
        elif table == "repair_orders":
            amount = conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = ?", [ref]).fetchone()[0]
        elif table == "ro_lines":
            amount = conn.execute("SELECT line_total FROM ro_lines WHERE ro_line_id = ?", [ref]).fetchone()[0]
        elif table == "gl_journals":
            debit, credit = journal_totals(conn, ref)
            amount = debit + credit
        elif table == "inventory_units":
            row = conn.execute(
                "SELECT COALESCE(vehicle_cost, 0.00) + COALESCE(floor_plan_balance, 0.00) FROM inventory_units WHERE stock_number = ?",
                [ref],
            ).fetchone()
            amount = row[0] if row else zero
        return amount, zero, "EXCLUDED_BY_CONTROLLER"

    if rule == "RULE_RO_003":
        count, parsed_count, calculated = conn.execute(
            "SELECT COUNT(*), COUNT(line_total), SUM(line_total) FROM ro_lines WHERE ro_id = ?", [ref]
        ).fetchone()
        if not count or parsed_count != count:
            raise HTTPException(422, "An RO without lines must be rejected or corrected at the source.")
        if req.resolved_amount is not None and req.resolved_amount != calculated:
            raise HTTPException(422, "The approved total must match the calculated line sum.")
        previous = conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = ?", [ref]).fetchone()[0]
        if previous is None:
            raise HTTPException(409, "Correct the source amount before approval.")
        conn.execute("UPDATE repair_orders SET ro_total = ? WHERE ro_id = ?", [calculated, ref])
        return previous, calculated, "APPROVED_WITH_ADJUSTMENT"

    if rule == "RULE_GL_004":
        account = (req.account_code or "").strip()
        debit, credit = journal_totals(conn, ref)
        difference = debit - credit
        if (req.action_type != "CONTROLLER_CORRECTING_ENTRY" or not account
                or not difference or req.resolved_amount != abs(difference)):
            raise HTTPException(422, "Choose a hold or enter an account and the exact balancing amount.")
        offset_debit = max(zero, -difference)
        offset_credit = max(zero, difference)
        conn.execute("""
            INSERT INTO gl_journal_lines
                (gl_line_id, journal_entry_id, account_code, memo, debit_amount, credit_amount)
            VALUES (?, ?, ?, ?, ?, ?)
        """, [str(uuid.uuid4()), ref, account, note, offset_debit, offset_credit])
        conn.execute("""
            UPDATE gl_journals SET total_debits = ?, total_credits = ?, is_balanced = TRUE, tier = 1
            WHERE journal_entry_id = ?
        """, [debit + offset_debit, credit + offset_credit, ref])
        return debit + credit, debit + credit + abs(difference), "APPROVED_WITH_ADJUSTMENT"

    if rule == "RULE_RO_008":
        previous, calculated = conn.execute(
            "SELECT line_total, labor_amount + parts_amount FROM ro_lines WHERE ro_line_id = ?", [ref]
        ).fetchone()
        if previous is None or calculated is None:
            raise HTTPException(409, "Correct the source amount before approval.")
        conn.execute("UPDATE ro_lines SET line_total = ? WHERE ro_line_id = ?", [calculated, ref])
        return previous, calculated, "APPROVED_WITH_ADJUSTMENT"

    if item_type == "CUSTOMER_DEDUP":
        conn.execute("UPDATE customers_unified SET tier = 1 WHERE unified_customer_id = ?", [ref])
        conn.execute("UPDATE merge_lineage SET status = 'APPROVED', approved_by = ? WHERE unified_customer_id = ?", [actor, ref])
    elif rule == "RULE_TYPE_006" and proposed.get("expected_value"):
        conn.execute("UPDATE repair_orders SET ro_open_date = CAST(? AS DATE) WHERE ro_id = ?",
                     [proposed["expected_value"], ref])
    elif not (rule == "RULE_FK_005_CLOSED" or
              (rule == "RULE_FK_005_POST" and proposed.get("historical_order"))):
        raise HTTPException(422, "Resolve the source defect or reject this record with a reason.")
    return zero, zero, "APPROVED"


def journal_totals(conn, ref):
    debit, credit, invalid_count = conn.execute("""
        SELECT COALESCE(SUM(debit_amount), 0.00), COALESCE(SUM(credit_amount), 0.00),
               COUNT(*) FILTER (WHERE debit_amount IS NULL OR credit_amount IS NULL)
        FROM gl_journal_lines WHERE journal_entry_id = ?
    """, [ref]).fetchone()
    if invalid_count:
        raise HTTPException(409, "Correct unparseable journal amounts at the source.")
    return debit, credit
