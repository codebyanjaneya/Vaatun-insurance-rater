"""Worker process: `python -m backend.worker.main`. Polls the jobs table; one job at a time (Groq free-tier limits and
the OCR memory peak make parallel jobs pointless). Safe to kill at any moment: leases expire and checkpoints keep
finished extraction tasks."""
from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import queue
from .run_job import LeaseLost, process

log = logging.getLogger("backend.worker")


class Worker:
    def __init__(self, db, storage, provider, settings, worker_id: str | None = None, extract_kw: dict | None = None):
        self.db, self.storage, self.provider, self.settings = db, storage, provider, settings
        self.extract_kw = extract_kw or {}            # passed to analyze_pdf (tests: sleep=no-op)
        self.id = worker_id or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.stopping = False

    def run_once(self) -> bool:
        """Claim and process one due job. Returns False when there was nothing to do (or the provider is blocked)."""
        with self.db.service_tx() as cur:
            if queue.provider_blocked_until(cur, getattr(self.provider, "name", "provider")):
                return False                       # quota known to be exhausted: do not burn attempts
            job = queue.claim(cur, self.id, self.settings.lease_s)
        if not job:
            self.sweep_orphans()
            return False
        try:
            process(self.db, self.storage, self.provider, self.settings, job, self.id, extract_kw=self.extract_kw)
        except LeaseLost:
            log.warning("job %s: lease lost; another worker owns it now", job["id"])
        except Exception as e:                     # bug or infrastructure error: retry with backoff, then fail
            log.exception("job %s crashed: %s", job["id"], type(e).__name__)
            self._requeue_or_fail(job, e)
        return True

    def _requeue_or_fail(self, job, e):
        retry = job["attempts"] < job["max_attempts"]
        delay = self.settings.retry_backoff_s[min(job["attempts"], len(self.settings.retry_backoff_s)) - 1]
        with self.db.service_tx() as cur:
            queue.finish(cur, job["id"], self.id, "queued" if retry else "failed", error_code="internal_error",
                         error_message=f"internal error ({type(e).__name__})",
                         next_attempt_at=datetime.now(timezone.utc) + timedelta(seconds=delay) if retry else None)

    def sweep_orphans(self):
        with self.db.service_tx() as cur:
            cur.execute("select path from public.storage_orphans order by created_at limit 20")
            paths = [r["path"] for r in cur.fetchall()]
        for p in paths:
            try:
                self.storage.delete(p)
            except Exception:
                continue
            with self.db.service_tx() as cur:
                cur.execute("delete from public.storage_orphans where path = %s", (p,))

    def run_forever(self):
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stopping", True))
        log.info("worker %s started", self.id)
        while not self.stopping:
            try:
                busy = self.run_once()
            except Exception:
                log.exception("worker loop error")
                busy = False
            if not busy:
                time.sleep(self.settings.poll_s)


def main():
    sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "scripts")]
    from _env import load_env
    load_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)   # request URLs carry storage object paths
    if os.environ.get("RATER_ALLOW_EXTERNAL_UPLOADS") == "1":
        # that CLI switch would bypass the backend's per-account authorization
        sys.exit("refusing to start: unset RATER_ALLOW_EXTERNAL_UPLOADS; use ALLOW_EXTERNAL_UPLOADS + profile approval")
    from extraction.provider import create_provider

    from ..app.config import Settings
    from ..app.db import Database
    from ..app.storage import make_storage
    settings = Settings()
    from ..app.config import ConfigError, validate_settings
    try:
        validate_settings(settings)
    except ConfigError as e:
        sys.exit(str(e))
    provider = create_provider(os.environ.get("RATER_PROVIDER", "groq"))
    # mock (local dev): nothing leaves the machine and the mock ignores the pages, so skip local OCR/redaction
    extract_kw = {"privacy": "none"} if provider.name == "mock" else {}
    if getattr(provider, "report_name", "") == "groq-replay":
        from extraction.recovery import GUIDANCE
        extract_kw = {"recover_fields": tuple(GUIDANCE)}   # replay the saved recovery results too (cache-only)
        log.warning("REPLAY MODE: saved real extraction results only; cache misses fail, nothing is sent")
    if provider.name == "mock":
        log.warning("LOCAL DEVELOPMENT MODE: mock extraction provider - results are test data, not AI extraction")
    Worker(Database(settings.database_url, max_size=3), make_storage(settings), provider, settings,
           extract_kw=extract_kw).run_forever()


if __name__ == "__main__":
    main()
