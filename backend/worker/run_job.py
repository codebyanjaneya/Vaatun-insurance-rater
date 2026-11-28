"""One job: authorize -> download -> analyze_pdf (DB checkpoints, progress, lease heartbeat) -> fenced finish.

Outcome mapping:
  extraction finished, rated / not_a_policy / invalid_document  -> completed (analysis is_final = true)
  quota hit (with or without finished tasks)                     -> quota_blocked, resumes at the provider reset
  transient stop (rate limit / timeout / provider error), tries left -> queued again with backoff
  incomplete after retries (or a non-retryable incompleteness)   -> partial (analysis is_final = false)
  nothing extracted after retries / not authorized / no OCR      -> failed
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from psycopg import errors as pg_errors

from extraction import analyze_pdf
from extraction.pipeline import AnalysisResult
from rater.registry import BUNDLE_DIR

from ..app.storage import NotFound
from . import queue
from .checkpoints import DbCheckpoints

log = logging.getLogger("backend.worker")
RETRYABLE_STOPS = {"rate_limited", "timeout", "provider_error"}


def _bundle_sha() -> str | None:
    try:
        return hashlib.sha256((BUNDLE_DIR / "MANIFEST.json").read_bytes()).hexdigest()
    except OSError:
        return None


GRID_BUNDLE_SHA256 = _bundle_sha()


class LeaseLost(Exception):
    """The job was taken over (lease expired) or deleted: stop without writing anything."""


@dataclass
class Decision:
    status: str
    error_code: str | None = None
    error_message: str | None = None
    resume_at: datetime | None = None
    next_attempt_at: datetime | None = None
    analysis: dict | None = None
    quota_until: datetime | None = None


def analysis_row(res: AnalysisResult, final: bool) -> dict:
    """Summary columns for listing; the complete result is stored verbatim. Rates only for final ratings."""
    rating = res.rating if res.status == "rated" else None
    rated_final = rating is not None and final
    ext = res.extraction
    return {"outcome": res.status, "is_final": final,
            "rating_status": rating.status.value if rated_final else None,
            "confidence": rating.confidence.level if rated_final else None,
            "insurer_id": rating.insurer_id if rating else None,
            "od_rate": rating.od.rate_pct if rated_final else None,
            "tp_rate": rating.tp.rate_pct if rated_final else None,
            "od_applicability": rating.od.applicability.value if rated_final else None,
            "tp_applicability": rating.tp.applicability.value if rated_final else None,
            # incomplete: the rating never enters the client-readable result (kept in withheld_ratings for audit)
            "result": (res if final else res.model_copy(update={"rating": None})).model_dump_json(),
            "withheld_rating": None if final or rating is None else rating.model_dump_json(),
            "engine_version": rating.engine_version if rating else None,
            "prompt_version": ext.prompt_version if ext else None, "model": ext.model if ext else None,
            "grid_bundle_sha256": GRID_BUNDLE_SHA256}


def decide(res: AnalysisResult, job: dict, settings, now: datetime) -> Decision:
    ext = res.extraction
    stop = ext.stop_reason if ext else None
    tries_left = job["attempts"] < job["max_attempts"]
    backoff = settings.retry_backoff_s[min(job["attempts"], len(settings.retry_backoff_s)) - 1]

    if res.status in ("not_a_policy", "invalid_document") or (res.status == "rated" and ext.status == "ok"):
        return Decision("completed", analysis=analysis_row(res, final=True))
    if stop == "quota":
        wait = ext.retry_after_s if ext.retry_after_s else settings.default_quota_wait_s
        until = now + timedelta(seconds=min(wait + 30, 26 * 3600))
        return Decision("quota_blocked", "provider_quota", "provider quota exhausted; resumes automatically at the "
                        "reset (finished pages are kept)", resume_at=until, next_attempt_at=until, quota_until=until)
    if stop in RETRYABLE_STOPS and tries_left:
        return Decision("queued", f"retry_{stop}", (res.error or "")[:500],
                        next_attempt_at=now + timedelta(seconds=backoff))
    if res.status == "rated":                       # incomplete extraction, no retry left / not retryable
        return Decision("partial", "incomplete_extraction", (res.error or "")[:500],
                        analysis=analysis_row(res, final=False))
    codes = {"refused": "external_processing_not_authorized", "ocr_unavailable": "ocr_unavailable",
             "cache_miss": "replay_cache_miss"}       # N5: replay mode had no saved result; nothing was sent
    return Decision("failed", codes.get(stop, "extraction_failed"), (res.error or "extraction failed")[:500])


class _Heartbeat(threading.Thread):
    def __init__(self, db, job_id, worker_id, settings):
        super().__init__(daemon=True)
        self.db, self.job_id, self.worker_id, self.settings = db, job_id, worker_id, settings
        self.stop_event, self.lost = threading.Event(), False

    def run(self):
        while not self.stop_event.wait(self.settings.heartbeat_s):
            try:
                with self.db.service_tx() as cur:
                    if not queue.renew(cur, self.job_id, self.worker_id, self.settings.lease_s):
                        self.lost = True
                        return
            except Exception:                        # DB hiccup: try again next beat; lease is 10x the beat
                log.warning("heartbeat failed job=%s", self.job_id)


def authorized_for_external(doc: dict, profile: dict | None, settings) -> bool:
    """Server-side authorization. Sample policies: authorised by the challenge. Anything else needs the
    server switch AND operator approval of this account; a consent record alone is never enough."""
    if doc["is_sample"]:
        return True
    return bool(settings.allow_external_uploads and profile and profile["external_processing_allowed"]
                and doc["consent_id"])


def process(db, storage, provider, settings, job: dict, worker_id: str, clock=lambda: datetime.now(timezone.utc),
            extract_kw: dict | None = None):
    job_id = job["id"]

    def finish(status, **kw):
        with db.service_tx() as cur:
            if not queue.finish(cur, job_id, worker_id, status, **kw):
                raise LeaseLost(job_id)

    if job["attempts"] > job["max_attempts"]:
        return finish("failed", error_code="worker_lost",
                      error_message="processing was interrupted repeatedly (worker restarts)")
    with db.service_tx() as cur:
        cur.execute("select d.*, p.external_processing_allowed from public.documents d "
                    "left join public.profiles p on p.user_id = d.owner_id where d.id = %s", (job["document_id"],))
        doc = cur.fetchone()
    if not doc:
        return                                       # deleted meanwhile; the job row went with it
    external = getattr(provider, "external", True)
    authorized = authorized_for_external(doc, doc, settings)
    if external and not authorized:
        return finish("failed", error_code="external_processing_not_authorized",
                      error_message="automatic extraction of uploaded (non-sample) policies is disabled until "
                                    "external processing is authorised for this account; the PDF is stored")
    try:
        data = storage.get(doc["storage_path"])
    except NotFound:
        return finish("failed", error_code="file_missing", error_message="the stored PDF could not be found")

    hb = _Heartbeat(db, job_id, worker_id, settings)
    hb.start()
    last = [0.0]

    def on_progress(stage, done, total):
        if hb.lost:
            raise LeaseLost(job_id)
        now = time.monotonic()
        if now - last[0] >= 2 or done == 0:
            last[0] = now
            with db.service_tx() as cur:
                if not queue.progress(cur, job_id, worker_id, stage, {"stage": stage, "done": done, "total": total}):
                    raise LeaseLost(job_id)

    try:
        reprocess = job.get("kind") == "reprocess"
        ns = f"reprocess:{job.get('reprocess_of') or job_id}:" if reprocess else ""
        res = analyze_pdf(data, doc["filename"], provider, checkpoints=DbCheckpoints(db, doc["id"], ns),
                          on_progress=on_progress, external_authorized=authorized, **(extract_kw or {}))
    except (LeaseLost, pg_errors.ForeignKeyViolation):
        log.warning("job %s lost its lease or was deleted during processing", job_id)
        return
    finally:
        hb.stop_event.set()
    if hb.lost:
        return
    d = decide(res, job, settings, clock())
    if job.get("kind") == "reprocess" and d.status == "partial":
        # never let an incomplete reprocess become the newest version: the completed analysis stays current
        d.analysis = None
        d.error_message = ((d.error_message or "incomplete extraction") + "; the previous analysis is kept")[:500]
    with db.service_tx() as cur:
        if d.quota_until:
            queue.block_provider(cur, getattr(provider, "name", "provider"), d.quota_until, d.error_message)
        if not queue.finish(cur, job_id, worker_id, d.status, error_code=d.error_code,
                            error_message=d.error_message, resume_at=d.resume_at, next_attempt_at=d.next_attempt_at):
            raise LeaseLost(job_id)                  # rolls back the quota row too: nothing half-written
        if d.analysis:
            a = d.analysis
            cur.execute("""insert into public.analyses (job_id, document_id, owner_id, outcome, is_final,
                rating_status, confidence, insurer_id, od_rate, tp_rate, od_applicability, tp_applicability, result,
                engine_version, prompt_version, model, grid_bundle_sha256, source, reprocess_of)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s) on conflict (job_id) do nothing
                returning id""",
                        (job_id, doc["id"], doc["owner_id"], a["outcome"], a["is_final"], a["rating_status"],
                         a["confidence"], a["insurer_id"], a["od_rate"], a["tp_rate"], a["od_applicability"],
                         a["tp_applicability"], a["result"], a["engine_version"], a["prompt_version"], a["model"],
                         a["grid_bundle_sha256"],
                         "reprocess" if job.get("kind") == "reprocess" else "extraction", job.get("reprocess_of")))
            row = cur.fetchone()
            if row and a["withheld_rating"]:
                cur.execute("insert into public.withheld_ratings (analysis_id, reason, rating) "
                            "values (%s, %s, %s::jsonb)", (row["id"], d.error_message or "incomplete extraction",
                                                           a["withheld_rating"]))
    log.info("job %s -> %s", job_id, d.status)
    return d
