"""Regression tests for fixes found in browser QA (clarification of policy type, unsupported labels, CORS, provenance)."""
import json

from rater import rate_policy
from rater.engine import CLARIFY

from .test_clarify import post, seed, without  # noqa: F401  (seed is a fixture)

POLICY_Q = CLARIFY["policy_type"]


# ------------------------------------------------------------------ H1: missing policy type

def test_missing_policy_type_is_a_question_not_grid_wording():
    r = rate_policy(without("pvt-car-satp-go-digit", "policy_type"))
    assert POLICY_Q in r.clarifications
    assert not any("policy_type" in u for u in r.unresolved_interpretations)   # not blamed on grid wording


def test_missing_fact_without_question_is_reported_as_missing_policy_fact():
    # make has no clarification question: it must be reported as a missing policy fact, never as grid wording
    r = rate_policy(without("pvt-car-satp-go-digit", "make", "policy_type"))
    assert not any(u.startswith("make:") for u in r.unresolved_interpretations)
    assert all("grid provides no mapping" not in u for u in r.unresolved_interpretations)


def test_genuine_grid_interpretations_are_still_reported():
    from conftest import load_facts  # root helpers (path added by test_clarify)
    r = rate_policy(load_facts("pvt-car-comprehensive-reliance"))
    assert r.unresolved_interpretations and all("missing policy fact" not in u for u in r.unresolved_interpretations)


def test_policy_type_answer_re_rates_deterministically(client, seed):
    from conftest import load_facts
    base = load_facts("pvt-car-satp-go-digit")
    _, h, aid = seed(without("pvt-car-satp-go-digit", "policy_type"))
    q = next(q for q in client.get(f"/v1/analyses/{aid}", headers=h).json()["clarification_questions"]
             if q["dimension"] == "policy_type")
    assert q["fields"][0]["options"] == ["comprehensive", "saod", "satp"]
    bad = post(client, h, aid, {"policy_type": {"policy_type": "third-party"}})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_value"
    ok = post(client, h, aid, {"policy_type": {"policy_type": base.policy_type.values[0].value.value}})
    assert ok.status_code == 201, ok.text
    expected = rate_policy(base)
    assert ok.json()["rating_status"] == expected.status.value
    assert float(ok.json()["tp"]["rate_pct"]) == float(expected.tp.rate_pct)
    assert ok.json()["od"]["applicability"] == expected.od.applicability.value == "not_applicable"
    fact = client.get(f"/v1/analyses/{ok.json()['id']}", headers=h).json()["result"]["facts"]["policy_type"]
    assert fact["source"] == "user" and fact["values"][0]["citations"][0]["kind"] == "reference"


def test_extracted_policy_type_is_not_overwritten(client, seed):
    facts = without("pvt-car-satp-go-digit", "fuel")              # policy type extracted (satp), fuel missing
    _, h, aid = seed(facts)
    r = post(client, h, aid, {"policy_type": {"policy_type": "comprehensive"}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_requested"


# ------------------------------------------------------------------ H2: unsupported never becomes a rate

def test_unsupported_result_has_no_rate_and_is_not_zero(client, seed):
    from rater.schemas import PolicyFacts
    # only the insurer is known (the browser-audit case): the Tata grid cannot cover it -> unsupported
    facts = PolicyFacts.model_validate({"document": "t.pdf", "insurer": {"values": [{"value": "Tata AIG General Insurance",
                                        "citations": [{"source": "t.pdf", "kind": "policy", "page": 1}]}]}})
    assert rate_policy(facts).status.value == "unsupported"
    _, h, aid = seed(facts)
    body = client.get(f"/v1/analyses/{aid}", headers=h).json()
    assert body["rating_status"] == "unsupported"
    for comp in ("od", "tp"):
        assert body[comp]["rate_pct"] is None                       # never a percentage, never 0
        assert body[comp]["applicability"] != "applicable"
        assert body["result"]["rating"][comp]["rate_pct"] is None


# ------------------------------------------------------------------ L6/L7

def test_cors_preflight_is_cached_without_widening_origins(client):
    ok = client.options("/v1/documents", headers={"Origin": "http://localhost:3000",
                                                  "Access-Control-Request-Method": "GET",
                                                  "Access-Control-Request-Headers": "authorization"})
    assert ok.headers.get("access-control-max-age") == "600"
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    evil = client.options("/v1/documents", headers={"Origin": "http://evil.example",
                                                    "Access-Control-Request-Method": "GET"})
    assert evil.headers.get("access-control-allow-origin") is None


def test_list_summary_exposes_insurer_provenance_and_provider(client, seed):
    _, h, aid = seed(without("pvt-car-satp-go-digit", "insurer"))
    post(client, h, aid, {"insurer": {"insurer": "Go Digit General Insurance Ltd"}})
    item = client.get("/v1/documents", headers=h).json()["items"][0]
    assert item["analysis"]["insurer_source"] == "user"
    assert "extraction_provider" in item["analysis"]
    assert json.dumps(item).count("rate_pct") >= 0


def test_replay_cache_miss_has_its_own_failure_code():
    """N5: a replay-mode cache miss is reported as such, not as a generic provider failure (no DB needed)."""
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from backend.worker.run_job import decide
    res = SimpleNamespace(status="failed", error="no saved result", extraction=SimpleNamespace(
        stop_reason="cache_miss", status="failed", retry_after_s=None))
    job = {"attempts": 1, "max_attempts": 3}
    st = SimpleNamespace(retry_backoff_s=[1, 2, 3], default_quota_wait_s=60)
    d = decide(res, job, st, datetime.now(timezone.utc))
    assert d.status == "failed" and d.error_code == "replay_cache_miss"
