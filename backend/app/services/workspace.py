"""Publish immutable signed packages and tear down temporary workspaces."""

import json
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.fernet import InvalidToken
from app.services.export_crypto import export_cipher
from fastapi import HTTPException

from app.config import settings
from app.db.duckdb_manager import close_workspace_db, find_workspace_db


def migration_directory(root, migration_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", migration_id):
        raise HTTPException(404, "Migration not found.")
    return Path(root).resolve() / migration_id


def package_path(migration_id):
    return migration_directory(settings.EXPORT_DIR, migration_id) / "migration_package.zip.fernet"


def publish_package(migration_id, package):
    """Publish an authenticated ciphertext atomically. Plaintext stays in memory."""
    destination = package_path(migration_id).parent
    temporary = migration_directory(settings.TEMP_WORKSPACE_DIR, migration_id)
    if temporary.is_symlink() or destination.is_symlink():
        raise HTTPException(409, "The migration directory must be local and isolated.")
    if temporary.is_relative_to(destination) or destination.is_relative_to(temporary):
        raise HTTPException(409, "Configure independent workspace and export directories.")
    try:
        cipher = export_cipher(settings.EXPORT_ENCRYPTION_KEY)
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from exc

    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".publish-", dir=destination.parent) as publish:
        completed = Path(publish) / "signed"
        completed.mkdir(mode=0o700)
        encrypted = completed / "migration_package.zip.fernet"
        with open(encrypted, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
            output.write(cipher.encrypt(package))
        completed.rename(destination)


def read_package(path):
    try:
        return export_cipher(settings.EXPORT_ENCRYPTION_KEY).decrypt(path.read_bytes())
    except (ValueError, InvalidToken):
        raise HTTPException(503, "The release cannot be decrypted with the configured export key.") from None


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


def require_domains_confirmed(conn, migration_id: str) -> list[str]:
    """Enforce that domains have been confirmed for this migration and return active domain names."""
    row = conn.execute(
        "SELECT domains_confirmed, active_domains FROM migrations WHERE migration_id = ?",
        [migration_id],
    ).fetchone()
    if not row or not bool(row[0]):
        raise HTTPException(409, "Confirm domains first.")
    raw_domains = row[1]
    if isinstance(raw_domains, str):
        parsed = json.loads(raw_domains)
    elif isinstance(raw_domains, list):
        parsed = raw_domains
    else:
        parsed = []
    return [str(d) for d in parsed]


def invalidate_downstream(conn, migration_id):
    """Keep the previous audit trail while deactivating its decisions and ledger effects."""
    conn.execute("""
        UPDATE migrations SET current_step = LEAST(current_step, 3),
            stale_from_step = 4 WHERE migration_id = ? AND current_step >= 4
    """, [migration_id])
    conn.execute("UPDATE review_queue SET status = 'SUPERSEDED' WHERE migration_id = ?", [migration_id])
    conn.execute("UPDATE reconciliation_ledger SET superseded = TRUE WHERE migration_id = ?", [migration_id])
    conn.execute("UPDATE domain_signoffs SET superseded = TRUE WHERE migration_id = ?", [migration_id])


def wipe_workspace(migration_id):
    temporary = migration_directory(settings.TEMP_WORKSPACE_DIR, migration_id)
    export = package_path(migration_id)
    if temporary.is_symlink() or export.resolve().is_relative_to(temporary):
        raise HTTPException(409, "The signed package and temporary workspace must remain separate.")
    if temporary.exists():
        shutil.rmtree(temporary)
    close_workspace_db(migration_id)
