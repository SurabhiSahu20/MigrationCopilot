"""Financial validators: RO line sums, GL journal debits=credits, and money guardrails."""

from decimal import Decimal
from typing import List, Dict, Any
import duckdb
import uuid

def validate_ro_line_sums(conn: duckdb.DuckDBPyConnection, migration_id: str, *,
                          order_id: str | None = None, update_totals: bool = True) -> List[Dict[str, Any]]:
    """RULE_RO_003 & RULE_RO_008: Verify ro_lines line_total and repair_orders total ($0.00 tolerance)."""
    findings = []
    
    # RULE_RO_008: Verify line_total == labor_amount + parts_amount
    order_filter = "WHERE ro_id = ?" if order_id is not None else ""
    params = [order_id] if order_id is not None else []
    line_rows = conn.execute(f"""
        SELECT ro_line_id, ro_id, labor_amount, parts_amount, line_total
        FROM ro_lines
        {order_filter}
    """, params).fetchall()
    
    for l_id, r_id, lbr, prt, tot in line_rows:
        if None in (lbr, prt, tot):
            continue
        lbr_dec = lbr
        prt_dec = prt
        tot_dec = tot
        expected_line = lbr_dec + prt_dec
        line_diff = tot_dec - expected_line
        if abs(line_diff) != Decimal("0.00"):
            findings.append({
                "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                "migration_id": migration_id,
                "rule_id": "RULE_RO_008",
                "severity": "CRITICAL",
                "tier": 3,
                "touches_money": True,
                "entity_table": "ro_lines",
                "record_ref": l_id,
                "legacy_value": f"{tot_dec:.2f}",
                "expected_value": f"{expected_line:.2f}",
                "delta_amount": line_diff,
                "message": f"RO line {l_id} total ${tot_dec:.2f} != labor (${lbr_dec:.2f}) + parts (${prt_dec:.2f}), delta: ${line_diff:.2f}"
            })

    # RULE_RO_003: Verify SUM(ro_lines.line_total) == repair_orders.ro_total
    order_filter = "WHERE ro.ro_id = ?" if order_id is not None else ""
    ro_sum_rows = conn.execute(f"""
        SELECT 
            ro.ro_id,
            ro.ro_total,
            COALESCE(SUM(lines.line_total), 0.00) as calculated_sum,
            COUNT(lines.line_total) as parsed_count,
            COUNT(lines.ro_line_id) as line_count,
            ro.status
        FROM repair_orders ro
        LEFT JOIN ro_lines lines ON ro.ro_id = lines.ro_id
        {order_filter}
        GROUP BY ro.ro_id, ro.ro_total, ro.status
    """, params).fetchall()
    
    for r_id, ro_tot, calc_sum, parsed_count, l_cnt, st in ro_sum_rows:
        if ro_tot is None or parsed_count != l_cnt:
            continue
        tot_dec = ro_tot
        sum_dec = calc_sum
        diff = tot_dec - sum_dec
        
        # Check for 0-line non-VOID ROs
        if l_cnt == 0 and st != "VOID":
            findings.append({
                "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                "migration_id": migration_id,
                "rule_id": "RULE_RO_003",
                "severity": "CRITICAL",
                "tier": 3,
                "touches_money": True,
                "entity_table": "repair_orders",
                "record_ref": r_id,
                "legacy_value": f"{tot_dec:.2f}",
                "expected_value": "0.00",
                "delta_amount": tot_dec,
                "message": f"Active repair order {r_id} has 0 line items but billed total of ${tot_dec:.2f}."
            })
            continue

        if abs(diff) != Decimal("0.00"):
            findings.append({
                "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                "migration_id": migration_id,
                "rule_id": "RULE_RO_003",
                "severity": "CRITICAL",
                "tier": 3,
                "touches_money": True,
                "entity_table": "repair_orders",
                "record_ref": r_id,
                "legacy_value": f"{tot_dec:.2f}",
                "expected_value": f"{sum_dec:.2f}",
                "delta_amount": diff,
                "message": f"RO {r_id} header total (${tot_dec:.2f}) does not match line item sum (${sum_dec:.2f}), discrepancy: ${diff:.2f}"
            })
        if update_totals:
            conn.execute(
                "UPDATE repair_orders SET calculated_line_sum = ? WHERE ro_id = ?",
                [sum_dec, r_id]
            )
            
    return findings

def validate_gl_journals(conn: duckdb.DuckDBPyConnection, migration_id: str, *,
                         journal_id: str | None = None, update_totals: bool = True) -> List[Dict[str, Any]]:
    """RULE_GL_004: Verify SUM(debit_amount) == SUM(credit_amount) per journal_entry_id ($0.00 tolerance)."""
    findings = []
    
    journal_filter = "WHERE journal_entry_id = ?" if journal_id is not None else ""
    params = [journal_id] if journal_id is not None else []
    gl_rows = conn.execute(f"""
        SELECT 
            journal_entry_id,
            SUM(debit_amount) as sum_debits,
            SUM(credit_amount) as sum_credits,
            COUNT(*) FILTER (WHERE debit_amount IS NULL OR credit_amount IS NULL) as invalid_count
        FROM gl_journal_lines
        {journal_filter}
        GROUP BY journal_entry_id
    """, params).fetchall()
    
    for j_id, dr, cr, invalid_count in gl_rows:
        if invalid_count:
            continue
        dr_dec = dr
        cr_dec = cr
        diff = dr_dec - cr_dec
        
        is_balanced = (abs(diff) == Decimal("0.00"))
        if update_totals:
            conn.execute("""
                UPDATE gl_journals
                SET total_debits = ?, total_credits = ?, is_balanced = ?
                WHERE journal_entry_id = ?
            """, [dr_dec, cr_dec, is_balanced, j_id])
        
        if not is_balanced:
            findings.append({
                "finding_id": f"find_{uuid.uuid4().hex[:10]}",
                "migration_id": migration_id,
                "rule_id": "RULE_GL_004",
                "severity": "CRITICAL",
                "tier": 3,
                "touches_money": True,
                "entity_table": "gl_journals",
                "record_ref": j_id,
                "legacy_value": f"DR: ${dr_dec:.2f}, CR: ${cr_dec:.2f}",
                "expected_value": f"DR == CR (${dr_dec:.2f})",
                "delta_amount": diff,
                "message": f"GL Journal {j_id} is out of balance: Debits (${dr_dec:.2f}) != Credits (${cr_dec:.2f}), delta: ${diff:.2f}"
            })
            
    return findings
