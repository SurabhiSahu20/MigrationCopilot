import asyncio

from app.services.ai_mapper import run_ai_mapping_all_tables
from app.config import settings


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
