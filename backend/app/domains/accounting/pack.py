"""Accounting domain pack: General Ledger journal headers and distribution lines."""

from __future__ import annotations

from pathlib import Path

from app.domains.accounting.rules import (
    GlBalanceRule,
    GlDatesRule,
    enrich_accounting_review,
    post_materialize_gl_journals,
)
from app.domains.base import (
    ControlTotal,
    DomainPack,
    FieldSpec,
    MigrationDepth,
    SourceSpec,
    TargetTable,
)

GL_JOURNALS_TABLE = TargetTable(
    name="gl_journals",
    primary_key="journal_entry_id",
    description="General Ledger journal entry headers.",
    has_tier_column=True,
    fields=(
        FieldSpec("journal_entry_id", "VARCHAR", "Unique accounting journal voucher/entry ID", required=True, kind="code"),
        FieldSpec("entry_date", "DATE", "ISO 8601 posting date", required=True, kind="date"),
        FieldSpec("raw_entry_date_str", "VARCHAR", "Original raw date string if normalization needed"),
        FieldSpec("description", "VARCHAR", "Journal entry memo or header note"),
        FieldSpec(
            "total_debits",
            "DECIMAL(12, 2)",
            "Aggregated sum of all debit lines",
            required=True,
            is_money=True,
            kind="money",
            not_null=True,
            default_sql="0.00",
            projected=False,
        ),
        FieldSpec(
            "total_credits",
            "DECIMAL(12, 2)",
            "Aggregated sum of all credit lines",
            required=True,
            is_money=True,
            kind="money",
            not_null=True,
            default_sql="0.00",
            projected=False,
        ),
        FieldSpec(
            "is_balanced",
            "BOOLEAN",
            "True if total_debits == total_credits exactly",
            required=True,
            kind="bool",
            not_null=True,
            default_sql="TRUE",
            projected=False,
        ),
        FieldSpec("tier", "INT", "Routing tier", kind="int", default_sql="1", projected=False),
    ),
    export_columns=(
        "journal_entry_id",
        "entry_date",
        "description",
        "total_debits",
        "total_credits",
        "is_balanced",
        "tier",
    ),
)

GL_JOURNAL_LINES_TABLE = TargetTable(
    name="gl_journal_lines",
    primary_key="gl_line_id",
    description="General Ledger individual debit and credit line distributions.",
    has_tier_column=False,
    fields=(
        FieldSpec("gl_line_id", "VARCHAR", "Unique line item identifier", required=True, kind="code"),
        FieldSpec(
            "journal_entry_id",
            "VARCHAR",
            "FK to gl_journals.journal_entry_id",
            required=True,
            kind="code",
            not_null=True,
            materializer_default="",
        ),
        FieldSpec(
            "account_code",
            "VARCHAR",
            "Chart of accounts code",
            required=True,
            kind="code",
            not_null=True,
            materializer_default="",
        ),
        FieldSpec("account_name", "VARCHAR", "Account title or category name"),
        FieldSpec("memo", "VARCHAR", "Line-level memo or transaction detail"),
        FieldSpec("debit_amount", "DECIMAL(12, 2)", "Debit dollar amount", required=True, is_money=True, kind="money"),
        FieldSpec("credit_amount", "DECIMAL(12, 2)", "Credit dollar amount", required=True, is_money=True, kind="money"),
    ),
    export_columns=(
        "gl_line_id",
        "journal_entry_id",
        "account_code",
        "account_name",
        "memo",
        "debit_amount",
        "credit_amount",
    ),
)

ACCOUNTING_PACK = DomainPack(
    name="accounting",
    display_name="Accounting & General Ledger",
    depends_on=(),
    sources=(
        SourceSpec(
            raw_table="raw_gl_journals",
            target_table="gl_journal_lines",
            record_key="journal_entry_id",
            extra_targets=("gl_journals",),
            reconciliation_entity="gl_journals",
            required_fields=("debit_amount", "credit_amount"),
            parent_table="gl_journals",
            child_parent_key="journal_entry_id",
        ),
    ),
    targets=(GL_JOURNALS_TABLE, GL_JOURNAL_LINES_TABLE),
    rules=(GlBalanceRule(), GlDatesRule()),
    control_totals=(
        ControlTotal(
            metric="gl_debits",
            source_field="debit_amount",
            entity_table="gl_journals",
            verified_field="total_debits",
            display_order=30,
        ),
        ControlTotal(
            metric="gl_credits",
            source_field="credit_amount",
            entity_table="gl_journals",
            verified_field="total_credits",
            display_order=40,
        ),
    ),
    signoff_roles=("controller", "admin"),
    depth=MigrationDepth.HISTORY,
    vocab_path=Path(__file__).parent / "vocab.yaml",
    config_paths=(("accounts", Path(__file__).parent / "accounts.yaml"),),
    post_materialize=post_materialize_gl_journals,
    review_enricher=enrich_accounting_review,
)
