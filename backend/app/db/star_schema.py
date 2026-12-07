"""Canonical model target schema definitions generated from registered domain packs."""

from __future__ import annotations

from typing import Any, Dict

from app.domains import ordered_packs


def get_canonical_table_definitions() -> Dict[str, Dict[str, Any]]:
    """Build canonical model table definitions dynamically from registered domain packs."""
    definitions: Dict[str, Dict[str, Any]] = {}
    for domain_pack in ordered_packs():
        for target in domain_pack.targets:
            if not target.include_in_star_schema:
                continue
            definitions[target.name] = {
                "description": target.description,
                "fields": [field.to_star_dict() for field in target.fields],
            }
    return definitions


STAR_TABLE_DEFINITIONS: Dict[str, Dict[str, Any]] = get_canonical_table_definitions()


def get_star_schema(entity_name: str) -> Dict[str, Any]:
    """Retrieve canonical model target schema for a given entity."""
    return get_canonical_table_definitions().get(entity_name, {"entity": entity_name, "fields": []})
