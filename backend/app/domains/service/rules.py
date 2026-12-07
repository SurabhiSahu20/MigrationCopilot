"""Service domain validation rules and review queue payload enrichers."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.domains.base import Finding, RuleContext, Severity, Tier


def _dict_to_finding(item: dict[str, Any], domain: str) -> Finding:
    """Adapt a legacy validator finding dict into a typed Finding."""
    return Finding(
        rule_id=item["rule_id"],
        domain=domain,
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


class OdometerRule:
    """RULE_ODO_002: Verify non-decreasing odometer readings per VIN."""

    rule_id = "RULE_ODO_002"
    domain = "service"
    requires = ("repair_orders",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        from app.services.validators.integrity import validate_odometer_monotonicity

        return [_dict_to_finding(item, self.domain) for item in validate_odometer_monotonicity(conn, migration_id)]


class RoLineSumsRule:
    """RULE_RO_003 & RULE_RO_008: Verify RO line totals and header sums."""

    rule_id = "RULE_RO_003"
    domain = "service"
    requires = ("repair_orders", "ro_lines")

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        from app.services.validators.financials import validate_ro_line_sums

        return [_dict_to_finding(item, self.domain) for item in validate_ro_line_sums(conn, migration_id)]


class RoFkPreRule:
    """RULE_FK_005_PRE & RULE_FK_005_CLOSED: Pre-dedup FK integrity for repair orders."""

    rule_id = "RULE_FK_005_PRE"
    domain = "service"
    requires = ("repair_orders", "vehicles")

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        from app.services.validators.integrity import validate_fk_integrity_pre

        return [_dict_to_finding(item, self.domain) for item in validate_fk_integrity_pre(conn, migration_id)]


class RoTypesDatesRule:
    """RULE_TYPE_006: Verify normalizable and parseable RO open dates."""

    rule_id = "RULE_TYPE_006"
    domain = "service"
    requires = ("repair_orders",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        from app.services.validators.integrity import validate_types_and_dates

        return [_dict_to_finding(item, self.domain) for item in validate_types_and_dates(conn, migration_id)]


class OrphanRoLinesRule:
    """RULE_FK_005_PRE: Flag RO lines referencing missing repair order headers."""

    rule_id = "RULE_FK_005_PRE"
    domain = "service"
    requires = ("ro_lines", "repair_orders")

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        rows = conn.execute(
            """
            SELECT l.ro_line_id, l.line_total
            FROM ro_lines l
            LEFT JOIN repair_orders r USING (ro_id)
            WHERE r.ro_id IS NULL
            """
        ).fetchall()
        return [
            Finding(
                rule_id=self.rule_id,
                domain=self.domain,
                tier=Tier.BLOCKED,
                severity=Severity.CRITICAL,
                touches_money=False,
                entity_table="ro_lines",
                record_ref=ref,
                delta_amount=amount if amount is not None else Decimal("0.00"),
                message="The RO line has no staged repair order. Exclude it with a reason or correct the source.",
            )
            for ref, amount in rows
        ]


def enrich_service_review(
    conn: Any,
    rule_id: str,
    record_ref: str,
    legacy_payload: dict[str, Any],
    proposed_payload: dict[str, Any],
) -> None:
    """Attach RO line-item breakdown to RULE_RO_003 review items."""
    if rule_id != "RULE_RO_003":
        return
    lines = conn.execute(
        """
        SELECT ro_line_id, line_number, op_code, description, labor_amount, parts_amount, line_total
        FROM ro_lines
        WHERE ro_id = ?
        ORDER BY line_number
        """,
        [record_ref],
    ).fetchall()
    legacy_payload["header_total"] = legacy_payload.get("legacy_value")
    proposed_payload["line_items"] = [
        {
            "line_id": row[0],
            "line_num": row[1],
            "op_code": row[2],
            "desc": row[3],
            "labor": str(row[4]) if row[4] is not None else None,
            "parts": str(row[5]) if row[5] is not None else None,
            "total": str(row[6]) if row[6] is not None else None,
        }
        for row in lines
    ]
    proposed_payload["calculated_sum"] = proposed_payload.get("expected_value")
