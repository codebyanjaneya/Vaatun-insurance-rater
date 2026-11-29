"""Provider-independent interface. A provider turns an ExtractionRequest into model text (JSON expected).

Concrete providers map their SDK errors onto the exception types below, honour `timeout_s`, and may expose
`max_images_for(request_chars)` to tell the pipeline how many page images fit into one request.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .prompt import ExtractionRequest


@dataclass
class ProviderResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    model: str | None = None
    cost_usd: float = 0.0


class ProviderError(Exception):
    """Non-retryable provider failure (bad request, auth, refusal...). Message must not contain document text."""
    cost_usd = 0.0                     # cost of a failed request that was nevertheless billed (paid providers)


class ProviderTimeout(ProviderError):
    pass


class ProviderRateLimited(ProviderError):
    def __init__(self, message: str = "rate limited", retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class ProviderUnavailable(ProviderError):
    """Transient server-side failure (5xx / overloaded)."""


class ProviderQuotaExhausted(ProviderError):
    """Daily (or other long-window) quota exhausted: waiting minutes inside a request makes no sense.
    `retry_after` (seconds), when the provider states it, lets a job queue resume at the reset."""

    def __init__(self, message: str = "quota exhausted", retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class ProviderBudgetExceeded(ProviderError):
    """A spending limit (per document or lifetime) would be exceeded by the next call: it is refused BEFORE any
    request is sent, and retrying cannot help. Message names the limit, never document text."""


class ProviderRequestTooLarge(ProviderError):
    """Request exceeds a per-request or per-minute token limit; must be split, not retried."""


class ProviderOutputTruncated(ProviderRequestTooLarge):
    """The model stopped at the output cap: the JSON is incomplete and must never be parsed."""


RETRYABLE = (ProviderTimeout, ProviderRateLimited, ProviderUnavailable)


class VisionProvider(Protocol):
    name: str
    model: str

    def complete(self, request: ExtractionRequest, *, timeout_s: float) -> ProviderResult | str: ...


class StaticProvider:
    """Replays prepared outputs (strings, or exceptions to raise). For tests and offline development only;
    it never sees or interprets the document."""

    name, model = "static", "none"
    external = False                     # never transmits anything

    def __init__(self, outputs: list, max_images: int | None = None):
        self.outputs = list(outputs)
        self.requests: list[ExtractionRequest] = []
        self.max_images = max_images

    def max_images_for(self, request_chars: int) -> int | None:
        return self.max_images

    def complete(self, request: ExtractionRequest, *, timeout_s: float) -> str:
        self.requests.append(request)
        out = self.outputs.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out(request) if callable(out) else out


MOCK_WARNING = ("MOCK PROVIDER (local development test data): no AI extraction was performed; no facts were read "
                "from the document")


class MockProvider:
    """Local-development stand-in. It never reads the document and never invents facts: every request returns a
    motor-policy answer with NO extracted values plus a warning that marks the result as test data."""

    name, model = "mock", "mock-no-extraction"
    external = False

    def complete(self, request: ExtractionRequest, *, timeout_s: float) -> str:
        import json
        return json.dumps({"document_type": "motor_policy", "fields": {}, "warnings": [MOCK_WARNING]})


class ProviderCacheMiss(ProviderError):
    """Replay mode: the request has no saved result. Never retried, never sent anywhere."""


class ReplayProvider:
    """Cache-only replay of saved REAL extraction results. Uses the live provider's name and model because those are
    part of the checkpoint keys; it never contacts a model: a request without a saved result raises
    ProviderCacheMiss, so a document can only end incomplete or failed, never filled in. Results are reported as
    'groq-replay' to keep them distinct from fresh live extraction and from mock data."""

    external = False
    report_name = "groq-replay"

    def __init__(self, name: str = "groq", model: str | None = None):
        import os
        self.name = name
        self.model = model or os.environ.get("GROQ_MODEL", "qwen/qwen3.8-27b")

    def max_images_for(self, request_chars: int) -> int | None:
        return 1                                   # same batching as the live free-tier run that made the cache

    def complete(self, request: ExtractionRequest, *, timeout_s: float):
        raise ProviderCacheMiss(f"replay mode: no saved result for pages {request.pages} "
                                f"fields {request.fields or 'all'}; nothing was sent")


def _replay():
    import os
    if os.environ.get("APP_ENV", "").lower() == "production":
        raise ProviderError("test providers (mock / replay) are never available when APP_ENV=production")
    if os.environ.get("RATER_ALLOW_REPLAY") != "1":
        raise ProviderError("the replay provider is for local verification only (set RATER_ALLOW_REPLAY=1)")
    return ReplayProvider()


def _mock():
    import os
    if os.environ.get("APP_ENV", "").lower() == "production":
        raise ProviderError("test providers (mock / replay) are never available when APP_ENV=production")
    if os.environ.get("RATER_ALLOW_MOCK_PROVIDER") != "1":
        raise ProviderError("the mock provider is for local development only (set RATER_ALLOW_MOCK_PROVIDER=1)")
    return MockProvider()


def _anthropic():
    from .anthropic_provider import AnthropicProvider
    return AnthropicProvider.from_env()


def _groq():
    from .groq_provider import GroqProvider
    return GroqProvider.from_env()


def _claude():
    from .claude_provider import ClaudeProvider
    return ClaudeProvider.from_env()


# Approved providers: name -> factory reading configuration from the environment.
PROVIDERS: dict[str, object] = {"groq": _groq, "anthropic": _anthropic, "claude": _claude, "mock": _mock,
                                "groq-replay": _replay}


def create_provider(name: str) -> VisionProvider:
    if name not in PROVIDERS:
        raise ProviderError(f"provider '{name}' is not implemented/approved; available: {sorted(PROVIDERS)}")
    return PROVIDERS[name]()
