"""Customer deduplication and merge lineage endpoints."""

from typing import Optional
import asyncio
from uuid import uuid4

from app.config import settings
from app.services.duplicate_adjudicator import DuplicatePairAdvice, adjudicate, local_advice
from app.services.ai_provider import live_available, workspace_can_use_provider
from app.services.masking import collect_raw_pii_set
from fastapi import APIRouter, Depends, HTTPException, Query
from app.auth import DATA_ROLES, require_role
from app.models.api import DedupClustersResponse, DedupResponse
from app.models.auth import User
from app.services.workspace import active_workspace, require_writable_workspace
from app.services.dedup import run_customer_deduplication

router = APIRouter(prefix="/api/dedup", tags=["Deduplication"])

@router.post("/{migration_id}/run", response_model=DedupResponse, response_model_exclude_unset=True)
async def run_dedup(
    migration_id: str,
    user: User = Depends(require_role(["specialist", "controller", "admin"]))
):
    """Execute rapidfuzz cross-department deduplication across Sales, Service, and Accounting."""
    conn = active_workspace(migration_id)
    require_writable_workspace(conn, migration_id)
    step = conn.execute("SELECT current_step FROM migrations").fetchone()[0]
    if step < 4 or step >= 6:
        raise HTTPException(409, "Run validation before deduplication.")
    raw_count = conn.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_name LIKE 'raw_customers_%'").fetchone()[0]
    if raw_count == 0:
        raise HTTPException(status_code=400, detail="No staged customer tables found. Please ingest files first.")
    
    pairs = []
    run_id = str(uuid4())
    result = run_customer_deduplication(conn, migration_id, advisory_pairs=pairs)
    conn.execute("UPDATE migrations SET dedup_run_id = ? WHERE migration_id = ?", [run_id, migration_id])
    conn.execute("DELETE FROM duplicate_advice WHERE migration_id = ?", [migration_id])
    if pairs:
        live = (
            settings.AI_ADJUDICATION_ENABLED and settings.AI_MODE == "live"
            and live_available() and workspace_can_use_provider(conn, migration_id)
        )
        raw_tokens = collect_raw_pii_set(conn) if live else set()

        async def advise(evidence, index):
            if live and index < settings.AI_ADJUDICATION_LIMIT:
                return await adjudicate(evidence, raw_tokens, workspace=(conn, migration_id))
            return local_advice(evidence)

        results = await asyncio.gather(*(advise(pair[-1], index) for index, pair in enumerate(pairs)))
        current, generation = conn.execute("SELECT current_step, CAST(dedup_run_id AS VARCHAR) FROM migrations").fetchone()
        if current in (5, 6) and generation == run_id:
            recommendations = []
            for (first, second, score, cluster, evidence), (advice, source) in zip(pairs, results):
                row = DuplicatePairAdvice(first_id=first, second_id=second, score=score, proposed_cluster=cluster,
                                          evidence=evidence, source=source, recommendation=advice)
                recommendations.append((migration_id, cluster or "", row.model_dump_json()))
            conn.executemany("INSERT INTO duplicate_advice VALUES (?, ?, ?)", recommendations)
    return result

@router.get("/{migration_id}/clusters", response_model=DedupClustersResponse, response_model_exclude_unset=True)
async def get_clusters(
    migration_id: str,
    tier: Optional[int] = Query(None),
    user: User = Depends(require_role(DATA_ROLES))
):
    """Retrieve deduplicated customer clusters with match score and survivorship details."""
    conn = active_workspace(migration_id)
    query = """
        SELECT 
            u.unified_customer_id,
            u.first_name,
            u.last_name,
            u.email,
            u.phone,
            u.address,
            u.customer_deposit,
            u.balance_due,
            u.source_departments,
            u.tier,
            COUNT(ml.lineage_id) as member_count,
            AVG(ml.match_score) as avg_score
        FROM customers_unified u
        JOIN merge_lineage ml ON u.unified_customer_id = ml.unified_customer_id
        WHERE 1=1
    """
    params = []
    if tier is not None:
        query += " AND u.tier = ?"
        params.append(tier)
        
    query += " GROUP BY u.unified_customer_id, u.first_name, u.last_name, u.email, u.phone, u.address, u.customer_deposit, u.balance_due, u.source_departments, u.tier HAVING COUNT(ml.lineage_id) > 1 ORDER BY u.tier DESC, avg_score DESC"
    
    rows = conn.execute(query, params).fetchall()
    clusters = []
    for r in rows:
        uid = r[0]
        # Fetch members for this cluster
        members = conn.execute("""
            SELECT legacy_source_table, legacy_customer_id, match_score, match_method, status
            FROM merge_lineage
            WHERE unified_customer_id = ?
        """, [uid]).fetchall()
        
        clusters.append({
            "unified_id": uid,
            "name": f"{r[1]} {r[2]}".strip(),
            "email": r[3],
            "phone": r[4],
            "address": r[5],
            "customer_deposit": str(r[6]) if r[6] is not None else None,
            "balance_due": str(r[7]) if r[7] is not None else None,
            "source_departments": r[8],
            "tier": r[9],
            "member_count": r[10],
            "score": round(float(r[11] or 100.0), 2),
            "touches_money": bool(r[6] or r[7]),
            "sources": [
                {
                    "source_table": m[0],
                    "legacy_id": m[1],
                    "match_score": float(m[2]),
                    "status": m[4]
                }
                for m in members
            ]
        })
        
    advice = []
    if conn.execute("SELECT current_step FROM migrations").fetchone()[0] >= 5:
        for (payload,) in conn.execute(
            "SELECT advice_json FROM duplicate_advice WHERE migration_id = ? ORDER BY rowid", [migration_id]
        ).fetchall():
            try:
                advice.append(DuplicatePairAdvice.model_validate_json(payload))
            except ValueError:
                continue  # Older runs stored cluster-level advice. Re-run to see pair evidence.
    return {
        "migration_id": migration_id,
        "cluster_count": len(clusters),
        "clusters": clusters,
        "advice": advice,
    }

@router.get("/{migration_id}/lineage")
async def get_lineage(
    migration_id: str,
    user: User = Depends(require_role(DATA_ROLES))
):
    """Retrieve full audit-proof merge lineage tracking old legacy IDs to unified IDs."""
    conn = active_workspace(migration_id)
    rows = conn.execute("""
        SELECT lineage_id, unified_customer_id, legacy_source_table, legacy_customer_id, match_score, match_method, status, approved_by
        FROM merge_lineage
        ORDER BY unified_customer_id, legacy_customer_id
    """).fetchall()
    
    lineage = [
        {
            "lineage_id": r[0],
            "unified_customer_id": r[1],
            "legacy_source_table": r[2],
            "legacy_customer_id": r[3],
            "match_score": float(r[4]),
            "match_method": r[5],
            "status": r[6],
            "approved_by": r[7]
        }
        for r in rows
    ]
    return {
        "migration_id": migration_id,
        "count": len(lineage),
        "lineage": lineage
    }
