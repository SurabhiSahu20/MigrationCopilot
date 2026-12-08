"""Synthetic-only demo lookup table for cached mapping mode."""

FALLBACK_SCHEMA_MAP = {
    "raw_customers_sales": {
        "target_table": "customers_unified",
        "mappings": {
            "SLS_CUST_ID": ("unified_customer_id", 0.95, "Primary customer identifier mapped to canonical ID", "none"),
            "CST_FNAME": ("first_name", 0.95, "Customer first name standard field", "none"),
            "CST_LNAME": ("last_name", 0.95, "Customer last name standard field", "none"),
            "EMAIL_ADDR": ("email", 0.95, "Customer email address standard field", "none"),
            "PH_NUM": ("phone", 0.95, "Customer telephone number", "none"),
            "STR_ADDR": ("address", 0.95, "Physical street address", "none"),
            "DEP_BAL_AMT": ("customer_deposit", 0.90, "Customer deposit balance monetary figure", "parse_decimal"),
        },
        "quarantine": {
            "LEGACY_FLAG_X": "Vendor-specific legacy internal flag with no matching STAR schema entity"
        },
    },
    "raw_customers_service": {
        "target_table": "customers_unified",
        "mappings": {
            "SVC_CUST_NO": ("unified_customer_id", 0.95, "Service department customer account number", "none"),
            "FULL_NM": ("first_name", 0.88, "Combined full name requires name split into first and last name", "split_full_name"),
            "CONTACT_MAIL": ("email", 0.95, "Contact email address", "none"),
            "MOBILE_NO": ("phone", 0.95, "Customer mobile telephone number", "none"),
            "MAILING_ADDR": ("address", 0.95, "Customer mailing address", "none"),
            "AR_BAL_DUE": ("balance_due", 0.92, "Accounts receivable balance owed monetary amount", "parse_decimal"),
        },
        "quarantine": {},
    },
    "raw_customers_accounting": {
        "target_table": "customers_unified",
        "mappings": {
            "ACCT_CUST_ID": ("unified_customer_id", 0.95, "Accounting customer identifier", "none"),
            "FIRST_NAME": ("first_name", 0.95, "Customer legal first name", "none"),
            "LAST_NAME": ("last_name", 0.95, "Customer legal last name", "none"),
            "EMAIL": ("email", 0.95, "Customer email address", "none"),
            "PHONE_NUM": ("phone", 0.95, "Customer telephone number", "none"),
            "BILLING_STREET": ("address", 0.95, "Billing street address", "none"),
            "DEP_AMT": ("customer_deposit", 0.90, "Customer deposit on deposit ledger", "parse_decimal"),
            "AR_BAL": ("balance_due", 0.92, "Accounts receivable balance", "parse_decimal"),
        },
        "quarantine": {},
    },
    "raw_vehicles": {
        "target_table": "vehicles",
        "mappings": {
            "VH_ID_17": ("vin", 0.98, "Standard 17-character vehicle identification number", "trim_upper"),
            "MOD_YR": ("model_year", 0.95, "Vehicle model manufacture year", "none"),
            "VEH_MK": ("make", 0.95, "Vehicle manufacturer brand make", "none"),
            "VEH_MDL": ("model", 0.95, "Vehicle line model name", "none"),
            "TRIM_CD": ("trim", 0.90, "Vehicle trim level designation code", "none"),
            "ODO_LAST": ("current_odometer", 0.92, "Most recent recorded vehicle odometer mileage", "none"),
            "OWNER_REF_ID": ("unified_customer_id", 0.88, "Reference link to owning customer ID", "none"),
        },
        "quarantine": {},
    },
    "raw_repair_orders": {
        "target_table": "repair_orders",
        "mappings": {
            "RO_NUM": ("ro_id", 0.98, "Primary repair order document number", "none"),
            "CUST_REF": ("legacy_customer_id", 0.92, "Customer foreign key reference", "none"),
            "VIN_REF": ("vin", 0.95, "Vehicle VIN foreign key reference", "trim_upper"),
            "RO_STAT": ("status", 0.95, "Repair order workflow status code", "trim_upper"),
            "OPEN_DT": ("ro_open_date", 0.92, "Date repair order was opened", "parse_date_iso"),
            "CLOSE_DT": ("ro_close_date", 0.90, "Date repair order was closed or invoiced", "parse_date_iso"),
            "ODO_IN": ("odometer_reading", 0.90, "Intake odometer reading at bay entry", "none"),
            "RO_AMT_TOT": ("ro_total", 0.95, "Header total billed amount for repair order", "parse_decimal"),
            "BAL_OWED": ("balance_due", 0.90, "Unpaid balance remaining on repair order", "parse_decimal"),
        },
        "quarantine": {
            "OLD_BAY_NOTE_99": "Legacy unstructured technician bay notes without corresponding STAR field"
        },
    },
    "raw_ro_lines": {
        "target_table": "ro_lines",
        "mappings": {
            "LINE_UID": ("ro_line_id", 0.98, "Unique line item identifier", "none"),
            "RO_NUM_FK": ("ro_id", 0.95, "Foreign key linking line to parent repair order", "none"),
            "SEQ_NO": ("line_number", 0.90, "Sequential order line index", "none"),
            "OP_CD": ("op_code", 0.92, "Service labor or operation labor code", "none"),
            "JOB_DESC": ("description", 0.95, "Description of service labor or parts task", "none"),
            "LBR_AMT": ("labor_amount", 0.95, "Labor billed monetary charge", "parse_decimal"),
            "PRT_AMT": ("parts_amount", 0.95, "Parts billed monetary charge", "parse_decimal"),
            "LN_TOT_AMT": ("line_total", 0.95, "Total monetary charge for line item", "parse_decimal"),
        },
        "quarantine": {},
    },
    "raw_gl_journals": {
        "target_table": "gl_journal_lines",
        "mappings": {
            "JRNL_ID": ("journal_entry_id", 0.95, "General ledger journal entry identifier", "none"),
            "LN_ID": ("gl_line_id", 0.98, "General ledger line transaction identifier", "none"),
            "POST_DT": ("entry_date", 0.92, "Posting date of the journal entry", "parse_date_iso"),
            "ACCT_NO": ("account_code", 0.95, "Chart of accounts code", "none"),
            "ACCT_DESC": ("account_name", 0.92, "Chart of accounts title name", "none"),
            "DR_AMT": ("debit_amount", 0.95, "Debit monetary distribution amount", "parse_decimal"),
            "CR_AMT": ("credit_amount", 0.95, "Credit monetary distribution amount", "parse_decimal"),
            "MEMO_TXT": ("memo", 0.90, "Transaction line explanation memo", "none"),
        },
        "quarantine": {},
    },
    "raw_inventory": {
        "target_table": "inventory_units",
        "mappings": {
            "STK_NO": ("stock_number", 0.98, "Unique dealership inventory stock number", "trim_upper"),
            "VIN_17": ("vin", 0.98, "17-character ISO 3779 VIN", "trim_upper"),
            "N_U": ("new_used", 0.95, "Inventory unit class (NEW, USED, CPO, DEMO)", "trim_upper"),
            "STAT_CD": ("status", 0.95, "Legacy inventory status code", "trim_upper"),
            "ACQ_DT": ("acquired_date", 0.94, "Date vehicle entered dealership inventory", "parse_date_iso"),
            "SOLD_DT": ("sold_date", 0.92, "Date unit was sold or wholesaled", "parse_date_iso"),
            "ODOM": ("mileage", 0.92, "Odometer mileage reading on lot", "none"),
            "COST_AMT": ("vehicle_cost", 0.96, "Capitalized dealership acquisition cost", "parse_decimal"),
            "LIST_PR": ("asking_price", 0.94, "Retail advertised asking price", "parse_decimal"),
            "FP_LNDR": ("floor_plan_lender", 0.93, "Floor-plan financing lender name", "none"),
            "FP_BAL": ("floor_plan_balance", 0.96, "Outstanding floor-plan payable balance", "parse_decimal"),
        },
        "quarantine": {},
    },
}
