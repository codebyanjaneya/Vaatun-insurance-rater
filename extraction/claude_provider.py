"""Claude vision provider (official `anthropic` SDK, Messages API).

Configuration (environment): ANTHROPIC_API_KEY (required), ANTHROPIC_MODEL (default claude-opus-5-5),
optional ANTHROPIC_EFFORT (default "medium"), ANTHROPIC_MAX_OUTPUT_TOKENS (default 16000),
ANTHROPIC_PRICE_INPUT_PER_M / ANTHROPIC_PRICE_OUTPUT_PER_M (USD; defaults follow the model's list price).

The model is asked for one JSON object (the prompt carries the schema in text); the pipeline validates it strictly
against the page text and labels, exactly as for any other provider. No sampling parameters are sent (current Claude
models reject them) and the API key is only ever passed to the SDK client: it is never logged or put in an error.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from pathlib import Path

from .prompt import ExtractionRequest, ImagePart, TextPart
from .provider import (ProviderBudgetExceeded, ProviderError, ProviderOutputTruncated, ProviderQuotaExhausted,
                       ProviderRateLimited, ProviderRequestTooLarge, ProviderResult, ProviderTimeout,
                       ProviderUnavailable)

log = logging.getLogger("extraction.claude")

DEFAULT_MODEL = "claude-opus-5-5"
MAX_IMAGES = 4                       # page images per request (the pipeline batches pages to this size)
LONG_WAIT_S = 120                    # a 429 asking for a longer wait is treated as an exhausted quota
PRICES = {                           # USD per million tokens (input, output); list prices, 2026-11
    "claude-opus-5-5": (4.00, 20.00), "claude-sonnet-5-5": (2.00, 10.00), "claude-haiku-5-5": (0.10, 0.50),
}
IMAGE_TOKENS_ESTIMATE = 4000         # conservative: measured 2.9-3.5k input tokens per rendered page on claude-opus-5-5
CHARS_PER_TOKEN = 3.0
DAY_S = 86400
# Spending limits (USD), enforced BEFORE every request by reserving that request's worst case (estimated input +
# the full max_tokens output). Defaults are deliberately small; raising them is an operator decision.
DEFAULT_MAX_DOCUMENT_USD = 0.75      # one document (measured: 4 pages ~$0.07, 12 pages ~$0.13, 15 pages ~$0.24)
DEFAULT_DAILY_USD = 3.00             # rolling 24 hours, all documents
DEFAULT_TOTAL_USD = 10.00            # lifetime of the ledger file
DEFAULT_MAX_OUTPUT_TOKENS = 8000     # measured peak 2.4k output tokens incl. thinking per call
DEFAULT_LEDGER = Path(__file__).resolve().parent.parent / "runtime" / "anthropic-spend.jsonl"
JSON_ONLY = ("\n\nOUTPUT FORMAT: reply with exactly one JSON object and nothing else: no prose before or after it "
             "and no markdown code fences.")


def _strip_fences(text: str) -> str:
    t = text.strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", t, re.S)
    return m.group(1) if m else t


class SpendLedger:
    """Append-only record of actual spend (one JSON line per call: epoch seconds and USD) that survives restarts.
    One worker runs per machine (file lock), so there is a single writer. With no path it is in-memory only."""

    def __init__(self, path=None, clock=time.time):
        self.path, self.clock = (Path(path) if path else None), clock
        self.entries: list[tuple[float, float]] = []
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    d = json.loads(line)
                    self.entries.append((float(d["t"]), float(d["usd"])))
                except (ValueError, KeyError, TypeError):
                    continue                                   # a damaged line never lowers the recorded total

    def total(self) -> float:
        return sum(u for _, u in self.entries)

    def window(self, seconds: float = DAY_S) -> float:
        now = self.clock()
        return sum(u for t, u in self.entries if t >= now - seconds)

    def add(self, usd: float, note: str | None = None) -> None:
        entry = (self.clock(), float(usd))
        self.entries.append(entry)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            rec = {"t": round(entry[0], 3), "usd": round(entry[1], 6)}
            if note:
                rec["note"] = note
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")

    def seconds_until_room(self, need: float, cap: float) -> float:
        """How long until `need` more USD fits under `cap` in the rolling window (entries age out one by one)."""
        now = self.clock()
        live = sorted((t, u) for t, u in self.entries if t >= now - DAY_S)
        excess = sum(u for _, u in live) + need - cap
        for t, u in live:
            excess -= u
            if excess <= 0:
                return max(t + DAY_S - now, 0.0) + 1.0
        return float(DAY_S)


class ClaudeProvider:
    name = "claude"
    external = True

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, *, client=None, effort: str | None = "medium",
                 max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS, price_in: float | None = None,
                 price_out: float | None = None, clock=time.monotonic, ledger: SpendLedger | None = None,
                 max_document_usd: float = DEFAULT_MAX_DOCUMENT_USD, daily_usd: float = DEFAULT_DAILY_USD,
                 total_usd: float = DEFAULT_TOTAL_USD):
        if client is None:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key, max_retries=0)      # the pipeline owns retries
        self.client, self.model, self.effort = client, model, effort
        self.max_output_tokens = max_output_tokens
        if model not in PRICES and (price_in is None or price_out is None):
            # an unknown price would make every spending limit meaningless (cost computed as zero)
            raise ProviderError(f"no known price for model '{model}': set ANTHROPIC_PRICE_INPUT_PER_M and "
                                "ANTHROPIC_PRICE_OUTPUT_PER_M so spending limits can be enforced")
        default_in, default_out = PRICES.get(model, (0.0, 0.0))
        self.price_in = default_in if price_in is None else price_in
        self.price_out = default_out if price_out is None else price_out
        self.clock = clock
        self.ledger = ledger if ledger is not None else SpendLedger(None)
        self.max_document_usd, self.daily_usd, self.total_usd = max_document_usd, daily_usd, total_usd
        self.doc_spent = 0.0

    @classmethod
    def from_env(cls, **kw) -> "ClaudeProvider":
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ProviderError("ANTHROPIC_API_KEY is not set (configure it in the environment file)")
        env = os.environ.get
        return cls(key, env("ANTHROPIC_MODEL") or DEFAULT_MODEL, effort=(env("ANTHROPIC_EFFORT") or "medium") or None,
                   max_output_tokens=int(env("ANTHROPIC_MAX_OUTPUT_TOKENS") or DEFAULT_MAX_OUTPUT_TOKENS),
                   ledger=SpendLedger(env("ANTHROPIC_LEDGER_PATH") or DEFAULT_LEDGER),
                   max_document_usd=float(env("ANTHROPIC_MAX_DOCUMENT_USD") or DEFAULT_MAX_DOCUMENT_USD),
                   daily_usd=float(env("ANTHROPIC_DAILY_BUDGET_USD") or DEFAULT_DAILY_USD),
                   total_usd=float(env("ANTHROPIC_TOTAL_BUDGET_USD") or DEFAULT_TOTAL_USD),
                   price_in=float(env("ANTHROPIC_PRICE_INPUT_PER_M")) if env("ANTHROPIC_PRICE_INPUT_PER_M") else None,
                   price_out=float(env("ANTHROPIC_PRICE_OUTPUT_PER_M")) if env("ANTHROPIC_PRICE_OUTPUT_PER_M") else None,
                   **kw)

    # ----------------------------------------------------------------------- batching

    def max_images_for(self, request_chars: int) -> int:
        return MAX_IMAGES

    # ----------------------------------------------------------------------- spending limits

    def begin_document(self, key: str | None = None) -> None:
        """Called by the pipeline when a document starts: the per-document limit counts from zero."""
        self.doc_spent = 0.0

    def worst_case_cost(self, request: ExtractionRequest) -> float:
        tokens_in = (request.text_chars() + len(request.system)) / CHARS_PER_TOKEN \
            + IMAGE_TOKENS_ESTIMATE * request.image_count()
        return (tokens_in * self.price_in + self.max_output_tokens * self.price_out) / 1_000_000

    def budget_status(self) -> dict:
        return {"per_document_usd": self.max_document_usd, "per_24h_usd": self.daily_usd,
                "lifetime_usd": self.total_usd, "spent_24h_usd": round(self.ledger.window(), 4),
                "spent_total_usd": round(self.ledger.total(), 4)}

    def _check_budget(self, need: float) -> None:
        if self.doc_spent + need > self.max_document_usd:
            raise ProviderBudgetExceeded(f"per-document spending limit (${self.max_document_usd:.2f}) would be "
                                         f"exceeded; ${self.doc_spent:.3f} already spent on this document")
        if self.ledger.total() + need > self.total_usd:
            raise ProviderBudgetExceeded(f"lifetime spending limit (${self.total_usd:.2f}) would be exceeded; "
                                         f"${self.ledger.total():.2f} spent so far")
        if self.ledger.window() + need > self.daily_usd:
            raise ProviderQuotaExhausted(f"24-hour spending limit (${self.daily_usd:.2f}) would be exceeded; "
                                         f"${self.ledger.window():.2f} spent in the last 24 hours",
                                         retry_after=self.ledger.seconds_until_room(need, self.daily_usd))

    # ----------------------------------------------------------------------- the call

    def _content(self, request: ExtractionRequest) -> list:
        out = []
        for p in request.parts:
            if isinstance(p, TextPart):
                out.append({"type": "text", "text": p.text})
            elif isinstance(p, ImagePart):
                out.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                        "data": base64.b64encode(p.png).decode()}})
        if request.repair_hint:
            out.append({"type": "text", "text": request.repair_hint})
        return out

    def complete(self, request: ExtractionRequest, *, timeout_s: float) -> ProviderResult:
        self._check_budget(self.worst_case_cost(request))          # refused before anything is sent
        kwargs = dict(model=self.model, max_tokens=self.max_output_tokens, timeout=timeout_s,
                      system=request.system + JSON_ONLY,
                      messages=[{"role": "user", "content": self._content(request)}])
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        start = self.clock()
        try:
            resp = self.client.messages.create(**kwargs)
        except Exception as e:                      # noqa: BLE001 - mapped onto the provider exception types
            raise self._map(e) from None
        u = resp.usage
        tin = (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) \
            + (getattr(u, "cache_creation_input_tokens", 0) or 0)
        tout = getattr(u, "output_tokens", 0) or 0
        cost = (tin * self.price_in + tout * self.price_out) / 1_000_000
        self.doc_spent += cost                                   # billed whatever the stop reason below turns out to be
        self.ledger.add(cost)
        if resp.stop_reason == "max_tokens":
            raise ProviderOutputTruncated(f"model output hit the {self.max_output_tokens}-token cap; the request "
                                          "must be split (fewer pages or fields)")
        if resp.stop_reason == "refusal":
            raise ProviderError("the model declined to process this request (refusal)")
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        return ProviderResult(text=_strip_fences(text), input_tokens=tin, output_tokens=tout,
                              latency_s=round(self.clock() - start, 3), model=getattr(resp, "model", self.model),
                              cost_usd=cost)

    # ----------------------------------------------------------------------- account check (no document data)

    def verify_model(self) -> dict:
        try:
            m = self.client.models.retrieve(self.model)
        except Exception as e:                      # noqa: BLE001
            raise self._map(e) from None
        return {"id": m.id, "display_name": getattr(m, "display_name", None)}

    # ----------------------------------------------------------------------- error mapping

    def _map(self, e: Exception) -> ProviderError:
        import anthropic
        status = getattr(e, "status_code", None)
        msg = _safe_message(e)
        if isinstance(e, anthropic.APITimeoutError):
            return ProviderTimeout("Claude request timed out")
        if isinstance(e, anthropic.APIConnectionError):
            return ProviderUnavailable("could not connect to the Anthropic API")
        if isinstance(e, anthropic.RateLimitError):
            headers = getattr(getattr(e, "response", None), "headers", {}) or {}
            try:
                retry = float(headers.get("retry-after")) if headers.get("retry-after") else None
            except ValueError:
                retry = None
            if retry is not None and retry > LONG_WAIT_S:
                return ProviderQuotaExhausted(f"Claude rate limit with a long wait: {msg}", retry_after=retry)
            return ProviderRateLimited(f"Claude rate limit: {msg}", retry_after=retry)
        if status == 529 or isinstance(e, anthropic.InternalServerError) or (status and status >= 500):
            return ProviderUnavailable(f"Claude server error {status}")
        if status == 413 or re.search(r"too large|too long|context (length|window)|exceed", msg, re.I):
            return ProviderRequestTooLarge(f"Claude request too large: {msg}")
        if isinstance(e, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
            return ProviderError("Claude authentication/permission failed (check ANTHROPIC_API_KEY and model access)")
        if isinstance(e, anthropic.NotFoundError):
            return ProviderError(f"Claude model '{self.model}' not available to this account")
        if isinstance(e, anthropic.APIStatusError):
            return ProviderError(f"Claude API error {status}: {msg}")
        return ProviderError(f"Claude client error ({type(e).__name__})")


def _safe_message(e: Exception) -> str:
    """Error body message only (never request content); keys scrubbed and trimmed."""
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        msg = err.get("message") if isinstance(err, dict) else str(err)
    else:
        msg = getattr(e, "message", "") or type(e).__name__
    return re.sub(r"sk-ant-[A-Za-z0-9_-]+", "[key]", str(msg))[:300]
