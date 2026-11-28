"""REAL end-to-end tests: sample PDF -> real vision provider -> facts -> rating.

Two sources, never mixed in one run:
* RATER_E2E_SOURCE=live (default): fresh API calls. Needs RATER_E2E_PROVIDER (approved, implemented) and its key.
* RATER_E2E_SOURCE=artifacts: re-checks saved results of earlier LIVE runs (docs/extraction-results/*.json). No API
  call. An artifact is refused if its PDF hash or prompt version does not match the current code; its facts are
  re-rated with the current engine.
Expected values come from the hand-verified fixture facts (test data); nothing is hardcoded in production code.
"""
import os
from decimal import Decimal
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from _env import load_env  # noqa: E402

load_env()                                   # git-ignored .env, if present

from conftest import SAMPLES, load_facts
from extraction import analyze_pdf
from extraction.provider import PROVIDERS, create_provider
from rater import rate_policy
from rater.normalize import insurer_id, rto_code_from_registration
from rater.registry import BUNDLE_DIR

PROVIDER = os.environ.get("RATER_E2E_PROVIDER")
SOURCE = os.environ.get("RATER_E2E_SOURCE", "live")
ARTIFACTS = Path(__file__).resolve().parent.parent / "docs" / "extraction-results"
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(SOURCE == "live" and (not PROVIDER or PROVIDER not in PROVIDERS),
                       reason="real extraction not run: set RATER_E2E_PROVIDER to an approved, implemented provider"),
    pytest.mark.skipif(SOURCE == "live" and PROVIDER == "groq" and not os.environ.get("GROQ_API_KEY"),
                       reason="real extraction not run: GROQ_API_KEY is not configured"),
]
SCALARS = ["policy_type", "fuel", "cc", "mfg_year", "ncb_percent", "od_premium", "tp_premium", "net_premium",
           "gross_premium", "policy_start", "cpa_opted", "brand_new"]


def values(fact):
    # Decimal('4714.0') and Decimal('4714.00') are the same amount: compare normalized numbers, not their spelling
    return sorted({repr(e.value.normalize() if isinstance(e.value, Decimal) else e.value) for e in fact.values})


def _artifact(name):
    from extraction.pipeline import AnalysisResult
    from extraction.prompt import PROMPT_VERSION
    from rater.registry import sha256
    f = ARTIFACTS / f"{name}.json"
    if not f.exists():
        pytest.skip(f"no saved live artifact for {name}")
    r = AnalysisResult.model_validate_json(f.read_text(encoding="utf-8"))
    if r.sha256 != sha256(BUNDLE_DIR / "sample-policies" / f"{name}.pdf"):
        pytest.skip(f"artifact for {name} is not from this PDF")
    if not r.extraction or r.extraction.prompt_version != PROMPT_VERSION:
        pytest.skip(f"artifact for {name} is stale (prompt {r.extraction and r.extraction.prompt_version})")
    if r.facts is not None:
        r.rating = rate_policy(r.facts)               # always the current deterministic engine
    return r


@pytest.fixture(scope="module")
def results():
    """Per-sample, cached for the module: a stale or missing artifact skips only its own tests."""
    kind = "fresh API calls" if SOURCE == "live" else "saved live results, no API call"
    print(f"\n[e2e source: {SOURCE} ({kind})]")
    cache, provider = {}, None

    def get(name):
        nonlocal provider
        if name not in cache:
            if SOURCE == "artifacts":
                cache[name] = _artifact(name)
            else:
                provider = provider or create_provider(PROVIDER)
                pdf = BUNDLE_DIR / "sample-policies" / f"{name}.pdf"
                cache[name] = analyze_pdf(pdf.read_bytes(), f"{name}.pdf", provider)
        return cache[name]
    return get


@pytest.mark.parametrize("name", SAMPLES)
def test_real_extraction_matches_verified_facts(results, name):
    r, want = results(name), load_facts(name)
    assert r.status == "rated", r.error
    got = r.facts
    assert insurer_id(got.insurer.values[0].value) == insurer_id(want.insurer.values[0].value)
    assert {rto_code_from_registration(e.value) for e in got.registration_number.values} == \
           {rto_code_from_registration(e.value) for e in want.registration_number.values}
    mismatches = {f: (values(getattr(got, f)), values(getattr(want, f))) for f in SCALARS
                  if values(getattr(got, f)) != values(getattr(want, f))}
    assert not mismatches, mismatches
    assert all(c.page for f in SCALARS for e in getattr(got, f).values for c in e.citations)


@pytest.mark.parametrize("name", SAMPLES)
def test_real_rating_matches_fixture_rating(results, name):
    r = results(name)
    assert r.status == "rated", r.error
    got, want = r.rating, rate_policy(load_facts(name))
    assert got.status == want.status
    assert (got.od.applicability, got.od.rate_pct, got.tp.applicability, got.tp.rate_pct) == \
           (want.od.applicability, want.od.rate_pct, want.tp.applicability, want.tp.rate_pct)
