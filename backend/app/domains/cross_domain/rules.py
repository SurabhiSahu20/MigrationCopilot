"""Cross-domain validation rules reading tables from two or more packs."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.domains.base import Finding, Rule, RuleContext, Severity, Tier

ZERO = Decimal("0.00")
_DEFAULT_ACCOUNTS_PATH = Path(__file__).resolve().parents[1] / "accounting" / "accounts.yaml"


def _load_accounts(ctx: RuleContext | None = None) -> dict[str, list[str]]:
    """Return semantic account role -> list of GL account codes from accounting config."""
    cfg = ctx.get_config("accounting", "accounts") if ctx is not None else None
    if cfg is None:
        cfg = RuleContext.load_yaml(_DEFAULT_ACCOUNTS_PATH)
    raw = cfg.get("accounts", cfg) if isinstance(cfg, dict) else {}
    return {role: [str(code) for code in codes] for role, codes in raw.items()}


def _table_has_rows(conn: Any, table_name: str) -> bool:
    exists = conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_name = ?",
        [table_name],
    ).fetchone()
    if exists is None:
        return False
    return conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0] > 0


def _check_required_tables(
    conn: Any,
    rule_id: str,
    related_domains: tuple[str, ...],
    required: tuple[str, ...],
) -> Finding | None:
    """Return an INFO XD_SKIPPED finding if any required table is absent or empty."""
    missing = [table for table in required if not _table_has_rows(conn, table)]
    if not missing:
        return None
    joined = ", ".join(missing)
    return Finding(
        rule_id="XD_SKIPPED",
        domain="cross_domain",
        tier=Tier.AUTO,
        severity=Severity.INFO,
        touches_money=False,
        entity_table="cross_domain",
        record_ref=rule_id,
        related_domains=related_domains,
        legacy_value=joined,
        expected_value="Populated required tables",
        delta_amount=ZERO,
        message=f"Skipped {rule_id}: required table(s) absent or empty ({joined}).",
    )


def _gl_net_balance(conn: Any, account_codes: list[str], *, credit_normal: bool = False) -> Decimal:
    """Compute exact Decimal net GL balance across the configured account codes."""
    if not account_codes:
        return ZERO
    marks = ", ".join("?" for _ in account_codes)
    debits, credits = conn.execute(
        f"""
        SELECT COALESCE(SUM(debit_amount), 0.00), COALESCE(SUM(credit_amount), 0.00)
        FROM gl_journal_lines
        WHERE account_code IN ({marks})
        """,
        account_codes,
    ).fetchone()
    dr_dec = debits if isinstance(debits, Decimal) else Decimal(str(debits or 0))
    cr_dec = credits if isinstance(credits, Decimal) else Decimal(str(credits or 0))
    return (cr_dec - dr_dec) if credit_normal else (dr_dec - cr_dec)


class InventoryVinInMasterRule:
    """XD_001: Flag inventory VINs absent from the Core vehicles master table."""

    rule_id = "XD_001"
    domain = "cross_domain"
    related_domains = ("inventory", "core")
    requires = ("inventory_units", "vehicles")

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        if skipped := _check_required_tables(conn, self.rule_id, self.related_domains, self.requires):
            return [skipped]
        rows = conn.execute(
            """
            SELECT i.stock_number, i.vin, i.new_used, i.mileage
            FROM inventory_units i
            LEFT JOIN vehicles v ON i.vin = v.vin
            WHERE i.vin IS NOT NULL AND trim(i.vin) <> '' AND v.vin IS NULL
            ORDER BY i.stock_number
            """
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
                related_domains=self.related_domains,
                legacy_value=vin,
                expected_value=f"Create master vehicle record for VIN {vin}",
                message=(
                    f"Inventory unit {stock} (VIN {vin}, {new_used or 'UNKNOWN'}, "
                    f"mileage={mileage}) has no record in Core vehicles master."
                ),
            )
            for stock, vin, new_used, mileage in rows
        ]


class InventoryVsGlBalanceRule:
    """XD_002: Compare in-stock NEW/USED inventory cost against GL inventory balances ($0.00 tolerance)."""

    rule_id = "XD_002"
    domain = "cross_domain"
    related_domains = ("inventory", "accounting")
    requires = ("inventory_units", "gl_journal_lines")

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        if skipped := _check_required_tables(conn, self.rule_id, self.related_domains, self.requires):
            return [skipped]
        accounts = _load_accounts(ctx)
        buckets = (
            ("NEW", ("NEW", "DEMO"), "new_vehicle_inventory"),
            ("USED", ("USED", "CPO"), "used_vehicle_inventory"),
        )
        findings: list[Finding] = []
        for label, classes, role in buckets:
            inv_total_raw = conn.execute(
                """
                SELECT COALESCE(SUM(vehicle_cost), 0.00)
                FROM inventory_units
                WHERE UPPER(COALESCE(status, '')) NOT IN ('SOLD', 'WHOLESALED')
                  AND UPPER(COALESCE(new_used, '')) IN (?, ?)
                """,
                list(classes),
            ).fetchone()[0]
            inv_total = inv_total_raw if isinstance(inv_total_raw, Decimal) else Decimal(str(inv_total_raw or 0))
            codes = accounts.get(role, [])
            gl_net = _gl_net_balance(conn, codes, credit_normal=False)
            diff = inv_total - gl_net
            if diff != ZERO:
                code_label = ",".join(codes) if codes else "unconfigured"
                findings.append(
                    Finding(
                        rule_id=self.rule_id,
                        domain=self.domain,
                        tier=Tier.BLOCKED,
                        severity=Severity.CRITICAL,
                        touches_money=True,
                        entity_table="inventory_units",
                        record_ref=f"INV_GL_{label}",
                        related_domains=self.related_domains,
                        legacy_value=f"Inventory {label}: ${inv_total:.2f}",
                        expected_value=f"GL {code_label}: ${gl_net:.2f}",
                        delta_amount=diff,
                        message=(
                            f"{label} vehicle inventory cost (${inv_total:.2f}) does not match "
                            f"GL account(s) {code_label} net balance (${gl_net:.2f}); delta ${diff:.2f}."
                        ),
                    )
                )
        return findings


class FloorPlanVsGlPayableRule:
    """XD_003: Compare total inventory floor-plan balance against GL floor-plan payable ($0.00 tolerance)."""

    rule_id = "XD_003"
    domain = "cross_domain"
    related_domains = ("inventory", "accounting")
    requires = ("inventory_units", "gl_journal_lines")

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        if skipped := _check_required_tables(conn, self.rule_id, self.related_domains, self.requires):
            return [skipped]
        accounts = _load_accounts(ctx)
        inv_raw = conn.execute("SELECT COALESCE(SUM(floor_plan_balance), 0.00) FROM inventory_units").fetchone()[0]
        inv_fp = inv_raw if isinstance(inv_raw, Decimal) else Decimal(str(inv_raw or 0))
        codes = accounts.get("floor_plan_payable", [])
        gl_fp = _gl_net_balance(conn, codes, credit_normal=True)
        diff = inv_fp - gl_fp
        if diff == ZERO:
            return []
        code_label = ",".join(codes) if codes else "unconfigured"
        return [
            Finding(
                rule_id=self.rule_id,
                domain=self.domain,
                tier=Tier.BLOCKED,
                severity=Severity.CRITICAL,
                touches_money=True,
                entity_table="inventory_units",
                record_ref="INV_GL_FLOOR_PLAN",
                related_domains=self.related_domains,
                legacy_value=f"Inventory floor plan: ${inv_fp:.2f}",
                expected_value=f"GL {code_label}: ${gl_fp:.2f}",
                delta_amount=diff,
                message=(
                    f"Inventory floor-plan balance (${inv_fp:.2f}) does not match "
                    f"GL floor-plan payable {code_label} (${gl_fp:.2f}); delta ${diff:.2f}."
                ),
            )
        ]


def _parse_ro_date(ro_open_date: date | None, raw_open_str: str | None) -> date | None:
    if ro_open_date is not None:
        return ro_open_date
    if not raw_open_str:
        return None
    from app.services.validators.integrity import parse_date_to_iso

    iso = parse_date_to_iso(raw_open_str)
    return date.fromisoformat(iso) if iso else None


class CustomerOwnedAvailableStockRule:
    """XD_004: Flag AVAILABLE/IN_RECON inventory with a retail owner and post-acquisition customer RO."""

    rule_id = "XD_004"
    domain = "cross_domain"
    related_domains = ("inventory", "core", "service")
    requires = ("inventory_units", "vehicles", "repair_orders")

    def run(self, conn: Any, migration_id: str, ctx: RuleContext) -> list[Finding]:
        if skipped := _check_required_tables(conn, self.rule_id, self.related_domains, self.requires):
            return [skipped]
        rows = conn.execute(
            """
            SELECT
                i.stock_number, i.vin, i.status, i.acquired_date,
                v.unified_customer_id,
                ro.ro_id, ro.ro_open_date, ro.raw_ro_open_date_str,
                COALESCE(NULLIF(trim(ro.unified_customer_id), ''), NULLIF(trim(ro.legacy_customer_id), '')) AS ro_cust
            FROM inventory_units i
            JOIN vehicles v ON i.vin = v.vin
            JOIN repair_orders ro ON i.vin = ro.vin
            WHERE UPPER(COALESCE(i.status, '')) IN ('AVAILABLE', 'IN_RECON')
              AND v.unified_customer_id IS NOT NULL AND trim(v.unified_customer_id) <> ''
              AND UPPER(COALESCE(ro.status, '')) <> 'VOID'
              AND COALESCE(NULLIF(trim(ro.unified_customer_id), ''), NULLIF(trim(ro.legacy_customer_id), '')) IS NOT NULL
            ORDER BY i.stock_number, ro.ro_id
            """
        ).fetchall()

        flagged: dict[str, tuple[str, str, str, date, str, date]] = {}
        for stock, vin, status, acq_dt, owner_id, ro_id, ro_dt, raw_ro_dt, _ro_cust in rows:
            if acq_dt is None:
                continue
            parsed_ro_dt = _parse_ro_date(ro_dt, raw_ro_dt)
            if parsed_ro_dt is not None and parsed_ro_dt > acq_dt:
                prev = flagged.get(stock)
                if prev is None or parsed_ro_dt >= prev[5]:
                    flagged[stock] = (vin, status, owner_id, acq_dt, ro_id, parsed_ro_dt)

        return [
            Finding(
                rule_id=self.rule_id,
                domain=self.domain,
                tier=Tier.BLOCKED,
                severity=Severity.CRITICAL,
                touches_money=False,
                entity_table="inventory_units",
                record_ref=stock,
                related_domains=self.related_domains,
                legacy_value=f"status={status}, owner={owner_id}, ro={ro_id} ({ro_dt})",
                expected_value="Reclassify sold unit or clear retail owner mismatch",
                message=(
                    f"Stock {stock} (VIN {vin}) is {status} (acquired {acq_dt}) but vehicle master "
                    f"has retail owner {owner_id} and customer RO {ro_id} dated {ro_dt}."
                ),
            )
            for stock, (vin, status, owner_id, acq_dt, ro_id, ro_dt) in sorted(flagged.items())
        ]


def _top_gl_lines(conn: Any, codes: list[str]) -> list[dict[str, Any]]:
    if not codes:
        return []
    marks = ", ".join("?" for _ in codes)
    rows = conn.execute(
        f"""
        SELECT gl_line_id, journal_entry_id, account_code, debit_amount, credit_amount, memo
        FROM gl_journal_lines
        WHERE account_code IN ({marks})
        ORDER BY ABS(COALESCE(debit_amount, 0.00) - COALESCE(credit_amount, 0.00)) DESC, gl_line_id
        LIMIT 5
        """,
        codes,
    ).fetchall()
    return [
        {
            "gl_line_id": r[0],
            "journal_entry_id": r[1],
            "account_code": r[2],
            "debit": str(r[3]) if r[3] is not None else "0.00",
            "credit": str(r[4]) if r[4] is not None else "0.00",
            "memo": r[5],
        }
        for r in rows
    ]


def _enrich_xd_001(conn: Any, record_ref: str, legacy_payload: dict[str, Any], proposed_payload: dict[str, Any]) -> None:
    row = conn.execute(
        "SELECT stock_number, vin, new_used, status, mileage FROM inventory_units WHERE stock_number = ?",
        [record_ref],
    ).fetchone()
    if not row:
        return
    stock, vin, new_used, status, mileage = row
    legacy_payload["inventory_unit"] = {
        "stock_number": stock, "vin": vin, "new_used": new_used, "status": status, "mileage": mileage,
    }
    proposed_payload["proposed_vehicle"] = {
        "vin": vin, "current_odometer": mileage, "action": "CREATE_MASTER_VEHICLE",
    }


def _enrich_xd_002(conn: Any, record_ref: str, legacy_payload: dict[str, Any], proposed_payload: dict[str, Any]) -> None:
    bucket = "NEW" if record_ref.endswith("_NEW") else "USED"
    classes = ["NEW", "DEMO"] if bucket == "NEW" else ["USED", "CPO"]
    role = "new_vehicle_inventory" if bucket == "NEW" else "used_vehicle_inventory"
    codes = _load_accounts().get(role, [])
    inv_total = conn.execute(
        """
        SELECT COALESCE(SUM(vehicle_cost), 0.00) FROM inventory_units
        WHERE UPPER(COALESCE(status, '')) NOT IN ('SOLD', 'WHOLESALED')
          AND UPPER(COALESCE(new_used, '')) IN (?, ?)
        """,
        classes,
    ).fetchone()[0]
    gl_net = _gl_net_balance(conn, codes, credit_normal=False)
    units = conn.execute(
        """
        SELECT stock_number, vin, new_used, status, vehicle_cost
        FROM inventory_units
        WHERE UPPER(COALESCE(status, '')) NOT IN ('SOLD', 'WHOLESALED')
          AND UPPER(COALESCE(new_used, '')) IN (?, ?)
        ORDER BY vehicle_cost DESC NULLS LAST, stock_number
        LIMIT 5
        """,
        classes,
    ).fetchall()
    legacy_payload["inventory_total"] = str(inv_total)
    proposed_payload["inventory_total"] = str(inv_total)
    proposed_payload["gl_balance"] = str(gl_net)
    proposed_payload["account_codes"] = codes
    proposed_payload["top_inventory_units"] = [
        {"stock_number": u[0], "vin": u[1], "new_used": u[2], "status": u[3], "vehicle_cost": str(u[4])}
        for u in units
    ]
    proposed_payload["top_journal_entries"] = _top_gl_lines(conn, codes)


def _enrich_xd_003(conn: Any, legacy_payload: dict[str, Any], proposed_payload: dict[str, Any]) -> None:
    codes = _load_accounts().get("floor_plan_payable", [])
    inv_fp = conn.execute("SELECT COALESCE(SUM(floor_plan_balance), 0.00) FROM inventory_units").fetchone()[0]
    gl_fp = _gl_net_balance(conn, codes, credit_normal=True)
    units = conn.execute(
        """
        SELECT stock_number, vin, floor_plan_lender, floor_plan_balance
        FROM inventory_units
        WHERE floor_plan_balance IS NOT NULL AND floor_plan_balance <> 0.00
        ORDER BY floor_plan_balance DESC, stock_number
        LIMIT 5
        """
    ).fetchall()
    legacy_payload["inventory_floor_plan_total"] = str(inv_fp)
    proposed_payload["inventory_floor_plan_total"] = str(inv_fp)
    proposed_payload["gl_floor_plan_balance"] = str(gl_fp)
    proposed_payload["account_codes"] = codes
    proposed_payload["top_floor_plan_units"] = [
        {"stock_number": u[0], "vin": u[1], "lender": u[2], "floor_plan_balance": str(u[3])}
        for u in units
    ]
    proposed_payload["top_journal_entries"] = _top_gl_lines(conn, codes)


def _enrich_xd_004(conn: Any, record_ref: str, legacy_payload: dict[str, Any], proposed_payload: dict[str, Any]) -> None:
    unit = conn.execute(
        """
        SELECT i.stock_number, i.vin, i.status, i.acquired_date, v.unified_customer_id
        FROM inventory_units i LEFT JOIN vehicles v ON i.vin = v.vin
        WHERE i.stock_number = ?
        """,
        [record_ref],
    ).fetchone()
    if not unit:
        return
    ros = conn.execute(
        """
        SELECT ro_id, status, ro_open_date, raw_ro_open_date_str, ro_total
        FROM repair_orders WHERE vin = ? ORDER BY ro_id
        """,
        [unit[1]],
    ).fetchall()
    legacy_payload["inventory_unit"] = {
        "stock_number": unit[0], "vin": unit[1], "status": unit[2],
        "acquired_date": str(unit[3]) if unit[3] else None, "vehicle_owner": unit[4],
    }
    proposed_payload["customer_repair_orders"] = [
        {"ro_id": r[0], "status": r[1], "ro_open_date": str(r[2] or r[3] or ""), "ro_total": str(r[4])}
        for r in ros
    ]


def enrich_cross_domain_review(
    conn: Any,
    rule_id: str,
    record_ref: str,
    legacy_payload: dict[str, Any],
    proposed_payload: dict[str, Any],
) -> None:
    """Attach cross-domain side-by-side evidence to XD_001..XD_004 review items."""
    if rule_id == "XD_001":
        _enrich_xd_001(conn, record_ref, legacy_payload, proposed_payload)
    elif rule_id == "XD_002":
        _enrich_xd_002(conn, record_ref, legacy_payload, proposed_payload)
    elif rule_id == "XD_003":
        _enrich_xd_003(conn, legacy_payload, proposed_payload)
    elif rule_id == "XD_004":
        _enrich_xd_004(conn, record_ref, legacy_payload, proposed_payload)


CROSS_DOMAIN_RULES: tuple[Rule, ...] = (
    InventoryVinInMasterRule(),
    InventoryVsGlBalanceRule(),
    FloorPlanVsGlPayableRule(),
    CustomerOwnedAvailableStockRule(),
)
