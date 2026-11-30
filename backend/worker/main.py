"""Worker process: `python -m backend.worker.main` (or under the supervisor `scripts/run_worker.py`). Polls the jobs
table; one job at a time (Groq free-tier limits and the OCR memory peak make parallel jobs pointless). Safe to kill
at any moment: leases expire and checkpoints keep finished extraction tasks.

Ctrl+C / SIGTERM / Ctrl+Break: graceful stop after the current job (a second signal stops at once; the job's lease
then expires and another start resumes it from its checkpoints).

Exit codes: 0 graceful stop, 2 configuration/preflight problem or already running (do not restart), other = crash.
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import health, queue
from .run_job import LeaseLost, process

log = logging.getLogger("backend.worker")
EXIT_CONFIG = 2
ROOT = Path(__file__).resolve().parents[2]


class Worker:
    def __init__(self, db, storage, provider, settings, worker_id: str | None = None, extract_kw: dict | None = None):
        self.db, self.storage, self.provider, self.settings = db, storage, provider, settings
        self.extract_kw = extract_kw or {}            # passed to analyze_pdf (tests: sleep=no-op)
        # random per process: nothing about the machine (hostname, PID) is stored in jobs or heartbeats
        self.id = worker_id or f"w-{uuid.uuid4().hex[:12]}"
        self.stop_event = threading.Event()
        self.state = "idle"

    @property
    def stopping(self) -> bool:
        return self.stop_event.is_set()

    def run_once(self) -> bool:
        """Claim and process one due job. Returns False when there was nothing to do (or the provider is blocked)."""
        with self.db.service_tx() as cur:
            blocked = queue.provider_blocked_until(cur, getattr(self.provider, "name", "provider"))
            job = None if blocked else queue.claim(cur, self.id, self.settings.lease_s)
        if blocked:
            self.sweep_orphans()                   # deletions must not wait for the provider quota
            return False                           # quota known to be exhausted: do not burn attempts
        if not job:
            self.sweep_orphans()
            return False
        self._set_state("busy")
        try:
            process(self.db, self.storage, self.provider, self.settings, job, self.id, extract_kw=self.extract_kw)
        except LeaseLost:
            log.warning("job %s: lease lost; another worker owns it now", job["id"])
        except Exception as e:                     # bug or infrastructure error: retry with backoff, then fail
            log.exception("job %s crashed: %s", job["id"], type(e).__name__)
            self._requeue_or_fail(job, e)
        finally:
            self._set_state("idle")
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

    # ------------------------------------------------------------------ heartbeat

    def _set_state(self, state: str):
        self.state = state
        self.beat()

    def beat(self) -> bool:
        try:
            with self.db.service_tx() as cur:
                health.beat(cur, self.id, self.state)
            return True
        except Exception as e:  # noqa: BLE001 - database unreachable: the status shows "unavailable" meanwhile
            log.warning("heartbeat failed (%s); will retry", type(e).__name__)
            return False

    def _heartbeat_loop(self):
        while not self.stop_event.wait(health.HEARTBEAT_S):
            self.beat()

    def retire(self):
        try:
            with self.db.service_tx() as cur:
                health.retire(cur, self.id)
                health.prune(cur)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ main loop

    def request_stop(self, *_):
        if self.stop_event.is_set():
            log.warning("second stop signal: exiting now; the current job resumes from its checkpoints on restart")
            os._exit(130)
        log.info("stop requested: finishing the current job, then exiting (press Ctrl+C again to stop at once)")
        self.stop_event.set()

    def install_signal_handlers(self):
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), self.request_stop)

    def run_forever(self, max_error_backoff_s: float = 60.0):
        self.beat()
        log.info("worker %s started", self.id)
        threading.Thread(target=self._heartbeat_loop, name="heartbeat", daemon=True).start()
        errors = 0
        while not self.stopping:
            try:
                busy = self.run_once()
                if errors:
                    log.info("database reachable again; resuming normal polling")
                errors = 0
            except Exception as e:  # noqa: BLE001 - e.g. internet or database outage: back off, keep running
                errors += 1
                wait = min(max_error_backoff_s, self.settings.poll_s * 2 ** min(errors, 6))
                log.warning("worker loop error (%s); retrying in %.0f s", type(e).__name__, wait)
                self.stop_event.wait(wait)
                continue
            if not busy:
                self.stop_event.wait(self.settings.poll_s)
        self.retire()
        log.info("worker %s stopped", self.id)


def _print_checks(results) -> bool:
    for ok, msg in results:
        print(f"  [{'ok' if ok else 'FAIL'}] {msg}", flush=True)
    return all(ok for ok, _ in results)


def main(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(prog="python -m backend.worker.main")
    ap.add_argument("--check", action="store_true", help="run the startup checks and exit (no job is processed)")
    ap.add_argument("--env-file", help="configuration file (default: the repo .env, or RATER_ENV_FILE)")
    args = ap.parse_args(argv)
    if args.env_file:
        if not Path(args.env_file).exists():
            sys.exit(f"configuration file not found: {args.env_file}")
        os.environ["RATER_ENV_FILE"] = str(Path(args.env_file).resolve())

    sys.path[:0] = [str(ROOT / "scripts")]
    from _env import load_env
    load_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)   # request URLs carry storage object paths
    logging.getLogger("psycopg.pool").setLevel(logging.ERROR)  # its connect warnings name the database host
    if os.environ.get("RATER_ALLOW_EXTERNAL_UPLOADS") == "1":
        # that CLI switch would bypass the backend's per-account authorization
        sys.exit("refusing to start: unset RATER_ALLOW_EXTERNAL_UPLOADS; use ALLOW_EXTERNAL_UPLOADS + profile approval")

    from extraction.provider import ProviderError, create_provider
    from rater.registry import BUNDLE_DIR

    from ..app.config import ConfigError, Settings, is_production, validate_settings
    from ..app.db import Database
    from ..app.storage import make_storage
    from . import preflight
    from .lock import AlreadyRunning, SingleInstance

    lock = SingleInstance(os.environ.get("RATER_WORKER_LOCK") or ROOT / "runtime" / "worker.lock")
    try:
        lock.acquire()
    except AlreadyRunning as e:
        print(f"refusing to start: {e}", file=sys.stderr)
        sys.exit(EXIT_CONFIG)

    settings = Settings()
    production = is_production()
    print(f"Worker startup checks ({'production' if production else 'development'} configuration):", flush=True)
    try:
        validate_settings(settings)
    except ConfigError as e:
        print(f"  [FAIL] {e}", flush=True)
        sys.exit(EXIT_CONFIG)
    db = Database(settings.database_url, max_size=3, check=True)
    if not _print_checks(preflight.run(settings, db, production, Path(BUNDLE_DIR))):
        print("Startup checks failed: fix the items marked FAIL (see the runbook).", file=sys.stderr, flush=True)
        sys.exit(EXIT_CONFIG)
    try:
        provider = create_provider(os.environ.get("RATER_PROVIDER", "groq"))
        storage = make_storage(settings)
    except (ProviderError, Exception) as e:  # noqa: BLE001
        print(f"  [FAIL] provider/storage configuration: {type(e).__name__}: {e}", flush=True)
        sys.exit(EXIT_CONFIG)
    print("All startup checks passed.", flush=True)
    if args.check:
        sys.exit(0)

    # mock (local dev): nothing leaves the machine and the mock ignores the pages, so skip local OCR/redaction
    extract_kw = {"privacy": "none"} if provider.name == "mock" else {"recover_fields": ("registration_prefix",)}
    if getattr(provider, "report_name", "") == "groq-replay":
        from extraction.recovery import GUIDANCE
        extract_kw = {"recover_fields": tuple(GUIDANCE)}   # replay the saved recovery results too (cache-only)
        log.warning("REPLAY MODE: saved real extraction results only; cache misses fail, nothing is sent")
    if provider.name == "mock":
        log.warning("LOCAL DEVELOPMENT MODE: mock extraction provider - results are test data, not AI extraction")
    worker = Worker(db, storage, provider, settings, extract_kw=extract_kw)
    worker.install_signal_handlers()
    if os.environ.get("RATER_SUPERVISED") == "1":
        # the supervisor holds our stdin open; EOF means it is gone (even if it was killed): stop gracefully
        # instead of running on as an orphan
        def watch_supervisor():
            try:
                sys.stdin.read()
            except (OSError, ValueError):
                pass
            if not worker.stopping:
                log.warning("supervisor is gone: stopping after the current job")
                worker.stop_event.set()
        threading.Thread(target=watch_supervisor, name="supervisor-watch", daemon=True).start()
    try:
        worker.run_forever()
    finally:
        lock.release()


if __name__ == "__main__":
    main()
