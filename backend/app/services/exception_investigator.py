"""Group pending exceptions and rank evidence-backed checks without writing decisions."""

import json
import logging
from collections import Counter, defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.services.ai_provider import GuardedProvider, live_available, model_name, workspace_can_use_provider
from app.services.masking import collect_raw_pii_set
from app.services.materializer import approved_projection

logger = logging.getLogger(__name__)
Check = Literal["missing_lines", "source_total", "line_components", "journal_lines", "debit_credit_mapping", "source_format", "source_reference"]
CHECK_TEXT = {
    "missing_lines": "Check whether the source export omitted repair order lines.",
    "source_total": "Compare the mapped order and line totals against the original export.",
    "line_components": "Check whether the line total includes charges beyond labor and parts.",
    "journal_lines": "Check whether the source export omitted a debit or credit line.",
    "debit_credit_mapping": "Check whether the source debit and credit columns were assigned correctly.",
    "source_format": "Check the source format and the approved transform.",
    "source_reference": "Check whether the referenced record is present in the corresponding source export.",
}
RULE_CHECKS = {
    "RULE_RO_003": (("missing_lines", "source_total"), {"ro_total", "line_total", "ro_id"}),
    "RULE_RO_008": (("line_components", "source_total"), {"line_total", "labor_amount", "parts_amount"}),
    "RULE_GL_004": (("journal_lines", "debit_credit_mapping"), {"debit_amount", "credit_amount", "journal_entry_id"}),
    "RULE_TYPE_006": (("source_format",), {"ro_open_date"}),
    "RULE_FK_005_PRE": (("source_reference",), {"vin", "legacy_customer_id"}),
    "RULE_FK_005_POST": (("source_reference",), {"vin", "legacy_customer_id"}),
    "RULE_FK_005_CLOSED": (("source_reference",), {"vin", "legacy_customer_id"}),
    "UNPARSEABLE_AMOUNT": (("source_format",), set()),
}


class InvestigationGroup(BaseModel):
    rule: str
    entity_table: str
    count: int
    review_ids: list[str]
    source_fields: list[str]
    missing_line_count: int = 0
    repeated_variance_count: int = 0
    checks: list[str]


class Investigation(BaseModel):
    source: Literal["live", "deterministic"]
    groups: list[InvestigationGroup]
    group_count: int


class RankedGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: int = Field(ge=0)
    checks: list[Check] = Field(min_length=1, max_length=2)


class Ranking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    groups: list[RankedGroup] = Field(max_length=12)


async def investigate(conn, migration_id, domain):
    rows = conn.execute("""
        SELECT review_id, rule_id, entity_table, proposed_payload_json, dollar_delta
        FROM review_queue WHERE migration_id = ? AND status = 'PENDING'
          AND (? IS NULL OR domain = ? OR related_domains LIKE ?)
        ORDER BY tier DESC, ABS(dollar_delta) DESC, review_id
    """, [migration_id, domain, domain, f'%"{domain}"%']).fetchall()
    grouped = defaultdict(list)
    for review_id, rule, table, payload, delta in rows:
        if rule in RULE_CHECKS:
            grouped[(rule, table)].append((review_id, payload, delta))
    _, bindings, _ = approved_projection(conn, migration_id)
    groups, evidence = [], []
    for (rule, table), members in sorted(grouped.items(), key=lambda entry: -len(entry[1]))[:12]:
        checks, fields = RULE_CHECKS[rule]
        missing = 0
        repeats = Counter(abs(delta) for _, _, delta in members if delta).most_common(1)
        repeated_variance = repeats[0][1] if repeats and repeats[0][1] > 1 else 0
        if rule == "RULE_RO_003":
            missing = sum(1 for _, payload, _ in members if not json.loads(payload).get("line_items"))
            if not missing:
                checks = tuple(reversed(checks))
        source_fields = sorted(f"{raw_table}.{column} ({hint.replace('_', ' ')})"
                               for raw_table, columns in bindings.items() for field, (column, hint) in columns.items()
                               if field in fields)
        groups.append(InvestigationGroup(rule=rule, entity_table=table, count=len(members),
                                         review_ids=[row[0] for row in members[:10]], source_fields=source_fields,
                                         missing_line_count=missing, repeated_variance_count=repeated_variance,
                                         checks=[CHECK_TEXT[check] for check in checks]))
        evidence.append({"index": len(groups) - 1, "rule": rule, "count": len(members),
                         "missing_line_count": missing, "repeated_variance_count": repeated_variance, "allowed_checks": checks})

    source = "deterministic"
    if (
        any(len(row["allowed_checks"]) > 1 for row in evidence)
        and settings.AI_REVIEW_ASSIST_ENABLED and settings.AI_MODE == "live"
        and live_available() and workspace_can_use_provider(conn, migration_id)
    ):
        provider = GuardedProvider("live", {"feature": "exception_investigator"}, collect_raw_pii_set(conn),
                                   workspace=(conn, migration_id))
        try:
            content, _, _, _, _ = await provider.send({
                "model": model_name(), "max_tokens": 600,
                "system": "Rank the allowed checks for every group using only the supplied evidence. Return all checks for each group.",
                "messages": [{"role": "user", "content": json.dumps(evidence)}],
                "tools": [{"name": "rank_checks", "description": "Rank investigation checks by group index.",
                           "input_schema": Ranking.model_json_schema()}],
                "tool_choice": {"type": "tool", "name": "rank_checks"},
            })
            block = next(block for block in content if block.type == "tool_use" and block.name == "rank_checks")
            ranking = Ranking.model_validate(block.input)
            choices = {item.index: item.checks for item in ranking.groups}
            if len(ranking.groups) != len(groups) or choices.keys() != set(range(len(groups))):
                raise ValueError("Expected exactly one ranking per group.")
            for row in evidence:
                ranked = choices[row["index"]]
                if sorted(ranked) != sorted(row["allowed_checks"]):
                    raise ValueError("Unexpected investigation check.")
            for index, group in enumerate(groups):
                group.checks = [CHECK_TEXT[check] for check in choices[index]]
            source = "live"
        except Exception as exc:
            logger.warning("Exception investigation unavailable (%s)", type(exc).__name__)

    return Investigation(source=source, groups=groups, group_count=len(grouped))
