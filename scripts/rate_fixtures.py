"""Dev-only: rate the manually verified sample facts and write full results to runtime/sample-results/ (git-ignored).

These are rating-engine outputs from hand-transcribed facts, not end-to-end PDF extraction results.
Usage: python scripts/rate_fixtures.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from conftest import SAMPLES, load_facts  # noqa: E402
from rater import rate_policy  # noqa: E402
from rater.normalize import fmt_pct  # noqa: E402

out = ROOT / "runtime" / "sample-results"
out.mkdir(parents=True, exist_ok=True)
for name in SAMPLES:
    r = rate_policy(load_facts(name))
    (out / f"{name}.json").write_text(r.model_dump_json(indent=2), encoding="utf-8")
    print(f"{name}: {r.status.value} | OD {r.od.applicability.value} {fmt_pct(r.od.rate_pct)} | "
          f"TP {r.tp.applicability.value} {fmt_pct(r.tp.rate_pct)} | confidence {r.confidence.level}")
