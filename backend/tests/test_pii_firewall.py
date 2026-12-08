import pytest
import json
import duckdb
from app.services.ingestion import ingest_synthetic_bundle
from app.services.masking import (
    build_masked_table_profile,
    collect_raw_pii_set,
    assert_no_pii_in_payload,
    PIILeakageBlockedError
)
from app.db.duckdb_manager import get_workspace_db, close_workspace_db

def test_pii_firewall_zero_leakage():
    migration_id = "test_pii_mig_01"
    conn = get_workspace_db(migration_id)
    
    # 1. Ingest synthetic legacy exports
    staged = ingest_synthetic_bundle(migration_id)
    assert len(staged) >= 6
    
    # 2. Collect real customer PII tokens
    raw_pii_set = collect_raw_pii_set(conn)
    assert len(raw_pii_set) > 0, "Should have extracted real customer PII tokens from staging"
    
    # Verify sample known tokens exist in raw_pii_set
    # (e.g. customer first/last names, phone substrings, email usernames)
    
    # 3. Build masked profiles for all staged tables
    profiles = []
    for s in staged:
        profile = build_masked_table_profile(conn, s["table_name"])
        profiles.append(profile.model_dump())
    
    # 4. Assert zero PII tokens appear in outbound masked profile JSON
    payload_json = json.dumps(profiles)
    assert assert_no_pii_in_payload(payload_json, raw_pii_set) is True

    # 5. Intentional leak injection test: Verify firewall detects and blocks contaminated payloads
    sample_pii_token = next(iter(raw_pii_set))
    contaminated_payload = {
        "table_name": "raw_customers_sales",
        "leaked_sample": f"Customer name was {sample_pii_token}"
    }
    
    with pytest.raises(PIILeakageBlockedError) as exc_info:
        assert_no_pii_in_payload(contaminated_payload, raw_pii_set)
    
    assert sample_pii_token not in str(exc_info.value)
    assert "prohibited raw token" in str(exc_info.value)
    
    # Cleanup
    close_workspace_db(migration_id)


@pytest.mark.asyncio
async def test_live_tool_loop_checks_the_complete_request_on_every_turn(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    import anthropic
    from anthropic.types import ToolUseBlock

    from app.config import settings
    from app.services import ai_mapper

    mid = "test_live_privacy_firewall"
    conn = get_workspace_db(mid)
    conn.execute("CREATE TABLE raw_customers_sales (CST_FNAME VARCHAR)")
    conn.execute("INSERT INTO raw_customers_sales VALUES ('PrivateName')")
    checked = []
    verify = ai_mapper.assert_no_pii_in_payload

    def observe(payload, raw_tokens):
        if isinstance(payload, dict) and "messages" in payload:
            checked.append(json.loads(json.dumps(payload)))
        return verify(payload, raw_tokens)

    tool_result = ToolUseBlock(
        type="tool_use", id="test-tool", name="get_star_target_schema", input={"entity_name": "customers_unified"},
    )
    contaminated_result = ToolUseBlock(
        type="tool_use", id="test-leak", name="get_star_target_schema", input={"entity_name": "PrivateName"},
    )
    outbound = AsyncMock(side_effect=[
        SimpleNamespace(content=[tool_result]), SimpleNamespace(content=[contaminated_result]),
    ])
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=outbound))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only-credential")
    monkeypatch.setattr(ai_mapper, "assert_no_pii_in_payload", observe)
    try:
        _, fallback = await ai_mapper.map_single_table(conn, mid, "raw_customers_sales", {"privatename"})
        captured = [json.loads(payload) for (payload,) in conn.execute(
            "SELECT request_json FROM mapping_outbound_requests ORDER BY turn"
        ).fetchall()]
    finally:
        close_workspace_db(mid)

    assert fallback
    assert outbound.await_count == 2
    assert len(checked) == 3
    assert all({"tools", "messages", "model"} <= request.keys() for request in checked)
    assert all("PrivateName" not in json.dumps(request) for request in checked[:2])
    assert "PrivateName" in json.dumps(checked[2])
    assert captured == checked[:2]
    assert all({"system", "messages", "tools"} <= request.keys() for request in captured)


@pytest.mark.asyncio
async def test_live_profile_aliases_are_sent_only_as_tool_data(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    import anthropic
    from anthropic.types import ToolUseBlock

    from app.config import settings
    from app.services.ai_mapper import map_single_table

    mid = "test_live_metadata_aliases"
    table = "raw_customers_sales"
    original = "SOURCE<HEADER>"
    alias = "SOURCE_HEADER_"
    conn = get_workspace_db(mid)
    conn.execute(f'CREATE TABLE {table} ("{original}" VARCHAR)')
    conn.execute(f'INSERT INTO {table} VALUES (?)', ["PrivateName"])
    conn.execute(
        "UPDATE migrations SET domains_confirmed = TRUE, active_domains = '[\"core\"]' WHERE migration_id = ?",
        [mid],
    )
    profile = ToolUseBlock(type="tool_use", id="profile", name="get_masked_table_profile", input={})
    proposal = ToolUseBlock(type="tool_use", id="submit", name="submit_mapping_proposal", input={
        "legacy_table": table, "quarantined": [], "mappings": [{
            "legacy_table": table, "legacy_column": alias, "target_table": "customers_unified",
            "target_column": "first_name", "confidence": 0.9, "reasoning": "Customer name field.",
            "transform_hint": "none",
        }],
    })
    repeated = proposal.model_copy(deep=True)
    repeated.input["mappings"].append({**proposal.input["mappings"][0], "target_column": "last_name"})
    outbound = AsyncMock(side_effect=[
        SimpleNamespace(content=[profile]), SimpleNamespace(content=[repeated]),
        SimpleNamespace(content=[proposal]), ConnectionError("Offline"),
    ])
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=outbound))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only-credential")
    try:
        result, used_fallback = await map_single_table(conn, mid, table, {"privatename"})
        assert not used_fallback
        assert result.mappings[0].legacy_column == original
        first, second, third = [call.kwargs for call in outbound.await_args_list]
        assert json.loads(third["messages"][-1]["content"][0]["content"])["accepted"] is False
        from httpx import AsyncClient, ASGITransport
        from app.main import app

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            login = await client.post("/api/auth/login", json={"role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD})
            assert login.status_code == 200
            response = await client.get(f"/api/profile/{mid}")
            assert response.status_code == 200
            assert [item["request"] for item in response.json()["outbound_requests"]] == [first, second, third]
        assert alias not in json.dumps(first)
        tool_data = second["messages"][-1]["content"][0]
        assert tool_data["type"] == "tool_result"
        assert json.loads(tool_data["content"])["columns"][0]["column_name"] == alias
        assert "PrivateName" not in json.dumps(second)
        _, after_disconnect = await map_single_table(conn, mid, table, {"privatename"})
        assert after_disconnect
    finally:
        close_workspace_db(mid)
