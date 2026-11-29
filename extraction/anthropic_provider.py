"""Anthropic (Claude) vision provider: official `anthropic` SDK, Messages API, redacted page images as base64 PNG.

Every request is reserved in the durable spending ledger (extraction/ledger.py) BEFORE it is sent and settled with
the actual billed usage afterwards; a request that would exceed the overall or per-document limit is never sent.
There is no automatic fallback to another (paid) model and the SDK's own retries are off (the pipeline owns retries,
and each retry is reserved separately). Only models with a known price are accepted, so Opus and unknown ids are
refused before any call.

Output modes: "json" sends the shared prompt unchanged (JSON in text, existing parse/repair path); "schema" adds
native schema-enforced structured output (output_config.format) and converts the result back to the compact format,
so parsing, evidence validation and rating stay identical.

Configuration (environment): ANTHROPIC_API_KEY (required), ANTHROPIC_MODEL (claude-haiku-5-5 | claude-sonnet-5-5),
ANTHROPIC_OUTPUT_MODE (json | schema), ANTHROPIC_EFFORT (low | medium | high; default low), ANTHROPIC_THINKING
(adaptive | off), ANTHROPIC_MAX_OUTPUT_TOKENS (default 8000; thinking counts toward it), ANTHROPIC_MAX_IMAGES
(per request, default 4), ANTHROPIC_MAX_IMAGE_PX (long-edge downscale before sending; empty = as rendered),
ANTHROPIC_BUDGET_USD and ANTHROPIC_DOC_BUDGET_USD (required), ANTHROPIC_LEDGER (default runtime/llm-ledger.jsonl),
ANTHROPIC_BUDGET_RUN (ledger scope label, e.g. one per evaluation configuration).

The API key is only passed to the SDK client; it is never logged, printed or included in errors.
"""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import re
import time
from pathlib import Path

from .ledger import Ledger
from .prompt import ExtractionRequest, ImagePart, TextPart
from .provider import (ProviderError, ProviderOutputTruncated, ProviderQuotaExhausted, ProviderRateLimited,
                       ProviderRequestTooLarge, ProviderResult, ProviderTimeout, ProviderUnavailable)
from .response import FIELDS

log = logging.getLogger("extraction.anthropic")
for _n in ("anthropic", "httpx", "httpcore"):          # never let SDK/HTTP debug logging print request bodies
    logging.getLogger(_n).setLevel(logging.WARNING)

# USD per million tokens, from https://platform.claude.com/docs/en/about-claude/pricing (verified 2026-11-29).
# (prompt-token ceiling, input, output); the tier is chosen per request by its total prompt length.
PRICES = {
    "claude-haiku-5-5": [(100_000, 0.10, 0.50), (math.inf, 0.50, 2.50)],
    "claude-sonnet-5-5": [(math.inf, 2.00, 10.00)],
}
CHARS_PER_TOKEN = 2.5        # deliberately low (the 5.x tokenizer counts ~30% more tokens than older models)
IMAGE_TOKEN_CAP = 4784       # largest per-image visual-token cap in the vision docs (high-resolution tier)
EST_MARGIN = 1.15            # input estimate margin; still an estimate, not a guaranteed bound
LONG_WAIT_S = 120
ROOT = Path(__file__).resolve().parents[1]

_VALUE = {"anyOf": [{"type": "string"}, {"type": "number"}, {"type": "boolean"},
                    {"type": "array", "items": {"type": "string"}}, {"type": "null"}]}
SCHEMA = {
    "type": "object",
    "properties": {
        "t": {"type": "string", "enum": ["motor_policy", "other", "unclear"]},
        "e": {"type": "array", "items": {
            "type": "object",
            "properties": {"field": {"type": "string", "enum": list(FIELDS)}, "v": _VALUE, "p": {"type": "integer"},
                           "l": {"type": "string"}, "q": {"type": "string"}},
            "required": ["field", "v", "p", "l", "q"], "additionalProperties": False}},
        "n": {"type": "array", "items": {
            "type": "object", "properties": {"field": {"type": "string", "enum": list(FIELDS)},
                                             "note": {"type": "string"}},
            "required": ["field", "note"], "additionalProperties": False}},
        "w": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["t", "e", "n", "w"], "additionalProperties": False,
}
SCHEMA_NOTE = ("OUTPUT FORMAT: the response is constrained by a JSON schema. Put every extracted value as one entry "
               "of \"e\": {\"field\", \"v\" (value), \"p\" (page), \"l\" (printed label), \"q\" (verbatim quote)} - the "
               "same meaning as [value, page, label, quote] above. Notes go in \"n\" as {\"field\", \"note\"}; "
               "\"t\" is the document type; \"w\" warnings. All other rules above apply unchanged.")


def schema_to_compact(text: str) -> str:
    """Structured-output JSON -> the compact format the shared parser reads. Unparseable text is returned unchanged
    (the pipeline's validation/repair path reports it)."""
    try:
        d = json.loads(text)
        f: dict = {}
        for e in d["e"]:
            f.setdefault(e["field"], []).append([e["v"], e["p"], e["l"], e["q"]])
        return json.dumps({"t": d["t"], "f": f, "n": {x["field"]: x["note"] for x in d["n"]}, "w": d["w"]})
    except (ValueError, KeyError, TypeError):
        return text


def image_tokens(w: int, h: int) -> int:
    return min(IMAGE_TOKEN_CAP, math.ceil(w / 28) * math.ceil(h / 28))


def _downscale(png: bytes, max_px: int | None) -> tuple[bytes, int, int]:
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    if max_px and max(h, w) > max_px:
        f = max_px / max(h, w)
        img = cv2.resize(img, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)
        png = cv2.imencode(".png", img)[1].tobytes()
        h, w = img.shape[:2]
    return png, w, h


class AnthropicProvider:
    name = "anthropic"
    external = True

    def __init__(self, api_key: str | None, model: str, ledger: Ledger, *, client=None, mode: str = "json",
                 effort: str = "low", thinking: str = "adaptive", max_output_tokens: int = 8000,
                 max_images: int = 4, max_image_px: int | None = None, clock=time.monotonic):
        if model not in PRICES:
            raise ProviderError(f"Anthropic model '{model}' is not approved for this pipeline "
                                f"(allowed: {sorted(PRICES)}; no Opus)")
        if mode not in ("json", "schema") or thinking not in ("adaptive", "off"):
            raise ProviderError("ANTHROPIC_OUTPUT_MODE must be json|schema and ANTHROPIC_THINKING adaptive|off")
        if client is None:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key, max_retries=0)    # the pipeline owns retries
        self.client, self.model, self.ledger = client, model, ledger
        self.mode, self.effort, self.thinking = mode, effort, thinking
        self.max_output_tokens, self.max_images, self.max_image_px = max_output_tokens, max_images, max_image_px
        self.clock = clock
        # everything that changes the answer for identical pages beyond provider name + model: own checkpoint keys
        self.cache_tag = f"{mode}|effort={effort}|thinking={thinking}|img={max_image_px or 'native'}"

    @classmethod
    def from_env(cls, model: str | None = None, **kw) -> "AnthropicProvider":
        env = os.environ.get
        key = env("ANTHROPIC_API_KEY")
        if not key and "client" not in kw:
            raise ProviderError("ANTHROPIC_API_KEY is not set (configure it in a git-ignored env file)")
        try:
            total, per_doc = float(env("ANTHROPIC_BUDGET_USD") or 0), float(env("ANTHROPIC_DOC_BUDGET_USD") or 0)
        except ValueError:
            raise ProviderError("ANTHROPIC_BUDGET_USD / ANTHROPIC_DOC_BUDGET_USD must be numbers") from None
        if total <= 0 or per_doc <= 0:
            raise ProviderError("paid provider refused: set ANTHROPIC_BUDGET_USD and ANTHROPIC_DOC_BUDGET_USD")
        ledger = Ledger(env("ANTHROPIC_LEDGER") or ROOT / "runtime" / "llm-ledger.jsonl", total, per_doc,
                        run=env("ANTHROPIC_BUDGET_RUN") or "default")
        px = env("ANTHROPIC_MAX_IMAGE_PX")
        cfg = dict(mode=env("ANTHROPIC_OUTPUT_MODE") or "json", effort=env("ANTHROPIC_EFFORT") or "low",
                   thinking=env("ANTHROPIC_THINKING") or "adaptive",
                   max_output_tokens=int(env("ANTHROPIC_MAX_OUTPUT_TOKENS") or 8000),
                   max_images=int(env("ANTHROPIC_MAX_IMAGES") or 4), max_image_px=int(px) if px else None)
        cfg.update(kw)                                   # explicit arguments (e.g. an evaluation config) win
        return cls(key, model or env("ANTHROPIC_MODEL") or "claude-haiku-5-5", ledger, **cfg)

    # ------------------------------------------------------------------ batching and cost

    def max_images_for(self, request_chars: int) -> int:
        return self.max_images

    def price(self, input_tokens: int, output_tokens: int, cache_write: int = 0, cache_read: int = 0) -> float:
        prompt = input_tokens + cache_write + cache_read
        _, pin, pout = next(t for t in PRICES[self.model] if prompt <= t[0])
        return (input_tokens * pin + cache_write * pin * 1.25 + cache_read * pin * 0.1
                + output_tokens * pout) / 1_000_000

    def _content(self, request: ExtractionRequest) -> tuple[list, int]:
        out, est = [], int(len(request.system) / CHARS_PER_TOKEN)
        for p in request.parts:
            if isinstance(p, TextPart):
                out.append({"type": "text", "text": p.text})
                est += int(len(p.text) / CHARS_PER_TOKEN)
            elif isinstance(p, ImagePart):
                png, w, h = _downscale(p.png, self.max_image_px)
                out.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                        "data": base64.standard_b64encode(png).decode()}})
                est += image_tokens(w, h)
        for extra in ([SCHEMA_NOTE] if self.mode == "schema" else []) + ([request.repair_hint] if request.repair_hint else []):
            out.append({"type": "text", "text": extra})
            est += int(len(extra) / CHARS_PER_TOKEN)
        if self.mode == "schema":
            est += int(len(json.dumps(SCHEMA)) / CHARS_PER_TOKEN)
        return out, int(est * EST_MARGIN)

    # ------------------------------------------------------------------ the call

    def complete(self, request: ExtractionRequest, *, timeout_s: float) -> ProviderResult:
        content, est_in = self._content(request)
        max_out = self.max_output_tokens
        reserved = self.price(est_in, max_out)
        rid = self.ledger.reserve(request.doc_id, reserved, model=self.model, est_input=est_in, max_output=max_out)
        output_config: dict = {"effort": self.effort}
        if self.mode == "schema":
            output_config["format"] = {"type": "json_schema", "schema": SCHEMA}
        kwargs = dict(model=self.model, max_tokens=max_out, system=request.system, timeout=timeout_s,
                      messages=[{"role": "user", "content": content}], output_config=output_config)
        if self.thinking == "off":
            kwargs["thinking"] = {"type": "between_tools" if self.model.startswith("claude-sonnet") else "disabled"}
        start = self.clock()
        try:
            resp = self.client.messages.create(**kwargs)
        except Exception as e:
            err = self._map(e)
            status = getattr(e, "status_code", None)
            # a 4xx is refused before inference (not billed); timeouts, connection loss and 5xx stay counted
            if status and 400 <= status < 500:
                self.ledger.settle(rid, 0.0, status="rejected", note=type(err).__name__)
            else:
                self.ledger.settle(rid, reserved, status="uncertain", note=type(err).__name__)
                err.cost_usd = reserved
            raise err from None
        u = resp.usage
        tin, tout = u.input_tokens or 0, u.output_tokens or 0           # output includes thinking tokens
        cw, cr = getattr(u, "cache_creation_input_tokens", 0) or 0, getattr(u, "cache_read_input_tokens", 0) or 0
        cost = self.price(tin, tout, cw, cr)
        over = cost > reserved
        self.ledger.settle(rid, cost, status="billed", input_tokens=tin + cw + cr, output_tokens=tout,
                           note=f"actual input {tin + cw + cr} > estimate {est_in}" if tin + cw + cr > est_in else None)
        if over:
            log.warning("actual cost $%.5f exceeded the reservation $%.5f (input estimate %d, actual %d)",
                        cost, reserved, est_in, tin + cw + cr)
        if resp.stop_reason == "refusal":
            cat = getattr(getattr(resp, "stop_details", None), "category", None)
            err = ProviderError(f"Anthropic declined the request (stop_reason refusal, category {cat})")
            err.cost_usd = cost
            raise err
        if resp.stop_reason == "max_tokens":
            err = ProviderOutputTruncated(f"model output hit the {max_out}-token cap (thinking included); the request "
                                          "must be split")
            err.cost_usd = cost
            raise err
        text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
        if self.mode == "schema":
            text = schema_to_compact(text)
        return ProviderResult(text=text, input_tokens=tin + cw + cr, output_tokens=tout,
                              latency_s=round(self.clock() - start, 3), model=getattr(resp, "model", self.model),
                              cost_usd=cost)

    # ------------------------------------------------------------------ error mapping

    def _map(self, e: Exception) -> ProviderError:
        import anthropic
        status = getattr(e, "status_code", None)
        msg = _safe_message(e)
        if isinstance(e, anthropic.APITimeoutError):
            return ProviderTimeout("Anthropic request timed out")
        if isinstance(e, anthropic.APIConnectionError):
            return ProviderUnavailable("could not connect to Anthropic")
        if isinstance(e, anthropic.RateLimitError):
            if re.search(r"spend|credit|billing", msg, re.I):
                return ProviderError(f"Anthropic account spend limit reached (not retried): {msg}")
            headers = getattr(getattr(e, "response", None), "headers", {}) or {}
            try:
                retry = float(headers.get("retry-after")) if headers.get("retry-after") else None
            except ValueError:
                retry = None
            if retry is not None and retry > LONG_WAIT_S:
                return ProviderQuotaExhausted(f"Anthropic rate limit with a long wait: {msg}", retry_after=retry)
            return ProviderRateLimited(f"Anthropic rate limit: {msg}", retry_after=retry)
        if status == 413 or re.search(r"prompt is too long|too large|context window", msg, re.I):
            return ProviderRequestTooLarge(f"Anthropic request too large: {msg}")
        if isinstance(e, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
            return ProviderError("Anthropic authentication/permission failed (check ANTHROPIC_API_KEY and model access)")
        if isinstance(e, anthropic.NotFoundError):
            return ProviderError(f"Anthropic model '{self.model}' not available to this account")
        if status == 529 or (status and status >= 500):
            return ProviderUnavailable(f"Anthropic server error {status}")
        if isinstance(e, anthropic.APIStatusError):
            return ProviderError(f"Anthropic API error {status}: {msg}")
        return ProviderError(f"Anthropic client error ({type(e).__name__})")


def _safe_message(e: Exception) -> str:
    """Error body message only (never request content); key-like strings removed; trimmed."""
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        msg = err.get("message") if isinstance(err, dict) else str(err)
    else:
        msg = getattr(e, "message", "") or type(e).__name__
    return re.sub(r"sk-ant-[A-Za-z0-9_\-]+", "[key]", str(msg))[:300]
