import asyncio
from contextlib import closing
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from anthropic.types import ToolUseBlock

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.services import ai_mapper, ai_provider, gemini_transport, mapping_cache
from app.services.mapping_cache import MappingCacheKey, SQLiteMappingCache, account_scope
from app.services.operational_metrics import workflow_metrics
from app.synthetic.mapping_benchmark import telemetry


SOURCE = "raw_customers_sales"
ACCOUNT = "cache-test-account"
CANARY = "PrivateRowCanary"


def profile_block():
    return {"type": "tool_use", "id": "tool-profile", "name": "get_masked_table_profile", "input": {}}


def submission():
    return {
        "type": "tool_use", "id": "tool-submit", "name": "submit_mapping_proposal",
        "input": {
            "legacy_table": SOURCE,
            "mappings": [
                {"legacy_table": SOURCE, "legacy_column": header, "target_table": "customers_unified",
                 "target_column": target, "confidence": 0.99, "reasoning": "Provider column explanation."}
                for header, target in (("QXZ", "first_name"), ("AMX", "customer_deposit"))
            ],
            "quarantined": [],
        },
    }


@pytest.fixture
def live_cache(tmp_path, monkeypatch):
    import anthropic

    monkeypatch.setattr(ai_provider, "cache_runtime", mapping_cache.MappingCacheRuntime())
    path = tmp_path / "schema-cache.sqlite3"
    for name, value in {
        "AI_MODE": "live", "AI_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "test-only-token",
        "AI_MAPPING_VARIANT": "S3", "AI_MAPPING_CACHE_ENABLED": True,
        "AI_MAPPING_CACHE_PATH": str(path), "AI_MAPPING_CACHE_SHARED": False, "AI_RECORD_SYNTHETIC": False,
    }.items():
        monkeypatch.setattr(settings, name, value)

    def answer(**request):
        block = profile_block() if len(request["messages"]) == 1 else submission()
        return SimpleNamespace(content=[ToolUseBlock.model_validate(block)], stop_reason="tool_use",
                               usage=SimpleNamespace(input_tokens=17, output_tokens=5))

    create = AsyncMock(side_effect=answer)
    monkeypatch.setattr(anthropic, "AsyncAnthropic", lambda **_: SimpleNamespace(messages=SimpleNamespace(create=create)))
    return path, create


@pytest.fixture
def workspace():
    created = []

    def open_workspace(mid):
        conn = get_workspace_db(mid)
        created.append(mid)
        conn.execute(f"CREATE TABLE {SOURCE} (QXZ VARCHAR, AMX VARCHAR)")
        conn.execute(f"INSERT INTO {SOURCE} VALUES (?, '4.25')", [CANARY])
        conn.execute("UPDATE migrations SET domains_confirmed = TRUE, active_domains = '[\"core\"]'")
        return conn

    yield open_workspace
    for mid in created:
        close_workspace_db(mid)


async def run_mapping(workspace, mid, account=ACCOUNT, **options):
    return await ai_mapper.run_ai_mapping_all_tables(
        workspace, mid, hybrid=options.pop("hybrid", True), auto_confirm=True,
        cache_account_id=account, **options,
    )


def budget(conn):
    return conn.execute("SELECT ai_calls, ai_reserved_tokens, ai_reserved_usd FROM migrations").fetchone()


@pytest.mark.asyncio
async def test_disk_cache_survives_workspaces_without_consuming_budget(live_cache, workspace):
    path, provider = live_cache
    first = workspace("MIG-CACHE-FIRST")
    result = await run_mapping(first, "MIG-CACHE-FIRST")
    assert not result["ai_fallback_mode"] and provider.await_count == 2
    assert budget(first)[0] == 2
    assert workflow_metrics(first, "MIG-CACHE-FIRST")["mapping_cache_misses"] == 2

    before = budget(first)
    await run_mapping(first, "MIG-CACHE-FIRST")
    assert provider.await_count == 2 and budget(first) == before
    close_workspace_db("MIG-CACHE-FIRST")

    second = workspace("MIG-CACHE-SECOND")
    result = await run_mapping(second, "MIG-CACHE-SECOND")
    assert provider.await_count == 2 and budget(second) == (0, 0, 0)
    assert not result["ai_fallback_mode"]
    assert {row["target_column"]: row["status"] for row in result["proposals"]} == {
        "first_name": "confirmed", "customer_deposit": "needs_review",
    }
    metrics = workflow_metrics(second, "MIG-CACHE-SECOND")
    assert (metrics["mapping_cache_hits"], metrics["mapping_cache_misses"]) == (2, 0)
    assert second.execute("SELECT count(*) FROM mapping_outbound_requests").fetchone() == (0,)
    assert telemetry(second, "MIG-CACHE-SECOND", None, None)[0]["provider_calls"] == 0
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute("SELECT response_json, hit_count, model, ttl_seconds FROM mapping_cache").fetchall()
    assert len(rows) == 2 and all(row[1:] == (2, settings.ANTHROPIC_MODEL, settings.AI_MAPPING_CACHE_TTL_SECONDS) for row in rows)
    assert all(CANARY not in row[0] and "Provider column explanation." not in row[0] and "4.25" not in row[0] for row in rows)
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.asyncio
@pytest.mark.parametrize("turns", [1, 2])
async def test_concurrent_live_misses_share_provider_budget(live_cache, workspace, turns):
    _, provider = live_cache
    migrations = [(f"MIG-FLIGHT-{i}", workspace(f"MIG-FLIGHT-{i}")) for i in range(6)]
    entered = asyncio.Event()
    release = asyncio.Event()

    async def answer(**request):
        entered.set()
        await release.wait()
        block = profile_block() if turns == 2 and len(request["messages"]) == 1 else submission()
        return SimpleNamespace(content=[ToolUseBlock.model_validate(block)], stop_reason="tool_use")

    async def release_provider():
        await entered.wait()
        assert provider.await_count == 1
        release.set()

    provider.side_effect = answer
    results = await asyncio.wait_for(asyncio.gather(
        *(run_mapping(conn, mid) for mid, conn in migrations),
        release_provider(),
    ), timeout=5)
    assert all(not result["ai_fallback_mode"] for result in results[:-1])
    assert provider.await_count == turns
    reservations = [budget(conn)[0] for _, conn in migrations]
    assert reservations == [turns, 0, 0, 0, 0, 0]
    assert all(workflow_metrics(conn, mid)["mapping_cache_hits"] == turns for mid, conn in migrations[1:])


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["rate_limit", "invalid_proposal", "cancelled_leader"])
async def test_waiters_retry_after_failed_leader(live_cache, workspace, monkeypatch, failure):
    path, provider = live_cache
    monkeypatch.setattr(settings, "MAX_AI_RETRIES", 0)
    migrations = [(f"MIG-RETRY-{i}", workspace(f"MIG-RETRY-{i}")) for i in range(4)]
    entered = asyncio.Event()
    release = asyncio.Event()
    waiting = asyncio.Event()
    claim = ai_provider.cache_runtime.claim

    def track_waiter(key):
        future, leader = claim(key)
        if not leader:
            waiting.set()
        return future, leader

    monkeypatch.setattr(ai_provider.cache_runtime, "claim", track_waiter)

    async def answer(**_):
        block = submission()
        if provider.await_count == 1:
            entered.set()
            await release.wait()
            if failure == "rate_limit":
                raise gemini_transport.GeminiRequestError(429)
            block["input"]["mappings"] = []
        return SimpleNamespace(content=[ToolUseBlock.model_validate(block)], stop_reason="tool_use")

    provider.side_effect = answer
    leader_mid, leader_conn = migrations[0]
    leader = asyncio.create_task(run_mapping(leader_conn, leader_mid))
    await asyncio.wait_for(entered.wait(), timeout=5)
    waiters = asyncio.gather(*(run_mapping(conn, mid) for mid, conn in migrations[1:]))
    await asyncio.wait_for(waiting.wait(), timeout=5)
    if failure == "cancelled_leader":
        leader.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leader
    else:
        release.set()
        assert (await leader)["ai_fallback_mode"]
    results = await asyncio.wait_for(waiters, timeout=5)
    assert all(not result["ai_fallback_mode"] for result in results)
    assert provider.await_count == sum(budget(conn)[0] for _, conn in migrations) == 2
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM mapping_cache").fetchone() == (1,)


@pytest.mark.asyncio
async def test_cancelling_waiter_leaves_leader_and_other_waiters_running(live_cache, workspace, monkeypatch):
    _, provider = live_cache
    entered = asyncio.Event()
    release = asyncio.Event()
    waiting = asyncio.Event()
    claim = ai_provider.cache_runtime.claim

    def track_waiter(key):
        future, leader = claim(key)
        if not leader:
            waiting.set()
        return future, leader

    monkeypatch.setattr(ai_provider.cache_runtime, "claim", track_waiter)

    async def answer(**_):
        entered.set()
        await release.wait()
        return SimpleNamespace(content=[ToolUseBlock.model_validate(submission())], stop_reason="tool_use")

    provider.side_effect = answer
    leader_conn = workspace("MIG-LEADER")
    leader = asyncio.create_task(run_mapping(leader_conn, "MIG-LEADER"))
    await asyncio.wait_for(entered.wait(), timeout=5)
    cancelled_conn = workspace("MIG-CANCELLED")
    cancelled = asyncio.create_task(run_mapping(cancelled_conn, "MIG-CANCELLED"))
    await asyncio.wait_for(waiting.wait(), timeout=5)
    waiting.clear()
    remaining_conn = workspace("MIG-REMAINING")
    remaining = asyncio.create_task(run_mapping(remaining_conn, "MIG-REMAINING"))
    await asyncio.wait_for(waiting.wait(), timeout=5)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    release.set()
    results = await asyncio.wait_for(asyncio.gather(leader, remaining), timeout=5)
    assert all(not result["ai_fallback_mode"] for result in results)
    assert provider.await_count == 1
    assert budget(leader_conn)[0] == 1
    assert budget(cancelled_conn)[0] == budget(remaining_conn)[0] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["blocked_path", "readonly_on_write"])
async def test_unwritable_cache_disables_once_for_process(live_cache, workspace, monkeypatch, caplog, failure):
    path, provider = live_cache
    original_put_many = SQLiteMappingCache.put_many
    if failure == "blocked_path":
        blocked = path.parent / "blocked"
        blocked.write_text("a file where the cache directory would be")
        monkeypatch.setattr(settings, "AI_MAPPING_CACHE_PATH", str(blocked / "schema.sqlite3"))
    else:
        def readonly(*args, **kwargs):
            raise sqlite3.OperationalError("attempt to write a readonly database")

        monkeypatch.setattr(SQLiteMappingCache, "put_many", readonly)

    for i in range(3):
        mid = f"MIG-CACHE-DISABLED-{i}"
        conn = workspace(mid)
        result = await run_mapping(conn, mid)
        assert not result["ai_fallback_mode"] and budget(conn)[0] == 2
        # Repair the cause after the first run. The current process must still bypass the cache.
        if i == 0 and failure == "blocked_path":
            blocked.unlink()
            blocked.mkdir()
        elif i == 0:
            monkeypatch.setattr(SQLiteMappingCache, "put_many", original_put_many)

    assert provider.await_count == 6
    assert not ai_provider.cache_runtime.enabled
    assert caplog.text.count("AI schema cache path is unwritable") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("dimension", ["account", "model", "variant", "prompt", "vocabulary", "schema", "slot", "hybrid", "profile"])
async def test_cache_scope_changes_force_a_miss(live_cache, workspace, monkeypatch, dimension):
    _, provider = live_cache
    conn = workspace("MIG-CACHE-VERSION")
    await run_mapping(conn, "MIG-CACHE-VERSION")
    options = {}
    if dimension == "account":
        options["account"] = "other-account"
    elif dimension == "model":
        monkeypatch.setattr(settings, "ANTHROPIC_MODEL", "another-test-model")
    elif dimension == "variant":
        monkeypatch.setattr(settings, "AI_MAPPING_VARIANT", "S2")
    elif dimension == "prompt":
        monkeypatch.setattr(ai_mapper, "MAPPING_PROMPT_VERSION", "schema-mapping-v2")
    elif dimension == "vocabulary":
        aliases, expansions = ai_mapper.load_vocabulary()
        monkeypatch.setattr(ai_mapper, "load_vocabulary", lambda: (aliases, {**expansions, "new-abbr": "new-term"}))
    elif dimension == "schema":
        definitions = ai_mapper.get_canonical_table_definitions()
        target = definitions["customers_unified"]
        changed = {**definitions, "customers_unified": {**target, "description": "New schema description."}}
        monkeypatch.setattr(ai_mapper, "get_canonical_table_definitions", lambda: changed)
    elif dimension == "slot":
        options["replay_slot"] = 1
    elif dimension == "hybrid":
        options["hybrid"] = False
    else:
        conn.execute(f"UPDATE {SOURCE} SET QXZ = 'LongerMaskedProfileCanary'")
    await run_mapping(conn, "MIG-CACHE-VERSION", **options)
    assert provider.await_count == 4 and budget(conn)[0] == 4


@pytest.mark.asyncio
async def test_shared_cache_requires_explicit_mode(live_cache, workspace, monkeypatch):
    _, provider = live_cache
    conn = workspace("MIG-CACHE-SHARED")
    await run_mapping(conn, "MIG-CACHE-SHARED")
    monkeypatch.setattr(settings, "AI_MAPPING_CACHE_SHARED", True)
    await run_mapping(conn, "MIG-CACHE-SHARED")
    await run_mapping(conn, "MIG-CACHE-SHARED", account="other-account")
    assert provider.await_count == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("poison", ["pii", "target", "shape"])
async def test_poisoned_cache_is_rejected_before_use(live_cache, workspace, monkeypatch, caplog, poison):
    path, provider = live_cache
    conn = workspace("MIG-CACHE-POISON")
    monkeypatch.setattr(ai_mapper, "collect_raw_pii_set", lambda _: {CANARY.lower()})
    await run_mapping(conn, "MIG-CACHE-POISON")
    with closing(sqlite3.connect(path)) as db, db:
        digest, raw = db.execute(
            "SELECT digest, response_json FROM mapping_cache WHERE response_json LIKE '%submit_mapping_proposal%'"
        ).fetchone()
        entry = json.loads(raw)
        if poison == "shape":
            entry["content"] = [None]
        else:
            proposal = entry["content"][0]["input"]["mappings"][0]
            proposal.update({"reasoning": CANARY} if poison == "pii" else {"target_column": "invalid_target"})
        db.execute("UPDATE mapping_cache SET response_json = ? WHERE digest = ?", (json.dumps(entry), digest))

    result = await run_mapping(conn, "MIG-CACHE-POISON")
    assert provider.await_count == 3
    assert not result["ai_fallback_mode"]
    assert CANARY not in json.dumps(result)
    if poison == "pii":
        assert "PIILeakageBlockedError" in caplog.text
    metrics = workflow_metrics(conn, "MIG-CACHE-POISON")
    assert (metrics["mapping_cache_hits"], metrics["mapping_cache_misses"]) == (1, 1)


@pytest.mark.asyncio
async def test_cached_transform_rechecks_current_compatibility(live_cache, workspace, monkeypatch):
    _, provider = live_cache
    conn = workspace("MIG-CACHE-INCOMPATIBLE")
    await run_mapping(conn, "MIG-CACHE-INCOMPATIBLE")
    calls = []
    original_check = ai_mapper.compatible_mapping

    def compatible(conn, table, column, field, hint):
        calls.append((column, field))
        if (column, field) == ("QXZ", "first_name"):
            return False
        return original_check(conn, table, column, field, hint)

    def corrected_answer(**request):
        block = submission()
        block["input"]["mappings"][0]["target_column"] = "last_name"
        return SimpleNamespace(content=[ToolUseBlock.model_validate(block)], stop_reason="tool_use")

    monkeypatch.setattr(ai_mapper, "compatible_mapping", compatible)
    provider.side_effect = corrected_answer

    result = await run_mapping(conn, "MIG-CACHE-INCOMPATIBLE")
    assert provider.await_count == 3
    assert ("QXZ", "first_name") in calls
    assert not result["ai_fallback_mode"]
    assert {row["target_column"] for row in result["proposals"]} == {"last_name", "customer_deposit"}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["rate_limit", "invalid_proposal", "db_unavailable"])
async def test_failures_do_not_write_transcripts(live_cache, workspace, failure):
    path, provider = live_cache
    conn = workspace("MIG-CACHE-FAIL")
    answer = provider.side_effect

    def fail_after_profile(**request):
        if len(request["messages"]) == 1:
            return answer(**request)
        if failure == "rate_limit":
            raise gemini_transport.GeminiRequestError(429)
        block = submission()
        block["input"]["mappings"] = []
        return SimpleNamespace(content=[ToolUseBlock.model_validate(block)], stop_reason="tool_use")

    if failure == "db_unavailable":
        path.write_bytes(b"not SQLite")
        path.chmod(0o600)
    else:
        provider.side_effect = fail_after_profile

    result = await run_mapping(conn, "MIG-CACHE-FAIL")
    assert provider.await_count >= 2
    assert result["ai_fallback_mode"] == (failure != "db_unavailable")
    if failure == "db_unavailable":
        assert path.read_bytes() == b"not SQLite"
    else:
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT count(*) FROM mapping_cache").fetchone() == (0,)


@pytest.mark.asyncio
async def test_gemini_cache_keeps_wire_tool_protocol_and_policy(live_cache, workspace, monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-only-token")
    monkeypatch.setattr(settings, "GEMINI_ALLOW_NON_SYNTHETIC", False)
    requests = []

    async def generate(_model, body, _key):
        requests.append(body)
        block = profile_block() if len(body["contents"]) == 1 else submission()
        block["_gemini_part"] = {
            "functionCall": {"id": block["id"], "name": block["name"], "args": block["input"]},
            "thoughtSignature": "dGVzdA==",
        }
        return [SimpleNamespace(**block)], [block], {}, "STOP"

    monkeypatch.setattr(gemini_transport, "generate", generate)
    conn = workspace("MIG-GEMINI-CACHE")
    conn.execute("UPDATE migrations SET synthetic_upload = TRUE")
    assert not (await run_mapping(conn, "MIG-GEMINI-CACHE"))["ai_fallback_mode"]
    assert not (await run_mapping(conn, "MIG-GEMINI-CACHE"))["ai_fallback_mode"]
    assert len(requests) == 2 and budget(conn)[0] == 2
    conn.execute("UPDATE migrations SET synthetic_upload = FALSE")
    assert (await run_mapping(conn, "MIG-GEMINI-CACHE"))["ai_fallback_mode"]
    assert len(requests) == 2 and workflow_metrics(conn, "MIG-GEMINI-CACHE")["mapping_cache_hits"] == 0


def test_sqlite_expiry_and_operator_invalidation(tmp_path, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(mapping_cache, "time", lambda: now[0])
    store = SQLiteMappingCache(tmp_path / "cache.sqlite3")
    one = MappingCacheKey("one", account_scope("account-one"), "provider-model", "v1")
    two = MappingCacheKey("two", account_scope("account-two"), "provider-model", "v2")
    three = MappingCacheKey("three", account_scope("account-three"), "provider-model", "v3")
    entry = {"content": [], "stop_reason": "tool_use"}
    store.put_many({one: entry, two: entry, three: entry}, 10)
    assert store.get(one) == entry and store.get(three) == entry
    assert store.clear(account_id="account-one") == 1 and store.get(one) is None
    assert store.clear(prompt_version="v2") == 1 and store.get(two) is None
    now[0] += 10
    assert store.get(three) is None
    assert store.clear() == 1 and store.clear() == 0
