"""Vehicle Inventory domain pack.

MigrationDepth.SNAPSHOT: migrates the dealership's current stock snapshot only.
SOLD and WHOLESALED units are counted in record counts and exported, but excluded
from the reconciled ``inventory_cost`` control total.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.domains.base import (
    ControlTotal,
    DomainPack,
    FieldSpec,
    MigrationDepth,
    SourceSpec,
    TargetTable,
)
from app.domains.inventory.rules import (
    InventoryDatesRule,
    InventoryDuplicateStockRule,
    InventoryFinancialsRule,
    InventoryFloorPlanRule,
    InventoryFutureAcquiredRule,
    InventoryStatusRule,
    InventoryVinRule,
    canonicalize_status,
    load_status_config,
    post_materialize_inventory,
)

_, _STATUS_MAPPINGS = load_status_config()


def _is_disposed_unit(row: dict[str, Any]) -> bool:
    """Exclude SOLD and WHOLESALED units from current inventory_cost totals."""
    raw = str(row.get("status") or "").strip().upper()
    canonical = canonicalize_status(raw, _STATUS_MAPPINGS) or raw
    return canonical in {"SOLD", "WHOLESALED"}


INVENTORY_UNITS_TABLE = TargetTable(
    name="inventory_units",
    primary_key="stock_number",
    description="Current dealership vehicle stock snapshot.",
    has_tier_column=True,
    fields=(
        FieldSpec(
            "stock_number",
            "VARCHAR",
            "Unique dealership inventory stock number",
            required=True,
            kind="code",
            upper=True,
            materializer_default="",
        ),
        FieldSpec(
            "vin",
            "VARCHAR",
            "17-character ISO 3779 VIN (must match vehicles master)",
            required=True,
            is_pii=True,
            pii_token_mode="exact",
            kind="code",
            not_null=True,
            upper=True,
            materializer_default="",
        ),
        FieldSpec("new_used", "VARCHAR", "Stock classification: NEW, USED, DEMO, or CPO", kind="code", upper=True),
        FieldSpec(
            "status",
            "VARCHAR",
            "Canonical status: AVAILABLE, IN_RECON, ON_HOLD, ACQUIRED, SOLD, or WHOLESALED",
            required=True,
            kind="code",
            upper=True,
            materializer_default="",
        ),
        FieldSpec("raw_status", "VARCHAR", "Original legacy status code preserved verbatim", projected=False),
        FieldSpec("acquired_date", "DATE", "ISO 8601 date unit entered stock", kind="date"),
        FieldSpec("raw_acquired_date_str", "VARCHAR", "Original raw acquired date string"),
        FieldSpec("sold_date", "DATE", "ISO 8601 date unit was sold", kind="date"),
        FieldSpec("raw_sold_date_str", "VARCHAR", "Original raw sold date string"),
        FieldSpec("mileage", "INT", "Recorded odometer mileage", kind="int"),
        FieldSpec(
            "vehicle_cost",
            "DECIMAL(12, 2)",
            "Protected inventory ledger vehicle cost",
            required=True,
            is_money=True,
            kind="money",
        ),
        FieldSpec(
            "asking_price",
            "DECIMAL(12, 2)",
            "Retail list/asking price (not ledger-gated)",
            is_money=False,
            kind="money",
        ),
        FieldSpec("floor_plan_lender", "VARCHAR", "Floor-plan financing lender name"),
        FieldSpec(
            "floor_plan_balance",
            "DECIMAL(12, 2)",
            "Protected floor-plan payable balance",
            required=True,
            is_money=True,
            kind="money",
        ),
        FieldSpec("tier", "INT", "Routing tier", kind="int", default_sql="1", projected=False),
    ),
    export_columns=(
        "stock_number",
        "vin",
        "new_used",
        "status",
        "raw_status",
        "acquired_date",
        "sold_date",
        "mileage",
        "vehicle_cost",
        "asking_price",
        "floor_plan_lender",
        "floor_plan_balance",
        "tier",
    ),
)

INVENTORY_PACK = DomainPack(
    name="inventory",
    display_name="Vehicle Inventory",
    depends_on=("core",),
    sources=(
        SourceSpec(
            raw_table="raw_inventory",
            target_table="inventory_units",
            record_key="stock_number",
            required_fields=("vin", "vehicle_cost", "floor_plan_balance"),
        ),
    ),
    targets=(INVENTORY_UNITS_TABLE,),
    rules=(
        InventoryDuplicateStockRule(),
        InventoryVinRule(),
        InventoryFinancialsRule(),
        InventoryDatesRule(),
        InventoryFloorPlanRule(),
        InventoryFutureAcquiredRule(),
        InventoryStatusRule(),
    ),
    control_totals=(
        ControlTotal(
            metric="inventory_cost",
            source_field="vehicle_cost",
            entity_table="inventory_units",
            exclude_when=_is_disposed_unit,
            display_order=70,
        ),
        ControlTotal(
            metric="floor_plan_total",
            source_field="floor_plan_balance",
            entity_table="inventory_units",
            display_order=80,
        ),
    ),
    signoff_roles=("controller", "admin", "specialist"),
    depth=MigrationDepth.SNAPSHOT,
    vocab_path=Path(__file__).parent / "vocab.yaml",
    config_paths=(("statuses", Path(__file__).parent / "statuses.yaml"),),
    post_materialize=post_materialize_inventory,
)
