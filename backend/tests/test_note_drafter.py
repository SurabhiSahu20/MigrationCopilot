import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import anthropic
from anthropic.types import ToolUseBlock
from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.main import app
from app.services.masking import assert_no_pii_in_payload, collect_raw_pii_set
from app.services.note_drafter import draft_decision_note
from app.services.reviewer_assist import numbers_grounded


@pytest.fixture
def workspace():
    mid = "test-note-drafter"
    try:
        conn = get_workspace_db(mid)
        conn.execute("UPDATE migrations SET current_step = 6, domains_confirmed = TRUE WHERE migration_id = ?", [mid])
        yield mid, conn
    finally:
        close_workspace_db(mid)


def _seed_ro_item(conn, mid: str, review_id: str = "rev-ro-1", *, status: str = "PENDING"):
    conn.execute("INSERT OR REPLACE INTO repair_orders (ro_id, vin, status, ro_total) VALUES ('RO-77', '', 'OPEN', 125.50)")
    conn.execute("INSERT OR REPLACE INTO ro_lines (ro_line_id, ro_id, line_number, line_total) VALUES ('LN-77-1', 'RO-77', 1, 120.00)")
    conn.execute(
        """
        INSERT INTO review_queue (
            review_id, migration_id, tier, item_type, domain, entity_table,
            record_ref, rule_id, touches_money, legacy_payload_json, proposed_payload_json, dollar_delta, status
        ) VALUES (?, ?, 3, 'FINANCIAL_DISCREPANCY', 'service', 'repair_orders', 'RO-77', 'RULE_RO_003', TRUE, '{}', '{}', 5.50, ?)
        """,
        [review_id, mid, status],
    )


@pytest.mark.asyncio
async def test_fallback_note_for_ro_003_and_gl_hold_are_grounded(workspace, monkeypatch):
    mid, conn = workspace
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    _seed_ro_item(conn, mid)

    ro_draft = await draft_decision_note(
        conn, mid, "rev-ro-1",
        item_type="FINANCIAL_DISCREPANCY", table="repair_orders", ref="RO-77",
        rule="RULE_RO_003", tier=3, touches_money=True, decision="APPROVED",
    )
    assert ro_draft.source == "deterministic"
    assert ro_draft.numbers_grounded is True
    assert "120.00" in ro_draft.note and "125.50" in ro_draft.note
    assert numbers_grounded(ro_draft.note, ["125.50", "120.00"])

    gl_draft = await draft_decision_note(
        conn, mid, "rev-gl-1",
        item_type="FINANCIAL_DISCREPANCY", table="gl_journals", ref="JRNL-1",
        rule="RULE_GL_004", tier=3, touches_money=True, decision="APPROVED",
        action_type="HOLD_FOR_SOURCE_CORRECTION",
    )
    assert gl_draft.source == "deterministic"
    assert gl_draft.numbers_grounded is True
    assert "Holding this journal" in gl_draft.note
    assert numbers_grounded(gl_draft.note, [])


@pytest.mark.asyncio
async def test_live_note_substitutes_placeholders_and_blocks_pii(workspace, monkeypatch):
    mid, conn = workspace
    conn.execute("CREATE TABLE raw_customers_sales (FNAME VARCHAR, E_MAIL VARCHAR)")
    conn.execute("INSERT INTO raw_customers_sales VALUES ('CanaryBob', 'canarybob@example.invalid')")
    _seed_ro_item(conn, mid)

    block = ToolUseBlock(
        type="tool_use",
        id="draft-1",
        name="draft_decision_note",
        input={"note": "Accepted calculated total of [expected] after verifying lines against source header [observed]."},
    )
    send = AsyncMock(return_value=SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=15, output_tokens=20), stop_reason="tool_use"))
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=send))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_NOTE_DRAFT_ENABLED", True)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")

    draft = await draft_decision_note(
        conn, mid, "rev-ro-1",
        item_type="FINANCIAL_DISCREPANCY", table="repair_orders", ref="RO-77",
        rule="RULE_RO_003", tier=3, touches_money=True, decision="APPROVED",
    )
    assert draft.source == "live"
    assert draft.numbers_grounded is True
    assert "120.00" in draft.note and "125.50" in draft.note

    raw_pii = collect_raw_pii_set(conn)
    outbound = json.dumps(send.await_args.kwargs)
    assert assert_no_pii_in_payload(outbound, raw_pii) is True
    assert "RO-77" not in outbound


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rule", "table", "ref", "bad_note"),
    [
        ("RULE_RO_003", "repair_orders", "RO-77", "Approved adjustment of 999.00 after reviewing the source repair order."),
        ("RULE_GL_004", "gl_journals", "JRNL-1", "Accepted [expected] total even though [observed] was never substituted."),
        ("RULE_RO_003", "repair_orders", "RO-77", "Approved this order for customer CanaryBob after checking source totals."),
    ],
)
async def test_invalid_ai_note_falls_back_to_deterministic(workspace, monkeypatch, rule, table, ref, bad_note):
    mid, conn = workspace
    conn.execute("CREATE TABLE raw_customers_sales (FNAME VARCHAR)")
    conn.execute("INSERT INTO raw_customers_sales VALUES ('CanaryBob')")
    _seed_ro_item(conn, mid)

    block = ToolUseBlock(type="tool_use", id="draft-bad", name="draft_decision_note", input={"note": bad_note})
    send = AsyncMock(return_value=SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=15, output_tokens=20), stop_reason="tool_use"))
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=send))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_NOTE_DRAFT_ENABLED", True)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")

    draft = await draft_decision_note(
        conn, mid, "rev-ro-1",
        item_type="FINANCIAL_DISCREPANCY", table=table, ref=ref,
        rule=rule, tier=3, touches_money=True, decision="APPROVED",
    )
    assert draft.source == "deterministic"
    assert draft.numbers_grounded is True


def test_draft_note_endpoint_404_for_non_pending_and_read_only(workspace, monkeypatch):
    mid, conn = workspace
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    _seed_ro_item(conn, mid, review_id="rev-pending", status="PENDING")
    _seed_ro_item(conn, mid, review_id="rev-done", status="APPROVED")

    with TestClient(app) as client:
        viewer = client.post("/api/auth/login", json={"role": "viewer", "password": settings.DEMO_VIEWER_PASSWORD})
        assert viewer.status_code == 200
        client.headers["X-CSRF-Token"] = viewer.headers["X-CSRF-Token"]
        assert client.post(f"/api/review/{mid}/rev-pending/draft-note", json={"decision": "APPROVED"}).status_code == 403

        ctrl = client.post("/api/auth/login", json={"role": "controller", "password": settings.DEMO_CONTROLLER_PASSWORD})
        assert ctrl.status_code == 200
        client.headers["X-CSRF-Token"] = ctrl.headers["X-CSRF-Token"]

        assert client.post(f"/api/review/{mid}/rev-done/draft-note", json={"decision": "APPROVED"}).status_code == 404
        assert client.post(f"/api/review/{mid}/missing-id/draft-note", json={"decision": "APPROVED"}).status_code == 404

        ok = client.post(f"/api/review/{mid}/rev-pending/draft-note", json={"decision": "APPROVED"})
        assert ok.status_code == 200
        payload = ok.json()
        assert payload["source"] == "deterministic"
        assert payload["numbers_grounded"] is True
        assert "120.00" in payload["note"]

    row = conn.execute(
        "SELECT status, decision_note FROM review_queue WHERE migration_id = ? AND review_id = 'rev-pending'",
        [mid],
    ).fetchone()
    assert row == ("PENDING", None)
    assert conn.execute("SELECT COUNT(*) FROM reconciliation_ledger").fetchone() == (0,)
    assert conn.execute("SELECT ro_total FROM repair_orders WHERE ro_id = 'RO-77'").fetchone() == (Decimal("125.50"),)
