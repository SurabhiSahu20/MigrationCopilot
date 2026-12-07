"""Pluggable dealership domain packs and registry interface."""

from app.domains.base import (
    ControlTotal,
    DomainPack,
    FieldKind,
    FieldSpec,
    Finding,
    MigrationDepth,
    Rule,
    RuleContext,
    Severity,
    SourceSpec,
    TargetTable,
    Tier,
)
from app.domains.registry import (
    CyclicDependencyError,
    DomainRegistry,
    DuplicatePackError,
    MissingDependencyError,
    RegistryError,
    all_packs,
    clear,
    ordered_packs,
    pack,
    register,
)
from app.domains.accounting import ACCOUNTING_PACK
from app.domains.core import CORE_PACK
from app.domains.inventory import INVENTORY_PACK
from app.domains.service import SERVICE_PACK

for _default_pack in (CORE_PACK, SERVICE_PACK, ACCOUNTING_PACK, INVENTORY_PACK):
    register(_default_pack)

__all__ = [
    "ACCOUNTING_PACK",
    "CORE_PACK",
    "INVENTORY_PACK",
    "SERVICE_PACK",
    "ControlTotal",
    "CyclicDependencyError",
    "DomainPack",
    "DomainRegistry",
    "DuplicatePackError",
    "FieldKind",
    "FieldSpec",
    "Finding",
    "MigrationDepth",
    "MissingDependencyError",
    "RegistryError",
    "Rule",
    "RuleContext",
    "Severity",
    "SourceSpec",
    "TargetTable",
    "Tier",
    "all_packs",
    "clear",
    "ordered_packs",
    "pack",
    "register",
]
