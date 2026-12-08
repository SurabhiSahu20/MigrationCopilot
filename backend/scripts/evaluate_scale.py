"""Measure an offline pipeline in its own process with exactly N staged rows."""

import argparse
import asyncio
import ctypes
from ctypes import wintypes
import json
from random import Random
import sys
from time import perf_counter

from app.config import settings
from app.db.duckdb_manager import get_workspace_db
from app.services.ai_mapper import run_ai_mapping_all_tables
from app.services.dedup import run_customer_deduplication
from app.services.ingestion import ingest_synthetic_bundle
from app.services.materializer import quote_identifier
from app.services.operational_metrics import workflow_metrics
from app.services.router import build_three_tier_review_queue
from app.services.rule_engine import run_deterministic_rules
from app.services.validators.vin import validate_iso_3779_vin
from app.synthetic.generator import generate_valid_vin

REFERENCE_COLUMNS = {
    "SLS_CUST_ID", "SVC_CUST_NO", "ACCT_CUST_ID", "CUST_REF", "OWNER_REF_ID",
    "RO_NUM", "RO_NUM_FK", "LINE_UID", "JRNL_ID", "LN_ID",
}
PHONE_COLUMNS = {"PH_NUM", "MOBILE_NO", "PHONE_NUM"}
EMAIL_COLUMNS = {"EMAIL_ADDR", "CONTACT_MAIL", "EMAIL"}


def scale_sources(conn, requested_rows):
    """Resample source tables proportionally and namespace identifiers per copy."""
    rows = conn.execute("""
        SELECT table_name, estimated_size FROM duckdb_tables()
        WHERE starts_with(table_name, 'raw_') ORDER BY table_name
    """).fetchall()
    total = sum(size for _, size in rows)
    sizes = {table: requested_rows * size // total for table, size in rows}
    for table, _ in rows[:requested_rows - sum(sizes.values())]:
        sizes[table] += 1

    rng = Random(8892)
    assigned_vins = {}
    for table, _ in rows:
        n = sizes[table]
        source = quote_identifier(table)
        query = conn.execute(f"SELECT * FROM {source}")
        names = [column[0] for column in query.description]
        originals = query.fetchall()
        out = []
        for idx in range(n):
            copy, original = divmod(idx, len(originals))
            row = []
            for field, value in zip(names, originals[original]):
                if not value:
                    row.append(value)
                elif field in REFERENCE_COLUMNS:
                    row.append(f"{value}-{copy}")
                elif field in PHONE_COLUMNS and value.isdigit():
                    row.append(f"{(int(value)+100_003*copy)%10**10:010d}")
                elif field in EMAIL_COLUMNS:
                    row.append(f"{copy}.{value}")
                elif field in {"VH_ID_17", "VIN_REF"}:
                    key = (copy, value)
                    if key not in assigned_vins:
                        generated = generate_valid_vin(rng)
                        if not validate_iso_3779_vin(value)[0]:
                            generated = generated[:-1] + "I"
                        assigned_vins[key] = generated
                    row.append(assigned_vins[key])
                elif field == "_raw_row_num":
                    row.append(str(idx + 1))
                else:
                    row.append(value)
            out.append(row)
        import pandas as pd
        conn.register("scaled_source", pd.DataFrame(out, columns=names, dtype=str))
        conn.execute(f"CREATE OR REPLACE TABLE {source} AS SELECT * FROM scaled_source")
        conn.unregister("scaled_source")


async def run(count):
    settings.AI_MODE = "cached"
    mid = "scale-fixture"
    conn = get_workspace_db(mid)
    start = perf_counter()
    ingest_synthetic_bundle(mid)
    scale_sources(conn, count)
    timings = {"ingest_and_resample": perf_counter() - start}
    start = perf_counter()
    await run_ai_mapping_all_tables(conn, mid)
    conn.execute("UPDATE mapping_proposals SET status = 'confirmed'")
    timings["mapping"] = perf_counter() - start
    for label, action in (("validation", run_deterministic_rules), ("dedup", run_customer_deduplication),
                          ("routing", build_three_tier_review_queue)):
        start = perf_counter()
        action(conn, mid)
        timings[label] = perf_counter() - start
    peak_rss = _peak_rss_bytes()
    return {"staged_rows": count, "mode": "legacy_fixture_lookup", "seconds_by_stage": timings,
            "peak_rss_bytes": peak_rss,
            "provider_usd": "0.00", "workflow": workflow_metrics(conn, mid)}


def _peak_rss_bytes() -> int:
    if sys.platform == "win32":
        class _MemCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]
        counters = _MemCounters()
        counters.cb = ctypes.sizeof(counters)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MemCounters), wintypes.DWORD]
        k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return int(counters.PeakWorkingSetSize)
    import resource
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss if sys.platform == "darwin" else rss * 1024


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rows", choices=(1000, 10000, 100000), type=int)
    print(json.dumps(asyncio.run(run(parser.parse_args().rows)), indent=2))
