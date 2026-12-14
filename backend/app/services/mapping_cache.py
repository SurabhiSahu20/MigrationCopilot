"""Persistent request-response storage for the live schema mapper."""

from concurrent.futures import Future
from contextlib import closing, contextmanager
from dataclasses import dataclass
from errno import EACCES, EEXIST, EISDIR, ENOTDIR, EPERM, EROFS
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from threading import Lock
from time import time
from typing import Protocol


SHARED_SCOPE = "shared"
CACHE_ERRORS = (OSError, sqlite3.Error, ValueError)


def account_scope(account_id: str) -> str:
    return "account:" + sha256(account_id.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MappingCacheKey:
    digest: str
    scope: str
    model: str
    prompt_version: str


class MappingCacheRuntime:
    """Coordinate cache misses and disable an unwritable cache for this process."""

    def __init__(self):
        self._lock = Lock()
        self._flights: dict[MappingCacheKey, Future] = {}
        self._disabled = False

    @property
    def enabled(self) -> bool:
        with self._lock:
            return not self._disabled

    def claim(self, key: MappingCacheKey) -> tuple[Future | None, bool]:
        with self._lock:
            if self._disabled:
                return None, False
            future = self._flights.get(key)
            if future is not None:
                return future, False
            future = Future()
            self._flights[key] = future
            return future, True

    def finish(self, key: MappingCacheKey, entry: dict | None) -> None:
        with self._lock:
            future = self._flights.pop(key, None)
        if future is not None:
            future.set_result(entry)

    def disable(self) -> bool:
        with self._lock:
            was_enabled = not self._disabled
            self._disabled = True
            return was_enabled


def is_unwritable(error: Exception) -> bool:
    if isinstance(error, PermissionError) or (
        isinstance(error, OSError) and error.errno in {EACCES, EEXIST, EISDIR, ENOTDIR, EPERM, EROFS}
    ):
        return True
    if not isinstance(error, sqlite3.Error):
        return False
    code = getattr(error, "sqlite_errorcode", 0) or 0
    # SQLite primary result codes for PERM, READONLY and CANTOPEN.
    if (code & 0xFF) in {3, 8, 14}:
        return True
    # Python 3.10 does not expose SQLite result codes.
    return str(error).lower() in {
        "attempt to write a readonly database", "unable to open database file", "access permission denied",
    }


class MappingCacheStore(Protocol):
    def get(self, key: MappingCacheKey) -> dict | None: ...
    def hit(self, key: MappingCacheKey) -> None: ...
    def put_many(self, entries: dict[MappingCacheKey, dict], ttl: int) -> None: ...


class SQLiteMappingCache:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not os.access(self.path.parent, os.W_OK | os.X_OK):
            raise PermissionError("Mapping cache directory is unwritable.")
        # SQLite's default file mode depends on umask. Reserve the file privately first.
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            if self.path.is_symlink() or not self.path.is_file() or self.path.stat().st_mode & 0o077:
                raise PermissionError("Mapping cache must be a private regular file.")
            if not os.access(self.path, os.W_OK):
                raise PermissionError("Mapping cache file is unwritable.")
        else:
            os.close(fd)
        with closing(sqlite3.connect(self.path, timeout=0.25)) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS mapping_cache (
                    digest TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    model TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    ttl_seconds INTEGER NOT NULL,
                    expires_at REAL NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0
                )
            """)
            yield conn

    def get(self, key: MappingCacheKey) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("""
                SELECT response_json FROM mapping_cache
                WHERE digest = ? AND scope = ? AND model = ? AND prompt_version = ? AND expires_at > ?
            """, (key.digest, key.scope, key.model, key.prompt_version, time())).fetchone()
        return json.loads(row[0]) if row else None

    def hit(self, key: MappingCacheKey) -> None:
        with self._connect() as conn:
            conn.execute("""
                UPDATE mapping_cache SET hit_count = hit_count + 1
                WHERE digest = ? AND scope = ? AND expires_at > ?
            """, (key.digest, key.scope, time()))

    def put_many(self, entries: dict[MappingCacheKey, dict], ttl: int) -> None:
        now = time()
        with self._connect() as conn:
            conn.execute("DELETE FROM mapping_cache WHERE expires_at <= ?", (now,))
            conn.executemany("""
                INSERT INTO mapping_cache (
                    digest, scope, model, prompt_version, response_json, created_at, ttl_seconds, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(digest) DO UPDATE SET
                    response_json = excluded.response_json, created_at = excluded.created_at,
                    ttl_seconds = excluded.ttl_seconds, expires_at = excluded.expires_at
            """, [
                (key.digest, key.scope, key.model, key.prompt_version, json.dumps(entry), now, ttl, now + ttl)
                for key, entry in entries.items()
            ])

    def clear(self, *, account_id: str | None = None, prompt_version: str | None = None) -> int:
        if not self.path.exists():
            return 0
        with self._connect() as conn:
            if account_id is not None:
                return conn.execute("DELETE FROM mapping_cache WHERE scope = ?", (account_scope(account_id),)).rowcount
            if prompt_version is not None:
                return conn.execute("DELETE FROM mapping_cache WHERE prompt_version = ?", (prompt_version,)).rowcount
            return conn.execute("DELETE FROM mapping_cache").rowcount


def schema_tool_blocks(blocks, validate_submission, target_names: set[str], *, provider: str) -> list[dict]:
    """Keep schema tool calls and strip human-readable provider text before persistence."""

    if not isinstance(blocks, list) or not blocks:
        raise ValueError("Missing schema tools.")
    safe_blocks = []
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            raise ValueError("Only schema tool calls can be cached.")
        name, args, call_id = block.get("name"), block.get("input"), block.get("id")
        if not isinstance(args, dict) or not isinstance(call_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,128}", call_id
        ):
            raise ValueError("Invalid cached tool call.")
        safe = {"type": "tool_use", "id": call_id, "name": name, "input": args}
        if name == "submit_mapping_proposal":
            proposal = validate_submission(args)
            # All remaining strings are validated aliases, schema fields or transform enums.
            for mapping in proposal.mappings:
                mapping.reasoning = "Previously validated schema mapping."
            for quarantine in proposal.quarantined:
                quarantine.reason = "No supported mapping in the accepted schema proposal."
                quarantine.sample_pattern = "[REDACTED]"
            safe["input"] = proposal.model_dump()
        elif (name == "get_masked_table_profile" and not args) or (
            name == "get_star_target_schema" and args.keys() == {"entity_name"}
            and isinstance(args["entity_name"], str) and args["entity_name"] in target_names
        ):
            # Gemini needs the original function call and opaque signature on follow-up turns.
            if provider == "gemini":
                part = block.get("_gemini_part")
                call = part.get("functionCall") if isinstance(part, dict) else None
                if (not isinstance(call, dict) or part.keys() - {"functionCall", "thoughtSignature", "thought"}
                        or call.keys() - {"name", "args", "id"} or call.get("name") != name
                        or call.get("args", {}) != args or ("id" in call and call["id"] != call_id)
                        or ("thought" in part and not isinstance(part["thought"], bool))
                        or ("thoughtSignature" in part and not re.fullmatch(
                            r"[a-zA-Z0-9_+/=-]{1,16384}", part["thoughtSignature"]
                        ))):
                    raise ValueError("Invalid Gemini tool metadata.")
                safe["_gemini_part"] = part
            elif block.get("caller") == {"type": "direct"}:
                safe["caller"] = block["caller"]
            if safe != block:
                raise ValueError("Unsupported metadata on a follow-up tool call.")
        else:
            raise ValueError("Unknown or malformed mapping tool.")
        safe_blocks.append(safe)
    return safe_blocks
