#!/usr/bin/env python3
"""US-modeled legacy dealership data generator (synthetic, no real people).

Outputs two "legacy dialects" (A, B) of the SAME underlying store, a clean
canonical copy, and a ground-truth manifest of injected faults.
Usage: python us_dealer_gen.py --seed 7 --out ./out [--customers 300 --ros 450]

NOTE: dialects are INSPIRED BY typical legacy export styles, not copies of any
real vendor's format. State tax rates / WMI prefixes are illustrative: verify
against official sources (state revenue depts, NHTSA vPIC) before relying on them.
"""
import argparse, csv, json, os, random
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from faker import Faker

C = Decimal("0.01")
def money(x): return Decimal(x).quantize(C, rounding=ROUND_HALF_UP)

# ---------- US reference data (illustrative) ----------
DEALER = {"name": "Lone Star Motors", "city": "Austin", "state": "TX", "tax_rate": Decimal("0.0825")}
LABOR_RATE = {"C": Decimal("185.00"), "W": Decimal("162.00"), "I": Decimal("120.00")}  # customer/warranty/internal
PAY_TYPES = ["C"] * 7 + ["W"] * 2 + ["I"]  # CWI = real US dealer RO classification
# (WMI, make, model) common US-market prefixes, from memory: verify via NHTSA vPIC
VEHICLES = [("1FT", "Ford", "F-150"), ("1FM", "Ford", "Explorer"), ("1G1", "Chevrolet", "Malibu"),
            ("1GC", "Chevrolet", "Silverado"), ("4T1", "Toyota", "Camry"), ("5TD", "Toyota", "Highlander"),
            ("1HG", "Honda", "Accord"), ("5FN", "Honda", "Pilot"), ("1C4", "Jeep", "Grand Cherokee"),
            ("5YJ", "Tesla", "Model 3"), ("1N4", "Nissan", "Altima")]
# state, ZIP prefix (first 3), weight
STATES = [("TX", ["787", "786", "750", "770"], 70), ("CA", ["900", "941"], 5), ("FL", ["331", "328"], 4),
          ("MA", ["021", "024"], 3), ("NJ", ["070", "085"], 3), ("NY", ["100", "112"], 4),
          ("IL", ["606"], 3), ("OH", ["432"], 3), ("AZ", ["850"], 3), ("WA", ["981"], 2)]
STATE_NAME = {"TX": "Texas", "CA": "California", "FL": "Florida", "MA": "Massachusetts", "NJ": "New Jersey",
              "NY": "New York", "IL": "Illinois", "OH": "Ohio", "AZ": "Arizona", "WA": "Washington"}
OPS = [("OIL", "Oil & filter change", 0.5, 45), ("BRKF", "Replace front brake pads/rotors", 1.8, 210),
       ("TIRE", "Rotate & balance tires", 0.7, 0), ("ALT", "Replace alternator", 2.2, 340),
       ("AC", "A/C diagnose & recharge", 1.5, 95), ("BATT", "Replace battery", 0.6, 180),
       ("CEL", "Diagnose check-engine light", 1.0, 0), ("COOL", "Replace water pump", 3.1, 260),
       ("RECALL", "Perform OEM recall campaign", 0.8, 0), ("TRANS", "Transmission fluid service", 1.2, 85)]
NICK = {"Robert": "Bob", "William": "Bill", "James": "Jim", "Richard": "Rick", "Michael": "Mike",
        "Elizabeth": "Liz", "Jennifer": "Jen", "Katherine": "Kate", "Thomas": "Tom", "Charles": "Chuck"}
ABBR = [(" Street", " St"), (" Avenue", " Ave"), (" Road", " Rd"), (" Drive", " Dr"), (" Lane", " Ln"),
        (" Boulevard", " Blvd"), (" Court", " Ct")]

# ---------- VIN (ISO 3779 / 49 CFR 565 check digit) ----------
TRANS = {**{str(i): i for i in range(10)}, **dict(zip("ABCDEFGH", range(1, 9))),
         **dict(zip("JKLMN", range(1, 6))), "P": 7, "R": 9, **dict(zip("STUVWXYZ", [2, 3, 4, 5, 6, 7, 8, 9]))}
WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]
YEAR_CODE = {2015: "F", 2016: "G", 2017: "H", 2018: "J", 2019: "K", 2020: "L", 2021: "M", 2022: "N",
             2023: "P", 2024: "R", 2025: "S", 2026: "T"}
SER = "ABCDEFGHJKLMNPRSTUVWXYZ0123456789"  # no I, O, Q

def check_digit(v17):
    r = sum(TRANS[c] * w for c, w in zip(v17, WEIGHTS)) % 11
    return "X" if r == 10 else str(r)

def make_vin(rng, wmi, year):
    body = wmi + "".join(rng.choice(SER) for _ in range(5)) + "0" + YEAR_CODE[year] + rng.choice("ABCDEFGHJKLMN") + \
        "".join(rng.choice("0123456789") for _ in range(6))
    return body[:8] + check_digit(body) + body[9:]

# ---------- canonical generation ----------
def build(seed, n_cust, n_ro):
    rng = random.Random(seed); fk = Faker("en_US"); Faker.seed(seed); fk.seed_instance(seed)
    faults = []
    customers, vehicles, ros, lines, gl = [], [], [], [], []
    wstates = [s for s in STATES for _ in range(s[2])]
    for i in range(1, n_cust + 1):
        st, zips, _ = rng.choice(wstates)
        first = fk.first_name(); last = fk.last_name()
        zipc = rng.choice(zips) + f"{rng.randint(0, 99):02d}"
        customers.append(dict(id=f"C{i:05d}", first=first, last=last, suffix="", street=fk.street_address().split("\n")[0],
                              city=fk.city(), state=st, zip=zipc, phone=f"{rng.choice([512,737,214,713,617,201])}{rng.randint(2000000,9999999)}",
                              email=f"{first}.{last}{rng.randint(1,99)}@{rng.choice(['gmail.com','yahoo.com','outlook.com','icloud.com'])}".lower()))
    # vehicles (1-2 per customer for ~70% of customers)
    for c in customers:
        for _ in range(rng.choice([0, 1, 1, 1, 2])):
            wmi, make, model = rng.choice(VEHICLES)
            year = rng.randint(2016, 2026)
            vehicles.append(dict(vin=make_vin(rng, wmi, year), year=year, make=make, model=model, odo=rng.randint(8000, 140000), cust=c["id"]))
    # repair orders
    start = date(2024, 1, 1); span = (date(2026, 10, 31) - start).days
    veh_odo = {v["vin"]: v["odo"] for v in vehicles}
    n = 0
    while n < n_ro:
        v = rng.choice(vehicles); n += 1
        pt = rng.choice(PAY_TYPES); od = start + timedelta(days=rng.randint(0, span))
        status = "OPEN" if od > date(2026, 10, 1) and rng.random() < .6 else ("VOID" if rng.random() < .02 else "CLOSED")
        cd = None if status == "OPEN" else od + timedelta(days=rng.randint(0, 5))
        veh_odo[v["vin"]] += rng.randint(300, 4000)
        ro = dict(ro=f"{100000+n}", cust=v["cust"], vin=v["vin"], open=od, close=cd, status=status, pay=pt, odo=veh_odo[v["vin"]])
        lab = par = Decimal("0")
        for ln in range(1, rng.randint(1, 4) + 1):
            code, desc, hrs, parts = rng.choice(OPS)
            h = Decimal(str(hrs)); la = money(h * LABOR_RATE[pt])
            pa = money(Decimal(parts) * Decimal(str(rng.uniform(1.0, 1.15))))
            if pt in "WI" and rng.random() < .3: pa = Decimal("0")
            lines.append(dict(ro=ro["ro"], ln=ln, op=code, desc=desc, hrs=h, rate=LABOR_RATE[pt], labor=la, parts=pa, total=la + pa))
            lab += la; par += pa
        tax = money(par * DEALER["tax_rate"]) if pt == "C" else Decimal("0")  # parts-only tax; real rules vary by state
        ro.update(labor=lab, parts=par, tax=tax, total=lab + par + tax)
        ros.append(ro)
    # general ledger: one journal per closed RO (A/R, labor sales, parts sales, sales tax payable)
    j = 0
    for ro in ros:
        if ro["status"] != "CLOSED": continue
        j += 1; jid = f"J{j:06d}"; dt = ro["close"]
        rows = [("1200", "A/R - Service", ro["total"], Decimal("0")), ("4100", "Service Labor Sales", Decimal("0"), ro["labor"]),
                ("4200", "Service Parts Sales", Decimal("0"), ro["parts"])]
        if ro["tax"]: rows.append(("2300", "Sales Tax Payable", Decimal("0"), ro["tax"]))
        for k, (acct, d, dr, cr) in enumerate(rows, 1):
            gl.append(dict(j=jid, ln=k, acct=acct, date=dt, debit=dr, credit=cr, desc=f"RO {ro['ro']} {d}"))
    return rng, fk, faults, customers, vehicles, ros, lines, gl

# ---------- fault injection (logged to manifest) ----------
def inject(rng, faults, customers, vehicles, ros, lines, gl):
    def log(t, tbl, rid, note=""): faults.append(dict(fault=t, table=tbl, record=rid, note=note))
    # 1) invalid VIN check digits (8), 2) valid VINs whose check digit is X (hard negatives, reported only)
    for v in rng.sample(vehicles, 8):
        old = v["vin"]; bad = rng.choice([c for c in "0123456789" if c != old[8]])
        if bad == check_digit(old[:8] + "0" + old[9:]): bad = "1" if bad != "1" else "2"
        v["vin"] = old[:8] + bad + old[9:]
        for r in ros:
            if r["vin"] == old: r["vin"] = v["vin"]
        log("INVALID_VIN_CHECK_DIGIT", "vehicles", v["vin"])
    for v in vehicles:
        if v["vin"][8] == "X": log("HARD_NEGATIVE_VALID_VIN_X", "vehicles", v["vin"], "must NOT be flagged")
    # 3) odometer rollbacks (4)
    by_vin = {}
    for r in ros: by_vin.setdefault(r["vin"], []).append(r)
    for vin, rs in rng.sample([x for x in by_vin.items() if len(x[1]) >= 2], 4):
        rs.sort(key=lambda r: r["open"]); rs[-1]["odo"] = max(1000, rs[0]["odo"] - rng.randint(2000, 9000))
        log("ODOMETER_ROLLBACK", "repair_orders", rs[-1]["ro"])
    # 4) RO header total != sum(lines): 3 by $0.01 (hard near-miss), 3 larger
    for k, r in enumerate(rng.sample([r for r in ros if r["status"] == "CLOSED"], 6)):
        d = Decimal("0.01") if k < 3 else Decimal(str(rng.choice([25, 40, 118])))
        r["total"] += d; log("RO_TOTAL_MISMATCH", "repair_orders", r["ro"], f"+${d}")
    # 5) orphan ROs (5): customer reference points nowhere
    for r in rng.sample(ros, 5): r["cust"] = f"C9{rng.randint(1000,9999)}"; log("ORPHAN_RO_CUSTOMER", "repair_orders", r["ro"])
    # 6) unbalanced GL journals (3, $0.01)
    for jid in rng.sample(sorted({g["j"] for g in gl}), 3):
        row = next(g for g in gl if g["j"] == jid and g["credit"] > 0); row["credit"] += Decimal("0.01")
        log("GL_UNBALANCED", "gl", jid, "+$0.01 credit")
    # 7) duplicates (40 pairs) with realistic US variation
    for base in rng.sample(customers, 40):
        d = dict(base); d["id"] = f"C{len(customers)+1:05d}"
        kind = rng.choice(["nick", "initial", "abbr", "phonefmt", "typo", "email"])
        if kind == "nick": d["first"] = NICK.get(base["first"], base["first"][:3] + ".")
        elif kind == "initial": d["first"] = base["first"] + " " + rng.choice("ABCDEJMRST") + "."
        elif kind == "abbr":
            for a, b in ABBR: d["street"] = d["street"].replace(a, b)
            d["street"] = d["street"].upper()
        elif kind == "phonefmt": d["phone"] = base["phone"][:3] + "." + base["phone"][3:6] + "." + base["phone"][6:]
        elif kind == "typo" and len(base["last"]) > 4: d["last"] = base["last"][:-2] + base["last"][-1] + base["last"][-2]
        elif kind == "email": d["email"] = base["email"].upper()
        customers.append(d); log("DUPLICATE_CUSTOMER", "customers", f"{base['id']}|{d['id']}", kind)
    # 8) hard negatives: Sr/Jr same address+phone, and different people sharing surname + last-4 phone
    for base in rng.sample(customers[:150], 3):
        d = dict(base); d["id"] = f"C{len(customers)+1:05d}"; base["suffix"] = "SR"; d["suffix"] = "JR"
        d["first"] = base["first"]; d["email"] = f"{base['first'].lower()}.jr@{base['email'].split('@')[1]}"
        customers.append(d); log("HARD_NEGATIVE_SR_JR", "customers", f"{base['id']}|{d['id']}", "must NOT merge")
    for base in rng.sample(customers[150:300], 3):
        d = dict(base); d["id"] = f"C{len(customers)+1:05d}"; d["first"] = "Dana"; d["street"] = "88 Elm Court"
        d["phone"] = str(rng.randint(512, 737)) + str(rng.randint(100, 999)) + base["phone"][-4:]; d["email"] = f"dana.{base['last'].lower()}@mail.com"
        customers.append(d); log("HARD_NEGATIVE_SHARED_SURNAME_PHONE4", "customers", f"{base['id']}|{d['id']}", "must NOT merge")
    # 9) placeholder junk values
    for c in rng.sample(customers, 8):
        c["phone"] = rng.choice(["0000000000", "9999999999", "5555555555"]); c["email"] = rng.choice(["none@none.com", "N/A", ""]); log("PLACEHOLDER_CONTACT", "customers", c["id"])

# ---------- rendering ----------
def d_a(d): return d.strftime("%m%d%y") if d else ""            # MMDDYY, 2-digit year
def d_b(d): return d.strftime("%m/%d/%Y") if d else ""
def cents(x): return int((x * 100).to_integral_value())
def usd(x): return f"(${abs(x):,.2f})" if x < 0 else f"${x:,.2f}"
def phone_b(p): return f"({p[:3]}) {p[3:6]}-{p[6:]}" if len(p) == 10 and p.isdigit() else p

def write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)

def render(out, customers, vehicles, ros, lines, gl, rng):
    A, B, G = (os.path.join(out, x) for x in ("dialect_A", "dialect_B", "canonical_clean"))
    for p in (A, B, G): os.makedirs(p, exist_ok=True)
    # Dialect A: uppercase cryptic, MMDDYY, integer cents, "LAST,FIRST", ZIP numeric (leading zeros lost), state abbreviations
    write(f"{A}/CUSTMAST.csv", ["CUSTNO", "CUSTNM", "ADDR1", "CITY", "ST", "ZIP", "HPHONE", "EMAIL"],
          [[c["id"][1:], f"{c['last'].upper()}{' '+c['suffix'] if c['suffix'] else ''},{c['first'].upper()}", c["street"].upper(), c["city"].upper(),
            c["state"], str(int(c["zip"])), c["phone"], c["email"]] for c in customers])
    write(f"{A}/VEHMAST.csv", ["VIN", "YR", "MK", "MDL", "ODOM", "OWNER"],
          [[v["vin"], v["year"], v["make"].upper(), v["model"].upper(), v["odo"], v["cust"][1:]] for v in vehicles])
    write(f"{A}/SVCRO.csv", ["RONO", "CUSTNO", "VIN", "OPNDT", "CLSDT", "STAT", "PAYTP", "ODOIN", "LBRAMT", "PRTAMT", "TAXAMT", "ROTOT"],
          [[r["ro"], r["cust"][1:], r["vin"], d_a(r["open"]), d_a(r["close"]), r["status"][0], r["pay"], r["odo"],
            cents(r["labor"]), cents(r["parts"]), cents(r["tax"]), cents(r["total"])] for r in ros])
    write(f"{A}/SVCROLN.csv", ["RONO", "LNNO", "OPCD", "LNDESC", "LBRHRS", "LBRRT", "LBRAMT", "PRTAMT", "LNTOT"],
          [[l["ro"], l["ln"], l["op"], l["desc"].upper(), l["hrs"], cents(l["rate"]), cents(l["labor"]), cents(l["parts"]), cents(l["total"])] for l in lines])
    write(f"{A}/GLJRNL.csv", ["JRNL", "LN", "ACCT", "POSTDT", "DEBIT", "CREDIT", "DESCR"],
          [[g["j"], g["ln"], g["acct"], d_a(g["date"]), cents(g["debit"]), cents(g["credit"]), g["desc"].upper()] for g in gl])
    # Dialect B: mixed case, MM/DD/YYYY, "$1,234.56" with (negatives), split names, formatted phones, mixed state names, some ZIP+4
    def st_b(c, i): return STATE_NAME[c["state"]] if i % 7 == 0 else c["state"]
    def zip_b(c, i): return c["zip"] + f"-{rng.randint(1000,9999)}" if i % 9 == 0 else c["zip"]
    write(f"{B}/Customers.csv", ["Customer ID", "First Name", "Last Name", "Suffix", "Street", "City", "State", "Zip Code", "Phone", "E-mail"],
          [[f"CU-{c['id'][1:]}", c["first"], c["last"], c["suffix"], c["street"], c["city"].title(), st_b(c, i), zip_b(c, i), phone_b(c["phone"]), c["email"]]
           for i, c in enumerate(customers)])
    write(f"{B}/Vehicles.csv", ["VIN Number", "Model Year", "Make", "Model", "Mileage", "Customer ID"],
          [[v["vin"], v["year"], v["make"], v["model"], f"{v['odo']:,}", f"CU-{v['cust'][1:]}"] for v in vehicles])
    write(f"{B}/RepairOrders.csv", ["RO #", "Customer ID", "VIN Number", "Open Date", "Close Date", "Status", "Pay Type", "Odometer In", "Labor $", "Parts $", "Tax $", "Total $"],
          [[r["ro"], f"CU-{r['cust'][1:]}", r["vin"], d_b(r["open"]), d_b(r["close"]), r["status"].title(), {"C": "Customer", "W": "Warranty", "I": "Internal"}[r["pay"]],
            r["odo"], usd(r["labor"]), usd(r["parts"]), usd(r["tax"]), usd(r["total"])] for r in ros])
    write(f"{B}/RepairOrderLines.csv", ["RO #", "Line", "Op Code", "Description", "Hours", "Rate", "Labor $", "Parts $", "Line Total"],
          [[l["ro"], l["ln"], l["op"], l["desc"], l["hrs"], usd(l["rate"]), usd(l["labor"]), usd(l["parts"]), usd(l["total"])] for l in lines])
    # canonical clean target-style copy (what a perfect mapping should produce) - without injected duplicates fixed
    write(f"{G}/customers.csv", ["customer_id", "first_name", "last_name", "suffix", "street", "city", "state", "zip5", "phone10", "email"],
          [[c["id"], c["first"], c["last"], c["suffix"], c["street"], c["city"], c["state"], c["zip"], c["phone"], c["email"]] for c in customers])
    write(f"{G}/repair_orders.csv", ["ro_number", "customer_id", "vin", "open_date", "close_date", "status", "pay_type", "odometer_in", "labor_total", "parts_total", "tax_total", "ro_total"],
          [[r["ro"], r["cust"], r["vin"], r["open"], r["close"] or "", r["status"], r["pay"], r["odo"], r["labor"], r["parts"], r["tax"], r["total"]] for r in ros])

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--seed", type=int, default=7); ap.add_argument("--out", default="./out")
    ap.add_argument("--customers", type=int, default=300); ap.add_argument("--ros", type=int, default=450); a = ap.parse_args()
    rng, fk, faults, customers, vehicles, ros, lines, gl = build(a.seed, a.customers, a.ros)
    inject(rng, faults, customers, vehicles, ros, lines, gl)
    render(a.out, customers, vehicles, ros, lines, gl, rng)
    counts = {}
    for f in faults: counts[f["fault"]] = counts.get(f["fault"], 0) + 1
    os.makedirs(a.out, exist_ok=True)
    json.dump(dict(seed=a.seed, dealer=DEALER["name"] + " (synthetic)", fault_counts=counts, faults=faults,
                   notes="Systematic dialect quirks (not in fault list): A drops ZIP leading zeros, uses MMDDYY dates and integer cents; B mixes state names/abbrs and ZIP+4."),
              open(os.path.join(a.out, "ground_truth_manifest.json"), "w"), indent=2, default=str)
    print(f"customers={len(customers)} vehicles={len(vehicles)} ros={len(ros)} lines={len(lines)} gl_lines={len(gl)}")
    print(json.dumps(counts, indent=1))

if __name__ == "__main__": main()
