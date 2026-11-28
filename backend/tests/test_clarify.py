"""Clarification answers -> user-provided facts -> deterministic re-rating. Uses the hand-verified fixture facts
(tests/fixtures/policies) with one fact removed, so the engine genuinely asks the question."""
import json
import sys
from pathlib import Path

import psycopg
import pytest

from rater import rate_policy
from rater.schemas import PolicyFacts

from .conftest import policy_pdf, upload

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from conftest import load_facts  # noqa: E402  (root test helpers: verified fixture facts)

FUEL_Q = "What is the vehicle's fuel type (petrol, diesel, CNG, LPG, electric or hybrid)?"


def without(name: str, *fields: str, **set_values) -> PolicyFacts:
    d = load_facts(name).model_dump()
    for f in fields:
        d[f] = {"values": []}
    for f, v in set_values.items():
        d[f] = {"values": [{"value": v, "citations": [{"source": "x.pdf", "kind": "policy", "page": 1}]}]}
    return PolicyFacts.model_validate(d)


@pytest.fixture
def seed(client, make_user, db):
    """Create a document + completed job + analysis row holding `facts` and their engine rating."""
    def make(facts: PolicyFacts, final=True, user=None, salt=""):
        uid, h = user or make_user()
        body = upload(client, h, policy_pdf(salt=salt or facts.document)).json()
        rating = rate_policy(facts)
        result = {"document": facts.document, "sha256": None, "status": "rated", "error": None, "extraction": None,
                  "facts": facts.model_dump(mode="json"), "rating": rating.model_dump(mode="json") if final else None}
        with db.service_tx() as cur:
            cur.execute("update public.jobs set status = %s where id = %s",
                        ("completed" if final else "partial", body["job"]["id"]))
            cur.execute("insert into public.analyses (job_id, document_id, owner_id, outcome, is_final, rating_status, "
                        "result) values (%s, %s, %s, 'rated', %s, %s, %s::jsonb) returning id",
                        (body["job"]["id"], body["document"]["id"], uid, final,
                         rating.status.value if final else None, json.dumps(result)))
            aid = str(cur.fetchone()["id"])
        return uid, h, aid
    return make


def post(client, h, aid, answers):
    return client.post(f"/v1/analyses/{aid}/clarifications", headers=h, json={"answers": answers})


def test_questions_are_exposed_with_input_specs(client, seed):
    _, h, aid = seed(without("pvt-car-satp-go-digit", "fuel"))
    body = client.get(f"/v1/analyses/{aid}", headers=h).json()
    [q] = body["clarification_questions"]
    assert q["question"] == FUEL_Q and q["fields"][0]["type"] == "choice" and "petrol" in q["fields"][0]["options"]


def test_answer_re_rates_deterministically_with_provenance_and_keeps_history(client, seed, db):
    base = load_facts("pvt-car-satp-go-digit")
    true_fuel = base.fuel.values[0].value.value
    uid, h, aid = seed(without("pvt-car-satp-go-digit", "fuel"))
    before = client.get(f"/v1/analyses/{aid}", headers=h).json()
    assert before["rating_status"] == "ambiguous"

    r = post(client, h, aid, {"fuel": {"fuel": true_fuel}})
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["source"] == "clarification" and new["parent_analysis_id"] == aid and new["job_id"] is None
    expected = rate_policy(base)                                   # the verified facts, rated directly
    assert new["rating_status"] == expected.status.value == "resolved"
    assert new["tp"]["applicability"] == expected.tp.applicability.value
    assert new["tp"]["rate_pct"] is not None and float(new["tp"]["rate_pct"]) == float(expected.tp.rate_pct)

    detail = client.get(f"/v1/analyses/{new['id']}", headers=h).json()
    fuel = detail["result"]["facts"]["fuel"]
    assert fuel["source"] == "user" and fuel["values"][0]["value"] == true_fuel
    assert all(c["kind"] == "reference" for c in fuel["values"][0]["citations"])   # never PDF evidence
    for f in ("insurer", "cc", "tp_premium", "registration_number"):              # extracted facts untouched
        assert detail["result"]["facts"][f] == before["result"]["facts"][f]
    assert detail["clarification"]["answers"] == {"fuel": {"fuel": true_fuel}}
    assert detail["clarification"]["questions"] == [FUEL_Q]
    assert client.get(f"/v1/analyses/{aid}", headers=h).json()["result"] == before["result"]   # original kept
    with db.user_tx(uid) as cur:
        cur.execute("select count(*) n from public.clarifications")
        assert cur.fetchone()["n"] == 1


@pytest.mark.parametrize("answers,code", [
    ({}, "no_answers"),
    ({"cc": {"cc": 1197}}, "not_requested"),                       # not asked by this analysis
    ({"od_rate": {"od_rate": "50"}}, "not_requested"),             # rates can never be supplied
    ({"fuel": {"fuel": "rocket"}}, "invalid_value"),
    ({"fuel": {"fuel": "petrol", "tp_rate": "40"}}, "unexpected_field"),
    ({"fuel": "petrol"}, "invalid_value"),
])
def test_strict_validation(client, seed, answers, code):
    _, h, aid = seed(without("pvt-car-satp-go-digit", "fuel"))
    r = post(client, h, aid, answers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == code


def test_extracted_facts_are_never_overwritten(client, seed):
    facts = without("pvt-car-satp-tata-aig", "previous_insurer", brand_new=False)
    _, h, aid = seed(facts)
    r = post(client, h, aid, {"business_type": {"business_type": "new"}})     # policy says not brand new
    assert r.status_code == 422 and r.json()["detail"]["code"] == "conflicts_with_extracted"


def test_business_type_answers_map_to_facts(client, seed):
    base = load_facts("pvt-car-satp-tata-aig")
    _, h, aid = seed(without("pvt-car-satp-tata-aig", "previous_insurer"))
    bad = post(client, h, aid, {"business_type": {"business_type": "rollover",
                                                  "previous_insurer": base.insurer.values[0].value}})
    assert bad.status_code == 422                                              # same insurer is a renewal
    ok = post(client, h, aid, {"business_type": {"business_type": "renewal"}})
    assert ok.status_code == 201, ok.text
    expected = rate_policy(base)
    assert ok.json()["rating_status"] == expected.status.value


def test_business_rule_ambiguity_is_not_resolved_by_clarification(client, seed):
    """Reliance: the grid's % adjustment wording (H3) stays an open interpretation whatever the user answers."""
    facts = load_facts("pvt-car-comprehensive-reliance")
    _, h, aid = seed(facts)
    r = post(client, h, aid, {"fuel": {"fuel": "petrol"}})
    assert r.status_code == 201, r.text
    detail = client.get(f"/v1/analyses/{r.json()['id']}", headers=h).json()
    assert detail["rating_status"] == "ambiguous"
    assert detail["result"]["rating"]["unresolved_interpretations"]
    assert detail["od"]["rate_pct"] is None


def test_incomplete_extraction_cannot_be_clarified(client, seed):
    _, h, aid = seed(without("pvt-car-satp-go-digit", "fuel"), final=False)
    r = post(client, h, aid, {"fuel": {"fuel": "petrol"}})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_clarifiable"
    assert client.get(f"/v1/analyses/{aid}", headers=h).json()["clarification_questions"] == []


def test_ownership(client, seed, make_user):
    _, _, aid = seed(without("pvt-car-satp-go-digit", "fuel"))
    _, other = make_user()
    assert post(client, other, aid, {"fuel": {"fuel": "petrol"}}).status_code == 404
    assert client.get(f"/v1/analyses/{aid}", headers=other).status_code == 404


def test_duplicate_and_concurrent_submissions_cannot_fork_history(client, seed, db):
    uid, h, aid = seed(without("pvt-car-satp-go-digit", "fuel"))
    assert post(client, h, aid, {"fuel": {"fuel": "petrol"}}).status_code == 201
    again = post(client, h, aid, {"fuel": {"fuel": "diesel"}})
    assert again.status_code == 409 and again.json()["detail"]["code"] in ("stale_analysis", "already_clarified")
    with db.service_tx() as cur:                                  # the database itself refuses a second child
        cur.execute("select document_id, result from public.analyses where id = %s", (aid,))
        row = cur.fetchone()
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.service_tx() as cur:
            cur.execute("insert into public.analyses (document_id, owner_id, outcome, is_final, result, source, "
                        "parent_analysis_id) values (%s, %s, 'rated', true, %s::jsonb, 'clarification', %s)",
                        (row["document_id"], uid, json.dumps(row["result"]), aid))


def test_history_lists_versions_newest_final_first(client, seed):
    _, h, aid = seed(without("pvt-car-satp-go-digit", "fuel"))
    new = post(client, h, aid, {"fuel": {"fuel": "petrol"}}).json()
    items = client.get("/v1/documents", headers=h).json()["items"]
    assert items[0]["analysis"]["id"] == new["id"]
    doc = client.get(f"/v1/documents/{items[0]['id']}", headers=h).json()
    assert [a["id"] for a in doc["analyses"]] == [new["id"], aid]
