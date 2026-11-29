"""PDF bytes -> document -> local OCR/redaction/triage -> provider extraction (batched) -> PolicyFacts -> rating.

Never raises for bad documents or provider failures: the result carries an explicit status instead.
Logs contain only hashes, counts, statuses and error classes — never document text, quotes or file names.
"""
from __future__ import annotations

import hashlib
import json
import os
import logging
import re
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from rater import rate_policy
from rater.schemas import PolicyFacts, RatingResult

from .document import Document, InvalidDocument, load_pdf
from .privacy import log_safe
from .prompt import PROMPT_VERSION, build_request, repair_message
from .provider import (RETRYABLE, ProviderError, ProviderQuotaExhausted, ProviderRateLimited,
                       ProviderRequestTooLarge, ProviderResult, VisionProvider)
from .response import FIELDS, ExtractionIssue, ExtractionResponse, from_compact, to_policy_facts

log = logging.getLogger("extraction")
RELEASE_IMAGES = os.environ.get("RATER_OCR_RELEASE_IMAGES", "1") == "1"     # memory
MIN_OCR_CHARS = 40                       # below this a scanned page's redaction cannot be verified
PrivacyMode = Literal["redact", "none"]


class PageInfo(BaseModel):
    page: int
    kind: str
    text_chars: int
    image_coverage: float
    sent: list[str]
    redactions: int = 0
    erased_px: int = 0
    triage_hits: list[str] = []
    error: str | None = None


class Usage(BaseModel):
    api_calls: int = 0
    failed_calls: int = 0
    batches: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    est_cost_usd: float = 0.0
    provider_seconds: float = 0.0
    ocr_seconds: float = 0.0
    total_seconds: float = 0.0
    pages_total: int = 0
    pages_sent: int = 0
    images_sent: int = 0
    cached_calls: int = 0          # tasks answered from the checkpoint cache (no API call)


class ExtractionReport(BaseModel):
    status: Literal["ok", "partial", "failed", "not_a_policy"]
    provider: str
    model: str
    prompt_version: str = PROMPT_VERSION
    privacy: str = "redact"
    attempts: int
    error: str | None = None
    pages: list[PageInfo]
    issues: list[ExtractionIssue] = []
    model_warnings: list[str] = []
    document_type: str | None = None
    usage: Usage = Usage()
    model_response: dict | None = None    # merged model output (values/pages/quotes of rating facts) for audits
    incomplete: list[str] = []            # tasks (pages/fields) that could not be extracted
    # why extraction stopped early, for job queues: quota (resume at reset) | rate_limited | timeout | provider_error
    # | refused (privacy gate) | ocr_unavailable; None when nothing stopped it
    stop_reason: str | None = None
    retry_after_s: float | None = None    # provider-stated wait before a retry can succeed (quota reset)
    recovery: list[str] = []              # targeted missing-field recovery: what was asked and proposed


class AnalysisResult(BaseModel):
    document: str
    sha256: str | None
    status: Literal["rated", "invalid_document", "extraction_failed", "not_a_policy"]
    error: str | None = None
    extraction: ExtractionReport | None = None
    facts: PolicyFacts | None = None
    rating: RatingResult | None = None


def _external_allowed(doc: Document, authorized: bool = False) -> bool:
    """Privacy gate: until real-user consent/terms exist, only the challenge's synthetic sample policies (identified
    by the SHA-256 in the bundle MANIFEST, authorised by challenge.md) may go to an external provider."""
    if authorized or os.environ.get("RATER_ALLOW_EXTERNAL_UPLOADS") == "1":
        return True                      # `authorized`: the caller (e.g. the backend) made its own server-side check
    return is_sample_sha256(doc.sha256)


def is_sample_sha256(sha256: str) -> bool:
    """One of the challenge's synthetic sample policies (SHA-256 listed in the bundle MANIFEST)."""
    from rater.registry import BUNDLE_DIR
    try:
        files = json.loads((BUNDLE_DIR / "MANIFEST.json").read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        return False
    return sha256 in {f["sha256"] for f in files if f["path"].startswith("sample-policies/")}


def parse_response(raw: str) -> ExtractionResponse:
    text = raw.strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
    data = json.loads(m[1] if m else text)
    if isinstance(data, dict) and "f" in data and "fields" not in data:
        data = from_compact(data)
    return ExtractionResponse.model_validate(data)


def _summary(e: Exception) -> str:
    if isinstance(e, ValidationError):          # locations and messages only, no echoed input values
        return "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:15])
    return f"invalid JSON ({type(e).__name__})"


# --------------------------------------------------------------------------- local privacy step

def prepare(doc: Document, privacy: PrivacyMode, triage: bool, scanner=None, redactor=None, on_progress=None
            ) -> tuple[list[int], float]:
    """Two passes. (1) OCR every scanned page and collect names stated anywhere in the document (labels,
    honorifics, salutations). (2) Redact only the pages that will be sent: page.png becomes the redacted image and
    known names are masked wherever they recur (footers, letters, watermark residue)."""
    from . import localocr
    t = time.monotonic()
    scans = {}
    if privacy == "redact":
        scan = scanner or localocr.scan
        for i, p in enumerate(doc.pages, 1):
            if on_progress:
                on_progress("ocr", i - 1, doc.page_count)   # also a heartbeat: one page takes seconds, not minutes
            if p.kind in ("image", "mixed") and p.png:
                s = scans[p.number] = scan(p.png)
                if scanner is None and RELEASE_IMAGES:
                    s.img = None             # ~8.5 MB per page; re-decoded from the PNG only for pages that are sent
                p.ocr_text = s.text
                p.lines = (p.lines or []) + list(s.lines) if p.kind == "mixed" else list(s.lines)
                p.triage_hits = sorted(set(s.triage_hits) | set(localocr.triage(p.text)))
            elif p.kind == "text":
                p.triage_hits = localocr.triage(p.text)
        text_lines = [localocr.OcrLine(l, 0, 0, 0, 0) for p in doc.pages for l in p.text.splitlines()]
        doc.names = sorted(set().union(*(localocr.collect_names(s.lines) for s in scans.values()),
                                       localocr.collect_names(text_lines)))
    readable = [p for p in doc.pages if p.kind != "unreadable"]
    if privacy == "redact":
        # A scanned page whose OCR found (almost) no text cannot be checked for personal data: redaction would mask
        # nothing and the raw image would leave the machine. Such pages are never sent (no silent unredacted path).
        for p in readable:
            if p.number in scans and len(re.sub(r"\W", "", p.ocr_text or "")) < MIN_OCR_CHARS:
                p.error = "local OCR found no readable text; page not sent because redaction cannot be verified"
                p.png = None
        readable = [p for p in readable if not (p.number in scans and p.png is None)]
    selected = [p.number for p in readable if len(p.triage_hits) >= localocr.TRIAGE_MIN_HITS] if triage else []
    if not selected:                     # triage off or nothing recognised: send every page that can be redacted
        selected = [p.number for p in readable]
    redact = redactor or localocr.redact
    for n in selected:
        if n in scans:
            p = doc.pages[n - 1]
            if scans[n].img is None:
                scans[n].img = localocr.decode(p.png)
            s = redact(scans[n], doc.names)
            scans[n].img = None
            p.png, p.redactions, p.erased_px = s.png, len(s.masks), s.erased_px
    for n, p in enumerate(doc.pages, 1):
        if n not in selected and n in scans:
            p.png = None                 # never keep an unredacted image around for a page that is not sent
    return selected, time.monotonic() - t


def plan_batches(doc: Document, selected: list[int], provider) -> list[list[int]]:
    fit = getattr(provider, "max_images_for", None)
    probe = build_request(doc, pages=[])
    limit = fit(probe.text_chars()) if fit else None
    if not limit:
        return [selected]
    batches, cur, imgs = [], [], 0
    for n in selected:
        page = doc.pages[n - 1]
        k = 1 if page.kind in ("image", "mixed") and page.png else 0
        if cur and imgs + k > limit:
            batches.append(cur)
            cur, imgs = [], 0
        cur.append(n)
        imgs += k
    return batches + ([cur] if cur else [])


def merge(responses: list[tuple]) -> tuple[ExtractionResponse, list[ExtractionIssue]]:
    """Deterministic union across batches: every value kept with its page; values citing a page that was not in
    their batch are dropped as unsupported."""
    issues, fields, warnings = [], {}, []
    for item in responses:
        pages, resp = item[0], item[-1]
        wanted = item[1] if len(item) == 3 else None
        warnings += resp.warnings
        for name, f in resp.fields.items():
            if wanted and name not in wanted:
                if f.values:
                    issues.append(ExtractionIssue(field=name, detail="value for a field not requested in this "
                                                                     "request was ignored"))
                continue
            tgt = fields.setdefault(name, {"values": [], "notes": []})
            for v in f.values:
                if v.page not in pages:
                    issues.append(ExtractionIssue(field=name, page=v.page,
                                                  detail=f"cited page {v.page} was not sent in this request {pages}"))
                    continue
                key = (repr(v.value), v.page, v.quote)
                if key not in {(repr(x.value), x.page, x.quote) for x in tgt["values"]}:
                    tgt["values"].append(v)
            if f.note and f.note not in tgt["notes"]:
                tgt["notes"].append(f.note)
    types = {item[-1].document_type for item in responses}
    dtype = "motor_policy" if "motor_policy" in types else "other" if types == {"other"} else "unclear"
    merged = ExtractionResponse(
        document_type=dtype, warnings=warnings[:20],
        fields={n: {"values": d["values"][:10], "note": "; ".join(d["notes"])[:300] or None}
                for n, d in fields.items() if n in FIELDS})
    return merged, issues


# --------------------------------------------------------------------------- extraction

GROUP_SPLIT_MIN = 3


def _replan(pages: list[int], fields) -> list[tuple]:
    """Smaller tasks for an oversized/truncated request: split the pages first, then the fields."""
    if len(pages) > 1:
        half = len(pages) // 2
        return [(pages[:half], fields), (pages[half:], fields)]
    fl = list(fields or FIELDS)
    if len(fl) >= 2 * GROUP_SPLIT_MIN or (fields is None and len(fl) > 1):
        half = (len(fl) + 1) // 2
        return [(pages, fl[:half]), (pages, fl[half:])]
    return []


def _task_label(pages, fields, why) -> str:
    return f"pages {pages}" + (f" fields {fields}" if fields else "") + f": {why}"


class FileCheckpoints:
    """Checkpoint store in a directory (CLI runs; opt-in RATER_EXTRACTION_CACHE_DIR, git-ignored). Any object with
    the same load/save methods can be passed to extract() instead, e.g. a database table in the backend."""

    def __init__(self, directory):
        self.dir = Path(directory)

    def load(self, key: str) -> str | None:
        f = self.dir / f"{key}.json"
        return f.read_text(encoding="utf-8") if f.exists() else None

    def save(self, key: str, text: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{key}.json").write_text(text, encoding="utf-8")


def _default_checkpoints():
    d = os.environ.get("RATER_EXTRACTION_CACHE_DIR")
    return FileCheckpoints(d) if d else None


def ckpt_key(doc: Document, provider, req) -> str:
    """One task's identity: document, prompt version, provider/model, pages, fields and the exact page images/text
    sent (so a change in redaction or prompt never reuses an old answer)."""
    h = hashlib.sha256()
    for part in (doc.sha256, PROMPT_VERSION, provider.name, provider.model, repr(req.pages), repr(req.fields)):
        h.update(str(part).encode())
    if tag := getattr(provider, "cache_tag", None):   # provider settings that change answers (absent for Groq)
        h.update(tag.encode())
    for part in req.parts:
        h.update(getattr(part, "png", None) or getattr(part, "text", "").encode())
    return h.hexdigest()[:40]


def _ckpt_load(store, doc, provider, req):
    if not store:
        return None
    try:
        text = store.load(ckpt_key(doc, provider, req))
        if text is None:
            return None
        return "split" if text == '"split"' else ExtractionResponse.model_validate_json(text)
    except (OSError, ValueError, ValidationError):
        return None                       # unreadable checkpoint: redo the task


def _ckpt_save(store, doc, provider, req, resp) -> None:
    if store:
        store.save(ckpt_key(doc, provider, req), '"split"' if resp == "split" else resp.model_dump_json())


def extract(doc: Document, provider: VisionProvider, *, privacy: PrivacyMode = "redact", triage: bool = True,
            allow_unredacted: bool = False, scanner=None, redactor=None, timeout_s: float = 120, max_retries: int = 3,
            max_repairs: int = 1, sleep=time.sleep, checkpoints=None, on_progress=None,
            external_authorized: bool = False, recover_fields: tuple = (),
            recovery_provider: VisionProvider | None = None) -> tuple[ExtractionReport, PolicyFacts | None]:
    """checkpoints: load/save store of finished tasks (default: RATER_EXTRACTION_CACHE_DIR or none).
    on_progress(stage, done, total): called per OCR page and per extraction task ('ocr' / 'extract').
    external_authorized: the caller has its own server-side authorization for sending this (redacted) document.
    recovery_provider: optional different provider/model for targeted recovery only (explicit; never automatic)."""
    started = time.monotonic()
    store = checkpoints if checkpoints is not None else _default_checkpoints()
    usage = Usage(pages_total=doc.page_count)
    meta = log_safe(doc)
    external = getattr(provider, "external", True) or getattr(recovery_provider, "external", False)
    begin_document = getattr(provider, "begin_document", None)      # per-document spending limits (paid providers)
    if begin_document:
        begin_document(meta["sha256"])

    def report(status, attempts, **kw):
        usage.total_seconds = round(time.monotonic() - started, 2)
        pages = [PageInfo(page=p.number, kind=p.kind, text_chars=p.text_chars, image_coverage=p.image_coverage,
                          sent=sent.get(p.number, []), redactions=p.redactions, erased_px=p.erased_px,
                          triage_hits=p.triage_hits,
                          error=p.error) for p in doc.pages]
        return ExtractionReport(status=status, provider=getattr(provider, "report_name", provider.name),
                                model=provider.model, privacy=privacy,
                                attempts=attempts, pages=pages, usage=usage, **kw), None

    sent: dict = {}
    if external and not _external_allowed(doc, external_authorized):
        return report("failed", 0, stop_reason="refused", error="refused: sending non-sample documents to an external provider is disabled "
                                         "until real-user privacy/consent requirements are met "
                                         "(RATER_ALLOW_EXTERNAL_UPLOADS)")
    if privacy == "none" and external and not allow_unredacted:
        return report("failed", 0, stop_reason="refused", error="refused: unredacted pages may not be sent to an external provider "
                                         "without explicit approval (allow_unredacted=True)")
    try:
        selected, usage.ocr_seconds = prepare(doc, privacy, triage, scanner, redactor, on_progress)
    except ImportError as e:
        return report("failed", 0, stop_reason="ocr_unavailable", error=f"local OCR unavailable ({e.name}); refusing to send unredacted images")
    usage.ocr_seconds = round(usage.ocr_seconds, 2)
    if not selected:
        return report("failed", 0, stop_reason="refused",
                      error="no page could be safely redacted (local OCR found no text); nothing was sent")
    try:
        batches = plan_batches(doc, selected, provider)
    except ProviderError as e:
        return report("failed", 0, error=str(e))
    usage.batches = len(batches)

    responses, attempts, incomplete = [], 0, []
    queue = [(pages, None) for pages in batches]           # task = (pages, field subset or None for all)
    stop = stop_reason = retry_after = None
    finished = 0
    while queue:
        if on_progress:
            on_progress("extract", finished, finished + len(queue))
        finished += 1
        pages, fields = queue.pop(0)
        if stop:                                           # an earlier fatal error: keep what is done, list the rest
            incomplete.append(_task_label(pages, fields, stop))
            continue
        req = build_request(doc, pages=pages, fields=fields)
        cached = _ckpt_load(store, doc, provider, req)
        if cached == "split":                              # known from a previous run: too large, replan directly
            queue[:0] = _replan(pages, fields) or []
            continue
        if cached is not None:
            responses.append((pages, fields, cached))
            usage.cached_calls += 1
            usage.pages_sent += len(pages)
            sent.update(req.sent)
            continue
        sent.update(req.sent)
        transient = repairs = 0
        while True:
            attempts += 1
            try:
                out = provider.complete(req, timeout_s=timeout_s)
            except RETRYABLE as e:
                usage.failed_calls += 1
                usage.est_cost_usd = round(usage.est_cost_usd + e.cost_usd, 6)
                transient += 1
                log.warning("provider %s attempt %d: %s %s", provider.name, attempts, type(e).__name__,
                            meta["sha256"])
                # per-minute rate limits clear by themselves: allow more patience than for timeouts/5xx
                limit = max_retries * 2 if isinstance(e, ProviderRateLimited) else max_retries
                if transient > limit:
                    stop = f"provider {type(e).__name__} after {transient} attempts: {str(e)[:300]}"
                    stop_reason = "rate_limited" if isinstance(e, ProviderRateLimited) else "timeout"
                    incomplete.append(_task_label(pages, fields, stop))
                    break
                wait = e.retry_after if isinstance(e, ProviderRateLimited) and e.retry_after else 2 ** transient
                sleep(min(wait + 1, 120))
                continue
            except ProviderRequestTooLarge as e:
                usage.failed_calls += 1
                usage.est_cost_usd = round(usage.est_cost_usd + e.cost_usd, 6)
                sub = _replan(pages, fields)                # never resend the same oversized request
                if sub:
                    _ckpt_save(store, doc, provider, req, "split")
                    queue[:0] = sub
                    usage.batches += len(sub) - 1
                    log.warning("request too large (%s); replanned into %d smaller requests %s",
                                type(e).__name__, len(sub), meta["sha256"])
                else:
                    incomplete.append(_task_label(pages, fields, f"too large even when minimal: {str(e)[:200]}"))
                break
            except ProviderError as e:
                usage.failed_calls += 1
                usage.est_cost_usd = round(usage.est_cost_usd + e.cost_usd, 6)
                log.warning("provider %s failed: %s %s", provider.name, type(e).__name__, meta["sha256"])
                stop = f"provider error ({type(e).__name__}): {str(e)[:300]}"
                if isinstance(e, ProviderQuotaExhausted):
                    stop_reason, retry_after = "quota", e.retry_after
                elif type(e).__name__ == "ProviderCacheMiss":
                    stop_reason = "cache_miss"            # replay mode: never retried, never filled in
                else:
                    stop_reason = "provider_error"
                incomplete.append(_task_label(pages, fields, stop))
                break
            res = out if isinstance(out, ProviderResult) else ProviderResult(text=out)
            usage.api_calls += 1
            usage.input_tokens += res.input_tokens
            usage.output_tokens += res.output_tokens
            usage.est_cost_usd = round(usage.est_cost_usd + res.cost_usd, 6)
            usage.provider_seconds = round(usage.provider_seconds + res.latency_s, 3)
            try:
                resp = parse_response(res.text)
            except (ValueError, ValidationError) as e:
                repairs += 1
                log.warning("malformed model output attempt %d %s", attempts, meta["sha256"])
                if repairs > max_repairs:
                    incomplete.append(_task_label(pages, fields, f"malformed model response: {_summary(e)[:300]}"))
                    break
                req.repair_hint = repair_message(_summary(e))
                continue
            responses.append((pages, fields, resp))
            _ckpt_save(store, doc, provider, req, resp)
            usage.pages_sent += len(pages)
            usage.images_sent += req.image_count()
            break

    if not responses:
        return report("failed", attempts, error="; ".join(incomplete)[:800] or "no extraction", incomplete=incomplete,
                      stop_reason=stop_reason, retry_after_s=retry_after)
    merged, merge_issues = merge(responses)
    if merged.document_type == "other":
        return report("not_a_policy", attempts, model_warnings=merged.warnings, document_type="other")
    facts, issues = to_policy_facts(merged, doc)
    recovery_notes: list[str] = []
    if recover_fields and not incomplete:
        # targeted second look for fields that ended up with no accepted value (own version + checkpoints)
        from .recovery import recover_missing
        rec, recovery_notes = recover_missing(doc, recovery_provider or provider, merged, facts, recover_fields, store=store, usage=usage,
                                              timeout_s=timeout_s, sleep=sleep)
        if rec is not None:
            merged = rec
            facts, issues = to_policy_facts(merged, doc)
    log.info("extracted %s pages=%d batches=%d attempts=%d issues=%d", meta["sha256"], meta["pages"], len(batches),
             attempts, len(issues) + len(merge_issues))
    rep, _ = report("partial" if incomplete else "ok", attempts, issues=merge_issues + issues,
                    model_warnings=merged.warnings, document_type=merged.document_type,
                    model_response=merged.model_dump(mode="json"), incomplete=incomplete,
                    error="; ".join(incomplete)[:800] or None, stop_reason=stop_reason, retry_after_s=retry_after,
                    recovery=recovery_notes)
    return rep, facts


def analyze_pdf(data: bytes, filename: str, provider: VisionProvider, **kw) -> AnalysisResult:
    try:
        doc = load_pdf(data, filename)
    except InvalidDocument as e:
        log.info("invalid document: %s", e)
        return AnalysisResult(document=filename, sha256=None, status="invalid_document", error=str(e))
    rep, facts = extract(doc, provider, **kw)
    if rep.status == "failed":
        return AnalysisResult(document=filename, sha256=doc.sha256, status="extraction_failed", error=rep.error,
                              extraction=rep)
    if rep.status == "not_a_policy":
        return AnalysisResult(document=filename, sha256=doc.sha256, status="not_a_policy",
                              error="the document does not appear to be a motor insurance policy", extraction=rep)
    rating = rate_policy(facts)
    if rep.status == "partial":
        # unread pages could hold missing or contradicting evidence: say so and never claim more than low confidence
        note = f"extraction incomplete ({len(rep.incomplete)} task(s) not extracted); facts from those pages are missing"
        rating.warnings = sorted(set(rating.warnings) | {note})
        rating.confidence = rating.confidence.model_copy(update={
            "level": "low", "explanation": [note, *rating.confidence.explanation]})
    return AnalysisResult(document=filename, sha256=doc.sha256, status="rated", extraction=rep, facts=facts,
                          rating=rating, error=f"partial extraction: {rep.error}" if rep.status == "partial" else None)
