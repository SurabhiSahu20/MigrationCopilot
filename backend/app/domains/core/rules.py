"""Core domain validation rules (VIN ISO 3779 verification)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.domains.base import Finding, RuleContext, Severity, Tier


class VinRule:
    """RULE_VIN_001: Verify ISO 3779 / 49 CFR 565 check digits on all vehicles."""

    rule_id = "RULE_VIN_001"
    domain = "core"
    requires = ("vehicles",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        """Scan canonical vehicles and emit Tier 3 findings for invalid VINs."""
        from app.services.validators.vin import validate_iso_3779_vin

        findings: list[Finding] = []
        for (vin,) in conn.execute("SELECT vin FROM vehicles").fetchall():
            is_valid, reason, expected_cd = validate_iso_3779_vin(vin)
            if not is_valid:
                conn.execute("UPDATE vehicles SET vin_valid = FALSE WHERE vin = ?", [vin])
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.BLOCKED,
                        severity=Severity.CRITICAL,
                        touches_money=False,
                        entity_table="vehicles",
                        record_ref=vin,
                        legacy_value=vin,
                        expected_value=(
                            f"Check digit '{expected_cd}'" if expected_cd else "Valid ISO 3779 VIN"
                        ),
                        delta_amount=Decimal("0.00"),
                        message=f"Invalid VIN '{vin}': {reason}",
                    )
                )
        return findings
