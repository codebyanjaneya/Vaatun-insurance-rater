"""Record spend that happened before the ledger existed, exactly once.

    python scripts/seed_spend_ledger.py --usd 0.73 --key pre-ledger-2026-11-29 [--at 2026-11-29T16:50:00Z] [--path FILE]
    python scripts/seed_spend_ledger.py --show

Idempotent: a second run with the same --key changes nothing (even with another amount), so it can be repeated safely
after a failed deploy. --at dates the spend (default: now); the rolling-24-hour limit counts it until 24 hours after
that time, so use the time of the last pre-ledger call for an accurate window. Replace the estimate by the figure shown
in the Anthropic Console when it is known by seeding a second key with the difference.
Run it as the service user, e.g. `sudo -u vaatun env PYTHONPATH=/opt/vaatun/app /opt/vaatun/venv/bin/python
scripts/seed_spend_ledger.py ...`, so the file keeps its owner.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT)]

from extraction.claude_provider import DEFAULT_LEDGER, SpendLedger  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--path", default=None, help=f"ledger file (default: ANTHROPIC_LEDGER_PATH or {DEFAULT_LEDGER})")
    ap.add_argument("--usd", type=float)
    ap.add_argument("--key", help="idempotency key, e.g. pre-ledger-2026-11-29")
    ap.add_argument("--at", help="ISO time of the spend, e.g. 2026-11-29T16:50:00Z (default: now)")
    ap.add_argument("--note", default="spend before the ledger existed (estimate)")
    ap.add_argument("--show", action="store_true", help="print totals and unsettled reservations, change nothing")
    a = ap.parse_args(argv)
    import os
    ledger = SpendLedger(a.path or os.environ.get("ANTHROPIC_LEDGER_PATH") or DEFAULT_LEDGER)
    if not a.show:
        if a.usd is None or not a.key or a.usd < 0:
            ap.error("--usd (>= 0) and --key are required unless --show is used")
        at = dt.datetime.fromisoformat(a.at.replace("Z", "+00:00")).timestamp() if a.at else None
        added = ledger.record_once(a.key, a.usd, a.note, at)
        print(f"{'added' if added else 'already recorded'}: key={a.key} amount=${a.usd:.4f}"
              + ("" if added else " (nothing changed)"))
    print(f"ledger total ${ledger.total():.4f}, last 24 h ${ledger.window():.4f}, "
          f"unsettled reservations: {len(ledger.unsettled())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
