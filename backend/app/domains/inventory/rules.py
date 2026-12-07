"""Inventory domain validation rules and status canonicalization."""

from __future__ import annotations

from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.domains.base import Finding, RuleContext, Severity, Tier

STATUSES_PATH = Path(__file__).parent / "statuses.yaml"
ZERO = Decimal("0.00")


def load_status_config(cfg: dict[str, Any] | None = None) -> tuple[set[str], dict[str, str]]:
    """Return canonical status set and uppercased legacy-to-canonical mapping."""
    data = cfg if cfg is not None else RuleContext.load_yaml(STATUSES_PATH)
    canonical = {str(item).strip().upper() for item in data.get("canonical", ())}
    mappings = {
        str(k).strip().upper(): str(v).strip().upper()
        for k, v in data.get("mappings", {}).items()
    }
    return canonical, mappings


def canonicalize_status(raw_value: str | None, mappings: dict[str, str]) -> str | None:
    """Resolve a legacy inventory status code via statuses.yaml without guessing."""
    if raw_value is None:
        return None
    key = str(raw_value).strip().upper()
    if not key:
        return None
    return mappings.get(key)


def post_materialize_inventory(
    conn: Any,
    migration_id: str,
    projected_by_source: dict[str, list[dict[str, Any]]],
    bindings: dict[str, dict[str, tuple[str, str]]],
) -> None:
    """Preserve raw_status and canonicalize inventory_units.status via statuses.yaml."""
    inv_bindings = bindings.get("raw_inventory", {})
    if "status" not in inv_bindings or "stock_number" not in inv_bindings:
        return
    status_col, _ = inv_bindings["status"]
    stock_col, _ = inv_bindings["stock_number"]
    from app.services.materializer import quote_identifier

    raw_rows = conn.execute(
        f"SELECT {quote_identifier(stock_col)}, {quote_identifier(status_col)} FROM raw_inventory"
    ).fetchall()
    seen: set[str] = set()
    _, mappings = load_status_config()
    updates: list[tuple[str, str, str]] = []
    for raw_stock, raw_stat in raw_rows:
        stock = str(raw_stock or "").strip().upper()
        if not stock or stock in seen:
            continue
        seen.add(stock)
        orig = str(raw_stat) if raw_stat is not None else ""
        canonical = canonicalize_status(orig, mappings)
        updates.append((canonical if canonical is not None else orig.strip().upper(), orig, stock))
    if updates:
        conn.executemany(
            "UPDATE inventory_units SET status = ?, raw_status = ? WHERE stock_number = ?",
            updates,
        )


def _table_exists(conn: Any, table_name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_name = ?",
            [table_name],
        ).fetchone()
        is not None
    )


class InventoryDuplicateStockRule:
    """INV_001: Flag duplicate stock_number rows in staged raw_inventory."""

    rule_id = "INV_001"
    domain = "inventory"
    requires = ("inventory_units",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        if not _table_exists(conn, "raw_inventory"):
            return []
        from app.services.materializer import approved_projection, source_rows

        _, bindings, _ = approved_projection(conn, migration_id)
        if not bindings.get("raw_inventory"):
            return []
        counts = Counter(
            row.get("stock_number")
            for row in source_rows(conn, "raw_inventory", bindings["raw_inventory"])
            if row.get("stock_number")
        )
        return [
            Finding(
                rule_id=self.rule_id,
                domain=self.domain,
                tier=Tier.BLOCKED,
                severity=Severity.CRITICAL,
                touches_money=False,
                entity_table="inventory_units",
                record_ref=stock,
                legacy_value=f"{count} rows",
                expected_value="Unique stock_number",
                message=f"Duplicate stock number '{stock}' appears {count} times in raw_inventory.",
            )
            for stock, count in sorted(counts.items())
            if count > 1
        ]


class InventoryVinRule:
    """INV_002: Verify ISO 3779 check digits on inventory unit VINs."""

    rule_id = "INV_002"
    domain = "inventory"
    requires = ("inventory_units",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        from app.services.validators.vin import validate_iso_3779_vin

        findings: list[Finding] = []
        rows = conn.execute("SELECT stock_number, vin FROM inventory_units ORDER BY stock_number").fetchall()
        for stock, vin in rows:
            is_valid, reason, expected_cd = validate_iso_3779_vin(vin)
            if not is_valid:
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.BLOCKED,
                        severity=Severity.CRITICAL,
                        touches_money=False,
                        entity_table="inventory_units",
                        record_ref=stock,
                        legacy_value=vin,
                        expected_value=(
                            f"Check digit '{expected_cd}'" if expected_cd else "Valid ISO 3779 VIN"
                        ),
                        message=f"Invalid VIN '{vin}' on stock {stock}: {reason}",
                    )
                )
        return findings


class InventoryFinancialsRule:
    """INV_003: Flag negative or unparseable vehicle_cost and floor_plan_balance."""

    rule_id = "INV_003"
    domain = "inventory"
    requires = ("inventory_units",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        findings: list[Finding] = []
        rows = conn.execute(
            "SELECT stock_number, vehicle_cost, floor_plan_balance FROM inventory_units ORDER BY stock_number"
        ).fetchall()
        for stock, cost, fp_bal in rows:
            for field_name, amount in (("vehicle_cost", cost), ("floor_plan_balance", fp_bal)):
                if amount is None:
                    findings.append(
                        Finding(
                            rule_id=self.rule_id,
                            domain=self.domain,
                            tier=Tier.BLOCKED,
                            severity=Severity.CRITICAL,
                            touches_money=True,
                            entity_table="inventory_units",
                            record_ref=stock,
                            legacy_value="unparseable",
                            expected_value="Valid decimal >= 0.00",
                            delta_amount=ZERO,
                            message=f"Unparseable {field_name} on inventory stock {stock}.",
                        )
                    )
                elif amount < ZERO:
                    findings.append(
                        Finding(
                            rule_id=self.rule_id,
                            domain=self.domain,
                            tier=Tier.BLOCKED,
                            severity=Severity.CRITICAL,
                            touches_money=True,
                            entity_table="inventory_units",
                            record_ref=stock,
                            legacy_value=f"{amount:.2f}",
                            expected_value=">= 0.00",
                            delta_amount=amount,
                            message=f"Negative {field_name} (${amount:.2f}) on inventory stock {stock}.",
                        )
                    )
        return findings


class InventoryDatesRule:
    """INV_004: Flag SOLD units missing sold_date or having sold_date < acquired_date."""

    rule_id = "INV_004"
    domain = "inventory"
    requires = ("inventory_units",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        findings: list[Finding] = []
        rows = conn.execute(
            "SELECT stock_number, status, acquired_date, sold_date FROM inventory_units ORDER BY stock_number"
        ).fetchall()
        for stock, status, acq_dt, sold_dt in rows:
            if status == "SOLD" and sold_dt is None:
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.ONE_CLICK,
                        severity=Severity.WARNING,
                        touches_money=False,
                        entity_table="inventory_units",
                        record_ref=stock,
                        legacy_value=None,
                        expected_value="Valid sold_date for SOLD unit",
                        message=f"Inventory unit {stock} has status SOLD without a sold_date.",
                    )
                )
            elif sold_dt is not None and acq_dt is not None and sold_dt < acq_dt:
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.ONE_CLICK,
                        severity=Severity.WARNING,
                        touches_money=False,
                        entity_table="inventory_units",
                        record_ref=stock,
                        legacy_value=str(sold_dt),
                        expected_value=f">= {acq_dt}",
                        message=f"Inventory unit {stock} has sold_date ({sold_dt}) before acquired_date ({acq_dt}).",
                    )
                )
        return findings


class InventoryFloorPlanRule:
    """INV_005: Flag positive floor-plan balances missing a lender or exceeding vehicle_cost."""

    rule_id = "INV_005"
    domain = "inventory"
    requires = ("inventory_units",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        findings: list[Finding] = []
        rows = conn.execute(
            """
            SELECT stock_number, vehicle_cost, floor_plan_lender, floor_plan_balance
            FROM inventory_units ORDER BY stock_number
            """
        ).fetchall()
        for stock, cost, lender, fp_bal in rows:
            if fp_bal is None:
                continue
            if fp_bal > ZERO and not (lender or "").strip():
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.BLOCKED,
                        severity=Severity.CRITICAL,
                        touches_money=True,
                        entity_table="inventory_units",
                        record_ref=stock,
                        legacy_value=f"balance=${fp_bal:.2f}, lender=empty",
                        expected_value="Non-empty floor_plan_lender",
                        delta_amount=fp_bal,
                        message=f"Inventory unit {stock} has floor_plan_balance ${fp_bal:.2f} with no lender.",
                    )
                )
            if cost is not None and cost >= ZERO and fp_bal > cost:
                excess = fp_bal - cost
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.BLOCKED,
                        severity=Severity.CRITICAL,
                        touches_money=True,
                        entity_table="inventory_units",
                        record_ref=stock,
                        legacy_value=f"fp=${fp_bal:.2f}, cost=${cost:.2f}",
                        expected_value=f"floor_plan_balance <= ${cost:.2f}",
                        delta_amount=excess,
                        message=(
                            f"Inventory unit {stock} floor_plan_balance (${fp_bal:.2f}) exceeds "
                            f"vehicle_cost (${cost:.2f}) by ${excess:.2f}."
                        ),
                    )
                )
        return findings


class InventoryFutureAcquiredRule:
    """INV_006: Flag inventory units with acquired_date in the future."""

    rule_id = "INV_006"
    domain = "inventory"
    requires = ("inventory_units",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        today = date.today()
        rows = conn.execute(
            "SELECT stock_number, acquired_date FROM inventory_units WHERE acquired_date IS NOT NULL ORDER BY stock_number"
        ).fetchall()
        return [
            Finding(
                rule_id=self.rule_id,
                domain=self.domain,
                tier=Tier.ONE_CLICK,
                severity=Severity.WARNING,
                touches_money=False,
                entity_table="inventory_units",
                record_ref=stock,
                legacy_value=str(acq_dt),
                expected_value=f"<= {today}",
                message=f"Inventory unit {stock} has future acquired_date {acq_dt}.",
            )
            for stock, acq_dt in rows
            if acq_dt > today
        ]


class InventoryStatusRule:
    """INV_STATUS_UNMAPPED: Flag unmapped legacy status codes while preserving raw_status."""

    rule_id = "INV_STATUS_UNMAPPED"
    domain = "inventory"
    requires = ("inventory_units",)

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        canonical, _ = load_status_config(ctx.get_config("inventory", "statuses"))
        rows = conn.execute(
            "SELECT stock_number, status, raw_status FROM inventory_units ORDER BY stock_number"
        ).fetchall()
        findings: list[Finding] = []
        for stock, status, raw_status in rows:
            normalized = (status or "").strip().upper()
            if normalized not in canonical:
                raw_label = raw_status if raw_status is not None and raw_status != "" else status
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.ONE_CLICK,
                        severity=Severity.WARNING,
                        touches_money=False,
                        entity_table="inventory_units",
                        record_ref=stock,
                        legacy_value=raw_label,
                        expected_value="One of " + ", ".join(sorted(canonical)),
                        message=f"Inventory unit {stock} has unmapped status '{raw_label}' (kept raw_status).",
                    )
                )
        return findings
