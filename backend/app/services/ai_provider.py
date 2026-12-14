"""Guarded AI transport and exact response replay for synthetic benchmarks."""

import asyncio
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import logging
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
from types import SimpleNamespace
from typing import Callable

from app.config import settings
from app.services.mapping_cache import (
    CACHE_ERRORS, MappingCacheKey, MappingCacheRuntime, MappingCacheStore, is_unwritable,
)
from app.services.masking import PIILeakageBlockedError, assert_no_pii_in_payload
from app.services import gemini_transport


logger = logging.getLogger(__name__)
cache_runtime = MappingCacheRuntime()


@dataclass(frozen=True)
class MappingCachePolicy:
    store: MappingCacheStore
    scope: str
    prompt_version: str
    metadata: dict
    ttl: int
    prepare_blocks: Callable[[list], list]
    observe: Callable[[str, str], None]


class ReplayMiss(ValueError):
    pass


def request_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def provider_key():
    return settings.GEMINI_API_KEY if settings.AI_PROVIDER == "gemini" else settings.ANTHROPIC_API_KEY


def model_name():
    return settings.GEMINI_MODEL if settings.AI_PROVIDER == "gemini" else settings.ANTHROPIC_MODEL


def live_available():
    key = provider_key()
    return bool(key) and not key.startswith("mock")


def workspace_can_use_provider(conn, migration_id):
    """Allow the built-in bundle or explicitly identified synthetic uploads for Gemini."""
    if settings.AI_PROVIDER != "gemini" or settings.GEMINI_ALLOW_NON_SYNTHETIC:
        return True
    result = conn.execute("""
        SELECT synthetic_manifest IS NOT NULL OR synthetic_upload
        FROM migrations WHERE migration_id = ?
    """, [migration_id]).fetchone()
    return bool(result and result[0])


class ProviderPolicyError(ValueError):
    pass


def reserve_workspace_call(conn, migration_id, provider, wire, max_output):
    input_bound = len(json.dumps(wire, ensure_ascii=False).encode("utf-8")) + 1024
    tokens = input_bound + max_output
    cost_limit = settings.AI_MAX_ESTIMATED_USD
    if cost_limit is not None and not (settings.AI_INPUT_USD_PER_MILLION and settings.AI_OUTPUT_USD_PER_MILLION):
        raise ProviderPolicyError("provider_price_configuration_missing")
    price = (settings.AI_INPUT_USD_PER_MILLION * input_bound
             + settings.AI_OUTPUT_USD_PER_MILLION * max_output) / Decimal(1_000_000)
    row = conn.execute("""
        UPDATE migrations SET ai_calls = ai_calls + 1, ai_reserved_tokens = ai_reserved_tokens + ?,
            ai_reserved_usd = ai_reserved_usd + ?
        WHERE migration_id = ? AND ai_calls < ? AND ai_reserved_tokens + ? <=?
          AND (ai_reserved_usd + ? <= ?)
          AND (? OR synthetic_manifest IS NOT NULL OR synthetic_upload)
        RETURNING ai_calls
    """, [tokens, price, migration_id, settings.AI_MAX_CALLS_PER_MIGRATION, tokens,
          settings.AI_MAX_RESERVED_TOKENS, price, cost_limit if cost_limit is not None else Decimal("999999"),
          provider != "gemini" or settings.GEMINI_ALLOW_NON_SYNTHETIC]).fetchone()
    if row is None:
        raise ProviderPolicyError("provider_budget_or_synthetic_policy")


class GuardedProvider:
    def __init__(self, mode, scope, raw_tokens, *, record=False, guard=assert_no_pii_in_payload,
                 workspace=None, mapping_cache: MappingCachePolicy | None = None):
        self.mode = mode
        self.provider = settings.AI_PROVIDER
        self.scope = {**scope, "provider": self.provider}
        self.raw_tokens = raw_tokens
        self.record = record
        self.workspace = workspace
        self.guard = guard
        self.client = None
        self.exchanges = {}
        self.mapping_cache = mapping_cache if mode == "live" and not record else None
        self.pending_cache: dict[MappingCacheKey, dict] = {}
        self.cache_flights: set[MappingCacheKey] = set()
        self.cacheable_run = True

    @property
    def file(self):
        return Path(settings.AI_REPLAY_DIR) / (request_hash(self.scope) + ".json")

    def validate(self, request):
        self.guard(request, self.raw_tokens)

    def _cache_error(self, operation, error):
        if is_unwritable(error):
            if cache_runtime.disable():
                logger.warning("AI schema cache path is unwritable. Cache disabled for this process.")
        elif cache_runtime.enabled:
            logger.warning("AI schema cache %s ignored (%s)", operation, type(error).__name__)

    def _validated_entry(self, entry):
        if entry is not None:
            blocks = entry["content"]
            self.validate(blocks)
            if (self.mapping_cache.prepare_blocks(blocks) != blocks
                    or entry["stop_reason"] not in {"tool_use", "STOP"}):
                raise ValueError("Invalid persisted mapping exchange.")
        return entry

    def _reuse_mapping(self, key, entry):
        if not cache_runtime.enabled:
            return None
        cache = self.mapping_cache
        try:
            cache.store.hit(key)
        except CACHE_ERRORS as exc:
            self._cache_error("hit counter", exc)
        if not cache_runtime.enabled:
            return None
        cache.observe("cache_hit", key.digest)
        blocks = deepcopy(entry["content"])
        return [SimpleNamespace(**block) for block in blocks], blocks, {}, entry["stop_reason"], 0.0

    async def _coalesce_mapping(self, key):
        cache = self.mapping_cache
        while self.cacheable_run:
            future, leader = cache_runtime.claim(key)
            if future is None:
                return None
            if leader:
                self.cache_flights.add(key)
            try:
                # A cancelled waiter must not cancel the shared future.
                entry = (cache.store.get(key) if leader
                         else await asyncio.shield(asyncio.wrap_future(future)))
                entry = self._validated_entry(entry)
            except (*CACHE_ERRORS, PIILeakageBlockedError, KeyError, TypeError, RecursionError) as exc:
                self._cache_error("read", exc)
                entry = None
            if entry is not None:
                reused = self._reuse_mapping(key, entry)
                if leader:
                    self.cache_flights.remove(key)
                    cache_runtime.finish(key, entry if reused is not None else None)
                return reused
            if leader:
                if cache_runtime.enabled:
                    cache.observe("cache_miss", key.digest)
                return None
            # The previous leader did not publish a valid result. Compete for the key again.
        return None

    def discard_pending_mapping_cache(self):
        for key in self.cache_flights:
            cache_runtime.finish(key, None)
        self.cache_flights.clear()
        self.pending_cache.clear()

    def _stage_mapping(self, key, blocks, stop_reason):
        if not self.cacheable_run or not cache_runtime.enabled:
            self.discard_pending_mapping_cache()
            return
        try:
            if stop_reason not in {"tool_use", "STOP"}:
                raise ValueError("Incomplete provider response.")
            self.validate(blocks)
            safe_blocks = self.mapping_cache.prepare_blocks(blocks)
            self.validate(safe_blocks)
        except (PIILeakageBlockedError, ValueError, KeyError, TypeError):
            self.cacheable_run = False
            self.discard_pending_mapping_cache()
            return
        self.pending_cache[key] = {"content": safe_blocks, "stop_reason": stop_reason}

    async def send(self, request, *, before_send=None):
        try:
            return await self._send(request, before_send=before_send)
        except (Exception, asyncio.CancelledError):
            self.discard_pending_mapping_cache()
            raise

    async def _send(self, request, *, before_send):
        wire = ({"provider": "gemini", "model": request["model"], "body": gemini_transport.wire_body(request)}
                if self.provider == "gemini" else request)
        self.validate(wire)
        digest = request_hash(wire)
        cache = self.mapping_cache
        key = None
        if cache is not None and self.cacheable_run and cache_runtime.enabled:
            key = MappingCacheKey(
                request_hash({
                    "wire": digest, "provider": self.provider, "model": request["model"],
                    "scope": cache.scope, "prompt_version": cache.prompt_version, **cache.metadata,
                }),
                cache.scope, request["model"], cache.prompt_version,
            )
            cached = await self._coalesce_mapping(key)
            if cached is not None:
                return cached
        if self.mode == "live" and self.workspace is not None:
            conn, migration_id = self.workspace
            reserve_workspace_call(conn, migration_id, self.provider, wire, request["max_tokens"])
        if before_send is not None:
            before_send(wire)
        start = perf_counter()
        if self.mode == "recorded":
            if not self.exchanges:
                try:
                    self.exchanges = json.loads(self.file.read_text())
                except FileNotFoundError:
                    raise ReplayMiss("recording_missing") from None
            if digest not in self.exchanges:
                raise ReplayMiss("request_hash_mismatch")
            entry = self.exchanges[digest]
            self.validate(entry["content"])
            blocks = [SimpleNamespace(**block) for block in entry["content"]]
            # Use the original response blocks and identifiers on follow-up turns.
            return blocks, entry["content"], entry["usage"], entry["stop_reason"], 0.0
        if self.provider == "gemini":
            content, blocks, counts, stop_reason = await gemini_transport.generate(
                request["model"], wire["body"], settings.GEMINI_API_KEY
            )
        else:
            if self.client is None:
                from anthropic import AsyncAnthropic

                self.client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
            response = await self.client.messages.create(**request)
            content = response.content
            blocks = [block.model_dump(exclude_none=True) for block in content]
            usage = getattr(response, "usage", None)
            counts = {field: getattr(usage, field, None) for field in ("input_tokens", "output_tokens")}
            stop_reason = getattr(response, "stop_reason", None)
        elapsed = (perf_counter() - start) * 1000
        if key in self.cache_flights:
            self._stage_mapping(key, blocks, stop_reason)
        if self.record:
            self.guard(blocks, self.raw_tokens)
            self.exchanges[digest] = {"content": blocks, "usage": counts, "stop_reason": stop_reason}
        return content, blocks, counts, stop_reason, elapsed

    def save(self):
        if self.cache_flights:
            try:
                if cache_runtime.enabled and self.pending_cache:
                    self.mapping_cache.store.put_many(self.pending_cache, self.mapping_cache.ttl)
                    for key, entry in self.pending_cache.items():
                        cache_runtime.finish(key, entry)
                        self.cache_flights.remove(key)
            except CACHE_ERRORS as exc:
                self._cache_error("write", exc)
            finally:
                self.discard_pending_mapping_cache()
        if not self.record or not self.exchanges:
            return
        self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(mode="w", dir=self.file.parent, delete=False) as output:
            json.dump(self.exchanges, output, sort_keys=True)
        Path(output.name).replace(self.file)
