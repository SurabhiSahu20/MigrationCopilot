"""Core master-data domain pack: unified customers, merge lineage, and vehicles."""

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
from app.domains.core.rules import VinRule

CUSTOMERS_UNIFIED_TABLE = TargetTable(
    name="customers_unified",
    primary_key="unified_customer_id",
    description="Canonical deduplicated customer record across Sales, Service, and Accounting.",
    has_tier_column=True,
    fields=(
        FieldSpec(
            "unified_customer_id",
            "VARCHAR",
            "Canonical customer ID, format CUST-U-XXXXX",
            required=True,
            kind="code",
        ),
        FieldSpec(
            "first_name",
            "VARCHAR",
            "Customer legal first name",
            required=True,
            is_pii=True,
            pii_short_name=True,
        ),
        FieldSpec(
            "last_name",
            "VARCHAR",
            "Customer legal last name",
            required=True,
            is_pii=True,
            pii_short_name=True,
        ),
        FieldSpec("email", "VARCHAR", "Customer primary email address", is_pii=True),
        FieldSpec("phone", "VARCHAR", "Customer primary 10-digit phone number", is_pii=True),
        FieldSpec("address", "VARCHAR", "Customer billing or physical street address", is_pii=True),
        FieldSpec(
            "customer_deposit",
            "DECIMAL(12, 2)",
            "Total customer deposit balance on file",
            is_money=True,
            kind="money",
            default_sql="0.00",
        ),
        FieldSpec(
            "balance_due",
            "DECIMAL(12, 2)",
            "Outstanding customer AR balance due",
            is_money=True,
            kind="money",
            default_sql="0.00",
        ),
        FieldSpec(
            "source_departments",
            "VARCHAR",
            "Comma-separated originating departments (e.g. SALES,SERVICE)",
            projected=False,
        ),
        FieldSpec(
            "tier",
            "INT",
            "Routing tier (1, 2, or 3)",
            kind="int",
            default_sql="1",
            projected=False,
        ),
    ),
    export_columns=(
        "unified_customer_id",
        "first_name",
        "last_name",
        "email",
        "phone",
        "address",
        "customer_deposit",
        "balance_due",
        "source_departments",
        "tier",
    ),
)

VEHICLES_TABLE = TargetTable(
    name="vehicles",
    primary_key="vin",
    description="Standard STAR vehicle inventory and service record.",
    has_tier_column=True,
    fields=(
        FieldSpec(
            "vin",
            "VARCHAR",
            "17-character ISO 3779 standardized VIN",
            required=True,
            is_pii=True,
            pii_token_mode="exact",
            kind="code",
            upper=True,
            materializer_default="",
        ),
        FieldSpec("model_year", "INT", "4-digit vehicle model year", required=True, kind="int"),
        FieldSpec("make", "VARCHAR", "Vehicle manufacturer make", required=True),
        FieldSpec("model", "VARCHAR", "Vehicle model name", required=True),
        FieldSpec("trim", "VARCHAR", "Vehicle trim level code or name"),
        FieldSpec("current_odometer", "INT", "Latest recorded odometer mileage reading", kind="int"),
        FieldSpec("unified_customer_id", "VARCHAR", "FK to customers_unified", kind="code"),
        FieldSpec(
            "vin_valid",
            "BOOLEAN",
            "Result of ISO 3779 modulo-11 check digit verification",
            kind="bool",
            default_sql="TRUE",
            projected=False,
        ),
        FieldSpec(
            "tier",
            "INT",
            "Routing tier",
            kind="int",
            default_sql="1",
            projected=False,
        ),
    ),
    export_columns=(
        "vin",
        "model_year",
        "make",
        "model",
        "trim",
        "current_odometer",
        "unified_customer_id",
        "vin_valid",
        "tier",
    ),
)

MERGE_LINEAGE_DDL = """
CREATE TABLE IF NOT EXISTS merge_lineage (
    lineage_id VARCHAR PRIMARY KEY,
    unified_customer_id VARCHAR NOT NULL,
    legacy_source_table VARCHAR NOT NULL,
    legacy_customer_id VARCHAR NOT NULL,
    match_score DOUBLE NOT NULL,
    match_method VARCHAR NOT NULL,
    status VARCHAR NOT NULL DEFAULT 'PENDING',
    approved_by VARCHAR
);
""".strip()


def _run_core_dedup(conn: Any, migration_id: str, **kwargs: Any) -> dict[str, Any]:
    """Run customer deduplication as the Core pack's post-validation step."""
    from app.services.dedup import run_customer_deduplication

    return run_customer_deduplication(conn, migration_id, **kwargs)


CORE_PACK = DomainPack(
    name="core",
    display_name="Core Master Data",
    depends_on=(),
    sources=(
        SourceSpec(
            raw_table="raw_customers_sales",
            target_table="customers_unified",
            record_key="unified_customer_id",
            department="SALES",
            required_fields=("customer_deposit",),
            materialize=False,
            nonnegative_money_fields=("customer_deposit", "balance_due"),
        ),
        SourceSpec(
            raw_table="raw_customers_service",
            target_table="customers_unified",
            record_key="unified_customer_id",
            department="SERVICE",
            required_fields=("balance_due",),
            materialize=False,
            nonnegative_money_fields=("customer_deposit", "balance_due"),
        ),
        SourceSpec(
            raw_table="raw_customers_accounting",
            target_table="customers_unified",
            record_key="unified_customer_id",
            department="ACCOUNTING",
            required_fields=("customer_deposit", "balance_due"),
            materialize=False,
            nonnegative_money_fields=("customer_deposit", "balance_due"),
        ),
        SourceSpec(
            raw_table="raw_vehicles",
            target_table="vehicles",
            record_key="vin",
        ),
    ),
    targets=(CUSTOMERS_UNIFIED_TABLE, VEHICLES_TABLE),
    rules=(VinRule(),),
    control_totals=(
        ControlTotal(
            metric="customer_deposit",
            source_field="customer_deposit",
            entity_table="customers_unified",
            display_order=50,
        ),
        ControlTotal(
            metric="balance_due",
            source_field="balance_due",
            entity_table="customers_unified",
            display_order=60,
        ),
    ),
    signoff_roles=("controller", "admin", "specialist"),
    depth=MigrationDepth.SNAPSHOT,
    vocab_path=Path(__file__).parent / "vocab.yaml",
    extra_ddl=(MERGE_LINEAGE_DDL,),
    post_dedup=_run_core_dedup,
)
