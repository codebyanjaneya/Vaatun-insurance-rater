"""Durable spending ledger for paid providers: reserve before every request, settle afterwards.

Append-only JSON lines file, fsync'd after every write and guarded by an OS file lock, so it survives restarts,
crashes and concurrent processes on one machine. Spent = settled actual cost + every reservation not (yet) settled:
a request whose outcome is unknown (crash, timeout, connection loss) stays counted at its reserved amount until
someone reconciles it against the provider's usage console. Nothing here can raise a limit by itself.

Reservations are ESTIMATES. The output part is bounded by the request's max_tokens (thinking included), but the
input part comes from a local token estimate and is not a guaranteed upper bound: an actual cost above the
reservation is recorded as such (and reported), and the next reservation sees the higher total.
Lines hold amounts, token counts, model ids and a short document hash only: no document content, no keys.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .provider import ProviderError


class BudgetExceeded(ProviderError):
    """A paid request was refused before it was sent: it would exceed a configured spending limit."""


@contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(path.suffix + ".lock"), "a+") as fh:
        deadline = time.monotonic() + 30
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise BudgetExceeded("spending ledger is locked by another process; request not sent")
                time.sleep(0.05)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass


class Ledger:
    def __init__(self, path: str | os.PathLike, total_limit_usd: float, doc_limit_usd: float, run: str = "default"):
        if total_limit_usd <= 0 or doc_limit_usd <= 0:
            raise ProviderError("spending limits must be positive")
        self.path = Path(path)
        self.total_limit, self.doc_limit, self.run = float(total_limit_usd), float(doc_limit_usd), run

    # ------------------------------------------------------------------ state

    def _events(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue                    # a torn last line after a crash: its reservation was never confirmed
        return out

    def _append(self, ev: dict) -> None:
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(ev, separators=(",", ":")) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    @staticmethod
    def _totals(events: list[dict]) -> dict[str, dict]:
        res = {}
        for e in events:
            if e.get("ev") == "reserve":
                res[e["id"]] = {"scope": e["scope"], "usd": e["usd"], "settled": None}
            elif e.get("ev") == "settle" and e.get("id") in res:
                res[e["id"]]["settled"] = e
        return res

    @staticmethod
    def _cost(r: dict) -> float:
        s = r["settled"]
        if s is None or s.get("status") == "uncertain":
            return max(r["usd"], s["usd"] if s else 0.0)      # outcome unknown: count the larger amount
        return s["usd"]

    def summary(self) -> dict:
        res = self._totals(self._events())
        by_scope: dict[str, float] = {}
        for r in res.values():
            by_scope[r["scope"]] = by_scope.get(r["scope"], 0.0) + self._cost(r)
        return {"spent_usd": round(sum(by_scope.values()), 6), "limit_usd": self.total_limit,
                "open_reservations": sum(r["settled"] is None for r in res.values()),
                "uncertain": sum(bool(r["settled"] and r["settled"].get("status") == "uncertain")
                                 for r in res.values()),
                "by_scope": {k: round(v, 6) for k, v in sorted(by_scope.items())}}

    # ------------------------------------------------------------------ operations

    def scope(self, doc_id: str | None) -> str:
        return f"{self.run}:{doc_id or 'unknown'}"

    def reserve(self, doc_id: str | None, usd: float, *, model: str, est_input: int, max_output: int) -> str:
        scope = self.scope(doc_id)
        with _locked(self.path):
            res = self._totals(self._events())
            spent = sum(self._cost(r) for r in res.values())
            spent_doc = sum(self._cost(r) for r in res.values() if r["scope"] == scope)
            if spent + usd > self.total_limit:
                raise BudgetExceeded(f"overall budget: spent/reserved ${spent:.4f} + this request ${usd:.4f} would "
                                     f"exceed ${self.total_limit:.2f}; request not sent")
            if spent_doc + usd > self.doc_limit:
                raise BudgetExceeded(f"per-document budget: ${spent_doc:.4f} + ${usd:.4f} would exceed "
                                     f"${self.doc_limit:.2f} for this document; request not sent")
            rid = uuid.uuid4().hex[:16]
            self._append({"ev": "reserve", "id": rid, "scope": scope, "usd": round(usd, 6), "model": model,
                          "est_input": est_input, "max_output": max_output, "ts": round(time.time(), 1)})
        return rid

    def settle(self, rid: str, usd: float, *, status: str, input_tokens: int = 0, output_tokens: int = 0,
               note: str | None = None) -> None:
        """status: 'billed' (actual usage), 'rejected' (provider refused before inference: nothing billed) or
        'uncertain' (outcome unknown: the reservation stays counted)."""
        with _locked(self.path):
            self._append({"ev": "settle", "id": rid, "usd": round(usd, 6), "status": status,
                          "in": input_tokens, "out": output_tokens, **({"note": note[:120]} if note else {}),
                          "ts": round(time.time(), 1)})
