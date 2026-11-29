"""Supervisor for the local processing worker (Windows, macOS, Linux; no service installation).

    python scripts/run_worker.py --env-file .env.worker.production

Runs `python -m backend.worker.main` as a child process and restarts it after an unexpected exit, with bounded
delays (10 s, 30 s, 60 s, 120 s, then 300 s). It gives up after too many crashes in a short window instead of
looping forever, and never restarts after a configuration/preflight failure (exit code 2) or a requested stop.
Ctrl+C stops the worker gracefully (after its current job); press it again to stop at once. Interrupted jobs resume
from their checkpoints through the queue's leases. Output goes to the console and to runtime/logs/.
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DELAYS_S = (10, 30, 60, 120, 300)
EXIT_CONFIG = 2


def log(msg: str, fh=None):
    line = f"{datetime.now().isoformat(timespec='seconds')} supervisor {msg}"
    print(line, flush=True)
    if fh:
        fh.write(line + "\n")
        fh.flush()


def should_restart(code: int, stop_requested: bool) -> bool:
    return not stop_requested and code not in (0, EXIT_CONFIG)


class CrashGuard:
    """Allows at most `limit` unexpected exits within `window_s`; restart delays grow and are capped."""

    def __init__(self, limit: int = 6, window_s: float = 900, delays=DELAYS_S, clock=time.monotonic):
        self.limit, self.window_s, self.delays, self.clock = limit, window_s, delays, clock
        self.crashes: list[float] = []

    def record(self) -> float | None:
        """Register a crash; return the delay before the next start, or None to give up."""
        now = self.clock()
        self.crashes = [t for t in self.crashes if now - t < self.window_s] + [now]
        if len(self.crashes) > self.limit:
            return None
        return self.delays[min(len(self.crashes), len(self.delays)) - 1]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--env-file", help="configuration file for this worker (default: the repo .env)")
    ap.add_argument("--max-crashes", type=int, default=6, help="give up after this many crashes within 15 minutes")
    ap.add_argument("--restart-delays", default=",".join(map(str, DELAYS_S)), help=argparse.SUPPRESS)  # tests
    args = ap.parse_args(argv)

    env = dict(os.environ)
    if args.env_file:
        p = Path(args.env_file).resolve()
        if not p.exists():
            sys.exit(f"configuration file not found: {args.env_file}")
        env["RATER_ENV_FILE"] = str(p)
    env.setdefault("PYTHONUNBUFFERED", "1")
    env["RATER_SUPERVISED"] = "1"

    logs = ROOT / "runtime" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    fh = open(logs / f"worker-{datetime.now():%Y%m%d}.log", "a", encoding="utf-8")
    guard = CrashGuard(limit=args.max_crashes, delays=tuple(float(x) for x in args.restart_delays.split(",")))
    stop = {"requested": False}

    def on_signal(*_):
        if stop["requested"]:
            return                      # the child handles the second Ctrl+C itself (immediate stop)
        stop["requested"] = True
        log("stop requested: waiting for the worker to finish its current job", fh)

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), on_signal)

    while True:
        log("starting worker", fh)
        child = subprocess.Popen([sys.executable, "-m", "backend.worker.main"], cwd=ROOT, env=env,
                                 stdin=subprocess.PIPE,    # closed when the supervisor exits: the worker stops too
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                 errors="replace", bufsize=1)
        for line in child.stdout:       # mirror the worker's output to the console and the log file
            sys.stdout.write(line)
            sys.stdout.flush()
            fh.write(line)
            fh.flush()
        code = child.wait()
        if not should_restart(code, stop["requested"]):
            reason = "stopped" if code == 0 or stop["requested"] else "configuration problem (see the checks above)"
            log(f"worker exited with code {code}: {reason}; not restarting", fh)
            return 0 if code == 0 or stop["requested"] else code
        delay = guard.record()
        if delay is None:
            log(f"worker crashed {len(guard.crashes)} times within {guard.window_s // 60:.0f} minutes; giving up. "
                "Check the log, fix the cause, then start again.", fh)
            return 1
        log(f"worker exited unexpectedly (code {code}); restarting in {delay} s (Ctrl+C to cancel)", fh)
        deadline = time.monotonic() + delay
        while time.monotonic() < deadline and not stop["requested"]:
            time.sleep(0.5)
        if stop["requested"]:
            log("stop requested during restart delay; not restarting", fh)
            return 0


if __name__ == "__main__":
    sys.exit(main())
