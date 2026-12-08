"""Cross-Department Customer Deduplication using blocked rapidfuzz matching and merge lineage."""

import re
import uuid
from decimal import Decimal
from app.services.materializer import approved_projection, get_customer_sources, source_rows
from app.services.reconciliation import active_packs
from typing import Dict, List, Any, Set, Tuple, Optional
import duckdb
from app.services.duplicate_adjudicator import describe_pair, surname, weighted_score

def compute_soundex(name: str) -> str:
    """Compute American Soundex code for blocking phonetically similar surnames."""
    if not name:
        return "0000"
    s = re.sub(r'[^A-Z]', '', name.upper())
    if not s:
        return "0000"
    first = s[0]
    mapping = {
        'B': '1', 'F': '1', 'P': '1', 'V': '1',
        'C': '2', 'G': '2', 'J': '2', 'K': '2', 'Q': '2', 'S': '2', 'X': '2', 'Z': '2',
        'D': '3', 'T': '3',
        'L': '4',
        'M': '5', 'N': '5',
        'R': '6'
    }
    encoded = [first]
    prev = mapping.get(first, '0')
    for char in s[1:]:
        code = mapping.get(char, '0')
        if code != '0' and code != prev:
            encoded.append(code)
            prev = code
        elif code == '0':
            prev = '0'
    res = "".join(encoded)[:4]
    return res.ljust(4, '0')

def normalize_phone(phone_str: Optional[str]) -> str:
    """Extract standard 10 digits from raw phone strings."""
    if not phone_str:
        return ""
    digits = re.sub(r'\D', '', str(phone_str))
    if len(digits) == 11 and digits.startswith('1'):
        digits = digits[1:]
    return digits[:10]

class UnionFind:
    """Disjoint Set Union (DSU) for transitive cluster merging."""
    def __init__(self):
        self.parent = {}
    
    def find(self, i):
        if self.parent.setdefault(i, i) != i:
            self.parent[i] = self.find(self.parent[i])
        return self.parent[i]
    
    def union(self, i, j):
        root_i = self.find(i)
        root_j = self.find(j)
        if root_i != root_j:
            self.parent[root_i] = root_j

def run_customer_deduplication(conn: duckdb.DuckDBPyConnection, migration_id: str, *, advisory_pairs=None, advice_limit=25) -> Dict[str, Any]:
    """Execute rapidfuzz cross-department deduplication across Sales, Service, and Accounting."""
    active = active_packs(conn, migration_id)
    active_names = {p.name for p in active}
    raw_records = []
    if "core" in active_names:
        _, bindings, _ = approved_projection(conn, migration_id)
        vins = {}
        for owner, vin in conn.execute("""
            SELECT unified_customer_id, vin FROM vehicles
            UNION SELECT legacy_customer_id, vin FROM repair_orders
        """).fetchall():
            if owner and vin:
                vins.setdefault(owner, set()).add(vin)
        for table, dept in get_customer_sources().items():
            for row in source_rows(conn, table, bindings[table]):
                if not row.get("unified_customer_id"):
                    continue
                raw_records.append({
                    "legacy_id": row["unified_customer_id"],
                    "source_table": table,
                    "dept": dept,
                    "vins": vins.get(row["unified_customer_id"], set()),
                    "fname": row.get("first_name", ""),
                    "lname": row.get("last_name", ""),
                    "email": row.get("email", "").lower(),
                    "phone": normalize_phone(row.get("phone")),
                    "address": row.get("address", ""),
                    "deposit": row.get("customer_deposit", Decimal("0.00")),
                    "balance": row.get("balance_due", Decimal("0.00")),
                })

    records_by_id = {rec["legacy_id"]: rec for rec in raw_records}
    
    # 2. Candidate Blocking per Errata §2.3:
    # (last_name_first3, phone_last4) OR exact phone_digits OR exact email OR soundex(last_name)
    blocks: Dict[str, List[str]] = {}
    for rec in raw_records:
        lid = rec["legacy_id"]
        lname = rec["lname"].upper()
        phone = rec["phone"]
        email = rec["email"]
        
        if len(lname) >= 3 and len(phone) >= 4:
            blocks.setdefault(f"b_name_phone:{lname[:3]}_{phone[-4:]}", []).append(lid)
        if phone and len(phone) == 10:
            blocks.setdefault(f"b_phone:{phone}", []).append(lid)
        if email and "@" in email:
            blocks.setdefault(f"b_email:{email}", []).append(lid)
        if lname:
            sdx = compute_soundex(lname)
            if phone and len(phone) >= 4:
                blocks.setdefault(f"b_sdx:{sdx}_{phone[-4:]}", []).append(lid)

    candidate_pairs: Set[Tuple[str, str]] = set()
    for block_key, members in blocks.items():
        if len(members) > 1:
            for i in range(len(members)):
                for j in range(i + 1, len(members)):
                    # Order pair IDs deterministically
                    pair = tuple(sorted([members[i], members[j]]))
                    candidate_pairs.add(pair)

    # 3. Weighted Similarity Scoring via rapidfuzz
    # name 0.40, phone 0.30, email 0.20, address 0.10
    uf = UnionFind()
    matched_pairs_info = {}

    suffix_groups = {key: surname(rec)[1] for key, rec in records_by_id.items()}
    uncertain = []
    guarded = []
    for id_a, id_b in sorted(candidate_pairs):
        rec_a, rec_b = records_by_id[id_a], records_by_id[id_b]
        score = weighted_score(rec_a, rec_b)
        if score < 75.0:
            continue
        # Different suffixes never enter the same component, even via a third record.
        if suffix_groups[id_a] != suffix_groups[id_b]:
            if advisory_pairs is not None and len(guarded) < advice_limit:
                guarded.append((id_a, id_b, score, describe_pair(rec_a, rec_b)))
            continue
        uf.union(id_a, id_b)
        matched_pairs_info[id_a, id_b] = round(score, 2)
        if advisory_pairs is not None and score < 90.0 and len(uncertain) < advice_limit:
            uncertain.append((id_a, id_b, score, describe_pair(rec_a, rec_b)))

    # 4. Group into transitive clusters
    clusters_by_root: Dict[str, List[str]] = {}
    for rec in raw_records:
        lid = rec["legacy_id"]
        root = uf.find(lid)
        clusters_by_root.setdefault(root, []).append(lid)

    cluster_ids = {}

    # 5. Populate customers_unified and merge_lineage
    conn.execute("DELETE FROM customers_unified")
    conn.execute("DELETE FROM merge_lineage")

    cluster_summaries = []
    unified_counter = 1001

    for root, members in clusters_by_root.items():
        unified_id = f"CUST-U-{unified_counter:05d}"
        unified_counter += 1
        cluster_ids[root] = unified_id
        
        # Calculate cluster match score
        scores = []
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                p = tuple(sorted([members[i], members[j]]))
                if p in matched_pairs_info:
                    scores.append(matched_pairs_info[p])
        
        cluster_score = round(sum(scores) / len(scores), 2) if scores else 100.0
        is_singleton = len(members) == 1
        
        # Survivorship rules (Errata §2.3)
        # Most recent contact info, sum deposits and balance due
        sum_deposit = Decimal("0.00")
        sum_balance = Decimal("0.00")
        depts = set()
        
        best_fname = ""
        best_lname = ""
        best_email = ""
        best_phone = ""
        best_addr = ""
        
        for mid in members:
            m_rec = records_by_id[mid]
            depts.add(m_rec["dept"])
            sum_deposit = sum_deposit + m_rec["deposit"] if sum_deposit is not None and m_rec["deposit"] is not None else None
            sum_balance = sum_balance + m_rec["balance"] if sum_balance is not None and m_rec["balance"] is not None else None
            
            if not best_fname and m_rec["fname"]:
                best_fname = m_rec["fname"]
            if not best_lname and m_rec["lname"]:
                best_lname = m_rec["lname"]
            if not best_email and m_rec["email"]:
                best_email = m_rec["email"]
            if not best_phone and m_rec["phone"]:
                best_phone = m_rec["phone"]
            if not best_addr and m_rec["address"]:
                best_addr = m_rec["address"]

        touches_money = any(
            records_by_id[member][field] is None or records_by_id[member][field] != Decimal("0.00")
            for member in members for field in ("deposit", "balance")
        )
        
        # Routing Tier determination
        if is_singleton:
            tier = 1
        elif touches_money:
            tier = 3 # RULE_MONEY_007: deposits or balance forces merge to Tier 3 human review
        elif cluster_score >= 90.0:
            tier = 2 # High-confidence non-financial normalization
        else:
            tier = 3 # 75.0 - 89.9 requires controller verification

        # Insert canonical record into customers_unified
        conn.execute("""
            INSERT INTO customers_unified (
                unified_customer_id, first_name, last_name, email,
                phone, address, customer_deposit, balance_due,
                source_departments, tier
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            unified_id, best_fname, best_lname, best_email,
            best_phone, best_addr, sum_deposit, sum_balance,
            ",".join(sorted(depts)), tier
        ])

        # Insert merge_lineage record for each member
        for mid in members:
            m_rec = records_by_id[mid]
            lineage_id = f"lin_{uuid.uuid4().hex[:10]}"
            conn.execute("""
                INSERT INTO merge_lineage (
                    lineage_id, unified_customer_id, legacy_source_table,
                    legacy_customer_id, match_score, match_method,
                    status, approved_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, [
                lineage_id, unified_id, m_rec["source_table"], mid,
                cluster_score, "rapidfuzz_weighted" if not is_singleton else "direct_singleton",
                "APPROVED" if tier == 1 else "PENDING",
                "SYSTEM" if tier == 1 else None
            ])

        cluster_summaries.append({
            "unified_id": unified_id,
            "score": cluster_score,
            "tier": tier,
            "touches_money": touches_money,
            "customer_name": f"{best_fname} {best_lname}".strip(),
            "sources": [records_by_id[m] for m in members]
        })

    if advisory_pairs is not None:
        advisory_pairs.extend(
            (first, second, round(score, 2), cluster_ids[uf.find(first)] if not evidence.suffix_mismatch else None, evidence)
            for first, second, score, evidence in (guarded + uncertain)[:advice_limit]
        )

    conn.execute("UPDATE domain_signoffs SET superseded = TRUE WHERE migration_id = ?", [migration_id])
    conn.execute("DELETE FROM validation_findings WHERE migration_id = ? AND rule_id = 'RULE_FK_005_POST'", [migration_id])
    if "service" in active_names:
        # 6. Step-Order Fix for RULE_FK_005 (Errata §1.1):
        if not conn.execute("SELECT 1 FROM repair_orders LIMIT 1").fetchone():
            from app.services.materializer import materialize_raw_to_canonical
            materialize_raw_to_canonical(conn, migration_id, packs=active)

        # Remap repair_orders.legacy_customer_id to unified_customer_id
        conn.execute("""
            UPDATE repair_orders
            SET unified_customer_id = (
                SELECT ml.unified_customer_id
                FROM merge_lineage ml
                WHERE ml.legacy_customer_id = repair_orders.legacy_customer_id
                LIMIT 1
            )
        """)

        conn.execute("""
            INSERT INTO validation_findings (
                finding_id, migration_id, rule_id, domain, severity, tier, touches_money,
                entity_table, record_ref, legacy_value, expected_value, delta_amount, message
            )
            SELECT uuid(), ?, 'RULE_FK_005_POST', 'service',
                CASE WHEN ro.status = 'OPEN' THEN 'CRITICAL' ELSE 'WARNING' END,
                CASE WHEN ro.status = 'OPEN' THEN 3 ELSE 2 END,
                ro.status = 'OPEN' AND COALESCE(ro.ro_total, 0.00) <> 0.00,
                'repair_orders', ro.ro_id, ro.legacy_customer_id, 'Valid unified customer ID',
                CASE WHEN ro.status = 'OPEN' THEN ro.ro_total ELSE 0.00 END,
                'Repair order has no customer link after deduplication.'
            FROM repair_orders ro
            LEFT JOIN customers_unified u ON ro.unified_customer_id = u.unified_customer_id
            WHERE u.unified_customer_id IS NULL
              AND NOT (
                  (ro.legacy_customer_id IS NULL OR trim(ro.legacy_customer_id) = '')
                  AND UPPER(COALESCE(ro.status, '')) <> 'OPEN'
                  AND EXISTS (
                      SELECT 1 FROM inventory_units iu
                      WHERE iu.vin = ro.vin AND UPPER(COALESCE(iu.status, '')) = 'IN_RECON'
                  )
              )
        """, [migration_id])
        conn.execute("""
            UPDATE repair_orders SET tier = 3 WHERE ro_id IN (
                SELECT record_ref FROM validation_findings
                WHERE migration_id = ? AND rule_id = 'RULE_FK_005_POST' AND tier = 3
            )
        """, [migration_id])
        post_unlinked_count = conn.execute("""
            SELECT COUNT(*) FROM validation_findings
            WHERE migration_id = ? AND rule_id = 'RULE_FK_005_POST' AND tier = 3
        """, [migration_id]).fetchone()[0]
    else:
        post_unlinked_count = 0
    conn.execute("""
        UPDATE migrations SET current_step = 5,
            stale_from_step = CASE WHEN stale_from_step IS NOT NULL THEN 6 END
        WHERE migration_id = ?
    """, [migration_id])

    return {
        "migration_id": migration_id,
        "total_source_records": len(raw_records),
        "total_unified_customers": len(clusters_by_root),
        "clusters_formed": len([c for c in cluster_summaries if len(c["sources"]) > 1]),
        "tier2_clusters": len([c for c in cluster_summaries if c["tier"] == 2]),
        "tier3_clusters": len([c for c in cluster_summaries if c["tier"] == 3]),
        "post_unlinked_open_ros": post_unlinked_count,
        "clusters": cluster_summaries
    }
