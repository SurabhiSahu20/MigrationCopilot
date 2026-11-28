"""Raw-to-canonical materializer transforming DuckDB raw_* tables into STAR-aligned canonical tables."""

from decimal import Decimal
import duckdb
from typing import Dict, Any, Optional

def materialize_raw_to_canonical(conn: duckdb.DuckDBPyConnection, migration_id: str):
    """Execute raw-to-canonical materialization for all staged tables in the workspace."""
    
    # 1. Materialize vehicles from raw_vehicles
    conn.execute("DELETE FROM vehicles")
    conn.execute("""
        INSERT INTO vehicles (vin, model_year, make, model, trim, current_odometer, unified_customer_id, vin_valid, tier)
        SELECT 
            UPPER(TRIM(VH_ID_17)) as vin,
            TRY_CAST(MOD_YR AS INT) as model_year,
            TRIM(VEH_MK) as make,
            TRIM(VEH_MDL) as model,
            TRIM(TRIM_CD) as trim,
            TRY_CAST(ODO_LAST AS INT) as current_odometer,
            TRIM(OWNER_REF_ID) as unified_customer_id,
            TRUE as vin_valid,
            1 as tier
        FROM raw_vehicles
        WHERE VH_ID_17 IS NOT NULL AND TRIM(VH_ID_17) != ''
    """)

    # 2. Materialize repair_orders from raw_repair_orders
    conn.execute("DELETE FROM repair_orders")
    conn.execute("""
        INSERT INTO repair_orders (
            ro_id, legacy_customer_id, unified_customer_id, vin, status,
            ro_open_date, raw_ro_open_date_str, ro_close_date, raw_ro_close_date_str,
            odometer_reading, ro_total, calculated_line_sum, balance_due, tier
        )
        SELECT 
            TRIM(RO_NUM) as ro_id,
            TRIM(CUST_REF) as legacy_customer_id,
            NULL as unified_customer_id, -- mapped in step 5 dedup
            UPPER(TRIM(VIN_REF)) as vin,
            UPPER(TRIM(RO_STAT)) as status,
            TRY_CAST(OPEN_DT AS DATE) as ro_open_date,
            OPEN_DT as raw_ro_open_date_str,
            TRY_CAST(CLOSE_DT AS DATE) as ro_close_date,
            CLOSE_DT as raw_ro_close_date_str,
            TRY_CAST(ODO_IN AS INT) as odometer_reading,
            COALESCE(TRY_CAST(RO_AMT_TOT AS DECIMAL(12, 2)), 0.00) as ro_total,
            0.00 as calculated_line_sum,
            COALESCE(TRY_CAST(BAL_OWED AS DECIMAL(12, 2)), 0.00) as balance_due,
            1 as tier
        FROM raw_repair_orders
        WHERE RO_NUM IS NOT NULL AND TRIM(RO_NUM) != ''
    """)

    # 3. Materialize ro_lines from raw_ro_lines
    conn.execute("DELETE FROM ro_lines")
    conn.execute("""
        INSERT INTO ro_lines (
            ro_line_id, ro_id, line_number, op_code, description,
            labor_amount, parts_amount, line_total
        )
        SELECT 
            TRIM(LINE_UID) as ro_line_id,
            TRIM(RO_NUM_FK) as ro_id,
            COALESCE(TRY_CAST(SEQ_NO AS INT), 1) as line_number,
            TRIM(OP_CD) as op_code,
            TRIM(JOB_DESC) as description,
            COALESCE(TRY_CAST(LBR_AMT AS DECIMAL(12, 2)), 0.00) as labor_amount,
            COALESCE(TRY_CAST(PRT_AMT AS DECIMAL(12, 2)), 0.00) as parts_amount,
            COALESCE(TRY_CAST(LN_TOT_AMT AS DECIMAL(12, 2)), 0.00) as line_total
        FROM raw_ro_lines
        WHERE LINE_UID IS NOT NULL AND TRIM(LINE_UID) != ''
    """)

    # 4. Materialize gl_journal_lines from raw_gl_journals
    conn.execute("DELETE FROM gl_journal_lines")
    conn.execute("""
        INSERT INTO gl_journal_lines (
            gl_line_id, journal_entry_id, account_code, account_name,
            memo, debit_amount, credit_amount
        )
        SELECT 
            TRIM(LN_ID) as gl_line_id,
            TRIM(JRNL_ID) as journal_entry_id,
            TRIM(ACCT_NO) as account_code,
            TRIM(ACCT_DESC) as account_name,
            TRIM(MEMO_TXT) as memo,
            COALESCE(TRY_CAST(DR_AMT AS DECIMAL(12, 2)), 0.00) as debit_amount,
            COALESCE(TRY_CAST(CR_AMT AS DECIMAL(12, 2)), 0.00) as credit_amount
        FROM raw_gl_journals
        WHERE LN_ID IS NOT NULL AND TRIM(LN_ID) != ''
    """)

    # 5. Group and materialize gl_journals headers
    conn.execute("DELETE FROM gl_journals")
    conn.execute("""
        INSERT INTO gl_journals (
            journal_entry_id, entry_date, raw_entry_date_str, description,
            total_debits, total_credits, is_balanced, tier
        )
        SELECT 
            TRIM(JRNL_ID) as journal_entry_id,
            TRY_CAST(MIN(POST_DT) AS DATE) as entry_date,
            MIN(POST_DT) as raw_entry_date_str,
            MIN(MEMO_TXT) as description,
            COALESCE(SUM(TRY_CAST(DR_AMT AS DECIMAL(12, 2))), 0.00) as total_debits,
            COALESCE(SUM(TRY_CAST(CR_AMT AS DECIMAL(12, 2))), 0.00) as total_credits,
            (COALESCE(SUM(TRY_CAST(DR_AMT AS DECIMAL(12, 2))), 0.00) = COALESCE(SUM(TRY_CAST(CR_AMT AS DECIMAL(12, 2))), 0.00)) as is_balanced,
            CASE 
                WHEN COALESCE(SUM(TRY_CAST(DR_AMT AS DECIMAL(12, 2))), 0.00) = COALESCE(SUM(TRY_CAST(CR_AMT AS DECIMAL(12, 2))), 0.00) THEN 1 
                ELSE 3 
            END as tier
        FROM raw_gl_journals
        WHERE JRNL_ID IS NOT NULL AND TRIM(JRNL_ID) != ''
        GROUP BY JRNL_ID
    """)
