"""Guarded AI transport and exact response replay for synthetic benchmarks."""

import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
from types import SimpleNamespace

from app.config import settings
from app.services.masking import assert_no_pii_in_payload
from app.services import gemini_transport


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


class GuardedProvider:
    def __init__(self, mode, scope, raw_tokens, *, record=False, guard=assert_no_pii_in_payload):
        self.mode = mode
        self.provider = settings.AI_PROVIDER
        self.scope = {**scope, "provider": self.provider}
        self.raw_tokens = raw_tokens
        self.record = record
        self.guard = guard
        self.client = None
        self.exchanges = {}

    @property
    def file(self):
        return Path(settings.AI_REPLAY_DIR) / (request_hash(self.scope) + ".json")

    def validate(self, request):
        self.guard(request, self.raw_tokens)

    async def send(self, request, *, before_send=None):
        wire = ({"provider": "gemini", "model": request["model"], "body": gemini_transport.wire_body(request)}
                if self.provider == "gemini" else request)
        self.validate(wire)
        if before_send is not None:
            before_send(wire)
        digest = request_hash(wire)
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
        if self.record:
            self.guard(blocks, self.raw_tokens)
            self.exchanges[digest] = {"content": blocks, "usage": counts, "stop_reason": stop_reason}
        return content, blocks, counts, stop_reason, elapsed

    def save(self):
        if not self.record or not self.exchanges:
            return
        self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(mode="w", dir=self.file.parent, delete=False) as output:
            json.dump(self.exchanges, output, sort_keys=True)
        Path(output.name).replace(self.file)
