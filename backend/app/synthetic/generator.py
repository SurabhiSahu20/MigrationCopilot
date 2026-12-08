"""Deterministic synthetic legacy DMS export generator with injected flaws and ground truth manifest."""

import json
import os
import random
from decimal import Decimal
from datetime import datetime, timedelta
from typing import Dict, List, Any

# ISO 3779 Transliteration table & weights
VIN_TRANSLITERATION = {
    'A': 1, 'B': 2, 'C': 3, 'D': 4, 'E': 5, 'F': 6, 'G': 7, 'H': 8,
    'J': 1, 'K': 2, 'L': 3, 'M': 4, 'N': 5, 'P': 7, 'R': 9,
    'S': 2, 'T': 3, 'U': 4, 'V': 5, 'W': 6, 'X': 7, 'Y': 8, 'Z': 9
}
VIN_WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]

def calculate_vin_check_digit(vin_17: str) -> str:
    """Calculate the expected ISO 3779 check digit for a 17-char VIN."""
    total = 0
    for i, char in enumerate(vin_17):
        if char.isdigit():
            val = int(char)
        elif char in VIN_TRANSLITERATION:
            val = VIN_TRANSLITERATION[char]
        else:
            return '?'
        total += val * VIN_WEIGHTS[i]
    rem = total % 11
    return 'X' if rem == 10 else str(rem)

def generate_valid_vin(rng: random.Random, force_x: bool = False) -> str:
    """Generate a valid 17-character ISO 3779 VIN, optionally forcing check digit 'X'."""
    allowed_chars = "1234567890ABCDEFGHJKLMNPRSTUVWXYZ"
    while True:
        prefix = "".join(rng.choice(allowed_chars) for _ in range(8))
        suffix = "".join(rng.choice(allowed_chars) for _ in range(8))
        vin_candidate = prefix + "0" + suffix
        check_digit = calculate_vin_check_digit(vin_candidate)
        if force_x and check_digit != 'X':
            continue
        return prefix + check_digit + suffix

def generate_synthetic_bundle(output_dir: str = "./synthetic_exports", seed: int = 42) -> Dict[str, Any]:
    """Generate the full 6-table legacy dataset with injected flaws and ground truth manifest."""
    rng = random.Random(seed)
    os.makedirs(output_dir, exist_ok=True)

    manifest: Dict[str, Any] = {
        "seed": seed,
        "total_records": 680,
        "tables": {},
        "ground_truth_mappings": {
            "legacy_customers_sales": {
                "SLS_CUST_ID": "unified_customer_id",
                "CST_FNAME": "first_name",
                "CST_LNAME": "last_name",
                "EMAIL_ADDR": "email",
                "PH_NUM": "phone",
                "STR_ADDR": "address",
                "DEP_BAL_AMT": "customer_deposit",
                "LEGACY_FLAG_X": "quarantined"
            },
            "legacy_customers_service": {
                "SVC_CUST_NO": "unified_customer_id",
                "FULL_NM": "first_name", # split_full_name
                "CONTACT_MAIL": "email",
                "MOBILE_NO": "phone",
                "MAILING_ADDR": "address",
                "AR_BAL_DUE": "balance_due"
            },
            "legacy_customers_accounting": {
                "ACCT_CUST_ID": "unified_customer_id",
                "FIRST_NAME": "first_name",
                "LAST_NAME": "last_name",
                "EMAIL": "email",
                "PHONE_NUM": "phone",
                "BILLING_STREET": "address",
                "DEP_AMT": "customer_deposit",
                "AR_BAL": "balance_due"
            },
            "legacy_vehicles": {
                "VH_ID_17": "vin",
                "MOD_YR": "model_year",
                "VEH_MK": "make",
                "VEH_MDL": "model",
                "TRIM_CD": "trim",
                "ODO_LAST": "current_odometer",
                "OWNER_REF_ID": "unified_customer_id"
            },
            "legacy_inventory": {
                "STK_NO": "stock_number",
                "VIN_17": "vin",
                "N_U": "new_used",
                "STAT_CD": "status",
                "ACQ_DT": "acquired_date",
                "SOLD_DT": "sold_date",
                "ODOM": "mileage",
                "COST_AMT": "vehicle_cost",
                "LIST_PR": "asking_price",
                "FP_LNDR": "floor_plan_lender",
                "FP_BAL": "floor_plan_balance"
            },
            "legacy_repair_orders": {
                "RO_NUM": "ro_id",
                "CUST_REF": "legacy_customer_id",
                "VIN_REF": "vin",
                "RO_STAT": "status",
                "OPEN_DT": "ro_open_date",
                "CLOSE_DT": "ro_close_date",
                "ODO_IN": "odometer_reading",
                "RO_AMT_TOT": "ro_total",
                "BAL_OWED": "balance_due",
                "OLD_BAY_NOTE_99": "quarantined"
            },
            "legacy_ro_lines": {
                "LINE_UID": "ro_line_id",
                "RO_NUM_FK": "ro_id",
                "SEQ_NO": "line_number",
                "OP_CD": "op_code",
                "JOB_DESC": "description",
                "LBR_AMT": "labor_amount",
                "PRT_AMT": "parts_amount",
                "LN_TOT_AMT": "line_total"
            },
            "legacy_gl_journals": {
                "JRNL_ID": "journal_entry_id",
                "LN_ID": "gl_line_id",
                "POST_DT": "entry_date",
                "ACCT_NO": "account_code",
                "ACCT_DESC": "account_name",
                "DR_AMT": "debit_amount",
                "CR_AMT": "credit_amount",
                "MEMO_TXT": "memo"
            }
        },
        "injected_flaws": {
            "duplicate_customer_pairs": [],
            "hard_negative_customer_pairs": [],
            "invalid_vins": [],
            "hard_negative_vins_x": [],
            "odometer_rollbacks": [],
            "broken_ro_totals": [],
            "unbalanced_gl_journals": [],
            "orphaned_open_ros": [],
            "non_iso_dates": [],
            "inventory_duplicate_stocks": [],
            "inventory_invalid_vins": [],
            "inventory_unmapped_statuses": [],
            "inventory_negative_costs": [],
            "inventory_floor_plan_over_cost": [],
            "inventory_missing_sold_dates": [],
            "xd_missing_master_vins": [],
            "xd_inventory_gl_mismatches": [],
            "xd_floor_plan_gl_mismatches": [],
            "xd_customer_owned_available": [],
            "xd_hard_negatives": [],
            "quarantined_columns": ["LEGACY_FLAG_X", "OLD_BAY_NOTE_99"]
        }
    }

    first_names = ["James", "John", "Robert", "Michael", "William", "David", "Richard", "Joseph", "Thomas", "Charles", "Mary", "Patricia", "Jennifer", "Linda", "Elizabeth", "Barbara", "Susan", "Jessica", "Sarah", "Karen"]
    last_names = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis", "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin"]
    streets = ["Main St", "Oak Ave", "Maple Rd", "Pine St", "Cedar Ln", "Elm St", "Washington Blvd", "Park Ave", "Lakeview Dr", "Highland Ave"]
    makes_models = [("Toyota", "Camry"), ("Toyota", "RAV4"), ("Honda", "Accord"), ("Honda", "CR-V"), ("Ford", "F-150"), ("Ford", "Explorer"), ("Chevrolet", "Silverado"), ("BMW", "330i"), ("Tesla", "Model 3"), ("Subaru", "Outback")]

    # 1. GENERATE CUSTOMERS: 150 rows across Sales (60), Service (60), Accounting (30)
    # 45 true duplicate pairs across departments. 5 pairs have money balances.
    sales_customers: List[Dict[str, Any]] = []
    service_customers: List[Dict[str, Any]] = []
    accounting_customers: List[Dict[str, Any]] = []

    # Ground truth pool of unique individuals (~105)
    base_pool = []
    for i in range(105):
        fname = rng.choice(first_names)
        lname = rng.choice(last_names)
        phone = f"555{rng.randint(1000000, 9999999)}"
        email = f"{fname.lower()}.{lname.lower()}{i}@example.com"
        street = f"{rng.randint(100, 999)} {rng.choice(streets)}, Austin, TX 78701"
        base_pool.append({
            "base_id": f"BASE-{i:04d}",
            "fname": fname,
            "lname": lname,
            "phone": phone,
            "email": email,
            "address": street
        })

    # Department population:
    # 60 Sales customers (IDs: S-0001 to S-0060)
    for i in range(60):
        person = base_pool[i]
        sales_customers.append({
            "_raw_row_num": i + 1,
            "SLS_CUST_ID": f"S-{i+1:04d}",
            "CST_FNAME": person["fname"],
            "CST_LNAME": person["lname"],
            "EMAIL_ADDR": person["email"],
            "PH_NUM": f"({person['phone'][:3]}) {person['phone'][3:6]}-{person['phone'][6:]}",
            "STR_ADDR": person["address"],
            "DEP_BAL_AMT": "500.00" if i < 5 else "0.00",
            "LEGACY_FLAG_X": "A1" if i % 2 == 0 else "B2",
            "_base_id": person["base_id"]
        })

    # 60 Service customers (IDs: V-0001 to V-0060)
    # Pairs 0..29 are duplicate matches with Sales 0..29
    # Pairs 30..44 will match with Accounting
    for i in range(60):
        if i < 30:
            person = base_pool[i]
            # Typo or slight variation in name/address
            fname_mod = person["fname"][:-1] if len(person["fname"]) > 4 and i % 3 == 0 else person["fname"]
            addr_mod = person["address"].replace("St", "Street").replace("Ave", "Avenue")
            manifest["injected_flaws"]["duplicate_customer_pairs"].append({
                "source_1": f"S-{i+1:04d}",
                "source_2": f"V-{i+1:04d}",
                "base_id": person["base_id"],
                "touches_money": i < 5,
                "notes": "Sales vs Service duplicate pair"
            })
            deposit = Decimal("250.00") if i < 5 else Decimal("0.00")
            ar_bal = Decimal("150.00") if i < 5 else Decimal("0.00")
        elif i < 45:
            # Match base pool 60..74 (will also appear in Accounting)
            person = base_pool[60 + (i - 30)]
            fname_mod = person["fname"]
            addr_mod = person["address"]
            deposit = Decimal("0.00")
            ar_bal = Decimal("0.00")
        else:
            # Independent customers 75..89
            person = base_pool[75 + (i - 45)]
            fname_mod = person["fname"]
            addr_mod = person["address"]
            deposit = Decimal("0.00")
            ar_bal = Decimal("0.00")

        service_customers.append({
            "_raw_row_num": i + 1,
            "SVC_CUST_NO": f"V-{i+1:04d}",
            "FULL_NM": f"{fname_mod} {person['lname']}",
            "CONTACT_MAIL": person["email"],
            "MOBILE_NO": person["phone"],
            "MAILING_ADDR": addr_mod,
            "AR_BAL_DUE": f"{ar_bal:.2f}",
            "_base_id": person["base_id"]
        })

    # 30 Accounting customers (IDs: A-0001 to A-0030)
    # 15 pairs duplicate with Service (indices 30..44 above) -> total 30 + 15 = 45 duplicates!
    for i in range(30):
        if i < 15:
            person = base_pool[60 + i]
            manifest["injected_flaws"]["duplicate_customer_pairs"].append({
                "source_1": f"V-{30+i+1:04d}",
                "source_2": f"A-{i+1:04d}",
                "base_id": person["base_id"],
                "touches_money": False,
                "notes": "Service vs Accounting duplicate pair"
            })
        else:
            person = base_pool[90 + (i - 15)]

        accounting_customers.append({
            "_raw_row_num": i + 1,
            "ACCT_CUST_ID": f"A-{i+1:04d}",
            "FIRST_NAME": person["fname"],
            "LAST_NAME": person["lname"],
            "EMAIL": person["email"],
            "PHONE_NUM": f"{person['phone'][:3]}-{person['phone'][3:6]}-{person['phone'][6:]}",
            "BILLING_STREET": person["address"],
            "DEP_AMT": "0.00",
            "AR_BAL": "0.00",
            "_base_id": person["base_id"]
        })

    # Hard negative customer pair: distinct persons sharing same last name & last-4 digits of phone
    manifest["injected_flaws"]["hard_negative_customer_pairs"].append({
        "cust1": sales_customers[50]["SLS_CUST_ID"],
        "cust2": service_customers[50]["SVC_CUST_NO"],
        "reason": "Different first name & address despite same last name or phone suffix"
    })

    # 2. GENERATE VEHICLES: 100 vehicles
    # 8 invalid VINs: 4 check-digit errors, 2 illegal chars (I, O), 2 truncated
    # 5 Hard negative VINs with check digit 'X'
    vehicles: List[Dict[str, Any]] = []
    all_customer_ids = [c["SLS_CUST_ID"] for c in sales_customers] + [c["SVC_CUST_NO"] for c in service_customers]

    # Pre-generate valid VINs
    for i in range(100):
        make, model = rng.choice(makes_models)
        year = rng.randint(2015, 2024)
        owner_ref = rng.choice(all_customer_ids)
        odometer = rng.randint(5000, 120000)

        if i < 4:
            # 4 check digit mismatches
            valid_vin = generate_valid_vin(rng)
            wrong_check = '9' if valid_vin[8] != '9' else '1'
            bad_vin = valid_vin[:8] + wrong_check + valid_vin[9:]
            vin = bad_vin
            manifest["injected_flaws"]["invalid_vins"].append({
                "vin": vin,
                "type": "check_digit_mismatch",
                "row": i + 1
            })
        elif i < 6:
            # 2 illegal letters (I, O)
            valid_vin = generate_valid_vin(rng)
            illegal_char = 'I' if i == 4 else 'O'
            bad_vin = valid_vin[:3] + illegal_char + valid_vin[4:]
            vin = bad_vin
            manifest["injected_flaws"]["invalid_vins"].append({
                "vin": vin,
                "type": "illegal_character",
                "row": i + 1
            })
        elif i < 8:
            # 2 truncated 16-char VINs
            valid_vin = generate_valid_vin(rng)
            bad_vin = valid_vin[:16]
            vin = bad_vin
            manifest["injected_flaws"]["invalid_vins"].append({
                "vin": vin,
                "type": "truncated_length",
                "row": i + 1
            })
        elif i < 13:
            # 5 hard negatives: valid VINs with check digit 'X'
            vin = generate_valid_vin(rng, force_x=True)
            manifest["injected_flaws"]["hard_negative_vins_x"].append({
                "vin": vin,
                "row": i + 1
            })
        else:
            vin = generate_valid_vin(rng)

        vehicles.append({
            "_raw_row_num": i + 1,
            "VH_ID_17": vin,
            "MOD_YR": str(year),
            "VEH_MK": make,
            "VEH_MDL": model,
            "TRIM_CD": "LX" if i % 2 == 0 else "EX",
            "ODO_LAST": str(odometer),
            "OWNER_REF_ID": owner_ref
        })

    # 3. GENERATE REPAIR ORDERS & RO LINES: 120 ROs, 250 RO lines
    repair_orders: List[Dict[str, Any]] = []
    ro_lines: List[Dict[str, Any]] = []
    
    line_uid_counter = 1
    # Distribute 250 lines across 120 ROs (~2 lines per RO, some 1, some 3)
    # 4 Odometer Rollbacks on same VIN
    # 6 Broken RO totals (including 1 hard negative with $0.01 mismatch)
    # 4 Orphaned Open ROs
    # 15 Non-ISO dates

    # Pick 4 VINs that will have multiple ROs for odometer rollback
    rollback_vins = [vehicles[20]["VH_ID_17"], vehicles[21]["VH_ID_17"], vehicles[22]["VH_ID_17"], vehicles[23]["VH_ID_17"]]

    base_date = datetime(2024, 1, 15)

    vin_history: Dict[str, Dict[str, Any]] = {}

    for i in range(120):
        ro_num = f"RO-{8000 + i}"
        status = "OPEN" if i < 35 else ("VOID" if i >= 115 else "CLOSED")
        
        # Vehicle selection
        if i < 4:
            # Earlier RO on rollback VIN
            vin_ref = rollback_vins[i]
            open_dt = base_date + timedelta(days=i*10)
            close_dt = open_dt + timedelta(days=2)
            odo_in = 50000
            vin_history[vin_ref] = {"last_dt": open_dt, "last_odo": odo_in}
        elif i < 8:
            # Later RO on rollback VIN with intentional rollback!
            vin_ref = rollback_vins[i - 4]
            open_dt = base_date + timedelta(days=(i + 10)*10)
            close_dt = open_dt + timedelta(days=2)
            odo_in = 42000 # Rollback from 50000!
            manifest["injected_flaws"]["odometer_rollbacks"].append({
                "ro_num": ro_num,
                "vin": vin_ref,
                "earlier_odo": 50000,
                "rollback_odo": 42000
            })
            vin_history[vin_ref] = {"last_dt": open_dt, "last_odo": odo_in}
        else:
            # Exclude the 4 designated rollback vehicles from random assignment so only the 4 injected rollbacks occur
            non_rollback_vehicles = [v for v in vehicles if v["VH_ID_17"] not in rollback_vins]
            v_chosen = rng.choice(non_rollback_vehicles)
            vin_ref = v_chosen["VH_ID_17"]
            if vin_ref in vin_history:
                # Subsequent visit on same vehicle: monotonic increase
                prev_info = vin_history[vin_ref]
                open_dt = prev_info["last_dt"] + timedelta(days=rng.randint(30, 90))
                close_dt = open_dt + timedelta(days=rng.randint(1, 5))
                odo_in = prev_info["last_odo"] + rng.randint(1500, 8000)
            else:
                open_dt = base_date + timedelta(days=rng.randint(1, 150))
                close_dt = open_dt + timedelta(days=rng.randint(1, 5))
                odo_in = max(1000, int(v_chosen["ODO_LAST"]) - rng.randint(2000, 10000))
            vin_history[vin_ref] = {"last_dt": open_dt, "last_odo": odo_in}

        # Customer selection
        if 8 <= i < 12:
            # 4 Orphaned Open ROs (referencing nonexistent customer or nonexistent VIN)
            cust_ref = "S-9999" if i % 2 == 0 else "V-8888"
            if i % 2 == 1:
                vin_ref = "1HGCR2F8XEA999999"
            status = "OPEN"
            manifest["injected_flaws"]["orphaned_open_ros"].append({
                "ro_num": ro_num,
                "cust_ref": cust_ref,
                "vin_ref": vin_ref,
                "status": status
            })
        else:
            cust_ref = rng.choice(all_customer_ids)

        # Date formatting (15 non-ISO dates)
        open_dt_str = open_dt.strftime("%Y-%m-%d")
        close_dt_str = close_dt.strftime("%Y-%m-%d") if status != "OPEN" else ""
        if 12 <= i < 27:
            # 15 non-ISO dates (MM/DD/YYYY or DD-Mon-YY)
            if i % 2 == 0:
                open_dt_str = open_dt.strftime("%m/%d/%Y")
            else:
                open_dt_str = open_dt.strftime("%d-%b-%y")
            manifest["injected_flaws"]["non_iso_dates"].append({
                "ro_num": ro_num,
                "raw_date": open_dt_str
            })

        # Generate line items for this RO
        num_lines = 1 if i < 30 else (3 if i >= 80 else 2)
        ro_line_sum = Decimal("0.00")
        for line_idx in range(num_lines):
            labor = Decimal(f"{rng.randint(50, 400)}.{rng.choice(['00', '50', '25', '75'])}")
            parts = Decimal(f"{rng.randint(20, 600)}.{rng.choice(['00', '15', '50', '99'])}")
            line_tot = labor + parts
            ro_line_sum += line_tot
            ro_lines.append({
                "_raw_row_num": len(ro_lines) + 1,
                "LINE_UID": f"L-{line_uid_counter:05d}",
                "RO_NUM_FK": ro_num,
                "SEQ_NO": str(line_idx + 1),
                "OP_CD": f"SVC-{rng.randint(101, 109)}",
                "JOB_DESC": "Brake pad replacement" if line_idx == 0 else "Synthetic oil change",
                "LBR_AMT": f"{labor:.2f}",
                "PRT_AMT": f"{parts:.2f}",
                "LN_TOT_AMT": f"{line_tot:.2f}"
            })
            line_uid_counter += 1

        # Calculate RO header total and inject broken RO totals
        if 27 <= i < 33:
            # 6 broken RO totals
            if i == 27:
                # Hard negative: $0.01 near miss!
                diff = Decimal("0.01")
            elif i == 28:
                diff = Decimal("180.50")
            elif i == 29:
                diff = Decimal("-45.00")
            elif i == 30:
                diff = Decimal("340.00")
            elif i == 31:
                diff = Decimal("-12.50")
            else:
                diff = Decimal("125.00")
            ro_total_amt = ro_line_sum + diff
            manifest["injected_flaws"]["broken_ro_totals"].append({
                "ro_num": ro_num,
                "line_sum": f"{ro_line_sum:.2f}",
                "header_total": f"{ro_total_amt:.2f}",
                "diff": f"{diff:.2f}"
            })
        else:
            ro_total_amt = ro_line_sum

        repair_orders.append({
            "_raw_row_num": i + 1,
            "RO_NUM": ro_num,
            "CUST_REF": cust_ref,
            "VIN_REF": vin_ref,
            "RO_STAT": status,
            "OPEN_DT": open_dt_str,
            "CLOSE_DT": close_dt_str,
            "ODO_IN": str(odo_in),
            "RO_AMT_TOT": f"{ro_total_amt:.2f}",
            "BAL_OWED": "0.00" if status == "CLOSED" else f"{ro_total_amt:.2f}",
            "OLD_BAY_NOTE_99": "Tech bay inspection notes preserved"
        })

    # Adjust ro_lines to exactly 250 rows if needed
    while len(ro_lines) < 250:
        ro_lines.append({
            "_raw_row_num": len(ro_lines) + 1,
            "LINE_UID": f"L-{line_uid_counter:05d}",
            "RO_NUM_FK": "RO-8050",
            "SEQ_NO": "3",
            "OP_CD": "SVC-105",
            "JOB_DESC": "Tire rotation and balance",
            "LBR_AMT": "45.00",
            "PRT_AMT": "0.00",
            "LN_TOT_AMT": "45.00"
        })
        line_uid_counter += 1

    # 4. GENERATE GL JOURNALS: 20 journal entries, 60 lines total (3 lines each)
    # 3 unbalanced entries: debits exceed credits by $45, $120, $500
    gl_journals: List[Dict[str, Any]] = []
    gl_accounts = [
        ("1010", "Cash on Hand"),
        ("1200", "Accounts Receivable"),
        ("2010", "Accounts Payable"),
        ("4010", "Service Labor Sales"),
        ("4020", "Parts Sales"),
        ("5010", "Cost of Labor"),
        ("5020", "Cost of Parts")
    ]

    for j_idx in range(20):
        jrnl_id = f"JRNL-{1000 + j_idx}"
        post_dt = (base_date + timedelta(days=j_idx * 15)).strftime("%Y-%m-%d")
        
        # 3 lines per journal: 1 debit, 2 credits
        base_amt = Decimal(f"{rng.randint(200, 2000)}.00")
        
        if j_idx == 3:
            # Unbalanced: $45.00
            diff = Decimal("45.00")
            manifest["injected_flaws"]["unbalanced_gl_journals"].append({
                "jrnl_id": jrnl_id,
                "diff": "45.00"
            })
        elif j_idx == 7:
            # Unbalanced: $120.00
            diff = Decimal("120.00")
            manifest["injected_flaws"]["unbalanced_gl_journals"].append({
                "jrnl_id": jrnl_id,
                "diff": "120.00"
            })
        elif j_idx == 12:
            # Unbalanced: $500.00
            diff = Decimal("500.00")
            manifest["injected_flaws"]["unbalanced_gl_journals"].append({
                "jrnl_id": jrnl_id,
                "diff": "500.00"
            })
        elif j_idx == 16:
            # Hard negative near miss: $0.01 imbalance!
            diff = Decimal("0.01")
            manifest["injected_flaws"]["unbalanced_gl_journals"].append({
                "jrnl_id": jrnl_id,
                "diff": "0.01"
            })
        else:
            diff = Decimal("0.00")

        dr_amt = base_amt + diff
        cr_amt_1 = base_amt * Decimal("0.60")
        cr_amt_2 = base_amt * Decimal("0.40")

        # Line 1 (Debit)
        gl_journals.append({
            "_raw_row_num": len(gl_journals) + 1,
            "JRNL_ID": jrnl_id,
            "LN_ID": f"GL-{len(gl_journals)+1:04d}",
            "POST_DT": post_dt,
            "ACCT_NO": gl_accounts[1][0],
            "ACCT_DESC": gl_accounts[1][1],
            "DR_AMT": f"{dr_amt:.2f}",
            "CR_AMT": "0.00",
            "MEMO_TXT": f"Service invoice posting {jrnl_id}"
        })
        # Line 2 (Credit 1)
        gl_journals.append({
            "_raw_row_num": len(gl_journals) + 1,
            "JRNL_ID": jrnl_id,
            "LN_ID": f"GL-{len(gl_journals)+1:04d}",
            "POST_DT": post_dt,
            "ACCT_NO": gl_accounts[3][0],
            "ACCT_DESC": gl_accounts[3][1],
            "DR_AMT": "0.00",
            "CR_AMT": f"{cr_amt_1:.2f}",
            "MEMO_TXT": f"Labor revenue {jrnl_id}"
        })
        # Line 3 (Credit 2)
        gl_journals.append({
            "_raw_row_num": len(gl_journals) + 1,
            "JRNL_ID": jrnl_id,
            "LN_ID": f"GL-{len(gl_journals)+1:04d}",
            "POST_DT": post_dt,
            "ACCT_NO": gl_accounts[4][0],
            "ACCT_DESC": gl_accounts[4][1],
            "DR_AMT": "0.00",
            "CR_AMT": f"{cr_amt_2:.2f}",
            "MEMO_TXT": f"Parts revenue {jrnl_id}"
        })

    inventory = _append_inventory_dataset(
        random.Random(seed + 700),
        vehicles,
        repair_orders,
        ro_lines,
        gl_journals,
        manifest,
        line_uid_counter,
        makes_models,
    )

    # Write files to CSV
    def write_csv(filename: str, rows: List[Dict[str, Any]], fieldnames: List[str]):
        path = os.path.join(output_dir, filename)
        with open(path, "w", encoding="utf-8") as f:
            f.write(",".join(fieldnames) + "\n")
            for r in rows:
                line = [str(r.get(col, "")).replace(",", " ") for col in fieldnames]
                f.write(",".join(line) + "\n")
        manifest["tables"][filename] = {
            "row_count": len(rows),
            "columns": fieldnames,
            "path": filename
        }

    write_csv("legacy_customers_sales.csv", sales_customers, [
        "_raw_row_num", "SLS_CUST_ID", "CST_FNAME", "CST_LNAME", "EMAIL_ADDR", "PH_NUM", "STR_ADDR", "DEP_BAL_AMT", "LEGACY_FLAG_X"
    ])
    write_csv("legacy_customers_service.csv", service_customers, [
        "_raw_row_num", "SVC_CUST_NO", "FULL_NM", "CONTACT_MAIL", "MOBILE_NO", "MAILING_ADDR", "AR_BAL_DUE"
    ])
    write_csv("legacy_customers_accounting.csv", accounting_customers, [
        "_raw_row_num", "ACCT_CUST_ID", "FIRST_NAME", "LAST_NAME", "EMAIL", "PHONE_NUM", "BILLING_STREET", "DEP_AMT", "AR_BAL"
    ])
    write_csv("legacy_vehicles.csv", vehicles, [
        "_raw_row_num", "VH_ID_17", "MOD_YR", "VEH_MK", "VEH_MDL", "TRIM_CD", "ODO_LAST", "OWNER_REF_ID"
    ])
    write_csv("legacy_inventory.csv", inventory, [
        "_raw_row_num", "STK_NO", "VIN_17", "N_U", "STAT_CD", "ACQ_DT", "SOLD_DT", "ODOM", "COST_AMT", "LIST_PR", "FP_LNDR", "FP_BAL"
    ])
    write_csv("legacy_repair_orders.csv", repair_orders, [
        "_raw_row_num", "RO_NUM", "CUST_REF", "VIN_REF", "RO_STAT", "OPEN_DT", "CLOSE_DT", "ODO_IN", "RO_AMT_TOT", "BAL_OWED", "OLD_BAY_NOTE_99"
    ])
    write_csv("legacy_ro_lines.csv", ro_lines, [
        "_raw_row_num", "LINE_UID", "RO_NUM_FK", "SEQ_NO", "OP_CD", "JOB_DESC", "LBR_AMT", "PRT_AMT", "LN_TOT_AMT"
    ])
    write_csv("legacy_gl_journals.csv", gl_journals, [
        "_raw_row_num", "JRNL_ID", "LN_ID", "POST_DT", "ACCT_NO", "ACCT_DESC", "DR_AMT", "CR_AMT", "MEMO_TXT"
    ])

    manifest["total_records"] = sum(t["row_count"] for t in manifest["tables"].values())

    # Save Ground Truth Manifest
    manifest_path = os.path.join(output_dir, "ground_truth_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    return manifest


def _add_inventory_vehicle(
    vehicles: List[Dict[str, Any]],
    inv_rng: random.Random,
    makes_models: List[tuple[str, str]],
    vin: str,
    odometer: int,
    owner_ref: str = "",
) -> None:
    make, model = inv_rng.choice(makes_models)
    vehicles.append({
        "_raw_row_num": len(vehicles) + 1,
        "VH_ID_17": vin,
        "MOD_YR": str(inv_rng.randint(2018, 2025)),
        "VEH_MK": make,
        "VEH_MDL": model,
        "TRIM_CD": inv_rng.choice(["LX", "EX", "XLE", "LIMITED"]),
        "ODO_LAST": str(odometer),
        "OWNER_REF_ID": owner_ref,
    })


def _add_inventory_ro(
    repair_orders: List[Dict[str, Any]],
    ro_lines: List[Dict[str, Any]],
    line_uid_counter: int,
    ro_num: str,
    cust_ref: str,
    vin: str,
    open_dt: str,
    close_dt: str,
    odo_in: int,
    amount: str,
) -> int:
    ro_lines.append({
        "_raw_row_num": len(ro_lines) + 1,
        "LINE_UID": f"L-{line_uid_counter:05d}",
        "RO_NUM_FK": ro_num,
        "SEQ_NO": "1",
        "OP_CD": "SVC-101",
        "JOB_DESC": "Pre-delivery / inspection service",
        "LBR_AMT": amount,
        "PRT_AMT": "0.00",
        "LN_TOT_AMT": amount,
    })
    repair_orders.append({
        "_raw_row_num": len(repair_orders) + 1,
        "RO_NUM": ro_num,
        "CUST_REF": cust_ref,
        "VIN_REF": vin,
        "RO_STAT": "CLOSED",
        "OPEN_DT": open_dt,
        "CLOSE_DT": close_dt,
        "ODO_IN": str(odo_in),
        "RO_AMT_TOT": amount,
        "BAL_OWED": "0.00",
        "OLD_BAY_NOTE_99": "Inventory linked service order",
    })
    return line_uid_counter + 1


def _append_inventory_gl_journals(
    inventory: List[Dict[str, Any]],
    gl_journals: List[Dict[str, Any]],
    manifest: Dict[str, Any],
) -> None:
    from app.domains.inventory.rules import canonicalize_status, load_status_config

    _, status_map = load_status_config()
    by_stock: Dict[str, Dict[str, Any]] = {row["STK_NO"]: row for row in inventory}
    new_cost = used_cost = fp_total = Decimal("0.00")
    for row in by_stock.values():
        canon = canonicalize_status(row["STAT_CD"], status_map) or row["STAT_CD"]
        cost = Decimal(row["COST_AMT"])
        fp_total += Decimal(row["FP_BAL"])
        if canon not in {"SOLD", "WHOLESALED"}:
            if row["N_U"] in {"NEW", "DEMO"}:
                new_cost += cost
            elif row["N_U"] in {"USED", "CPO"}:
                used_cost += cost

    entries = [
        ("JRNL-INV-NEW", "2024-06-30", "1210", "New Vehicle Inventory", new_cost - Decimal("1250.00"), "1010", "Cash on Hand", "New inventory balance adjustment"),
        ("JRNL-INV-USED", "2024-06-30", "1220", "Used Vehicle Inventory", used_cost - Decimal("0.01"), "1010", "Cash on Hand", "Used inventory $0.01 near-miss balance"),
        ("JRNL-INV-FP", "2024-06-30", "1010", "Cash on Hand", fp_total - Decimal("500.00"), "2100", "Floor Plan Payable", "Floor plan payable reconciliation"),
    ]
    for jrnl_id, post_dt, dr_acct, dr_desc, amount, cr_acct, cr_desc, memo in entries:
        for is_dr, acct, desc, dr, cr in ((True, dr_acct, dr_desc, amount, Decimal("0.00")), (False, cr_acct, cr_desc, Decimal("0.00"), amount)):
            gl_journals.append({
                "_raw_row_num": len(gl_journals) + 1,
                "JRNL_ID": jrnl_id,
                "LN_ID": f"GL-{len(gl_journals)+1:04d}",
                "POST_DT": post_dt,
                "ACCT_NO": acct,
                "ACCT_DESC": desc,
                "DR_AMT": f"{dr:.2f}" if is_dr else "0.00",
                "CR_AMT": f"{cr:.2f}" if not is_dr else "0.00",
                "MEMO_TXT": memo,
            })

    manifest["injected_flaws"]["xd_inventory_gl_mismatches"].extend([
        {"record_ref": "INV_GL_NEW", "diff": "1250.00"},
        {"record_ref": "INV_GL_USED", "diff": "0.01"},
    ])
    manifest["injected_flaws"]["xd_floor_plan_gl_mismatches"].append({"record_ref": "INV_GL_FLOOR_PLAN", "diff": "500.00"})


def _append_inventory_dataset(
    inv_rng: random.Random,
    vehicles: List[Dict[str, Any]],
    repair_orders: List[Dict[str, Any]],
    ro_lines: List[Dict[str, Any]],
    gl_journals: List[Dict[str, Any]],
    manifest: Dict[str, Any],
    line_uid_counter: int,
    makes_models: List[tuple[str, str]],
) -> List[Dict[str, Any]]:
    inventory: List[Dict[str, Any]] = []
    flaws = manifest["injected_flaws"]

    def push_row(stock: str, vin: str, n_u: str, stat: str, acq_dt: str, sold_dt: str, odom: int, cost: str, price: str, lender: str, fp_bal: str) -> None:
        inventory.append({
            "_raw_row_num": len(inventory) + 1,
            "STK_NO": stock,
            "VIN_17": vin,
            "N_U": n_u,
            "STAT_CD": stat,
            "ACQ_DT": acq_dt,
            "SOLD_DT": sold_dt,
            "ODOM": str(odom),
            "COST_AMT": cost,
            "LIST_PR": price,
            "FP_LNDR": lender,
            "FP_BAL": fp_bal,
        })

    # 1. Duplicate stock number STK-2001 (2 identical rows -> 1 INV_001)
    dup_vin = generate_valid_vin(inv_rng)
    _add_inventory_vehicle(vehicles, inv_rng, makes_models, dup_vin, 15)
    for _ in range(2):
        push_row("STK-2001", dup_vin, "NEW", "AVL", "2024-06-01", "", 15, "32000.00", "36900.00", "Ally Financial", "28000.00")
    flaws["inventory_duplicate_stocks"].append({"stock_number": "STK-2001"})

    # 2. 3 invalid VINs (reuse existing invalid VINs from vehicles so vehicles stays at 8 RULE_VIN_001 & XD_001 stays clean)
    for idx, v_idx in enumerate((0, 4, 6)):
        stk = f"STK-200{2 + idx}"
        push_row(stk, vehicles[v_idx]["VH_ID_17"], "USED", "HLD", "2025-11-01", "", 22000, "18500.00", "21995.00", "Ally Financial", "12000.00")
        flaws["inventory_invalid_vins"].append({"stock_number": stk, "vin": vehicles[v_idx]["VH_ID_17"]})

    # 3. 2 unknown status codes
    for idx, bad_code in enumerate(("ZZX", "PEND9")):
        stk = f"STK-200{5 + idx}"
        vin = generate_valid_vin(inv_rng)
        _add_inventory_vehicle(vehicles, inv_rng, makes_models, vin, 18000 + idx * 500)
        push_row(stk, vin, "USED", bad_code, "2024-06-05", "", 18000 + idx * 500, "21000.00", "24500.00", "Chase Auto", "15000.00")
        flaws["inventory_unmapped_statuses"].append({"stock_number": stk, "raw_status": bad_code})

    # 4. Negative cost (disposed unit with valid sold_date so XD_002 stays isolated)
    neg_vin = generate_valid_vin(inv_rng)
    _add_inventory_vehicle(vehicles, inv_rng, makes_models, neg_vin, 45000)
    push_row("STK-2007", neg_vin, "USED", "SOLD", "2024-04-01", "2024-05-15", 45000, "-1500.00", "18995.00", "", "0.00")
    flaws["inventory_negative_costs"].append({"stock_number": "STK-2007"})

    # 5. Floor-plan balance > vehicle cost (non-empty lender -> single INV_005)
    fp_vin = generate_valid_vin(inv_rng)
    _add_inventory_vehicle(vehicles, inv_rng, makes_models, fp_vin, 20)
    push_row("STK-2008", fp_vin, "NEW", "AVL", "2024-07-10", "", 20, "22000.00", "26500.00", "Ally Financial", "24500.00")
    flaws["inventory_floor_plan_over_cost"].append({"stock_number": "STK-2008"})

    # 6. SOLD with no sold_date
    sold_vin = generate_valid_vin(inv_rng)
    _add_inventory_vehicle(vehicles, inv_rng, makes_models, sold_vin, 31000)
    push_row("STK-2009", sold_vin, "USED", "S", "2024-05-01", "", 31000, "19500.00", "22995.00", "", "0.00")
    flaws["inventory_missing_sold_dates"].append({"stock_number": "STK-2009"})

    # 7. 2 VINs missing from master vehicles (XD_001)
    for idx, n_u in enumerate(("NEW", "USED")):
        stk = f"STK-201{idx}"
        miss_vin = generate_valid_vin(inv_rng)
        push_row(stk, miss_vin, n_u, "AVL", "2024-06-10", "", 100 + idx * 14000, "27000.00", "30500.00", "Chase Auto", "20000.00")
        flaws["xd_missing_master_vins"].append({"stock_number": stk, "vin": miss_vin})

    # 8. 2 customer-owned AVAILABLE units with post-acquisition customer ROs (XD_004)
    for idx, cust_id in enumerate(("S-0001", "S-0002")):
        stk = f"STK-201{2 + idx}"
        vin = generate_valid_vin(inv_rng)
        odo = 16000 + idx * 2000
        _add_inventory_vehicle(vehicles, inv_rng, makes_models, vin, odo, owner_ref=cust_id)
        push_row(stk, vin, "USED", "AVL", "2024-03-01", "", odo, "24000.00", "27995.00", "Chase Auto", "18000.00")
        line_uid_counter = _add_inventory_ro(repair_orders, ro_lines, line_uid_counter, f"RO-{8200 + idx}", cust_id, vin, "2024-05-10", "2024-05-12", odo + 150, "215.00")
        flaws["xd_customer_owned_available"].append({"stock_number": stk, "vin": vin})

    # 9. Hard negative 1: IN_RECON unit with internal RO (no customer)
    hn1_vin = generate_valid_vin(inv_rng)
    _add_inventory_vehicle(vehicles, inv_rng, makes_models, hn1_vin, 18000, owner_ref="")
    push_row("STK-2014", hn1_vin, "USED", "INRC", "2024-03-01", "", 18000, "23000.00", "26400.00", "Ally Financial", "17000.00")
    line_uid_counter = _add_inventory_ro(repair_orders, ro_lines, line_uid_counter, "RO-8202", "", hn1_vin, "2024-04-15", "2024-04-16", 18050, "140.00")
    flaws["xd_hard_negatives"].append({"stock_number": "STK-2014", "type": "in_recon_internal_ro"})

    # 10. Hard negative 2: trade-in re-acquired AFTER an earlier customer RO
    hn2_vin = generate_valid_vin(inv_rng)
    _add_inventory_vehicle(vehicles, inv_rng, makes_models, hn2_vin, 27500, owner_ref="S-0003")
    push_row("STK-2015", hn2_vin, "USED", "AVL", "2024-06-15", "", 27500, "25000.00", "28995.00", "Chase Auto", "19000.00")
    line_uid_counter = _add_inventory_ro(repair_orders, ro_lines, line_uid_counter, "RO-8203", "S-0003", hn2_vin, "2024-02-10", "2024-02-12", 26800, "320.00")
    flaws["xd_hard_negatives"].append({"stock_number": "STK-2015", "type": "trade_in_prior_ro"})

    # 11. 124 clean units (STK-2016..STK-2139 -> 140 total rows)
    clean_classes = ["NEW", "USED", "CPO", "DEMO"]
    in_stock_codes = ["AVL", "A", "INRC", "HLD", "ACQ"]
    for idx in range(124):
        stk = f"STK-{2016 + idx}"
        vin = generate_valid_vin(inv_rng)
        n_u = clean_classes[idx % len(clean_classes)]
        disposed = idx >= 104
        stat = ("SOLD" if idx % 2 == 0 else "WHL") if disposed else in_stock_codes[idx % len(in_stock_codes)]
        acq_date = datetime(2024, 1, 5) + timedelta(days=idx)
        sold_date = (acq_date + timedelta(days=20)).strftime("%Y-%m-%d") if disposed else ""
        odom = inv_rng.randint(5, 120) if n_u in {"NEW", "DEMO"} else inv_rng.randint(8000, 75000)
        cost = Decimal(inv_rng.randint(14000, 48000)) + Decimal("0.25") * (idx % 4)
        price = cost + Decimal("3500.00")
        lender, fp_bal = ("", Decimal("0.00")) if disposed or idx % 3 == 0 else (inv_rng.choice(["Ally Financial", "Chase Auto", "Wells Fargo Auto"]), (cost * Decimal("0.80")).quantize(Decimal("0.01")))
        _add_inventory_vehicle(vehicles, inv_rng, makes_models, vin, odom)
        push_row(stk, vin, n_u, stat, acq_date.strftime("%Y-%m-%d"), sold_date, odom, f"{cost:.2f}", f"{price:.2f}", lender, f"{fp_bal:.2f}")

    _append_inventory_gl_journals(inventory, gl_journals, manifest)
    return inventory

if __name__ == "__main__":
    out_dir = os.path.join(os.path.dirname(__file__), "..", "..", "synthetic_exports")
    manifest = generate_synthetic_bundle(out_dir, seed=42)
    print(f"Generated synthetic bundle with {manifest['total_records']} total records into {out_dir}")
