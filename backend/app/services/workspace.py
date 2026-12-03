"""Publish immutable signed packages and tear down temporary workspaces."""

import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.fernet import Fernet
from fastapi import HTTPException

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, find_workspace_db


def migration_directory(root, migration_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", migration_id):
        raise HTTPException(404, "Migration not found.")
    return Path(root).resolve() / migration_id


def package_path(migration_id):
    return migration_directory(settings.EXPORT_DIR, migration_id) / "migration_package.zip"


def publish_package(migration_id, package):
    """Stage encrypted bytes and publish the finished archive as one directory."""
    destination = package_path(migration_id).parent
    temporary = migration_directory(settings.TEMP_WORKSPACE_DIR, migration_id)
    if temporary.is_symlink() or destination.is_symlink():
        raise HTTPException(409, "The migration directory must be local and isolated.")
    if temporary.is_relative_to(destination) or destination.is_relative_to(temporary):
        raise HTTPException(409, "Configure independent workspace and export directories.")

    temporary.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="release-", dir=temporary) as stage, TemporaryDirectory(
        prefix=".publish-", dir=destination.parent
    ) as publish:
        cipher = Fernet(Fernet.generate_key())
        sealed = Path(stage) / "package.fernet"
        sealed.write_bytes(cipher.encrypt(package))
        completed = Path(publish) / "signed"
        completed.mkdir(mode=0o700)
        (completed / "migration_package.zip").write_bytes(cipher.decrypt(sealed.read_bytes()))
        completed.rename(destination)


def active_workspace(migration_id):
    conn = find_workspace_db(migration_id)
    if conn is None:
        raise HTTPException(404, "Migration not found.")
    return conn


def require_writable_workspace(conn, migration_id):
    if package_path(migration_id).is_file() or conn.execute(
        "SELECT status FROM migrations WHERE migration_id = ?", [migration_id]
    ).fetchone() == ("SIGNED",):
        raise HTTPException(409, "This migration is signed. Start a new migration to change the source.")


def invalidate_downstream(conn, migration_id):
    """Keep the previous audit trail while deactivating its decisions and ledger effects."""
    conn.execute("""
        UPDATE migrations SET current_step = LEAST(current_step, 3),
            stale_from_step = 4 WHERE migration_id = ? AND current_step >= 4
    """, [migration_id])
    conn.execute("UPDATE review_queue SET status = 'SUPERSEDED' WHERE migration_id = ?", [migration_id])
    conn.execute("UPDATE reconciliation_ledger SET superseded = TRUE WHERE migration_id = ?", [migration_id])


def wipe_workspace(migration_id):
    temporary = migration_directory(settings.TEMP_WORKSPACE_DIR, migration_id)
    export = package_path(migration_id)
    if temporary.is_symlink() or export.resolve().is_relative_to(temporary):
        raise HTTPException(409, "The signed package and temporary workspace must remain separate.")
    if temporary.exists():
        shutil.rmtree(temporary)
    close_workspace_db(migration_id)
