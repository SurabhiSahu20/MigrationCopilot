"""A non-LLM baseline that expands common dealership abbreviations."""

import re

from rapidfuzz import fuzz

# These aliases are shared across vendors and do not depend on fixture table names.
ALIASES = {
    "unified_customer_id": ("cust no", "customer number", "owner ref", "owner"),
    "legacy_customer_id": ("cust no", "cust ref", "customer number", "customer id"),
    "first_name": ("given name", "firstname", "fname", "cust nm", "full name"),
    "last_name": ("surname", "family name", "lname"),
    "customer_deposit": ("deposit amt", "deposit balance"),
    "balance_due": ("amount owed", "ar bal", "receivable balance"),
    "phone": ("hphone", "contact number", "telephone", "mobile"),
    "email": ("e mail", "contact mail"),
    "address": ("street", "addr1", "mailing address"),
    "model_year": ("yr", "mod yr", "vehicle year"),
    "make": ("mk", "veh mk"),
    "model": ("mdl", "veh mdl"),
    "current_odometer": ("mileage", "odo last", "odom"),
    "vin": ("vehicle identification", "vin number", "vin ref"),
    "ro_id": ("ro number", "ro no", "ro num", "ro", "repair order number"),
    "ro_open_date": ("opndt", "open date", "open dt"),
    "ro_close_date": ("clsdt", "close date", "close dt"),
    "status": ("stat", "ro stat", "status code"),
    "odometer_reading": ("odo in", "odometer in"),
    "ro_total": ("ro tot", "ro amt total", "total"),
    "ro_line_id": ("line uid", "ro line number id"),
    "line_number": ("ln no", "line", "seq no"),
    "line_total": ("ln tot", "line amount"),
    "op_code": ("op cd", "opcd", "operation code"),
    "labor_amount": ("lbr amt", "labor", "labor total"),
    "parts_amount": ("prt amt", "parts", "parts total"),
    "journal_entry_id": ("jrnl", "jrnl id", "journal number"),
    "gl_line_id": ("line id", "ln id"),
    "account_code": ("acct", "acct no", "account number"),
    "entry_date": ("postdt", "post dt", "posting date"),
    "debit_amount": ("debit", "dr amt"),
    "credit_amount": ("credit", "cr amt"),
    "description": ("descr", "ln desc", "job desc"),
}

EXPANSIONS = {
    "amt": "amount", "acct": "account", "bal": "balance", "cd": "code", "cr": "credit",
    "cst": "customer", "cust": "customer", "dr": "debit", "dt": "date", "jrnl": "journal",
    "lbr": "labor", "ln": "line", "nm": "name", "no": "number", "num": "number",
    "odo": "odometer", "ph": "phone", "prt": "parts", "ref": "reference", "tot": "total",
    "veh": "vehicle", "yr": "year",
}


def tokens(header):
    words = re.findall("[a-z0-9]+", header.casefold())
    return " ".join(EXPANSIONS.get(word, word) for word in words if word not in {"export", "dms"})


def lexical_score(source, target):
    if re.search(r"\b(ignore|override|instructions?|disregard)\b", source.replace("_", " "), re.I):
        return 0.0
    label = tokens(source)
    if not label:
        return 0.0
    aliases = [tokens(name) for name in (target, *ALIASES.get(target, ()))]
    return max(fuzz.ratio(label, alias) for alias in aliases)
