"""Integrity validators: Odometer monotonicity (RULE_ODO_002), FK integrity (RULE_FK_005), and Type/Date rules (RULE_TYPE_006)."""

from typing import List, Dict, Any, Set
from datetime import datetime
import duckdb
import uuid
import re
from decimal import Decimal
from app.services.materializer import approved_projection, get_customer_sources, source_rows

def parse_date_to_iso(date_str: str) -> str:
    """Attempt to parse date strings (MM/DD/YYYY, DD-Mon-YY, YYYY-MM-DD) into ISO YYYY-MM-DD."""
    if not date_str or not date_str.strip():
        return ""
    clean = date_str.strip()
    # Try ISO
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d-%b-%y", "%d-%b-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(clean, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""

def validate_odometer_monotonicity(conn: duckdb.DuckDBPyConnection, migration_id: str) -> List[Dict[str, Any]]:
    """RULE_ODO_002: Verify odometer readings are strictly non-decreasing per VIN by ro_open_date."""
    findings = []
    
    # Query all ROs per VIN
    rows = conn.execute("""
        SELECT ro_id, vin, ro_open_date, raw_ro_open_date_str, odometer_reading
        FROM repair_orders
        WHERE vin IS NOT NULL AND odometer_reading IS NOT NULL
    """).fetchall()
    
    # Parse dates accurately in Python to handle non-ISO dates cleanly
    parsed_rows = []
    for r_id, vin, open_dt, raw_dt, odo in rows:
        dt_val = open_dt
        if not dt_val and raw_dt:
            iso_str = parse_date_to_iso(raw_dt)
            if iso_str:
                try:
                    dt_val = datetime.strptime(iso_str, "%Y-%m-%d").date()
                except Exception:
                    dt_val = None
        parsed_rows.append({
            "ro_id": r_id,
            "vin": vin,
            "date": dt_val or datetime(1970, 1, 1).date(),
            "odo": odo
        })
    
    # Sort by vin, date, ro_id
    parsed_rows.sort(key=lambda x: (x["vin"], x["date"], x["ro_id"]))
    
    current_vin = None
    prev_odo = None
    prev_ro = None
    
    for item in parsed_rows:
        vin = item["vin"]
        odo = item["odo"]
        r_id = item["ro_id"]

        if odo < 0:
            findings.append({
                "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                "migration_id": migration_id,
                "rule_id": "RULE_ODO_002",
                "severity": "CRITICAL",
                "tier": 3,
                "touches_money": False,
                "entity_table": "repair_orders",
                "record_ref": r_id,
                "legacy_value": str(odo),
                "expected_value": ">= 0",
                "delta_amount": Decimal("0.00"),
                "message": f"Negative odometer reading ({odo}) recorded on RO {r_id} for VIN {vin}."
            })
            continue

        if vin != current_vin:
            current_vin = vin
            prev_odo = odo
            prev_ro = r_id
        else:
            if odo < prev_odo:
                findings.append({
                    "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                    "migration_id": migration_id,
                    "rule_id": "RULE_ODO_002",
                    "severity": "CRITICAL",
                    "tier": 3,
                    "touches_money": False,
                    "entity_table": "repair_orders",
                    "record_ref": r_id,
                    "legacy_value": f"{odo} miles",
                    "expected_value": f">= {prev_odo} miles (from {prev_ro})",
                    "delta_amount": Decimal("0.00"),
                    "message": f"Odometer rollback detected on VIN {vin}: RO {r_id} shows {odo} miles, but earlier RO {prev_ro} was {prev_odo} miles."
                })
            prev_odo = max(prev_odo, odo)
            prev_ro = r_id

    return findings

def validate_fk_integrity_pre(conn: duckdb.DuckDBPyConnection, migration_id: str) -> List[Dict[str, Any]]:
    """RULE_FK_005_PRE & RULE_FK_005_CLOSED: Two-pass pre-dedup foreign key validation for repair orders."""
    findings = []
    
    _, bindings, _ = approved_projection(conn, migration_id)
    staged_cust_ids = {row["unified_customer_id"]
                       for table in get_customer_sources() for row in source_rows(conn, table, bindings[table])
                       if row.get("unified_customer_id")}

    # 2. Collect all known vehicle VINs and internal IN_RECON VINs
    vehicle_vins = set(r[0] for r in conn.execute("SELECT vin FROM vehicles").fetchall())
    in_recon_vins = {
        r[0]
        for r in conn.execute(
            "SELECT vin FROM inventory_units WHERE UPPER(COALESCE(status, '')) = 'IN_RECON'"
        ).fetchall()
    }
    
    # 3. Check every repair order
    ro_rows = conn.execute("""
        SELECT ro_id, legacy_customer_id, vin, status, ro_total
        FROM repair_orders
    """).fetchall()
    
    for r_id, cust_id, vin, st, tot in ro_rows:
        has_cust = cust_id in staged_cust_ids if cust_id else False
        has_vin = vin in vehicle_vins if vin else False
        is_internal_recon = (
            st != "OPEN"
            and not (cust_id or "").strip()
            and has_vin
            and vin in in_recon_vins
        )
        
        if st == "OPEN":
            if not has_cust:
                findings.append({
                    "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                    "migration_id": migration_id,
                    "rule_id": "RULE_FK_005_PRE",
                    "severity": "CRITICAL",
                    "tier": 3,
                    "touches_money": bool(tot),
                    "entity_table": "repair_orders",
                    "record_ref": r_id,
                    "legacy_value": f"cust: {cust_id}",
                    "expected_value": "Valid customer ID in staged customers",
                    "delta_amount": tot if tot is not None else Decimal("0.00"),
                    "message": f"Orphaned OPEN Repair Order {r_id} references nonexistent customer ID '{cust_id}'."
                })
            if not has_vin:
                findings.append({
                    "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                    "migration_id": migration_id,
                    "rule_id": "RULE_FK_005_PRE",
                    "severity": "CRITICAL",
                    "tier": 3,
                    "touches_money": bool(tot),
                    "entity_table": "repair_orders",
                    "record_ref": r_id,
                    "legacy_value": f"vin: {vin}",
                    "expected_value": "Valid VIN in vehicles",
                    "delta_amount": tot if tot is not None else Decimal("0.00"),
                    "message": f"Orphaned OPEN Repair Order {r_id} references nonexistent vehicle VIN '{vin}'."
                })
        else:
            # Closed or VOID RO missing FKs flagged as WARNING Tier 2 (except internal IN_RECON ROs)
            if not is_internal_recon and (not has_cust or not has_vin):
                missing_links = [label for label, found in (("customer", has_cust), ("vehicle", has_vin)) if not found]
                findings.append({
                    "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                    "migration_id": migration_id,
                    "rule_id": "RULE_FK_005_CLOSED",
                    "severity": "WARNING",
                    "tier": 2,
                    "touches_money": False,
                    "entity_table": "repair_orders",
                    "record_ref": r_id,
                    "legacy_value": f"cust: {cust_id}, vin: {vin}",
                    "expected_value": "Historical customer/vehicle link",
                    "delta_amount": Decimal("0.00"),
                    "message": f"Historical {st} repair order {r_id} is missing the {' and '.join(missing_links)} reference in the staged data."
                })
                
    return findings

def validate_types_and_dates(conn: duckdb.DuckDBPyConnection, migration_id: str) -> List[Dict[str, Any]]:
    """RULE_TYPE_006: Check non-null constraints and normalizable dates."""
    findings = []
    
    # Check shadow raw date strings in repair_orders where TRY_CAST failed
    raw_date_rows = conn.execute("""
        SELECT ro_id, raw_ro_open_date_str
        FROM repair_orders
        WHERE raw_ro_open_date_str IS NOT NULL AND raw_ro_open_date_str != '' AND ro_open_date IS NULL
    """).fetchall()
    
    for r_id, raw_str in raw_date_rows:
        iso_candidate = parse_date_to_iso(raw_str)
        if iso_candidate:
            # Normalizable date -> Tier 2 One-Click Approve
            findings.append({
                "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                "migration_id": migration_id,
                "rule_id": "RULE_TYPE_006",
                "severity": "WARNING",
                "tier": 2,
                "touches_money": False,
                "entity_table": "repair_orders",
                "record_ref": r_id,
                "legacy_value": raw_str,
                "expected_value": iso_candidate,
                "delta_amount": Decimal("0.00"),
                "message": f"Non-ISO date '{raw_str}' on RO {r_id} is normalizable to '{iso_candidate}'."
            })
        else:
            # Unparseable date -> Tier 3
            findings.append({
                "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                "migration_id": migration_id,
                "rule_id": "RULE_TYPE_006",
                "severity": "CRITICAL",
                "tier": 3,
                "touches_money": False,
                "entity_table": "repair_orders",
                "record_ref": r_id,
                "legacy_value": raw_str,
                "expected_value": "Valid ISO 8601 Date",
                "delta_amount": Decimal("0.00"),
                "message": f"Unparseable date string '{raw_str}' on RO {r_id}."
            })
            
    return findings
