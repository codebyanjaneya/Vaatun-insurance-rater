"""Groq vision provider (official `groq` SDK, OpenAI-style chat completions, JSON mode).

Configuration (environment): GROQ_API_KEY (required), GROQ_MODEL (default qwen/qwen3.8-27b — a preview model),
optional GROQ_TPM_LIMIT, GROQ_PRICE_INPUT_PER_M / GROQ_PRICE_OUTPUT_PER_M (USD, default 0.80 / 4.00 from the Groq
models page, 2026-11-27), GROQ_MAX_OUTPUT_TOKENS, GROQ_REASONING_EFFORT ("none" by default; dropped automatically if
the model rejects it).

The API key is only ever passed to the SDK client; it is never logged, printed or included in errors.
"""
from __future__ import annotations

import base64
import logging
import os
import re
import time

from .prompt import ExtractionRequest, ImagePart, TextPart
from .provider import (ProviderError, ProviderOutputTruncated, ProviderQuotaExhausted, ProviderRateLimited,
                       ProviderRequestTooLarge,
                       ProviderResult, ProviderTimeout, ProviderUnavailable)

log = logging.getLogger("extraction.groq")

DEFAULT_MODEL = "qwen/qwen3.8-27b"
IMAGE_TOKENS = 2048          # Groq vision docs: each image counts as 2048 input tokens (qwen/qwen3.8-27b)
MAX_IMAGES = 3               # Groq vision docs: max 3 images per request for this model
CHARS_PER_TOKEN = 3.0        # conservative estimate for prompt text
OUTPUT_PER_PAGE = 600       # compact output of one dense schedule page (observed 2026-11-28); plans batches
LONG_WAIT_S = 120            # a 429 asking for a longer wait is treated as an exhausted (daily) quota


def _duration(s: str | None) -> float | None:
    """Groq reset headers look like '7.66s', '2m59.56s', '1h2m3s', '350ms'."""
    if not s:
        return None
    total, found = 0.0, False
    for num, unit in re.findall(r"([\d.]+)(ms|h|m|s)", s):
        found = True
        total += float(num) * {"h": 3600, "m": 60, "s": 1, "ms": 0.001}[unit]
    return total if found else None


class GroqProvider:
    name = "groq"
    external = True

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, *, client=None, tpm_limit: int | None = None,
                 max_output_tokens: int = 2500, price_in: float = 0.80, price_out: float = 4.00,
                 reasoning_effort: str | None = "none", itpm_limit: int | None = None,
                 otpm_limit: int | None = None, sleep=time.sleep,
                 clock=time.monotonic):
        if client is None:
            import groq
            client = groq.Groq(api_key=api_key, max_retries=0)    # the pipeline owns retries
        self.client, self.model = client, model
        self.tpm_limit, self.max_output_tokens = tpm_limit, max_output_tokens
        self.itpm_limit = itpm_limit              # input tokens/minute (not reported in headers)
        self.otpm_limit = otpm_limit              # output tokens/minute (not reported in headers)
        self.window: list[tuple[float, int, int, int]] = []   # (time, input, output, total) of recent calls
        self.price_in, self.price_out = price_in, price_out
        self.reasoning_effort = reasoning_effort
        self.sleep, self.clock = sleep, clock
        self.remaining_tokens: int | None = None
        self.tokens_reset_at: float | None = None
        self.last_limits: dict = {}

    @classmethod
    def from_env(cls, **kw) -> "GroqProvider":
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise ProviderError("GROQ_API_KEY is not set (configure it in the environment or a git-ignored .env)")
        env = os.environ.get
        return cls(key, env("GROQ_MODEL") or DEFAULT_MODEL,
                   tpm_limit=int(env("GROQ_TPM_LIMIT")) if env("GROQ_TPM_LIMIT") else None,
                   itpm_limit=int(env("GROQ_ITPM_LIMIT")) if env("GROQ_ITPM_LIMIT") else None,
                   otpm_limit=int(env("GROQ_OTPM_LIMIT")) if env("GROQ_OTPM_LIMIT") else None,
                   max_output_tokens=int(env("GROQ_MAX_OUTPUT_TOKENS") or 2500),
                   price_in=float(env("GROQ_PRICE_INPUT_PER_M") or 0.80),
                   price_out=float(env("GROQ_PRICE_OUTPUT_PER_M") or 4.00),
                   reasoning_effort=(env("GROQ_REASONING_EFFORT") or "none") or None, **kw)

    # ----------------------------------------------------------------------- account checks (no document data)

    def verify_model(self) -> dict:
        # models.list(), not retrieve(): retrieve() puts the id in the URL path and ids such as
        # "qwen/qwen3.8-27b" contain a slash, which returns 404 although the model is available.
        try:
            models = self.client.models.list().data
        except Exception as e:
            raise self._map(e) from None
        m = next((x for x in models if x.id == self.model), None)
        if m is None:
            raise ProviderError(f"Groq model '{self.model}' is not available to this account")
        info = {k: getattr(m, k, None) for k in ("id", "owned_by", "active", "context_window")}
        if info.get("active") is False:
            raise ProviderError(f"model {self.model} is not active for this account")
        return info

    def probe_limits(self) -> dict:
        """One-token text request (no document data) to read this account's rate-limit headers."""
        try:
            raw = self.client.chat.completions.with_raw_response.create(
                model=self.model, messages=[{"role": "user", "content": "Reply with: ok"}],
                max_completion_tokens=1, temperature=0)
        except Exception as e:
            raise self._map(e) from None
        self._update_budget(raw.headers)
        return dict(self.last_limits)

    # ----------------------------------------------------------------------- batching budget

    def input_estimate(self, request: ExtractionRequest) -> int:
        return int(request.text_chars() / CHARS_PER_TOKEN) + IMAGE_TOKENS * request.image_count()

    def out_cap(self) -> int:
        """Requested output tokens: the configured maximum kept under the output-tokens-per-minute limit (Groq
        refuses a request whose expected output alone exceeds it)."""
        return min(self.max_output_tokens, self.otpm_limit - 50) if self.otpm_limit else self.max_output_tokens

    def estimate_tokens(self, request: ExtractionRequest) -> int:
        return self.input_estimate(request) + self.out_cap()

    def _limits(self) -> tuple[int, int]:
        """(input tokens/minute, total tokens/minute). Learns the account limit with a 1-token probe if unknown."""
        if not self.tpm_limit:
            self.probe_limits()
        tpm = self.tpm_limit or 6000
        itpm = self.itpm_limit or tpm - self.out_cap()               # unknown ITPM: assume output is reserved
        return min(itpm, tpm - self.out_cap()), tpm

    def max_images_for(self, request_chars: int) -> int:
        itpm, _ = self._limits()
        room = itpm - int(request_chars / CHARS_PER_TOKEN)
        n = min(MAX_IMAGES, room // IMAGE_TOKENS, max(1, self.out_cap() // OUTPUT_PER_PAGE))
        if n < 1:
            raise ProviderRequestTooLarge(f"even one page image does not fit the {itpm} input tokens/minute "
                                          "limit with the current prompt")
        return n

    def _update_budget(self, headers) -> None:
        g = headers.get
        lim = {"requests_per_day": g("x-ratelimit-limit-requests"),
               "remaining_requests_today": g("x-ratelimit-remaining-requests"),
               "tokens_per_minute": g("x-ratelimit-limit-tokens"),
               "remaining_tokens_this_minute": g("x-ratelimit-remaining-tokens"),
               "tokens_reset": g("x-ratelimit-reset-tokens")}
        self.last_limits = {k: v for k, v in lim.items() if v is not None}
        if lim["tokens_per_minute"] and not self.tpm_limit:
            self.tpm_limit = int(float(lim["tokens_per_minute"]))
        if lim["remaining_tokens_this_minute"] is not None:
            self.remaining_tokens = int(float(lim["remaining_tokens_this_minute"]))
            reset = _duration(lim["tokens_reset"])
            self.tokens_reset_at = self.clock() + reset if reset is not None else None

    def _wait_for_budget(self, request: ExtractionRequest) -> None:
        """Own 60-second sliding window over input and total tokens (headers only report total tokens, and Groq
        also enforces a separate input-tokens-per-minute limit), plus the header-reported reset."""
        need_in, need_total = self.input_estimate(request), self.estimate_tokens(request)
        itpm, tpm = self._limits()
        if need_in > itpm or need_total > tpm:
            raise ProviderRequestTooLarge(f"request needs ~{need_in} input / {need_total} total tokens; limits are "
                                          f"{itpm} input and {tpm} total per minute")
        while True:
            now = self.clock()
            self.window = [w for w in self.window if now - w[0] < 60]
            used_in = sum(w[1] for w in self.window)
            used_out = sum(w[2] for w in self.window)
            used_total = sum(w[3] for w in self.window)
            out_ok = not self.otpm_limit or used_out + self.out_cap() <= self.otpm_limit
            if used_in + need_in <= itpm and used_total + need_total <= tpm and out_ok:
                break
            wait = 60 - (now - self.window[0][0]) + 0.5
            log.info("pacing: waiting %.1fs for the per-minute token window", wait)
            self.sleep(wait)
        if self.remaining_tokens is not None and need_total > self.remaining_tokens and self.tokens_reset_at:
            wait = self.tokens_reset_at - self.clock()
            if wait > 0:
                log.info("pacing: waiting %.1fs for the tokens-per-minute reset", wait)
                self.sleep(min(wait + 0.5, 65))
            self.remaining_tokens = None

    # ----------------------------------------------------------------------- the call

    def _content(self, request: ExtractionRequest) -> list:
        out = []
        for p in request.parts:
            if isinstance(p, TextPart):
                out.append({"type": "text", "text": p.text})
            elif isinstance(p, ImagePart):
                url = "data:image/png;base64," + base64.b64encode(p.png).decode()
                out.append({"type": "image_url", "image_url": {"url": url}})
        if request.repair_hint:
            out.append({"type": "text", "text": request.repair_hint})
        return out

    def complete(self, request: ExtractionRequest, *, timeout_s: float, _retry: bool = False) -> ProviderResult:
        self._wait_for_budget(request)
        kwargs = dict(model=self.model, temperature=0, response_format={"type": "json_object"},
                      max_completion_tokens=self.out_cap(), timeout=timeout_s,
                      messages=[{"role": "system", "content": request.system},
                                {"role": "user", "content": self._content(request)}])
        if self.reasoning_effort:
            kwargs["reasoning_effort"] = self.reasoning_effort
        start = self.clock()
        try:
            raw = self.client.chat.completions.with_raw_response.create(**kwargs)
        except Exception as e:
            if self.reasoning_effort and _rejects_param(e, "reasoning"):
                log.info("model rejected reasoning_effort; retrying without it")
                self.reasoning_effort = None
                return self.complete(request, timeout_s=timeout_s)
            before = self.out_cap()
            err = self._map(e)
            if isinstance(err, ProviderRequestTooLarge) and self.out_cap() < before and not _retry:
                # a newly learned output limit lowers the request: retry once with the smaller output cap
                log.info("learned output limit %s; retrying with max output %d", self.otpm_limit, self.out_cap())
                return self.complete(request, timeout_s=timeout_s, _retry=True)
            raise err from None
        self._update_budget(raw.headers)
        resp = raw.parse()
        u = resp.usage
        tin_ = getattr(u, "prompt_tokens", 0) or self.input_estimate(request)
        tout_ = getattr(u, "completion_tokens", 0) or self.out_cap()
        self.window.append((self.clock(), tin_, tout_, tin_ + tout_))
        choice = resp.choices[0]
        if choice.finish_reason == "length":
            raise ProviderOutputTruncated(f"model output hit the {self.out_cap()}-token cap; the request must be "
                                          "split (fewer pages or fields)")
        usage = resp.usage
        tin, tout = getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0
        return ProviderResult(text=choice.message.content or "", input_tokens=tin, output_tokens=tout,
                              latency_s=round(self.clock() - start, 3), model=getattr(resp, "model", self.model),
                              cost_usd=(tin * self.price_in + tout * self.price_out) / 1_000_000)

    # ----------------------------------------------------------------------- error mapping

    def _map(self, e: Exception) -> ProviderError:
        import groq
        status = getattr(e, "status_code", None)
        msg = _safe_message(e)
        if isinstance(e, groq.APITimeoutError):
            return ProviderTimeout("Groq request timed out")
        if isinstance(e, groq.APIConnectionError):
            return ProviderUnavailable("could not connect to Groq")
        if m := re.search(r"input tokens per minute.*?Limit (\d+)", msg, re.I):
            self.itpm_limit = int(m[1])           # learned from the error; used for later batch sizing
        if m := re.search(r"output tokens per minute.*?Limit (\d+)", msg, re.I):
            self.otpm_limit = int(m[1])           # learned from the error; caps max_completion_tokens
        if re.search(r"request too large|exceed the enforced limit|reduce max_tokens", msg, re.I):
            return ProviderRequestTooLarge(f"Groq request too large: {msg}")    # size problem, not a wait
        if isinstance(e, groq.RateLimitError):
            headers = getattr(getattr(e, "response", None), "headers", {}) or {}
            retry = _duration(headers.get("retry-after") and f"{headers.get('retry-after')}s")
            if (retry is not None and retry > LONG_WAIT_S) or re.search(r"per day|\bTPD\b|\bRPD\b", msg, re.I):
                stated = re.search(r"try again in ((?:[\d.]+(?:ms|h|m|s))+)", msg)
                return ProviderQuotaExhausted(f"Groq quota exhausted: {msg}",
                                              retry_after=_duration(stated and stated[1]) or retry)
            return ProviderRateLimited(f"Groq rate limit: {msg}", retry_after=retry)
        if status == 400 and re.search(r"failed to generate json|json_validate_failed", msg + _error_code(e), re.I):
            # JSON mode cut off at the output cap (or invalid JSON): never parse it; the request must be made smaller
            return ProviderOutputTruncated(f"Groq JSON mode could not complete the output within "
                                           f"{self.out_cap()} tokens: {msg}")
        if status == 413 or re.search(r"too large|context length|maximum context", msg, re.I):
            return ProviderRequestTooLarge(f"Groq request too large: {msg}")
        if isinstance(e, (groq.AuthenticationError, groq.PermissionDeniedError)):
            return ProviderError("Groq authentication/permission failed (check GROQ_API_KEY and model access)")
        if isinstance(e, groq.NotFoundError):
            return ProviderError(f"Groq model '{self.model}' not available to this account")
        if isinstance(e, groq.InternalServerError) or (status and status >= 500):
            return ProviderUnavailable(f"Groq server error {status}")
        if isinstance(e, groq.APIStatusError):
            return ProviderError(f"Groq API error {status}: {msg}")
        return ProviderError(f"Groq client error ({type(e).__name__})")


def _safe_message(e: Exception) -> str:
    """Error body message only (never request content); trimmed."""
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        msg = err.get("message") if isinstance(err, dict) else str(err)
    else:
        msg = getattr(e, "message", "") or type(e).__name__
    return re.sub(r"gsk_[A-Za-z0-9]+", "[key]", str(msg))[:300]


def _error_code(e: Exception) -> str:
    body = getattr(e, "body", None)
    err = body.get("error", body) if isinstance(body, dict) else None
    return str(err.get("code", "")) if isinstance(err, dict) else ""


def _rejects_param(e: Exception, name: str) -> bool:
    return getattr(e, "status_code", None) == 400 and name in _safe_message(e).lower()
