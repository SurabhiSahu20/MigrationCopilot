"""Canonical STAR (Standards for Technology in Automotive Retail) target schema definitions."""

from typing import Dict, List, Any

STAR_TABLE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "customers_unified": {
        "description": "Canonical deduplicated customer record across Sales, Service, and Accounting.",
        "fields": [
            {"name": "unified_customer_id", "type": "VARCHAR", "description": "Canonical customer ID, format CUST-U-XXXXX", "required": True, "is_pii": False},
            {"name": "first_name", "type": "VARCHAR", "description": "Customer legal first name", "required": True, "is_pii": True},
            {"name": "last_name", "type": "VARCHAR", "description": "Customer legal last name", "required": True, "is_pii": True},
            {"name": "email", "type": "VARCHAR", "description": "Customer primary email address", "required": False, "is_pii": True},
            {"name": "phone", "type": "VARCHAR", "description": "Customer primary 10-digit phone number", "required": False, "is_pii": True},
            {"name": "address", "type": "VARCHAR", "description": "Customer billing or physical street address", "required": False, "is_pii": True},
            {"name": "customer_deposit", "type": "DECIMAL(12, 2)", "description": "Total customer deposit balance on file", "required": False, "is_money": True},
            {"name": "balance_due", "type": "DECIMAL(12, 2)", "description": "Outstanding customer AR balance due", "required": False, "is_money": True},
            {"name": "source_departments", "type": "VARCHAR", "description": "Comma-separated originating departments (e.g. SALES,SERVICE)", "required": False, "is_pii": False},
            {"name": "tier", "type": "INT", "description": "Routing tier (1, 2, or 3)", "required": False, "is_pii": False},
        ],
    },
    "vehicles": {
        "description": "Standard STAR vehicle inventory and service record.",
        "fields": [
            {"name": "vin", "type": "VARCHAR", "description": "17-character ISO 3779 standardized VIN", "required": True, "is_pii": False},
            {"name": "model_year", "type": "INT", "description": "4-digit vehicle model year", "required": True, "is_pii": False},
            {"name": "make", "type": "VARCHAR", "description": "Vehicle manufacturer make", "required": True, "is_pii": False},
            {"name": "model", "type": "VARCHAR", "description": "Vehicle model name", "required": True, "is_pii": False},
            {"name": "trim", "type": "VARCHAR", "description": "Vehicle trim level code or name", "required": False, "is_pii": False},
            {"name": "current_odometer", "type": "INT", "description": "Latest recorded odometer mileage reading", "required": False, "is_pii": False},
            {"name": "unified_customer_id", "type": "VARCHAR", "description": "FK to customers_unified", "required": False, "is_pii": False},
            {"name": "vin_valid", "type": "BOOLEAN", "description": "Result of ISO 3779 modulo-11 check digit verification", "required": False, "is_pii": False},
            {"name": "tier", "type": "INT", "description": "Routing tier", "required": False, "is_pii": False},
        ],
    },
    "repair_orders": {
        "description": "Service repair order header.",
        "fields": [
            {"name": "ro_id", "type": "VARCHAR", "description": "Unique Repair Order identifier", "required": True, "is_pii": False},
            {"name": "legacy_customer_id", "type": "VARCHAR", "description": "Pre-dedup legacy customer ID reference", "required": False, "is_pii": False},
            {"name": "unified_customer_id", "type": "VARCHAR", "description": "FK to customers_unified", "required": False, "is_pii": False},
            {"name": "vin", "type": "VARCHAR", "description": "FK to vehicles", "required": True, "is_pii": False},
            {"name": "status", "type": "VARCHAR", "description": "RO Status: OPEN, CLOSED, or VOID", "required": True, "is_pii": False},
            {"name": "ro_open_date", "type": "DATE", "description": "ISO 8601 opening date", "required": True, "is_pii": False},
            {"name": "raw_ro_open_date_str", "type": "VARCHAR", "description": "Original raw string if date parsing required normalization", "required": False, "is_pii": False},
            {"name": "ro_close_date", "type": "DATE", "description": "ISO 8601 closing date", "required": False, "is_pii": False},
            {"name": "raw_ro_close_date_str", "type": "VARCHAR", "description": "Original raw string if close date parsing required normalization", "required": False, "is_pii": False},
            {"name": "odometer_reading", "type": "INT", "description": "Vehicle mileage at RO intake", "required": False, "is_pii": False},
            {"name": "ro_total", "type": "DECIMAL(12, 2)", "description": "Total customer billed amount on RO header", "required": True, "is_money": True},
            {"name": "calculated_line_sum", "type": "DECIMAL(12, 2)", "description": "Sum of all line items for this RO", "required": False, "is_money": True},
            {"name": "balance_due", "type": "DECIMAL(12, 2)", "description": "Unpaid balance remaining on this RO", "required": False, "is_money": True},
            {"name": "tier", "type": "INT", "description": "Routing tier", "required": False, "is_pii": False},
        ],
    },
    "ro_lines": {
        "description": "Repair order individual labor and parts line items.",
        "fields": [
            {"name": "ro_line_id", "type": "VARCHAR", "description": "Unique line item identifier", "required": True, "is_pii": False},
            {"name": "ro_id", "type": "VARCHAR", "description": "FK to repair_orders.ro_id", "required": True, "is_pii": False},
            {"name": "line_number", "type": "INT", "description": "Sequential line position number", "required": True, "is_pii": False},
            {"name": "op_code", "type": "VARCHAR", "description": "Standard service operation labor code", "required": False, "is_pii": False},
            {"name": "description", "type": "VARCHAR", "description": "Operation job or technician notes", "required": False, "is_pii": False},
            {"name": "labor_amount", "type": "DECIMAL(12, 2)", "description": "Labor monetary cost", "required": True, "is_money": True},
            {"name": "parts_amount", "type": "DECIMAL(12, 2)", "description": "Parts monetary cost", "required": True, "is_money": True},
            {"name": "line_total", "type": "DECIMAL(12, 2)", "description": "Total line amount (labor + parts)", "required": True, "is_money": True},
        ],
    },
    "gl_journals": {
        "description": "General Ledger journal entry headers.",
        "fields": [
            {"name": "journal_entry_id", "type": "VARCHAR", "description": "Unique accounting journal voucher/entry ID", "required": True, "is_pii": False},
            {"name": "entry_date", "type": "DATE", "description": "ISO 8601 posting date", "required": True, "is_pii": False},
            {"name": "raw_entry_date_str", "type": "VARCHAR", "description": "Original raw date string if normalization needed", "required": False, "is_pii": False},
            {"name": "description", "type": "VARCHAR", "description": "Journal entry memo or header note", "required": False, "is_pii": False},
            {"name": "total_debits", "type": "DECIMAL(12, 2)", "description": "Aggregated sum of all debit lines", "required": True, "is_money": True},
            {"name": "total_credits", "type": "DECIMAL(12, 2)", "description": "Aggregated sum of all credit lines", "required": True, "is_money": True},
            {"name": "is_balanced", "type": "BOOLEAN", "description": "True if total_debits == total_credits exactly", "required": True, "is_pii": False},
            {"name": "tier", "type": "INT", "description": "Routing tier", "required": False, "is_pii": False},
        ],
    },
    "gl_journal_lines": {
        "description": "General Ledger individual debit and credit line distributions.",
        "fields": [
            {"name": "gl_line_id", "type": "VARCHAR", "description": "Unique line item identifier", "required": True, "is_pii": False},
            {"name": "journal_entry_id", "type": "VARCHAR", "description": "FK to gl_journals.journal_entry_id", "required": True, "is_pii": False},
            {"name": "account_code", "type": "VARCHAR", "description": "Chart of accounts code", "required": True, "is_pii": False},
            {"name": "account_name", "type": "VARCHAR", "description": "Account title or category name", "required": False, "is_pii": False},
            {"name": "memo", "type": "VARCHAR", "description": "Line-level memo or transaction detail", "required": False, "is_pii": False},
            {"name": "debit_amount", "type": "DECIMAL(12, 2)", "description": "Debit dollar amount", "required": True, "is_money": True},
            {"name": "credit_amount", "type": "DECIMAL(12, 2)", "description": "Credit dollar amount", "required": True, "is_money": True},
        ],
    },
}

def get_star_schema(entity_name: str) -> Dict[str, Any]:
    """Retrieve STAR target schema for a given entity."""
    return STAR_TABLE_DEFINITIONS.get(entity_name, {"entity": entity_name, "fields": []})
