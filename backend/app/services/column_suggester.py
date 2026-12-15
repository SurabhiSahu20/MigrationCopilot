"""Read-only AI & deterministic custom-column suggestions for quarantined columns."""

import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.services.ai_mapper import sanitize_header_for_ai
from app.services.ai_provider import GuardedProvider, live_available, model_name, workspace_can_use_provider
from app.services.masking import MaskedColumnProfile, build_masked_table_profile, collect_raw_pii_set
from app.services.materializer import get_target_tables

logger = logging.getLogger(__name__)

SuggestedType = Literal["text", "integer", "decimal", "date", "boolean"]
NAME_REGEX = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
MONEY_HEADER_HINTS = (
    "amt", "amount", "bal", "balance", "cost", "price", "fee", "dep", "deposit",
    "tot", "total", "tax", "pay", "dr_", "cr_", "debit", "credit", "rate", "cents", "usd",
)


class ColumnSuggestionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suggested_name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    suggested_type: SuggestedType
    description: str = Field(min_length=12, max_length=200)
    looks_like_money: bool
    confidence: float = Field(ge=0.0, le=1.0)


class ColumnSuggestion(ColumnSuggestionProposal):
    source: Literal["live", "deterministic"]


def _reserved_names() -> set[str]:
    reserved = {field.name for table in get_target_tables().values() for field in table.fields}
    return reserved | {"source_row", "legacy_column"}


def _existing_custom_names(conn, migration_id: str, legacy_table: str, quarantine_id: str) -> set[str]:
    rows = conn.execute("""
        SELECT resolved_target
        FROM quarantined_columns
        WHERE migration_id = ? AND legacy_table = ? AND resolution_status = 'MAPPED_CUSTOM'
          AND resolved_target IS NOT NULL AND quarantine_id <> ?
    """, [migration_id, legacy_table, quarantine_id]).fetchall()
    return {row[0] for row in rows if row[0]}


def _to_snake_case(header: str, forbidden: set[str]) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", header.lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = "legacy_field"
    if cleaned[0].isdigit():
        cleaned = f"legacy_{cleaned}"
    candidate = cleaned[:63].rstrip("_") or "legacy_field"

    if candidate in forbidden:
        base = candidate[:56].rstrip("_") or "legacy"
        candidate = f"{base}_custom"
    suffix = 2
    while candidate in forbidden or not NAME_REGEX.fullmatch(candidate):
        tag = f"_{suffix}"
        base = cleaned[: 63 - len(tag)].rstrip("_") or "legacy"
        if base[0].isdigit():
            base = f"legacy_{base}"[: 63 - len(tag)].rstrip("_")
        candidate = f"{base}{tag}"
        suffix += 1
    return candidate


def _infer_type(col_profile: MaskedColumnProfile | None) -> SuggestedType:
    if col_profile is None:
        return "text"
    mapping: dict[str, SuggestedType] = {
        "INTEGER": "integer",
        "DECIMAL": "decimal",
        "DATE": "date",
        "BOOLEAN": "boolean",
    }
    return mapping.get(col_profile.inferred_type.upper(), "text")


def _infer_looks_like_money(col_profile: MaskedColumnProfile | None, legacy_column: str) -> bool:
    patterns = col_profile.masked_sample_patterns if col_profile else []
    if any("$" in pattern or "INTEGER_CENTS" in pattern for pattern in patterns):
        return True
    col_lower = legacy_column.lower()
    inferred = col_profile.inferred_type.upper() if col_profile else ""
    if inferred == "DECIMAL" and any(hint in col_lower for hint in MONEY_HEADER_HINTS):
        return True
    if inferred == "INTEGER" and re.search(r"(?:^|[^a-z0-9])cents?(?:$|[^a-z0-9])", col_lower):
        return True
    return False


def _deterministic_fallback(
    legacy_column: str,
    col_profile: MaskedColumnProfile | None,
    null_rate: float,
    forbidden: set[str],
) -> ColumnSuggestion:
    suggested_name = _to_snake_case(legacy_column, forbidden)
    suggested_type = _infer_type(col_profile)
    effective_null_rate = col_profile.null_rate if col_profile else float(null_rate or 0.0)
    pct = max(0, min(100, round(effective_null_rate * 100)))
    header_label = sanitize_header_for_ai(legacy_column) or "UNKNOWN"
    suffix = f" kept as a custom field ({suggested_type}, {pct}% empty)."
    prefix = "Legacy column "
    max_header_len = 200 - len(prefix) - len(suffix)
    description = f"{prefix}{header_label[:max_header_len]}{suffix}"
    return ColumnSuggestion(
        suggested_name=suggested_name,
        suggested_type=suggested_type,
        description=description,
        looks_like_money=_infer_looks_like_money(col_profile, legacy_column),
        confidence=0.65,
        source="deterministic",
    )


def _column_profile_for(conn, legacy_table: str, legacy_column: str) -> MaskedColumnProfile | None:
    exists = conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_name = ?",
        [legacy_table],
    ).fetchone()
    if not exists:
        return None
    profile = build_masked_table_profile(conn, legacy_table)
    return next((col for col in profile.columns if col.column_name == legacy_column), None)


async def suggest_custom_column(conn, migration_id: str, quarantine_id: str) -> ColumnSuggestion:
    """Return a cached, live AI, or deterministic custom-column suggestion without mutating state."""
    record = conn.execute("""
        SELECT legacy_table, legacy_column, null_rate, sample_pattern
        FROM quarantined_columns
        WHERE migration_id = ? AND quarantine_id = ?
    """, [migration_id, quarantine_id]).fetchone()
    if record is None:
        raise ValueError(f"Quarantined column {quarantine_id} not found.")

    legacy_table, legacy_column, null_rate, sample_pattern = record
    forbidden = _reserved_names() | _existing_custom_names(conn, migration_id, legacy_table, quarantine_id)

    cached = conn.execute("""
        SELECT suggestion_json
        FROM column_suggestions
        WHERE quarantine_id = ? AND migration_id = ?
    """, [quarantine_id, migration_id]).fetchone()
    if cached is not None and cached[0] is not None:
        try:
            parsed = ColumnSuggestion.model_validate_json(cached[0])
            if parsed.suggested_name not in forbidden:
                return parsed
        except Exception:
            pass

    col_profile = _column_profile_for(conn, legacy_table, legacy_column)
    suggestion = _deterministic_fallback(legacy_column, col_profile, null_rate, forbidden)

    if (
        settings.AI_COLUMN_SUGGEST_ENABLED
        and settings.AI_MODE == "live"
        and live_available()
        and workspace_can_use_provider(conn, migration_id)
    ):
        safe_header = sanitize_header_for_ai(legacy_column) or "UNKNOWN"
        if col_profile is not None:
            masked_column = col_profile.model_copy(update={"column_name": safe_header}).model_dump()
        else:
            masked_column = {
                "column_name": safe_header,
                "inferred_type": "VARCHAR",
                "null_rate": float(null_rate or 0.0),
                "distinct_ratio": 0.0,
                "min_length": 0,
                "max_length": 0,
                "masked_sample_patterns": [sample_pattern or "[PATTERN: UNKNOWN]"],
            }
        safe_input = {
            "legacy_table": legacy_table,
            "sanitized_header": safe_header,
            "column_profile": masked_column,
            "reserved_names": sorted(forbidden),
        }
        provider = GuardedProvider(
            "live",
            {"feature": "column_suggester"},
            collect_raw_pii_set(conn),
            workspace=(conn, migration_id),
        )
        try:
            content, _, _, _, _ = await provider.send({
                "model": model_name(),
                "max_tokens": 300,
                "system": (
                    "Suggest a custom STAR archive column name, type, and short plain-English description "
                    "for one quarantined legacy dealership column using only the masked metadata. "
                    "suggested_name must match ^[a-z][a-z0-9_]{0,62}$ and must not appear in reserved_names. "
                    "Never invent row values or identifiers."
                ),
                "messages": [{"role": "user", "content": json.dumps(safe_input)}],
                "tools": [{
                    "name": "suggest_custom_column",
                    "description": "Propose a safe custom column definition for a quarantined column.",
                    "input_schema": ColumnSuggestionProposal.model_json_schema(),
                }],
                "tool_choice": {"type": "tool", "name": "suggest_custom_column"},
            })
            block = next(b for b in content if b.type == "tool_use" and b.name == "suggest_custom_column")
            proposal = ColumnSuggestionProposal.model_validate(block.input)
            provider.validate(proposal.model_dump())
            if proposal.suggested_name in forbidden:
                raise ValueError("Suggested column name collides with reserved or existing custom names.")
            suggestion = ColumnSuggestion(**proposal.model_dump(), source="live")
        except Exception as exc:
            logger.warning("Column suggestion unavailable (%s)", type(exc).__name__)

    conn.execute("""
        INSERT OR REPLACE INTO column_suggestions (quarantine_id, migration_id, suggestion_json)
        VALUES (?, ?, ?)
    """, [quarantine_id, migration_id, suggestion.model_dump_json()])
    return suggestion
