import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import anthropic
from anthropic.types import ToolUseBlock
from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.main import app
from app.services.column_suggester import NAME_REGEX, suggest_custom_column
from app.services.masking import assert_no_pii_in_payload, collect_raw_pii_set


@pytest.fixture
def workspace():
    mid = "test-column-suggester"
    try:
        conn = get_workspace_db(mid)
        conn.execute(
            "UPDATE migrations SET current_step = 4, domains_confirmed = TRUE, active_domains = '[\"core\",\"service\"]' WHERE migration_id = ?",
            [mid],
        )
        yield mid, conn
    finally:
        close_workspace_db(mid)


def _insert_quarantine(conn, mid: str, qid: str, table: str, column: str, *, status: str = "QUARANTINED", target: str | None = None):
    conn.execute(
        """
        INSERT INTO quarantined_columns (
            quarantine_id, migration_id, legacy_table, legacy_column,
            reason, sample_pattern, null_rate, resolution_status, resolved_target
        ) VALUES (?, ?, ?, ?, 'Unmapped column', '[PATTERN: TEXT]', 0.12, ?, ?)
        """,
        [qid, mid, table, column, status, target],
    )


@pytest.mark.asyncio
async def test_fallback_produces_valid_non_reserved_non_colliding_name(workspace, monkeypatch):
    mid, conn = workspace
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    conn.execute("CREATE TABLE raw_repair_orders (_raw_row_num INT, \"99_BAY_NOTE\" VARCHAR, \"VIN\" VARCHAR, \"SHOP_AMT\" VARCHAR, \"MISC_FLAG\" VARCHAR)")
    conn.execute("INSERT INTO raw_repair_orders VALUES (1, 'Bay note', '1HGBH41JXMN109186', '45.00', 'Y')")

    _insert_quarantine(conn, mid, "q-digit", "raw_repair_orders", "99_BAY_NOTE")
    _insert_quarantine(conn, mid, "q-reserved", "raw_repair_orders", "VIN")
    _insert_quarantine(conn, mid, "q-existing", "raw_repair_orders", "OLD_CUSTOM", status="MAPPED_CUSTOM", target="misc_flag")
    _insert_quarantine(conn, mid, "q-collide", "raw_repair_orders", "MISC_FLAG")
    _insert_quarantine(conn, mid, "q-money", "raw_repair_orders", "SHOP_AMT")

    digit = await suggest_custom_column(conn, mid, "q-digit")
    assert digit.source == "deterministic"
    assert NAME_REGEX.fullmatch(digit.suggested_name)
    assert digit.suggested_name == "legacy_99_bay_note"
    assert digit.suggested_type == "text"
    assert not digit.looks_like_money

    reserved = await suggest_custom_column(conn, mid, "q-reserved")
    assert reserved.source == "deterministic"
    assert reserved.suggested_name == "vin_custom"

    colliding = await suggest_custom_column(conn, mid, "q-collide")
    assert colliding.source == "deterministic"
    assert colliding.suggested_name != "misc_flag"
    assert NAME_REGEX.fullmatch(colliding.suggested_name)

    money = await suggest_custom_column(conn, mid, "q-money")
    assert money.source == "deterministic"
    assert money.suggested_type == "decimal"
    assert money.looks_like_money is True


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_name", ["Bad-Name", "vin", "source_row", "already_taken"])
async def test_invalid_ai_output_falls_back_to_deterministic(workspace, monkeypatch, bad_name):
    mid, conn = workspace
    conn.execute("CREATE TABLE raw_repair_orders (_raw_row_num INT, DEALER_TAG VARCHAR)")
    conn.execute("INSERT INTO raw_repair_orders VALUES (1, 'VIP')")
    _insert_quarantine(conn, mid, "q-taken", "raw_repair_orders", "TAKEN", status="MAPPED_CUSTOM", target="already_taken")
    _insert_quarantine(conn, mid, "q-test", "raw_repair_orders", "DEALER_TAG")

    block = ToolUseBlock(
        type="tool_use",
        id="suggest-1",
        name="suggest_custom_column",
        input={
            "suggested_name": bad_name,
            "suggested_type": "text",
            "description": "Dealer-specific tag stored on repair orders.",
            "looks_like_money": False,
            "confidence": 0.9,
        },
    )
    send = AsyncMock(return_value=SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=10, output_tokens=10), stop_reason="tool_use"))
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=send))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_COLUMN_SUGGEST_ENABLED", True)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")

    result = await suggest_custom_column(conn, mid, "q-test")
    assert result.source == "deterministic"
    assert result.suggested_name == "dealer_tag"


@pytest.mark.asyncio
async def test_live_ai_suggestion_sends_no_pii_and_caches_per_quarantine_id(workspace, monkeypatch):
    mid, conn = workspace
    conn.execute("CREATE TABLE raw_customers_sales (_raw_row_num INT, FNAME VARCHAR, E_MAIL VARCHAR, HPHONE VARCHAR, EXTRA_TIER VARCHAR)")
    conn.execute("INSERT INTO raw_customers_sales VALUES (1, 'CanaryAlice', 'canaryalice@example.invalid', '5558675309', 'GOLD')")
    _insert_quarantine(conn, mid, "q-live", "raw_customers_sales", "EXTRA_TIER")

    block = ToolUseBlock(
        type="tool_use",
        id="suggest-live",
        name="suggest_custom_column",
        input={
            "suggested_name": "loyalty_tier",
            "suggested_type": "text",
            "description": "Legacy dealership customer loyalty tier code.",
            "looks_like_money": False,
            "confidence": 0.92,
        },
    )
    send = AsyncMock(return_value=SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=20, output_tokens=15), stop_reason="tool_use"))
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=send))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_COLUMN_SUGGEST_ENABLED", True)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")

    first = await suggest_custom_column(conn, mid, "q-live")
    assert first.source == "live"
    assert first.suggested_name == "loyalty_tier"
    assert send.await_count == 1

    raw_pii = collect_raw_pii_set(conn)
    assert "canaryalice" in raw_pii
    outbound = json.dumps(send.await_args.kwargs)
    assert assert_no_pii_in_payload(outbound, raw_pii) is True
    assert "GOLD" not in outbound

    second = await suggest_custom_column(conn, mid, "q-live")
    assert second == first
    assert send.await_count == 1


def test_suggest_endpoint_rbac_404_and_read_only(workspace, monkeypatch):
    mid, conn = workspace
    monkeypatch.setattr(settings, "AI_MODE", "cached")
    conn.execute("CREATE TABLE raw_repair_orders (_raw_row_num INT, OLD_BAY_NOTE_99 VARCHAR)")
    conn.execute("INSERT INTO raw_repair_orders VALUES (1, 'Bay 3')")
    _insert_quarantine(conn, mid, "q-ro", "raw_repair_orders", "OLD_BAY_NOTE_99")

    with TestClient(app) as client:
        viewer_login = client.post("/api/auth/login", json={"role": "viewer", "password": settings.DEMO_VIEWER_PASSWORD})
        assert viewer_login.status_code == 200
        client.headers["X-CSRF-Token"] = viewer_login.headers["X-CSRF-Token"]
        forbidden = client.post(f"/api/mapping/{mid}/quarantine/q-ro/suggest")
        assert forbidden.status_code == 403

        spec_login = client.post("/api/auth/login", json={"role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD})
        assert spec_login.status_code == 200
        client.headers["X-CSRF-Token"] = spec_login.headers["X-CSRF-Token"]

        missing = client.post(f"/api/mapping/{mid}/quarantine/does-not-exist/suggest")
        assert missing.status_code == 404

        ok = client.post(f"/api/mapping/{mid}/quarantine/q-ro/suggest")
        assert ok.status_code == 200
        data = ok.json()
        assert data["suggested_name"] == "old_bay_note_99"
        assert data["source"] == "deterministic"

    row = conn.execute(
        "SELECT resolution_status, resolved_target FROM quarantined_columns WHERE migration_id = ? AND quarantine_id = ?",
        [mid, "q-ro"],
    ).fetchone()
    assert row == ("QUARANTINED", None)
    mig = conn.execute("SELECT current_step, stale_from_step FROM migrations WHERE migration_id = ?", [mid]).fetchone()
    assert mig == (4, None)
