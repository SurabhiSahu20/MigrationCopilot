"""Read-only review explanations with local numeric grounding."""

import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.services.ai_provider import GuardedProvider, live_available, model_name, workspace_can_use_provider
from app.services.masking import collect_raw_pii_set

logger = logging.getLogger(__name__)
Resolution = Literal["verify_source", "accept_calculated_total", "hold_for_source_correction", "acknowledge_warning"]
RULE_FIELDS = {
    "RULE_VIN_001": ("vehicles", "vin"),
    "RULE_ODO_002": ("repair_orders", "odometer_reading"),
    "RULE_RO_003": ("repair_orders", "ro_total"),
    "RULE_RO_008": ("ro_lines", "line_total"),
    "RULE_GL_004": ("gl_journals", "journal_totals"),
    "RULE_FK_005_PRE": ("repair_orders", "source_reference"),
    "RULE_FK_005_POST": ("repair_orders", "customer_reference"),
    "RULE_FK_005_CLOSED": ("repair_orders", "historical_reference"),
    "RULE_TYPE_006": ("repair_orders", "open_date"),
    "RULE_MONEY_007": ("customers_unified", "balances"),
}
FIGURE = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?")
TEMPLATES = {
    "verify_source": "Check the finding against the original source before deciding.",
    "accept_calculated_total": "Compare the source total with the independently calculated total before accepting it.",
    "hold_for_source_correction": "Hold this journal until its debit and credit amounts reconcile.",
    "acknowledge_warning": "Verify the historical relationship before acknowledging the warning.",
}
TIER_TWO_GUIDANCE = {
    "RULE_TYPE_006": "Check the original repair order date against the proposed ISO date. Approval applies the date normalization.",
    "RULE_FK_005_CLOSED": "Check the staged customer and vehicle references for this historical repair order. Acknowledging the warning records your review.",
    "RULE_FK_005_POST": "Check why this historical repair order has no unified customer link after deduplication. Acknowledging the warning records your review.",
    "CUSTOMER_DEDUP": "Compare the source customer records and the proposed profile. Approve the merge only if the records belong to the same customer.",
}


class ReviewSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution: Resolution
    explanation: str = Field(min_length=12, max_length=360)


class ReviewAssistance(ReviewSuggestion):
    source: Literal["live", "deterministic"]
    observed: str | None = None
    expected: str | None = None
    numbers_grounded: bool
    generated_number_count: int = 0
    generated_numbers_grounded: bool | None = None


def numbers_grounded(text, facts):
    allowed = {str(value).replace(",", "") for value in facts if value is not None}
    return all(match.group().replace(",", "") in allowed for match in FIGURE.finditer(text))


def review_facts(conn, table, ref, rule, tier):
    actions = ["verify_source"]
    observed = expected = None
    if (table, rule) in {("repair_orders", "RULE_RO_003"), ("ro_lines", "RULE_RO_008")}:
        if rule == "RULE_RO_003":
            record = conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = ?", [ref]).fetchone()
            count, parsed, total = conn.execute(
                "SELECT count(*), count(line_total), sum(line_total) FROM ro_lines WHERE ro_id = ?", [ref]
            ).fetchone()
            calculated = total if count and count == parsed else None
        else:
            row = conn.execute("SELECT line_total, labor_amount + parts_amount FROM ro_lines WHERE ro_line_id = ?", [ref]).fetchone()
            record, calculated = (row[0:1], row[1]) if row else (None, None)
        observed = record[0] if record else None
        expected = calculated
        if observed is not None and expected is not None:
            actions.insert(0, "accept_calculated_total")
    elif table == "gl_journals" and rule == "RULE_GL_004":
        actions.insert(0, "hold_for_source_correction")
    elif rule in {"RULE_FK_005_CLOSED", "RULE_FK_005_POST"} and tier == 2:
        actions.insert(0, "acknowledge_warning")
    return actions, observed, expected


async def suggest_review(conn, table, ref, rule, tier, touches_money, *, migration_id=None):
    actions, observed, expected = review_facts(conn, table, ref, rule, tier)
    source = "deterministic"
    guidance_key = "CUSTOMER_DEDUP" if rule is None and table == "customers_unified" else rule
    tier_two_guidance = TIER_TWO_GUIDANCE.get(guidance_key) if tier == 2 else None
    suggestion = ReviewSuggestion(resolution=actions[0], explanation=tier_two_guidance or TEMPLATES[actions[0]])
    generated_count = 0
    generated_grounded = None
    if (
        tier_two_guidance is None and settings.AI_REVIEW_ASSIST_ENABLED and settings.AI_MODE == "live"
        and live_available() and (migration_id is None or workspace_can_use_provider(conn, migration_id))
    ):
        entity, field = RULE_FIELDS.get(rule, ("other", "unknown"))
        safe_input = {"rule": rule if rule in RULE_FIELDS else "UNCLASSIFIED", "entity": entity,
                      "field": field, "financial_finding": touches_money, "allowed_resolutions": actions,
                      "independent_total_available": expected is not None}
        raw_tokens = collect_raw_pii_set(conn)
        provider = GuardedProvider("live", {"feature": "review_assist"}, raw_tokens,
                                   workspace=(conn, migration_id) if migration_id else None)
        try:
            content, _, _, _, _ = await provider.send({
                "model": model_name(),
                "max_tokens": 350,
                "system": "Explain the rule in plain language. Provide advisory text only. Never invent figures. For verified totals use [observed] and [expected] as placeholders if available. Do not use names or identifiers.",
                "messages": [{"role": "user", "content": json.dumps(safe_input)}],
                "tools": [{"name": "explain_finding", "description": "Explain the finding and suggest an allowed resolution.",
                           "input_schema": ReviewSuggestion.model_json_schema()}],
                "tool_choice": {"type": "tool", "name": "explain_finding"},
            })
            block = next(block for block in content if block.type == "tool_use" and block.name == "explain_finding")
            proposal = ReviewSuggestion.model_validate(block.input)
            provider.validate(proposal.model_dump())
            grounded = proposal.explanation
            if observed is not None and expected is not None:
                grounded = grounded.replace("[observed]", str(observed)).replace("[expected]", str(expected))
            generated_count = len(FIGURE.findall(grounded))
            generated_grounded = numbers_grounded(grounded, [observed, expected]) if generated_count else None
            if (proposal.resolution in actions and not any(marker in grounded for marker in ("[observed]", "[expected]"))
                    and generated_grounded is not False):
                suggestion = proposal.model_copy(update={"explanation": grounded})
                source = "live"
        except Exception as exc:
            logger.warning("Reviewer advice unavailable (%s)", type(exc).__name__)
    return ReviewAssistance(**suggestion.model_dump(), source=source,
                            observed=str(observed) if observed is not None else None,
                            expected=str(expected) if expected is not None else None,
                            numbers_grounded=numbers_grounded(suggestion.explanation, [observed, expected]),
                            generated_number_count=generated_count, generated_numbers_grounded=generated_grounded)


def reconciliation_narrative(reconciliation):
    dollars = str(reconciliation.unexplained_dollars)
    pending = reconciliation.tier3_pending_count
    text = f"Unexplained dollars total ${dollars}. Pending controller reviews: {pending}."
    if not numbers_grounded(text, (dollars, pending)):
        raise ValueError("Reconciliation narrative contained an unsupported amount.")
    return text
