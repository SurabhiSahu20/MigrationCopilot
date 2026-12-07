"""Service domain pack: repair orders and RO labor/parts line items."""

from __future__ import annotations

from pathlib import Path

from app.domains.base import (
    ControlTotal,
    DomainPack,
    FieldSpec,
    MigrationDepth,
    SourceSpec,
    TargetTable,
)
from app.domains.service.rules import (
    OdometerRule,
    OrphanRoLinesRule,
    RoFkPreRule,
    RoLineSumsRule,
    RoTypesDatesRule,
    enrich_service_review,
)

REPAIR_ORDERS_TABLE = TargetTable(
    name="repair_orders",
    primary_key="ro_id",
    description="Service repair order header.",
    has_tier_column=True,
    fields=(
        FieldSpec("ro_id", "VARCHAR", "Unique Repair Order identifier", required=True, kind="code", materializer_default=""),
        FieldSpec("legacy_customer_id", "VARCHAR", "Pre-dedup legacy customer ID reference", kind="code"),
        FieldSpec("unified_customer_id", "VARCHAR", "FK to customers_unified", kind="code", projected=False),
        FieldSpec(
            "vin",
            "VARCHAR",
            "FK to vehicles",
            required=True,
            is_pii=True,
            pii_token_mode="exact",
            kind="code",
            not_null=True,
            upper=True,
            materializer_default="",
        ),
        FieldSpec(
            "status",
            "VARCHAR",
            "RO Status: OPEN, CLOSED, or VOID",
            required=True,
            kind="code",
            not_null=True,
            upper=True,
            materializer_default="",
        ),
        FieldSpec("ro_open_date", "DATE", "ISO 8601 opening date", required=True, kind="date"),
        FieldSpec(
            "raw_ro_open_date_str",
            "VARCHAR",
            "Original raw string if date parsing required normalization",
        ),
        FieldSpec("ro_close_date", "DATE", "ISO 8601 closing date", kind="date"),
        FieldSpec(
            "raw_ro_close_date_str",
            "VARCHAR",
            "Original raw string if close date parsing required normalization",
        ),
        FieldSpec("odometer_reading", "INT", "Vehicle mileage at RO intake", kind="int"),
        FieldSpec(
            "ro_total",
            "DECIMAL(12, 2)",
            "Total customer billed amount on RO header",
            required=True,
            is_money=True,
            kind="money",
        ),
        FieldSpec(
            "calculated_line_sum",
            "DECIMAL(12, 2)",
            "Sum of all line items for this RO",
            is_money=True,
            kind="money",
            not_null=True,
            default_sql="0.00",
            projected=False,
        ),
        FieldSpec(
            "balance_due",
            "DECIMAL(12, 2)",
            "Unpaid balance remaining on this RO",
            is_money=True,
            kind="money",
            default_sql="0.00",
        ),
        FieldSpec("tier", "INT", "Routing tier", kind="int", default_sql="1", projected=False),
    ),
    export_columns=(
        "ro_id",
        "unified_customer_id",
        "vin",
        "status",
        "ro_open_date",
        "ro_close_date",
        "odometer_reading",
        "ro_total",
        "calculated_line_sum",
        "balance_due",
        "tier",
    ),
)

RO_LINES_TABLE = TargetTable(
    name="ro_lines",
    primary_key="ro_line_id",
    description="Repair order individual labor and parts line items.",
    has_tier_column=False,
    fields=(
        FieldSpec("ro_line_id", "VARCHAR", "Unique line item identifier", required=True, kind="code", materializer_default=""),
        FieldSpec("ro_id", "VARCHAR", "FK to repair_orders.ro_id", required=True, kind="code", not_null=True, materializer_default=""),
        FieldSpec("line_number", "INT", "Sequential line position number", required=True, kind="int", not_null=True, materializer_default=1),
        FieldSpec("op_code", "VARCHAR", "Standard service operation labor code", kind="code"),
        FieldSpec("description", "VARCHAR", "Operation job or technician notes"),
        FieldSpec("labor_amount", "DECIMAL(12, 2)", "Labor monetary cost", required=True, is_money=True, kind="money"),
        FieldSpec("parts_amount", "DECIMAL(12, 2)", "Parts monetary cost", required=True, is_money=True, kind="money"),
        FieldSpec("line_total", "DECIMAL(12, 2)", "Total line amount (labor + parts)", required=True, is_money=True, kind="money"),
    ),
    export_columns=(
        "ro_line_id",
        "ro_id",
        "line_number",
        "op_code",
        "description",
        "labor_amount",
        "parts_amount",
        "line_total",
    ),
)

SERVICE_PACK = DomainPack(
    name="service",
    display_name="Service & Repair Orders",
    depends_on=("core",),
    sources=(
        SourceSpec(
            raw_table="raw_repair_orders",
            target_table="repair_orders",
            record_key="ro_id",
            required_fields=("ro_total", "balance_due", "status"),
        ),
        SourceSpec(
            raw_table="raw_ro_lines",
            target_table="ro_lines",
            record_key="ro_line_id",
            required_fields=("line_total", "labor_amount", "parts_amount", "ro_id"),
            parent_table="repair_orders",
            child_parent_key="ro_id",
        ),
    ),
    targets=(REPAIR_ORDERS_TABLE, RO_LINES_TABLE),
    rules=(
        OdometerRule(),
        RoLineSumsRule(),
        RoFkPreRule(),
        RoTypesDatesRule(),
        OrphanRoLinesRule(),
    ),
    control_totals=(
        ControlTotal(
            metric="ro_total",
            source_field="ro_total",
            entity_table="repair_orders",
            exclude_when=lambda row: row.get("status") == "VOID",
            display_order=10,
        ),
        ControlTotal(
            metric="ro_line_total",
            source_field="line_total",
            entity_table="ro_lines",
            exclude_when=lambda row: row.get("status") == "VOID",
            display_order=20,
        ),
        ControlTotal(
            metric="balance_due",
            source_field="balance_due",
            entity_table="repair_orders",
            display_order=60,
        ),
    ),
    signoff_roles=("controller", "admin", "specialist"),
    depth=MigrationDepth.HISTORY,
    vocab_path=Path(__file__).parent / "vocab.yaml",
    review_enricher=enrich_service_review,
)
