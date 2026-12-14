"""Count measurable workflow outcomes from a single migration audit trail."""

from app.services.materializer import quote_identifier


def workflow_metrics(conn, migration_id):
    tables = conn.execute("""
        SELECT table_name FROM information_schema.tables WHERE starts_with(table_name, 'raw_')
    """).fetchall()
    rows = sum(conn.execute(f"SELECT COUNT(*) FROM {quote_identifier(name)}").fetchone()[0] for (name,) in tables)
    automatic = conn.execute("""
        SELECT COUNT(*) FROM (
            SELECT DISTINCT entity_table, record_ref FROM reconciliation_ledger
            WHERE migration_id = ? AND tier = 1 AND NOT superseded AND action = 'AUTO_APPLY_STAGING'
        ) automatic
    """, [migration_id]).fetchone()[0]
    touches, decided_tier3, escalations_with_change = conn.execute("""
        SELECT count(*), count(*) FILTER (WHERE r.tier = 3),
            count(*) FILTER (WHERE r.tier = 3 AND r.decision IS NOT NULL AND (
                r.status = 'REJECTED' OR EXISTS (
                    SELECT 1 FROM reconciliation_ledger l
                    WHERE l.migration_id = r.migration_id AND NOT l.superseded
                      AND l.review_id = r.review_id
                      AND l.action = 'APPROVED_WITH_ADJUSTMENT'
                )
            ))
        FROM review_queue r
        WHERE r.migration_id = ? AND r.status IN ('APPROVED', 'REJECTED')
    """, [migration_id]).fetchone()
    assisted, measured, grounded, followups, overrides, seconds = conn.execute("""
        SELECT count(*),
            count(*) FILTER (WHERE CAST(json_extract(a.advice_json, '$.generated_number_count') AS INT) > 0),
            count(*) FILTER (WHERE CAST(json_extract(a.advice_json, '$.generated_numbers_grounded') AS BOOL)),
            count(*) FILTER (WHERE r.decided_at >= a.shown_at),
            count(*) FILTER (WHERE r.decided_at >= a.shown_at AND (
                (a.resolution IN ('accept_calculated_total','acknowledge_warning') AND r.decision = 'REJECTED')
                OR (a.resolution = 'hold_for_source_correction' AND r.decision = 'APPROVED'
                    AND EXISTS (SELECT 1 FROM reconciliation_ledger l
                        WHERE l.migration_id = r.migration_id AND NOT l.superseded
                          AND l.review_id = r.review_id
                          AND l.action = 'APPROVED_WITH_ADJUSTMENT'))
            )),
            avg(epoch(r.decided_at - a.shown_at)) FILTER (WHERE r.decided_at >= a.shown_at)
        FROM review_assistance_runs a JOIN review_queue r USING (review_id)
        WHERE a.migration_id = ? AND r.status <> 'SUPERSEDED'
    """, [migration_id]).fetchone()
    cache_hits, cache_misses = conn.execute("""
        SELECT count(*) FILTER (WHERE stop_reason = 'cache_hit' AND skipped_ai_call),
               count(*) FILTER (WHERE stop_reason = 'cache_miss')
        FROM mapping_runs WHERE migration_id = ?
    """, [migration_id]).fetchone()
    return {
        "mapping_cache_hits": cache_hits, "mapping_cache_misses": cache_misses,
        "source_rows": rows, "auto_applied_records": automatic, "human_decisions": touches,
        "automation_rate": automatic / rows if rows else None,
        "human_touches_per_100_records": touches * 100 / rows if rows else None,
        "decided_tier3": decided_tier3,
        "escalation_precision": escalations_with_change / decided_tier3 if decided_tier3 else None,
        "assistance_requests": assisted, "number_grounding_rate": grounded / measured if measured else None,
        "assisted_decisions": followups, "assistance_override_rate": overrides / followups if followups else None,
        "mean_seconds_after_assistance": seconds,
    }
