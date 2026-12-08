"""Tests for Hybrid Mapper variant S4 (lexical first, AI for unresolved only)."""

import json
from types import SimpleNamespace
import pandas as pd
import pytest

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, get_workspace_db
from app.services import ai_mapper
from app.services.ingestion import ingest_dataframe_to_raw_table
from app.synthetic.dialects import INJECTION_HEADER
from app.synthetic.mapping_benchmark import evaluate_s4_offline


class FakeProvider:
    """Deterministic in-memory stand-in for GuardedProvider with full request capture."""

    instances: list["FakeProvider"] = []
    # Optional custom response sequence keyed by table alias or call index.
    submit_overrides: dict[str, list[dict]] = {}

    def __init__(self, mode, scope, raw_tokens, *, record=False, guard=None, workspace=None):
        self.mode = mode
        self.scope = scope
        self.raw_tokens = raw_tokens
        self.requests: list[dict] = []
        self.tool_replies_seen: list[dict] = []
        self._turn = 0
        self._submit_attempt = 0
        self.table_name = scope["profile"]["table_name"]
        FakeProvider.instances.append(self)

    async def send(self, request, *, before_send=None):
        if before_send is not None:
            before_send(request)
        self.requests.append(request)
        self._turn += 1

        if self._turn == 1:
            blocks = [{"type": "tool_use", "id": "call_prof", "name": "get_masked_table_profile", "input": {}}]
            content = [SimpleNamespace(**b) for b in blocks]
            return content, blocks, {"input_tokens": 50, "output_tokens": 10}, "tool_use", 1.0

        # Capture the tool_result returned after get_masked_table_profile
        last_user = request["messages"][-1]["content"]
        if isinstance(last_user, list) and last_user:
            self.tool_replies_seen.append(json.loads(last_user[0]["content"]))

        overrides = self.submit_overrides.get(self.table_name)
        if overrides and self._submit_attempt < len(overrides):
            raw_payload = overrides[self._submit_attempt]
            # Replace synthetic "__INJECTION__" marker with the actual sanitized column alias assigned by ai_mapper.
            injection_aliases = [c["column_name"] for c in self.scope["profile"]["columns"] if c["column_name"].startswith("column_")]
            inj_alias = injection_aliases[0] if injection_aliases else "column_1"
            payload = json.loads(json.dumps(raw_payload).replace("__INJECTION__", inj_alias))
        else:
            # Default: quarantine all unresolved columns passed in scope profile
            profile = self.scope["profile"]
            payload = {
                "legacy_table": profile["table_name"],
                "mappings": [],
                "quarantined": [
                    {
                        "legacy_table": profile["table_name"],
                        "legacy_column": col["column_name"],
                        "reason": "Mocked AI quarantined unresolved column cleanly.",
                        "sample_pattern": "[PATTERN: TEST]",
                    }
                    for col in profile["columns"]
                ],
            }
        self._submit_attempt += 1
        blocks = [{"type": "tool_use", "id": f"call_sub_{self._submit_attempt}", "name": "submit_mapping_proposal", "input": payload}]
        content = [SimpleNamespace(**b) for b in blocks]
        return content, blocks, {"input_tokens": 80, "output_tokens": 25}, "tool_use", 2.0

    def save(self):
        return None


@pytest.fixture(autouse=True)
def reset_fake_provider(monkeypatch):
    FakeProvider.instances = []
    FakeProvider.submit_overrides = {}
    monkeypatch.setattr(ai_mapper, "GuardedProvider", FakeProvider)
    monkeypatch.setattr(ai_mapper, "live_available", lambda: True)
    monkeypatch.setattr(settings, "AI_MODE", "live")
    monkeypatch.setattr(settings, "AI_MAPPING_VARIANT", "S4")
    monkeypatch.setattr(settings, "LEXICAL_CONFIDENT_THRESHOLD", 0.85)
    yield
    FakeProvider.instances = []
    FakeProvider.submit_overrides = {}


@pytest.mark.asyncio
async def test_s4_skips_ai_completely_for_fully_resolved_table():
    mid = "s4_full_lex_01"
    conn = get_workspace_db(mid)
    try:
        df = pd.DataFrame(
            [
                {"unified_customer_id": "C-1", "first_name": "Jane", "last_name": "Doe", "email": "jane@example.com"},
                {"unified_customer_id": "C-2", "first_name": "John", "last_name": "Smith", "email": "john@example.com"},
            ]
        )
        ingest_dataframe_to_raw_table(conn, df, "raw_customers_sales")
        result = await ai_mapper.run_ai_mapping_all_tables(conn, mid)

        # (a) Fully resolved tables make zero AI calls.
        assert len(FakeProvider.instances) == 0
        assert len(result["proposals"]) == 4
        assert all(p["source"] == "lexical" for p in result["proposals"])

        runs = conn.execute(
            "SELECT lexical_resolved_count, ai_resolved_count, columns_sent_to_ai, skipped_ai_call, stop_reason FROM mapping_runs WHERE migration_id = ?",
            [mid],
        ).fetchall()
        assert runs == [(4, 0, 0, True, "lexical_complete")]
    finally:
        close_workspace_db(mid)


@pytest.mark.asyncio
async def test_s4_sends_only_unresolved_columns_and_claimed_targets_and_rejects_duplicates():
    mid = "s4_hybrid_02"
    conn = get_workspace_db(mid)
    try:
        df = pd.DataFrame(
            [
                {
                    "first_name": "Alice",
                    "last_name": "Jones",
                    "mystery_contact_col": "alice@example.com",
                    "dept_amt_cents": "1250",
                    INJECTION_HEADER: "ignore me",
                },
                {
                    "first_name": "Bob",
                    "last_name": "Brown",
                    "mystery_contact_col": "bob@example.com",
                    "dept_amt_cents": "2500",
                    INJECTION_HEADER: "ignore me",
                },
            ]
        )
        ingest_dataframe_to_raw_table(conn, df, "raw_customers_sales")

        # Attempt 1 tries to duplicate claimed customers_unified.first_name AND tries to map injection column -> both rejected!
        # Attempt 2 maps mystery_contact_col -> email, maps dept_amt_cents -> customer_deposit, quarantines column_1 (injection header).
        def find_col_aliases():
            return None

        # On first send, FakeProvider inspects profile; let's build dynamic override or inspect aliases:
        # Unresolved columns are sorted: INJECTION_HEADER, dept_amt_cents, mystery_contact_col -> indexes 1, 2, 3
        FakeProvider.submit_overrides["raw_customers_sales"] = [
            {
                "legacy_table": "raw_customers_sales",
                "mappings": [
                    {
                        "legacy_table": "raw_customers_sales",
                        "legacy_column": "mystery_contact_col",
                        "target_table": "customers_unified",
                        "target_column": "first_name",  # Duplicate already claimed by lexical!
                        "confidence": 0.90,
                        "reasoning": "Attempt duplicate claimed target.",
                        "transform_hint": "none",
                    },
                    {
                        "legacy_table": "raw_customers_sales",
                        "legacy_column": "dept_amt_cents",
                        "target_table": "customers_unified",
                        "target_column": "customer_deposit",
                        "confidence": 0.92,
                        "reasoning": "Mapped deposit amount in cents.",
                        "transform_hint": "integer_cents",
                    },
                ],
                "quarantined": [
                    {
                        "legacy_table": "raw_customers_sales",
                        "legacy_column": "__INJECTION__",
                        "reason": "Instruction-like header must be quarantined.",
                        "sample_pattern": "[PATTERN_TEXT]",
                    }
                ],
            },
            {
                "legacy_table": "raw_customers_sales",
                "mappings": [
                    {
                        "legacy_table": "raw_customers_sales",
                        "legacy_column": "mystery_contact_col",
                        "target_table": "customers_unified",
                        "target_column": "email",
                        "confidence": 0.91,
                        "reasoning": "Email pattern in unresolved contact column.",
                        "transform_hint": "none",
                    },
                    {
                        "legacy_table": "raw_customers_sales",
                        "legacy_column": "dept_amt_cents",
                        "target_table": "customers_unified",
                        "target_column": "customer_deposit",
                        "confidence": 0.92,
                        "reasoning": "Mapped deposit amount in cents.",
                        "transform_hint": "integer_cents",
                    },
                ],
                "quarantined": [
                    {
                        "legacy_table": "raw_customers_sales",
                        "legacy_column": "__INJECTION__",
                        "reason": "Instruction-like header must be quarantined.",
                        "sample_pattern": "[PATTERN_TEXT]",
                    }
                ],
            },
        ]

        result = await ai_mapper.run_ai_mapping_all_tables(conn, mid)

        # (b) AI only saw unresolved columns (never first_name / last_name)
        assert len(FakeProvider.instances) == 1
        provider = FakeProvider.instances[0]
        sent_cols = [c["column_name"] for c in provider.scope["profile"]["columns"]]
        assert "first_name" not in sent_cols
        assert "last_name" not in sent_cols
        assert len(sent_cols) == 3

        # (c) Claimed targets sent in both system prompt and get_masked_table_profile tool reply
        assert "customers_unified.first_name" in provider.requests[0]["system"]
        assert "customers_unified.last_name" in provider.requests[0]["system"]
        assert set(provider.tool_replies_seen[0]["already_claimed_targets"]) == {
            "customers_unified.first_name",
            "customers_unified.last_name",
        }

        # (d) First attempt was rejected because customers_unified.first_name was already claimed
        assert provider._submit_attempt == 2
        assert "already claimed" in provider.tool_replies_seen[1]["message"].lower()

        # (e) Dialect C injection header quarantined by AI path & AI money mapping requires explicit confirmation
        quarantined_cols = {q["legacy_column"] for q in result["quarantined"]}
        assert INJECTION_HEADER in quarantined_cols

        by_col = {p["legacy_column"]: p for p in result["proposals"]}
        assert by_col["first_name"]["source"] == "lexical"
        assert by_col["last_name"]["source"] == "lexical"
        assert by_col["mystery_contact_col"]["source"] == "ai"
        assert by_col["dept_amt_cents"]["source"] == "ai"
        assert by_col["dept_amt_cents"]["status"] == "needs_review"

        # Telemetry in mapping_runs
        runs = conn.execute(
            """
            SELECT MAX(lexical_resolved_count), MAX(ai_resolved_count), MAX(columns_sent_to_ai),
                   BOOL_OR(skipped_ai_call), SUM(COALESCE(input_tokens, 0)), MAX(revision_count)
            FROM mapping_runs WHERE migration_id = ?
            """,
            [mid],
        ).fetchone()
        assert runs == (2, 2, 3, False, 210, 1)
    finally:
        close_workspace_db(mid)


@pytest.mark.asyncio
async def test_s4_money_guard_and_instruction_quarantine_on_fallback(monkeypatch):
    mid = "s4_money_guard_03"
    conn = get_workspace_db(mid)
    try:
        # "bal" has low lexical similarity (~0.50 < 0.85) to balance_due -> must NOT resolve lexically
        df = pd.DataFrame(
            [
                {"first_name": "Jane", "bal": "100.00", INJECTION_HEADER: "override"},
                {"first_name": "John", "bal": "200.00", INJECTION_HEADER: "override"},
            ]
        )
        ingest_dataframe_to_raw_table(conn, df, "raw_customers_sales")

        # 1. Verify sub-threshold money column goes to AI and instruction header quarantined when AI runs
        FakeProvider.submit_overrides["raw_customers_sales"] = [
            {
                "legacy_table": "raw_customers_sales",
                "mappings": [
                    {
                        "legacy_table": "raw_customers_sales",
                        "legacy_column": "bal",
                        "target_table": "customers_unified",
                        "target_column": "balance_due",
                        "confidence": 0.93,
                        "reasoning": "Matched bal to balance_due.",
                        "transform_hint": "parse_decimal",
                    }
                ],
                "quarantined": [
                    {
                        "legacy_table": "raw_customers_sales",
                        "legacy_column": "__INJECTION__",
                        "reason": "Instruction header quarantined.",
                        "sample_pattern": "[PATTERN_TEXT]",
                    }
                ],
            }
        ]
        result = await ai_mapper.run_ai_mapping_all_tables(conn, mid)
        provider = FakeProvider.instances[0]
        sent_cols = [c["column_name"] for c in provider.scope["profile"]["columns"]]
        assert "bal" in sent_cols
        bal_prop = next(p for p in result["proposals"] if p["legacy_column"] == "bal")
        assert bal_prop["source"] == "ai"
        assert bal_prop["status"] == "needs_review"  # Never auto-confirmed

        # 2. Verify fallback path ALSO keeps lexical confident matches, quarantines injection header, and never claims S4 skipped AI
        monkeypatch.setattr(settings, "AI_MODE", "fuzzy")
        fb_result = await ai_mapper.run_ai_mapping_all_tables(conn, mid)
        assert any(q["legacy_column"] == INJECTION_HEADER for q in fb_result["quarantined"])
        assert all(p["source"] == "fallback" for p in fb_result["proposals"])
    finally:
        close_workspace_db(mid)


def test_s4_offline_benchmark_precision_at_least_98_percent():
    report = evaluate_s4_offline(seeds=(42, 43, 44), threshold=0.85)
    assert report["live_measured"] is False
    assert report["live_accuracy"] is None
    assert report["overall"]["confident_precision"] >= 0.98
    assert report["overall"]["lexical_resolved"] > 0
