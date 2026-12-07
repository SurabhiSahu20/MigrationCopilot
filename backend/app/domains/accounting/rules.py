"""Accounting domain validation rules, GL header builder, and review enricher."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from app.domains.base import Finding, RuleContext, Severity, Tier


class GlBalanceRule:
    """RULE_GL_004: Verify SUM(debit_amount) == SUM(credit_amount) per journal."""

    rule_id = "RULE_GL_004"
    domain = "accounting"
    requires = ("gl_journals", "gl_journal_lines")

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        from app.services.validators.financials import validate_gl_journals

        return [
            Finding(
                rule_id=item["rule_id"],
                domain=self.domain,
                tier=Tier(item["tier"]),
                severity=Severity(item["severity"]),
                touches_money=bool(item["touches_money"]),
                entity_table=item["entity_table"],
                record_ref=item["record_ref"],
                message=item["message"],
                legacy_value=item.get("legacy_value"),
                expected_value=item.get("expected_value"),
                delta_amount=item.get("delta_amount") if item.get("delta_amount") is not None else Decimal("0.00"),
                finding_id=item["finding_id"],
            )
            for item in validate_gl_journals(conn, migration_id)
        ]


class GlDatesRule:
    """RULE_TYPE_006: Validate and normalize GL journal entry posting dates."""

    rule_id = "RULE_TYPE_006"
    domain = "accounting"
    requires = ("gl_journals",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        from app.services.validators.integrity import parse_date_to_iso

        rows = conn.execute(
            """
            SELECT journal_entry_id, raw_entry_date_str
            FROM gl_journals
            WHERE raw_entry_date_str IS NOT NULL AND raw_entry_date_str != '' AND entry_date IS NULL
            """
        ).fetchall()
        findings: list[Finding] = []
        for j_id, raw_str in rows:
            iso_candidate = parse_date_to_iso(raw_str)
            if iso_candidate:
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.ONE_CLICK,
                        severity=Severity.WARNING,
                        touches_money=False,
                        entity_table="gl_journals",
                        record_ref=j_id,
                        legacy_value=raw_str,
                        expected_value=iso_candidate,
                        message=f"Non-ISO date '{raw_str}' on GL journal {j_id} is normalizable to '{iso_candidate}'.",
                    )
                )
            else:
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.BLOCKED,
                        severity=Severity.CRITICAL,
                        touches_money=False,
                        entity_table="gl_journals",
                        record_ref=j_id,
                        legacy_value=raw_str,
                        expected_value="Valid ISO 8601 Date",
                        message=f"Unparseable date string '{raw_str}' on GL journal {j_id}.",
                    )
                )
        return findings


def post_materialize_gl_journals(
    conn: Any,
    migration_id: str,
    projected_by_source: dict[str, list[dict[str, Any]]],
    bindings: dict[str, dict[str, tuple[str, str]]],
) -> None:
    """Populate gl_journals headers aggregated from materialized gl_journal_lines."""
    rows = projected_by_source.get("raw_gl_journals", [])
    headers: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row.get("journal_entry_id"):
            headers[row["journal_entry_id"]].append(row)

    batch = [
        (
            journal,
            min((r["entry_date"] for r in group if r.get("entry_date")), default=None),
            min((r["raw_entry_date_str"] for r in group if r.get("raw_entry_date_str")), default=None),
            min((r.get("description") or r.get("memo") or "" for r in group)),
        )
        for journal, group in headers.items()
    ]
    conn.execute("DELETE FROM gl_journals")
    if batch:
        conn.executemany(
            "INSERT INTO gl_journals (journal_entry_id, entry_date, raw_entry_date_str, description) VALUES (?, ?, ?, ?)",
            batch,
        )


def enrich_accounting_review(
    conn: Any,
    rule_id: str,
    record_ref: str,
    legacy_payload: dict[str, Any],
    proposed_payload: dict[str, Any],
) -> None:
    """Attach GL journal line distributions to RULE_GL_004 review items."""
    if rule_id != "RULE_GL_004":
        return
    gl_lines = conn.execute(
        """
        SELECT gl_line_id, account_code, account_name, debit_amount, credit_amount, memo
        FROM gl_journal_lines
        WHERE journal_entry_id = ?
        """,
        [record_ref],
    ).fetchall()
    proposed_payload["journal_lines"] = [
        {
            "line_id": g[0],
            "account": f"{g[1]} - {g[2]}",
            "debit": str(g[3]) if g[3] is not None else None,
            "credit": str(g[4]) if g[4] is not None else None,
            "memo": g[5],
        }
        for g in gl_lines
    ]
