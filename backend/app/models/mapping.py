"""Pydantic contracts for provider tool-use column mapping and quarantine proposals."""

from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Any, Literal, List, Optional

TargetTableLiteral = str


def _target_table_schema(schema: dict[str, Any]) -> None:
    """Populate target_table enum dynamically from registered domain packs."""
    from app.db.star_schema import get_canonical_table_definitions

    props = schema.get("properties", {})
    if "target_table" in props:
        props["target_table"]["enum"] = list(get_canonical_table_definitions())

TransformHintLiteral = Literal[
    "none",
    "trim_upper",
    "parse_date_iso",
    "parse_decimal",
    "strip_currency",
    "split_full_name",
    "split_last_first",
    "parse_date_mmddyy",
    "integer_cents"
]

ProposalStatusLiteral = Literal[
    "proposed_high_confidence",
    "needs_review",
    "confirmed",
    "overridden"
]

QuarantineStatusLiteral = Literal[
    "QUARANTINED",
    "MAPPED_MANUALLY",
    "MAPPED_CUSTOM",
    "PRESERVE_QUARANTINED"
]

class ColumnMappingProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra=_target_table_schema)
    legacy_table: str
    legacy_column: str
    target_table: str
    target_column: str
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str = Field(min_length=10, max_length=500)
    transform_hint: TransformHintLiteral = "none"

    @field_validator("target_table")
    @classmethod
    def validate_target_table(cls, value: str) -> str:
        """Ensure target_table belongs to a registered domain pack."""
        from app.db.star_schema import get_canonical_table_definitions

        if value not in get_canonical_table_definitions():
            raise ValueError(f"Unknown canonical target table: {value}")
        return value

class QuarantinedColumnProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    legacy_table: str
    legacy_column: str
    reason: str = Field(min_length=10, max_length=500)
    sample_pattern: str

class TableMappingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    legacy_table: str
    mappings: List[ColumnMappingProposal]
    quarantined: List[QuarantinedColumnProposal]

class MappingProposalRecord(BaseModel):
    proposal_id: str
    migration_id: str
    legacy_table: str
    legacy_column: str
    target_table: str
    target_column: str
    confidence: float
    reasoning: str
    transform_hint: str
    status: ProposalStatusLiteral
    retry_count: int

class QuarantinedColumnRecord(BaseModel):
    quarantine_id: str
    migration_id: str
    legacy_table: str
    legacy_column: str
    reason: str
    sample_pattern: str
    null_rate: float
    resolution_status: QuarantineStatusLiteral
    resolved_target: Optional[str] = None
