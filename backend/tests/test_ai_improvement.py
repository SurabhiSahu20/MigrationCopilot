import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from anthropic.types import ToolUseBlock

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.services.ai_mapper import generate_fallback_mapping, map_single_table
from app.services.duplicate_adjudicator import adjudicate, describe_pair
from app.services.ingestion import ingest_synthetic_bundle
from app.services.materializer import approved_projection, materialize_raw_to_canonical, transform
from app.services.reviewer_assist import numbers_grounded, suggest_review
from app.services.reconciliation import source_money
from app.services.transforms import compatible_mapping
from app.synthetic.dialects import DIALECTS, generate_dialect
from app.synthetic.evaluator import TARGET_TABLES
from app.synthetic import mapping_benchmark


@pytest.fixture
def workspace():
    mid = "ai-improvement-regression"
    try:
        yield mid, get_workspace_db(mid)
    finally:
        close_workspace_db(mid)


@pytest.mark.asyncio
async def test_live_benchmark_scores_mixed_response_without_credit_for_fallback(monkeypatch):
    async def mixed_mapping(conn, _mid, *, replay_slot):
        proposals = []
        for source, columns in (
            ("raw_vehicles", {"VH_ID_17"}),
            ("raw_gl_journals", {"DR_AMT"}),
        ):
            proposal = generate_fallback_mapping(source, columns)
            proposals += [row.model_dump() for row in proposal.mappings]
        return {"mapping_mode": "mixed", "proposals": proposals, "quarantined": []}

    monkeypatch.setattr(mapping_benchmark, "run_ai_mapping_all_tables", mixed_mapping)
    monkeypatch.setattr(mapping_benchmark, "telemetry", lambda *_: [
        {"legacy_table": "raw_vehicles", "converged": True, "provider_calls": 2, "revisions": 0},
        {"legacy_table": "raw_gl_journals", "converged": False, "provider_calls": 2, "revisions": 0},
    ])
    result = await mapping_benchmark.evaluate_mapping("seed42", 42, "S3", "live", 1)
    run = result["runs"][0]
    assert run["metrics"] is None
    assert "validator_detection" not in run
    live = run["live_only_without_fallback"]
    assert (live["accepted_tables"], live["expected_tables"]) == (1, 8)
    assert (live["correct_columns"], live["expected_columns"]) == (1, 66)
    assert live["column_accuracy"] == 1 / 66
    assert live["money_accuracy"] == 0


@pytest.mark.asyncio
async def test_synthetic_live_transcript_replays_without_network(workspace, tmp_path, monkeypatch):
    import anthropic

    mid, conn = workspace
    conn.execute("CREATE TABLE raw_customers_sales(CST_FNAME VARCHAR)")
    conn.execute("INSERT INTO raw_customers_sales VALUES ('PrivateCanary')")
    conn.execute("UPDATE migrations SET synthetic_manifest = '{}'")
    profile = ToolUseBlock(type="tool_use", id="profile-call", name="get_masked_table_profile", input={})
    submit = ToolUseBlock(type="tool_use", id="map-call", name="submit_mapping_proposal", input={
        "legacy_table": "raw_customers_sales", "quarantined": [], "mappings": [{
            "legacy_table": "raw_customers_sales", "legacy_column": "CST_FNAME",
            "target_table": "customers_unified", "target_column": "first_name",
            "confidence": 0.95, "reasoning": "Customer first name.",
        }],
    })
    reply = lambda block: SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=21, output_tokens=8),
                                          stop_reason="tool_use")
    send = AsyncMock(side_effect=[reply(profile), reply(submit)])
    factory = Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=send)))
    monkeypatch.setattr(anthropic, "AsyncAnthropic", factory)
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")
    monkeypatch.setattr(settings, "AI_RECORD_SYNTHETIC", True)
    monkeypatch.setattr(settings, "AI_REPLAY_DIR", str(tmp_path))
    live, fallback = await map_single_table(conn, mid, "raw_customers_sales", {"privatecanary"})
    assert not fallback
    assert send.await_count == 2
    recordings = list(tmp_path.glob("*.json"))
    assert len(recordings) == 1
    assert "PrivateCanary" not in recordings[0].read_text()
    assert conn.execute("SELECT SUM(input_tokens), SUM(output_tokens) FROM mapping_runs").fetchone() == (42, 16)

    monkeypatch.setattr(settings, "AI_MODE", "recorded")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    replayed, fallback = await map_single_table(conn, mid, "raw_customers_sales", {"privatecanary"})
    assert not fallback and replayed == live
    assert send.await_count == 2
    assert conn.execute("SELECT COUNT(*) FROM mapping_outbound_requests").fetchone() == (2,)


@pytest.mark.asyncio
async def test_historical_link_explanation_uses_the_failed_reference(workspace, monkeypatch):
    from app.services.router import build_three_tier_review_queue
    from app.services.validators.integrity import validate_fk_integrity_pre

    mid, conn = workspace
    conn.execute("INSERT INTO vehicles (vin) VALUES ('known-vehicle')")
    conn.execute("INSERT INTO repair_orders (ro_id, legacy_customer_id, vin, status) VALUES ('closed-order', 'missing-customer', 'known-vehicle', 'CLOSED')")
    [finding] = validate_fk_integrity_pre(conn, mid)
    assert "missing the customer reference" in finding["message"]
    assert "vehicle" not in finding["message"]
    conn.execute(
        """
        INSERT INTO validation_findings (
            finding_id, migration_id, rule_id, severity, tier, touches_money,
            entity_table, record_ref, legacy_value, expected_value, delta_amount, message, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, now())
        """,
        list(finding.values()),
    )
    build_three_tier_review_queue(conn, mid)
    item_type, payload = conn.execute("SELECT item_type, proposed_payload_json FROM review_queue").fetchone()
    assert item_type == "DATA_INTEGRITY" and json.loads(payload)["historical_order"] is True
    conn.execute("UPDATE review_queue SET item_type = 'DATE_NORMALIZATION'")
    assert build_three_tier_review_queue(conn, mid)["tier2_queue_count"] == 1

    provider = Mock(side_effect=AssertionError("Tier 2 guidance should use the rule"))
    monkeypatch.setattr(settings, "AI_REVIEW_ASSIST_ENABLED", True)
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")
    monkeypatch.setattr("app.services.reviewer_assist.GuardedProvider", provider)
    advice = await suggest_review(conn, "repair_orders", "closed-order", "RULE_FK_005_CLOSED", 2, False)
    assert advice.source == "deterministic" and advice.resolution == "acknowledge_warning"
    assert "customer and vehicle references" in advice.explanation
    provider.assert_not_called()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_labelled_dialect_can_materialize_protected_money(workspace, tmp_path, dialect):
    mid, conn = workspace
    truth = generate_dialect(tmp_path, dialect, 42)
    explicit = {f"{leg}.csv": leg.replace("legacy_", "raw_", 1) for leg in truth["ground_truth_mappings"]}
    ingest_synthetic_bundle(mid, tmp_path, explicit_assignments=explicit)
    for legacy, fields in truth["ground_truth_mappings"].items():
        table = legacy.replace("legacy_", "raw_", 1)
        for index, (source, field) in enumerate(fields.items()):
            if field == "quarantined":
                continue
            target = "gl_journals" if field == "entry_date" else TARGET_TABLES[legacy]
            hint = truth["ground_truth_transforms"][legacy][source]
            conn.execute("""
                INSERT INTO mapping_proposals
                    (proposal_id, migration_id, legacy_table, legacy_column, target_table, target_column,
                     confidence, reasoning, transform_hint, status)
                VALUES (?, ?, ?, ?, ?, ?, 1, 'Independent truth label', ?, 'confirmed')
            """, [f"{table}-{index}", mid, table, source, target, field, hint])
            if hint in {"integer_cents", "parse_date_mmddyy", "split_last_first"}:
                assert compatible_mapping(conn, table, source, field, hint)
    _, _, binding_errors = approved_projection(conn, mid)
    assert not binding_errors
    materialize_raw_to_canonical(conn, mid)
    _, blockers, _ = source_money(conn, mid)
    assert not blockers
    assert conn.execute("SELECT COUNT(*) FROM repair_orders").fetchone() == (124,)


def test_transform_guard_and_independent_fuzzy_baseline(workspace):
    _, conn = workspace
    conn.execute("CREATE TABLE raw_ro_lines (AMOUNT VARCHAR, AMOUNT_CENTS VARCHAR, \"CLOSE_DATE\" VARCHAR)")
    conn.execute("INSERT INTO raw_ro_lines VALUES ('12','12','023199')")
    assert not compatible_mapping(conn, "raw_ro_lines", "AMOUNT", "line_total", "integer_cents")
    assert not compatible_mapping(conn, "raw_ro_lines", "CLOSE_DATE", "entry_date", "parse_date_mmddyy")
    assert transform("12", "line_total", "integer_cents") == Decimal("0.12")
    assert transform("12.5", "line_total", "integer_cents") is None
    assert generate_fallback_mapping("raw_vehicles", {"VH_ID_17"}).mappings
    assert not generate_fallback_mapping("raw_vehicles", {"VH_ID_17"}, use_fixture_lookup=False).mappings
    journal = generate_fallback_mapping("raw_gl_journals", {"journal_entry_id"}, use_fixture_lookup=False)
    assert [(proposal.target_table, proposal.target_column) for proposal in journal.mappings] == [
        ("gl_journal_lines", "journal_entry_id"),
    ]


@pytest.mark.asyncio
async def test_advisory_sends_only_descriptors_and_rejects_ungrounded_figures(workspace, monkeypatch):
    import anthropic

    _, conn = workspace
    base = {"fname": "PrivateCanary", "lname": "SampleName", "phone": "0123456789",
            "email": "test@example.invalid", "address": "3 PrivateRoad Road", "dept": "SALES"}
    different = {**base, "lname": "SampleName Jr", "dept": "SERVICE"}
    answer = ToolUseBlock(type="tool_use", id="recommendation", name="explain_finding", input={
        "resolution": "accept_calculated_total", "explanation": "Approve an adjustment of 900 dollars.",
    })
    send = AsyncMock(return_value=SimpleNamespace(content=[answer]))
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=send))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_REVIEW_ASSIST_ENABLED", True)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")
    outcome, source = await adjudicate(describe_pair(base, different), {"privatecanary"})
    assert (outcome.decision, source) == ("keep_separate", "guard")
    assert not send.called
    outcome, source = await adjudicate(describe_pair(base, {**base, "dept": "SERVICE"}), {"privatecanary"})
    assert "PrivateCanary" not in json.dumps(send.await_args.kwargs)
    conn.execute("INSERT INTO repair_orders (ro_id, legacy_customer_id, vin, status, ro_total) VALUES ('PRIVATE-REF', '', '', 'OPEN', 1.00)")
    advice = await suggest_review(conn, "repair_orders", "PRIVATE-REF", "RULE_RO_003", 3, True)
    assert advice.source == "deterministic" and advice.numbers_grounded
    assert advice.generated_number_count == 1 and advice.generated_numbers_grounded is False
    assert "PRIVATE-REF" not in json.dumps(send.await_args.kwargs)
    assert not numbers_grounded("A difference of $0.02.", ["0.01"])
    assert numbers_grounded("A difference of $0.01.", ["0.01"])


def test_review_assistance_route_does_not_change_amount_or_decision(workspace):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.operational_metrics import workflow_metrics

    mid, conn = workspace
    conn.execute("INSERT INTO repair_orders (ro_id, vin, status, ro_total) VALUES ('RO-A', '', 'OPEN', 20.01)")
    conn.execute("INSERT INTO ro_lines (ro_line_id, ro_id, line_number, line_total) VALUES ('LINE-A', 'RO-A', 1, 20.00)")
    conn.execute("""
        INSERT INTO review_queue (review_id, migration_id, tier, item_type, entity_table, record_ref, rule_id,
                                  touches_money, legacy_payload_json, proposed_payload_json)
        VALUES ('review-a', ?, 3, 'FINANCIAL_DISCREPANCY', 'repair_orders', 'RO-A', 'RULE_RO_003', TRUE, '{}', '{}')
    """, [mid])
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={
            "role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD,
        })
        assert login.status_code == 200
        client.headers["X-CSRF-Token"] = login.headers["X-CSRF-Token"]
        response = client.post(f"/api/review/{mid}/review-a/assist")
    assert response.status_code == 200
    assert response.json()["expected"] == "20.00"
    assert response.json()["observed"] == "20.01"
    assert conn.execute("SELECT ro_total FROM repair_orders").fetchone() == (Decimal("20.01"),)
    assert conn.execute("SELECT status FROM review_queue").fetchone() == ("PENDING",)
    assert conn.execute("SELECT COUNT(*) FROM reconciliation_ledger").fetchone() == (0,)
    assert workflow_metrics(conn, mid)["number_grounding_rate"] is None


@pytest.mark.asyncio
async def test_gemini_guards_its_actual_wire_body(workspace, monkeypatch):
    from app.services import gemini_transport
    from app.services.ai_provider import GuardedProvider
    from app.services.masking import PIILeakageBlockedError

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-only")
    send = AsyncMock(return_value=([], [], {"input_tokens": 12, "output_tokens": 1}, "STOP"))
    monkeypatch.setattr(gemini_transport, "generate", send)
    request = {"model": "gemini-test", "max_tokens": 50, "system": "Allowlisted schema metadata only.",
               "messages": [{"role": "user", "content": "Masked profile"}],
               "tools": [{"name": "submit", "description": "Submit metadata", "input_schema": {"type": "object"}}]}
    provider = GuardedProvider("live", {}, {"privatecanary"})
    captured = []
    await provider.send(request, before_send=captured.append)
    assert send.await_args.args[1] == captured[0]["body"]
    assert "test-only" not in json.dumps(captured)
    request["messages"][0]["content"] = "PrivateCanary leaked"
    with pytest.raises(PIILeakageBlockedError):
        await provider.send(request)
    assert send.await_count == 1


@pytest.mark.asyncio
async def test_hybrid_sends_only_unknown_columns_and_rejects_reserved_targets(workspace, monkeypatch):
    import anthropic
    from app.services import ai_mapper

    load_vocabulary = Mock(wraps=ai_mapper.load_vocabulary)
    monkeypatch.setattr(ai_mapper, "load_vocabulary", load_vocabulary)

    mid, conn = workspace
    conn.execute("CREATE TABLE raw_vehicles (_raw_row_num INT, VIN VARCHAR, QXZ VARCHAR)")
    conn.execute("INSERT INTO raw_vehicles VALUES (1, 'test-vehicle-id', 'PrivateCanary')")
    profile = ToolUseBlock(type="tool_use", id="profile", name="get_masked_table_profile", input={})

    def submit(field):
        return ToolUseBlock(type="tool_use", id=field, name="submit_mapping_proposal", input={
            "legacy_table": "raw_vehicles", "quarantined": [], "mappings": [{
                "legacy_table": "raw_vehicles", "legacy_column": "QXZ",
                "target_table": "vehicles", "target_column": field,
                "confidence": 0.99, "reasoning": "Example proposal for the unresolved legacy column.",
            }],
        })

    send = AsyncMock(side_effect=[SimpleNamespace(content=[block]) for block in
                                 (profile, submit("vin"), submit("make"))])
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=send))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_MAPPING_VARIANT", "S3")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")
    result = await ai_mapper.run_ai_mapping_all_tables(conn, mid, hybrid=True)
    load_vocabulary.assert_called_once_with()
    assert send.await_count == 3
    contents = send.await_args_list[1].kwargs["messages"][-1]["content"]
    shared_profile = json.loads(contents[0]["content"])
    assert [column["column_name"] for column in shared_profile["columns"]] == ["QXZ"]
    assert shared_profile["reserved_destinations"] == [{"table": "vehicles", "column": "vin"}]
    assert "PrivateCanary" not in json.dumps(shared_profile)
    assert [(row["legacy_column"], row["target_column"], row["status"]) for row in result["proposals"]] == [
        ("VIN", "vin", "proposed_high_confidence"), ("QXZ", "make", "needs_review"),
    ]


@pytest.mark.asyncio
async def test_investigator_sends_group_counts_without_raw_evidence(workspace, monkeypatch):
    import anthropic
    from app.services.exception_investigator import investigate

    mid, conn = workspace
    conn.execute("""
        INSERT INTO review_queue (review_id, migration_id, tier, item_type, entity_table, record_ref,
                                  rule_id, touches_money, dollar_delta, legacy_payload_json, proposed_payload_json)
        VALUES ('review-1', ?, 3, 'FINANCIAL_DISCREPANCY', 'repair_orders', 'PRIVATE-REF',
                'RULE_RO_003', TRUE, 17.22, '{}', '{}'),
               ('review-2', ?, 3, 'FINANCIAL_DISCREPANCY', 'repair_orders', 'PRIVATE-REF2',
                'RULE_RO_003', TRUE, -17.22, '{}', '{}')
    """, [mid, mid])
    reply = ToolUseBlock(type="tool_use", id="rank", name="rank_checks", input={
        "groups": [{"index": 0, "checks": ["source_total", "missing_lines"]}],
    })
    send = AsyncMock(return_value=SimpleNamespace(content=[reply]))
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Mock(return_value=SimpleNamespace(messages=SimpleNamespace(create=send))))
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_REVIEW_ASSIST_ENABLED", True)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-only")
    result = await investigate(conn, mid, None)
    assert result.source == "live"
    assert result.groups[0].repeated_variance_count == 2
    assert result.groups[0].checks[0].startswith("Compare the mapped")
    request = json.dumps(send.await_args.kwargs)
    assert "PRIVATE-REF" not in request and "17.22" not in request and "review-1" not in request
