import asyncio
from secrets import token_urlsafe

import pytest

from app.services.ai_mapper import run_ai_mapping_all_tables
from app.config import settings


@pytest.fixture(autouse=True)
def demo_auth_for_tests(monkeypatch):
    from app import auth

    monkeypatch.setattr(auth, "LOOPBACK", auth.LOOPBACK | {"test", "testserver", "testclient"})
    auth._attempts.clear()
    monkeypatch.setattr(settings, "APP_ENV", "test")
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    for role in ("controller", "specialist", "admin", "viewer"):
        monkeypatch.setattr(settings, f"DEMO_{role.upper()}_PASSWORD", f"test-fixture-only-{role}")
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
    monkeypatch.setattr(settings, "SESSION_SECRET_KEY", TEST_SESSION_KEY)


TEST_SESSION_KEY = token_urlsafe(32)


async def approve_fixture_mappings(conn, migration_id):
    """The synthetic fixture must use the same explicit approvals as an upload."""
    original = settings.AI_MODE
    try:
        settings.AI_MODE = "cached"
        await run_ai_mapping_all_tables(conn, migration_id)
    finally:
        settings.AI_MODE = original
    conn.execute("UPDATE mapping_proposals SET status = 'confirmed' WHERE migration_id = ?", [migration_id])


def confirm_fixture_mappings(conn, migration_id):
    asyncio.run(approve_fixture_mappings(conn, migration_id))


def confirm_api_mappings(client, migration_id, *, all_proposals=False):
    base = f"/api/mapping/{migration_id}"
    assert client.post(f"{base}/confirm-all").status_code == 200
    for proposal in client.get(base).json()["proposals"]:
        if proposal["status"] != "confirmed" and (all_proposals or proposal["requires_explicit_confirmation"]):
            result = client.patch(f'{base}/proposal/{proposal["proposal_id"]}', json={"status": "confirmed"})
            assert result.status_code == 200, result.text
