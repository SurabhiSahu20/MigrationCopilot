"""Core contracts and typed schemas for pluggable dealership domain packs."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum, IntEnum
from pathlib import Path
from typing import Any, Callable, Literal, Protocol, runtime_checkable
from uuid import uuid4
import yaml

try:
    from enum import StrEnum
except ImportError:  # pragma: no cover - Python 3.10 compatibility
    class StrEnum(str, Enum):
        """String-valued enum backport for Python 3.10."""

        def __str__(self) -> str:
            return str(self.value)


class Tier(IntEnum):
    """Deterministic routing tier for records and validation findings."""

    AUTO = 1
    ONE_CLICK = 2
    BLOCKED = 3


class Severity(StrEnum):
    """Finding severity level."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class MigrationDepth(StrEnum):
    """Whether a domain pack migrates current snapshot state or full history."""

    SNAPSHOT = "snapshot"
    HISTORY = "history"


FieldKind = Literal["text", "int", "date", "money", "bool", "code"]


@dataclass(frozen=True)
class FieldSpec:
    """Canonical field metadata used for DDL, AI mapping, masking, and materialization."""

    name: str
    sql_type: str
    description: str
    required: bool = False
    is_pii: bool = False
    is_money: bool = False
    kind: FieldKind = "text"
    not_null: bool = False
    default_sql: str | None = None
    projected: bool = True
    upper: bool = False
    materializer_default: Any = None
    pii_short_name: bool = False
    pii_token_mode: Literal["words", "exact"] = "words"

    def ddl_fragment(self, is_primary_key: bool = False) -> str:
        """Render the DuckDB column definition clause for this field."""
        parts = [f"{self.name} {self.sql_type}"]
        if is_primary_key:
            parts.append("PRIMARY KEY")
        elif self.not_null:
            parts.append("NOT NULL")
        if self.default_sql is not None:
            parts.append(f"DEFAULT {self.default_sql}")
        return " ".join(parts)

    def to_star_dict(self) -> dict[str, Any]:
        """Serialize field metadata for AI canonical model schema tools."""
        entry: dict[str, Any] = {
            "name": self.name,
            "type": self.sql_type,
            "description": self.description,
            "required": self.required,
        }
        if self.is_money:
            entry["is_money"] = True
            if self.is_pii:
                entry["is_pii"] = True
        else:
            entry["is_pii"] = self.is_pii
        return entry


@dataclass(frozen=True)
class TargetTable:
    """Canonical target table specification owned by a domain pack."""

    name: str
    primary_key: str
    fields: tuple[FieldSpec, ...]
    export_columns: tuple[str, ...]
    description: str = ""
    include_in_star_schema: bool = True
    has_tier_column: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "fields", tuple(self.fields))
        object.__setattr__(self, "export_columns", tuple(self.export_columns))

    def ddl(self) -> str:
        """Generate CREATE TABLE IF NOT EXISTS DDL for this canonical target."""
        lines = [f"    {f.ddl_fragment(f.name == self.primary_key)}" for f in self.fields]
        body = ",\n".join(lines)
        return f"CREATE TABLE IF NOT EXISTS {self.name} (\n{body}\n);"

    def field_map(self) -> dict[str, FieldSpec]:
        """Return fields keyed by column name."""
        return {f.name: f for f in self.fields}

    def projected_field_names(self) -> tuple[str, ...]:
        """Return field names projected from raw source tables."""
        return tuple(f.name for f in self.fields if f.projected)


@dataclass(frozen=True)
class SourceSpec:
    """Maps a staged raw_* table to its canonical target table(s)."""

    raw_table: str
    target_table: str
    record_key: str
    extra_targets: tuple[str, ...] = ()
    department: str | None = None
    reconciliation_entity: str | None = None
    required_fields: tuple[str, ...] = ()
    materialize: bool = True
    nonnegative_money_fields: tuple[str, ...] = ()
    parent_table: str | None = None
    child_parent_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "extra_targets", tuple(self.extra_targets))
        object.__setattr__(self, "required_fields", tuple(self.required_fields))
        object.__setattr__(self, "nonnegative_money_fields", tuple(self.nonnegative_money_fields))

    @property
    def effective_entity(self) -> str:
        """Return the reconciliation entity table name associated with this source."""
        return self.reconciliation_entity or self.target_table


@dataclass(frozen=True)
class ControlTotal:
    """Protected money metric reconciled between legacy sources and verified output."""

    metric: str
    source_field: str
    entity_table: str = ""
    verified_field: str | None = None
    exclude_when: Callable[[dict[str, Any]], bool] | None = None
    display_order: int = 100

    @property
    def target_column(self) -> str:
        """Return the canonical column name storing the verified amount."""
        return self.verified_field or self.source_field


@dataclass
class Finding:
    """Deterministic validation or cross-domain finding produced by a Rule."""

    rule_id: str
    domain: str
    tier: Tier
    severity: Severity
    touches_money: bool
    entity_table: str
    record_ref: str
    message: str
    legacy_value: str | None = None
    expected_value: str | None = None
    delta_amount: Decimal = Decimal("0.00")
    related_domains: tuple[str, ...] = ()
    finding_id: str = field(default_factory=lambda: f"find_{uuid4().hex[:10]}")

    def __post_init__(self) -> None:
        self.tier = Tier(self.tier)
        self.severity = Severity(self.severity)
        self.related_domains = tuple(self.related_domains)
        if self.delta_amount is None:
            self.delta_amount = Decimal("0.00")
        elif not isinstance(self.delta_amount, Decimal):
            self.delta_amount = Decimal(str(self.delta_amount))

    def to_dict(self, migration_id: str) -> dict[str, Any]:
        """Convert finding to a dict compatible with DuckDB persistence and API models."""
        return {
            "finding_id": self.finding_id,
            "migration_id": migration_id,
            "rule_id": self.rule_id,
            "domain": self.domain,
            "related_domains": list(self.related_domains),
            "severity": str(self.severity),
            "tier": int(self.tier),
            "touches_money": bool(self.touches_money),
            "entity_table": self.entity_table,
            "record_ref": self.record_ref,
            "legacy_value": self.legacy_value,
            "expected_value": self.expected_value,
            "delta_amount": self.delta_amount,
            "message": self.message,
        }


@dataclass
class RuleContext:
    """Execution context passed to domain and cross-domain validation rules."""

    migration_id: str
    settings: Any
    pack_configs: dict[str, dict[str, Any]] = field(default_factory=dict)

    def get_config(self, pack_name: str, key: str | None = None, default: Any = None) -> Any:
        """Fetch configuration for a pack, or a specific key within that config."""
        cfg = self.pack_configs.get(pack_name, {})
        if key is None:
            return cfg
        return cfg.get(key, default)

    @staticmethod
    def load_yaml(path: Path) -> dict[str, Any]:
        """Load a YAML mapping file safely, returning an empty dict if blank."""
        content = Path(path).read_text(encoding="utf-8")
        loaded = yaml.safe_load(content)
        if loaded is None:
            return {}
        if not isinstance(loaded, dict):
            raise ValueError(f"Expected YAML mapping in {path}, got {type(loaded).__name__}.")
        return loaded


@runtime_checkable
class Rule(Protocol):
    """Protocol implemented by every deterministic validation rule."""

    rule_id: str
    domain: str
    requires: tuple[str, ...]

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        """Execute deterministic checks and return Findings."""
        ...


@dataclass(frozen=True)
class DomainPack:
    """Self-contained pluggable specification for one dealership business domain."""

    name: str
    display_name: str
    depends_on: tuple[str, ...]
    sources: tuple[SourceSpec, ...]
    targets: tuple[TargetTable, ...]
    rules: tuple[Rule, ...]
    control_totals: tuple[ControlTotal, ...]
    signoff_roles: tuple[str, ...]
    depth: MigrationDepth
    vocab_path: Path
    config_paths: tuple[tuple[str, Path], ...] = ()
    extra_ddl: tuple[str, ...] = ()
    post_materialize: Callable[..., Any] | None = None
    post_dedup: Callable[..., Any] | None = None
    review_enricher: Callable[..., None] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "depends_on", tuple(self.depends_on))
        object.__setattr__(self, "sources", tuple(self.sources))
        object.__setattr__(self, "targets", tuple(self.targets))
        object.__setattr__(self, "rules", tuple(self.rules))
        object.__setattr__(self, "control_totals", tuple(self.control_totals))
        object.__setattr__(self, "signoff_roles", tuple(self.signoff_roles))
        object.__setattr__(self, "vocab_path", Path(self.vocab_path))
        normalized_configs: tuple[tuple[str, Path], ...] = tuple(
            (key, Path(path)) for key, path in self.config_paths
        )
        object.__setattr__(self, "config_paths", normalized_configs)
        object.__setattr__(self, "extra_ddl", tuple(self.extra_ddl))

    def ddl(self) -> str:
        """Generate DuckDB DDL for all target tables and auxiliary pack tables."""
        statements: list[str] = [target.ddl() for target in self.targets]
        statements.extend(stmt.strip() for stmt in self.extra_ddl if stmt.strip())
        return "\n\n".join(statements)

    def load_vocab(self) -> dict[str, Any]:
        """Load this pack's header vocabulary YAML."""
        return RuleContext.load_yaml(self.vocab_path)

    def load_configs(self) -> dict[str, dict[str, Any]]:
        """Load all auxiliary YAML config files declared by this pack."""
        return {key: RuleContext.load_yaml(path) for key, path in self.config_paths}
