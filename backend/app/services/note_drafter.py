"""Read-only AI & template decision-note drafting with strict numeric grounding."""

import json
import logging
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.services.ai_provider import GuardedProvider, live_available, model_name, workspace_can_use_provider
from app.services.masking import assert_no_pii_in_payload, collect_raw_pii_set
from app.services.reviewer_assist import RULE_FIELDS, numbers_grounded, review_facts

logger = logging.getLogger(__name__)

ALLOWED_TABLES = {
    "customers_unified",
    "vehicles",
    "repair_orders",
    "ro_lines",
    "gl_journals",
    "vehicle_inventory",
}


class DraftNoteRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    action_type: Optional[str] = None


class DecisionNoteProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=20, max_length=400)


class DecisionNoteDraft(BaseModel):
    note: str = Field(min_length=20, max_length=400)
    source: Literal["live", "deterministic"]
    numbers_grounded: bool


def _deterministic_note(
    rule: str | None,
    item_type: str,
    decision: Literal["APPROVED", "REJECTED"],
    action_type: str | None,
    observed,
    expected,
) -> str:
    if rule == "RULE_RO_003" and decision == "APPROVED":
        if observed is not None and expected is not None:
            return (
                f"Accepted the calculated RO total of {expected}; the source header showed {observed}. "
                "Line items were checked against the source export."
            )
        return "Accepted the repair order total after checking the associated line items against the source export."

    if rule == "RULE_RO_008" and decision == "APPROVED":
        if observed is not None and expected is not None:
            return (
                f"Accepted the calculated RO line total of {expected}; the source line showed {observed}. "
                "Labor and parts amounts were verified against the source export."
            )
        return "Accepted the repair order line total after verifying labor and parts amounts against the source export."

    if rule == "RULE_GL_004" and decision == "APPROVED":
        if action_type == "HOLD_FOR_SOURCE_CORRECTION" or not action_type:
            return "Holding this journal until the debit and credit lines are corrected in the source system."
        if action_type == "CONTROLLER_CORRECTING_ENTRY":
            return "Approved a controller correcting entry to balance this general ledger journal after reviewing its lines."

    if rule == "RULE_VIN_001" and decision == "REJECTED":
        return "Excluded this vehicle record because the VIN failed check-digit validation and requires source correction."

    if rule == "RULE_ODO_002" and decision == "REJECTED":
        return "Excluded this repair order because the odometer reading decreased relative to prior vehicle history."

    if rule in {"RULE_FK_005_PRE", "RULE_FK_005_POST", "RULE_FK_005_CLOSED"}:
        if decision == "APPROVED":
            return "Acknowledged the missing historical customer or vehicle reference after reviewing the staged source records."
        return "Excluded this repair order because the referenced customer or vehicle record is missing from the source exports."

    if rule == "RULE_TYPE_006" and decision == "APPROVED":
        return "Approved the standardized date format after verifying the original date value in the source export."

    if rule == "RULE_MONEY_007" or item_type == "CUSTOMER_DEDUP":
        if decision == "APPROVED":
            return "Approved this customer merge after verifying the source profiles and associated customer balances."
        return "Rejected this proposed customer merge to keep the source customer records and balances separate."

    if decision == "APPROVED":
        return "Approved this migration exception after reviewing the legacy and proposed values against the source export."
    return "Excluded this record from the migration export after reviewing the validation finding against the source export."


async def draft_decision_note(
    conn,
    migration_id: str,
    review_id: str,
    *,
    item_type: str,
    table: str,
    ref: str,
    rule: str | None,
    tier: int,
    touches_money: bool,
    decision: Literal["APPROVED", "REJECTED"],
    action_type: str | None = None,
) -> DecisionNoteDraft:
    """Draft a read-only audit decision note for an already-chosen review decision."""
    actions, observed, expected = review_facts(conn, table, ref, rule, tier)
    fallback = _deterministic_note(rule, item_type, decision, action_type, observed, expected)
    fallback_grounded = numbers_grounded(fallback, [observed, expected])

    if (
        settings.AI_NOTE_DRAFT_ENABLED
        and settings.AI_MODE == "live"
        and live_available()
        and workspace_can_use_provider(conn, migration_id)
    ):
        entity, field = RULE_FIELDS.get(
            rule,
            (table if table in ALLOWED_TABLES else "other", "unknown"),
        )
        safe_rule = (
            rule
            if (rule in RULE_FIELDS or (rule and (rule.startswith("INV_") or rule.startswith("XD_"))))
            else ("CUSTOMER_DEDUP" if rule is None and table == "customers_unified" else "UNCLASSIFIED")
        )
        safe_input = {
            "rule_id": safe_rule,
            "entity_table": entity,
            "field": field,
            "tier": int(tier),
            "touches_money": bool(touches_money),
            "decision": decision,
            "action_type": action_type,
            "allowed_actions": actions,
            "observed_available": observed is not None,
            "expected_available": expected is not None,
        }
        raw_tokens = collect_raw_pii_set(conn)
        provider = GuardedProvider(
            "live",
            {"feature": "note_drafter"},
            raw_tokens,
            workspace=(conn, migration_id),
        )
        try:
            content, _, _, _, _ = await provider.send({
                "model": model_name(),
                "max_tokens": 300,
                "system": (
                    "Draft a concise audit decision note (20-400 characters) for the reviewer's already-chosen decision "
                    "using only the supplied metadata. When observed_available is true use [observed], and when "
                    "expected_available is true use [expected] as placeholders for figures. Never invent numbers, "
                    "rule digits, tier numbers, customer names, VINs, phones, emails, or record references."
                ),
                "messages": [{"role": "user", "content": json.dumps(safe_input)}],
                "tools": [{
                    "name": "draft_decision_note",
                    "description": "Draft a concise audit decision note for the reviewer's chosen decision.",
                    "input_schema": DecisionNoteProposal.model_json_schema(),
                }],
                "tool_choice": {"type": "tool", "name": "draft_decision_note"},
            })
            block = next(b for b in content if b.type == "tool_use" and b.name == "draft_decision_note")
            proposal = DecisionNoteProposal.model_validate(block.input)
            provider.validate(proposal.model_dump())

            text = proposal.note.strip()
            if observed is not None:
                text = text.replace("[observed]", str(observed))
            if expected is not None:
                text = text.replace("[expected]", str(expected))

            if "[observed]" in text or "[expected]" in text:
                raise ValueError("Unsubstituted placeholder remained in drafted note.")
            if not (20 <= len(text) <= 400):
                raise ValueError("Drafted note outside allowed character range.")
            if not numbers_grounded(text, [observed, expected]):
                raise ValueError("Drafted note contained ungrounded numbers.")
            assert_no_pii_in_payload(text, raw_tokens)
            return DecisionNoteDraft(note=text, source="live", numbers_grounded=True)
        except Exception as exc:
            logger.warning("Decision note draft unavailable (%s)", type(exc).__name__)

    return DecisionNoteDraft(note=fallback, source="deterministic", numbers_grounded=fallback_grounded)
