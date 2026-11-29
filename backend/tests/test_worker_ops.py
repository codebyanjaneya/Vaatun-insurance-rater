"""Local-worker operations: heartbeat status, the reviewer-facing worker-status API, single-instance lock, startup
checks, graceful shutdown, supervisor restarts with bounded delays, and recovery from a temporary database outage.
Real Postgres (test harness), mock/scripted providers only: no Groq."""
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import psycopg
import pytest

from backend.worker import health
from backend.worker.lock import AlreadyRunning, SingleInstance
from backend.worker.main import Worker

from .conftest import BOTH, ScriptedProvider, policy_pdf, upload

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import run_worker  # noqa: E402


@pytest.fixture(autouse=True)
def no_heartbeats(db):
    with db.service_tx() as cur:
        cur.execute("delete from public.worker_heartbeats")


def status(db):
    with db.service_tx() as cur:
        return health.status(cur)["status"]


def age(db, worker_id, seconds):
    with db.service_tx() as cur:
        cur.execute("update public.worker_heartbeats set last_seen = now() - make_interval(secs => %s) "
                    "where worker_id = %s", (seconds, worker_id))


# ------------------------------------------------------------------ heartbeat and status

def test_status_reflects_heartbeat_freshness_and_job_state(db):
    assert status(db) == "unknown"                         # no worker has ever reported
    with db.service_tx() as cur:
        health.beat(cur, "w-a", "idle")
    assert status(db) == "online"
    with db.service_tx() as cur:
        health.beat(cur, "w-a", "busy")
    assert status(db) == "busy"
    with db.service_tx() as cur:
        health.beat(cur, "w-b", "idle")
    assert status(db) == "online", "one free worker is enough to be online"
    age(db, "w-a", health.FRESH_S + 5)
    age(db, "w-b", health.FRESH_S + 5)
    assert status(db) == "unavailable"                     # heartbeat expired
    with db.service_tx() as cur:
        health.beat(cur, "w-b", "idle")
    assert status(db) == "online"                          # recovered
    with db.service_tx() as cur:
        health.retire(cur, "w-b")
    assert status(db) == "unavailable"                     # w-a is still remembered but stale


def test_worker_ids_carry_no_machine_details():
    w = Worker(None, None, None, None)
    import socket
    assert w.id.startswith("w-") and socket.gethostname().lower() not in w.id.lower() and str(os.getpid()) not in w.id


def test_worker_status_api_is_authenticated_and_minimal(client, db, make_user):
    assert client.get("/v1/worker-status").status_code == 401
    _, h_unapproved = make_user(approved=False)
    assert client.get("/v1/worker-status", headers=h_unapproved).status_code == 403
    _, h = make_user()
    assert client.get("/v1/worker-status", headers=h).json() == {"status": "unknown", "last_seen": None}
    with db.service_tx() as cur:
        health.beat(cur, "w-secret-id", "busy")
    body = client.get("/v1/worker-status", headers=h).json()
    assert set(body) == {"status", "last_seen"} and body["status"] == "busy"
    assert "w-secret-id" not in str(body)


def test_clients_cannot_read_worker_heartbeats(db, make_user):
    uid, _ = make_user()
    with db.service_tx() as cur:
        health.beat(cur, "w-a", "idle")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.user_tx(uid) as cur:
            cur.execute("select * from public.worker_heartbeats")


# ------------------------------------------------------------------ queued while offline, then processed

def test_upload_is_queued_while_offline_and_processed_when_the_worker_returns(client, db, storage, settings, make_user):
    _, h = make_user()
    body = upload(client, h, policy_pdf(salt="offline")).json()
    assert body["job"]["status"] == "queued"
    assert client.get("/v1/worker-status", headers=h).json()["status"] == "unknown"
    w = Worker(db, storage, ScriptedProvider([BOTH]), settings, extract_kw={"sleep": lambda s: None})
    assert w.run_once()
    assert client.get(f"/v1/jobs/{body['job']['id']}", headers=h).json()["status"] == "completed"
    with db.service_tx() as cur:
        cur.execute("select state from public.worker_heartbeats where worker_id = %s", (w.id,))
        assert cur.fetchone()["state"] == "idle", "busy during the job, idle afterwards"


class FlakyDb:
    """Database whose first N transactions fail like a dropped internet/database connection."""

    def __init__(self, db, failures):
        self.db, self.failures = db, failures

    def service_tx(self):
        if self.failures > 0:
            self.failures -= 1
            raise psycopg.OperationalError("connection to server lost")
        return self.db.service_tx()

    def __getattr__(self, name):
        return getattr(self.db, name)


def test_worker_survives_a_temporary_database_outage(client, db, storage, settings, make_user):
    _, h = make_user()
    job_id = upload(client, h, policy_pdf(salt="flaky")).json()["job"]["id"]
    settings.poll_s = 0.05
    w = Worker(FlakyDb(db, failures=4), storage, ScriptedProvider([BOTH]), settings, extract_kw={"sleep": lambda s: None})
    t = threading.Thread(target=w.run_forever, kwargs={"max_error_backoff_s": 0.1}, daemon=True)
    t.start()
    deadline = time.time() + 30
    while time.time() < deadline:
        if client.get(f"/v1/jobs/{job_id}", headers=h).json()["status"] == "completed":
            break
        time.sleep(0.2)
    w.stop_event.set()
    t.join(10)
    assert client.get(f"/v1/jobs/{job_id}", headers=h).json()["status"] == "completed"
    assert not t.is_alive(), "graceful stop"
    assert status(db) == "unknown", "a gracefully stopped worker retires its heartbeat"


# ------------------------------------------------------------------ single instance

def test_second_worker_on_the_same_machine_is_refused(tmp_path):
    lock = tmp_path / "worker.lock"
    with SingleInstance(lock):
        code = subprocess.run([sys.executable, "-c", "import sys; from backend.worker.lock import SingleInstance, "
                               "AlreadyRunning\ntry:\n SingleInstance(sys.argv[1]).acquire()\nexcept AlreadyRunning:\n "
                               "sys.exit(3)", str(lock)], cwd=ROOT).returncode
        assert code == 3
    SingleInstance(lock).acquire().release()       # released on exit: a restart is never blocked by a stale file


# ------------------------------------------------------------------ supervisor policy

def test_supervisor_restart_policy():
    assert run_worker.should_restart(1, False) and run_worker.should_restart(-9, False)
    assert not run_worker.should_restart(0, False)                     # graceful stop
    assert not run_worker.should_restart(run_worker.EXIT_CONFIG, False)  # configuration problem: never loop
    assert not run_worker.should_restart(1, True)                      # owner asked to stop
    t = [0.0]
    g = run_worker.CrashGuard(limit=3, window_s=100, delays=(1, 5, 30), clock=lambda: t[0])
    assert [g.record(), g.record(), g.record()] == [1, 5, 30]
    assert g.record() is None, "too many crashes in the window: give up"
    t[0] = 1000
    assert g.record() == 1, "old crashes age out"


# ------------------------------------------------------------------ real processes (startup, shutdown, restart)

def worker_env(pg_url, tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RATER_", "GROQ_"))}
    env.update(RATER_ENV_FILE=str(tmp_path / "no-such.env"), DATABASE_URL=pg_url, SUPABASE_URL="http://127.0.0.1:54321",
               STORAGE_BACKEND="local", LOCAL_STORAGE_DIR=str(tmp_path / "objects"), RATER_PROVIDER="mock",
               RATER_ALLOW_MOCK_PROVIDER="1", RATER_WORKER_LOCK=str(tmp_path / "worker.lock"), APP_ENV="",
               PYTHONUNBUFFERED="1")
    env.update(extra)
    return env


def test_startup_checks_pass_and_fail_clearly(pg_url, tmp_path):
    ok = subprocess.run([sys.executable, "-m", "backend.worker.main", "--check"], cwd=ROOT, capture_output=True,
                        text=True, env=worker_env(pg_url, tmp_path), timeout=120)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "challenge bundle verified" in ok.stdout and "All startup checks passed" in ok.stdout
    bad = subprocess.run([sys.executable, "-m", "backend.worker.main", "--check"], cwd=ROOT, capture_output=True,
                         text=True, env=worker_env(pg_url, tmp_path, RATER_BUNDLE_DIR=str(tmp_path / "missing")), timeout=120)
    assert bad.returncode == 2 and "challenge bundle not found" in bad.stdout
    prod = subprocess.run([sys.executable, "-m", "backend.worker.main", "--check"], cwd=ROOT, capture_output=True,
                          text=True, env=worker_env(pg_url.replace("localhost", "db.example.invalid").replace("127.0.0.1", "db.example.invalid"),
                                                    tmp_path, APP_ENV="production", RATER_PROVIDER="groq",
                                                    GROQ_API_KEY="not-a-key"), timeout=120)
    assert prod.returncode == 2
    out = prod.stdout + prod.stderr
    assert "sslmode=require" in out and "GROQ_API_KEY" in out and "RATER_ALLOW_MOCK_PROVIDER is not set" in out
    assert "not-a-key" not in out and "db.example.invalid" not in out, "values are never printed"


def _start(cmd, env):
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    return subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            creationflags=flags, start_new_session=os.name != "nt")


def _interrupt(p):
    if os.name == "nt":
        p.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        os.killpg(p.pid, signal.SIGINT)


def _wait_for(p, text, timeout=120):
    lines, deadline = [], time.time() + timeout
    while time.time() < deadline:
        line = p.stdout.readline()
        if not line:
            break
        lines.append(line)
        if text in line:
            return lines
    raise AssertionError(f"did not see {text!r}:\n" + "".join(lines))


def test_worker_starts_refuses_a_duplicate_and_stops_gracefully(pg_url, db, tmp_path):
    env = worker_env(pg_url, tmp_path)
    p = _start([sys.executable, "-m", "backend.worker.main"], env)
    try:
        _wait_for(p, "started")
        assert status(db) == "online"
        dup = subprocess.run([sys.executable, "-m", "backend.worker.main"], cwd=ROOT, env=env, capture_output=True,
                             text=True, timeout=60)
        assert dup.returncode == 2 and "already running" in dup.stderr
        _interrupt(p)
        assert p.wait(60) == 0
        assert status(db) == "unknown", "graceful stop retires the heartbeat at once"
    finally:
        if p.poll() is None:
            p.kill()


def test_supervisor_restarts_a_killed_worker_and_stops_on_request(pg_url, db, tmp_path):
    env = worker_env(pg_url, tmp_path)
    sup = _start([sys.executable, str(ROOT / "scripts" / "run_worker.py"), "--restart-delays", "1,1,1"], env)
    try:
        _wait_for(sup, "started")
        with db.service_tx() as cur:
            cur.execute("select worker_id from public.worker_heartbeats")
            first = {r["worker_id"] for r in cur.fetchall()}
        # kill the worker process (not the supervisor): simulate an unexpected termination
        psutil = pytest.importorskip("psutil")
        [child] = psutil.Process(sup.pid).children()
        child.kill()
        _wait_for(sup, "restarting in")
        _wait_for(sup, "started")
        with db.service_tx() as cur:
            cur.execute("select worker_id from public.worker_heartbeats where last_seen > now() - interval '30 seconds'")
            assert {r["worker_id"] for r in cur.fetchall()} - first, "a new worker process is reporting"
        _interrupt(sup)
        assert sup.wait(60) == 0
    finally:
        if sup.poll() is None:
            psutil = pytest.importorskip("psutil")
            for c in psutil.Process(sup.pid).children(recursive=True):
                c.kill()
            sup.kill()


class BlockingProvider(ScriptedProvider):
    """Holds the first model call until released, so a stop can be requested mid-job."""

    def __init__(self, outputs):
        super().__init__(outputs)
        self.entered, self.release = threading.Event(), threading.Event()

    def complete(self, request, *, timeout_s):
        self.entered.set()
        assert self.release.wait(30)
        return super().complete(request, timeout_s=timeout_s)


def test_graceful_shutdown_during_an_active_job_finishes_it_once(client, db, storage, settings, make_user):
    _, h = make_user()
    job_id = upload(client, h, policy_pdf(salt="graceful")).json()["job"]["id"]
    settings.poll_s = 0.05
    provider = BlockingProvider([BOTH])
    w = Worker(db, storage, provider, settings, extract_kw={"sleep": lambda s: None})
    t = threading.Thread(target=w.run_forever, daemon=True)
    t.start()
    assert provider.entered.wait(30)
    assert status(db) == "busy", "heartbeat reports the active job"
    w.stop_event.set()                                   # stop requested while the job runs
    time.sleep(0.3)
    assert t.is_alive() and status(db) == "busy", "the current job is not abandoned"
    provider.release.set()
    t.join(30)
    assert not t.is_alive()
    j = client.get(f"/v1/jobs/{job_id}", headers=h).json()
    assert j["status"] == "completed" and j["attempts"] == 1, "finished exactly once"
    assert provider.calls == 1
    assert status(db) == "unknown", "heartbeat retired after the graceful stop"


def test_a_killed_supervisor_leaves_no_orphan_worker(pg_url, db, tmp_path):
    psutil = pytest.importorskip("psutil")
    sup = _start([sys.executable, str(ROOT / "scripts" / "run_worker.py"), "--restart-delays", "1"], worker_env(pg_url, tmp_path))
    try:
        _wait_for(sup, "started")
        [child] = psutil.Process(sup.pid).children()
        sup.kill()                                       # hard kill: no chance to stop the child itself
        child.wait(30)                                   # raises TimeoutExpired if the worker kept running
        assert not child.is_running()
    finally:
        for c in psutil.Process(sup.pid).children(recursive=True) if sup.poll() is None else []:
            c.kill()
        if sup.poll() is None:
            sup.kill()
