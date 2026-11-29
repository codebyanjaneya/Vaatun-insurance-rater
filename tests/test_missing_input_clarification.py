"""A policy fact that a grid lookup cannot proceed without (RTO code, engine cc) is ASKED for, and answering it
re-rates deterministically. Before this, such a policy ended 'ambiguous, RTO code missing' with no way to continue."""
import pytest

from backend.app import clarify
from conftest import make_facts
from rater import rate_policy

GJ13 = dict(cc=1197, mfg_year=2014, mfg_month=6, registration_number="GJ13QX4821", rto_location="Ahmedabad,GUJARAT",
            policy_start="2026-03-18", issue_date="2026-03-17")


def result_for(base, **facts):
    f = make_facts(base, **facts)
    return {"facts": f.model_dump(mode="json"), "rating": rate_policy(f).model_dump(mode="json")}


def test_missing_rto_code_is_asked_and_the_answer_resolves_the_rate():
    res = result_for("pvt-car-satp-go-digit", **{**GJ13, "registration_number": None, "rto_location": None})
    assert res["rating"]["status"] == "ambiguous" and "RTO code missing" in res["rating"]["confidence"]["explanation"]
    assert [q["dimension"] for q in clarify.requested(res["rating"])] == ["rto_code"]
    new, answers, _ = clarify.apply(res, {"rto_code": {"rto_code": "GJ13"}}, "tester")
    assert new["rating"]["status"] == "resolved" and float(new["rating"]["tp"]["rate_pct"]) == 47.5
    assert new["rating"]["od"]["applicability"] == "not_applicable"
    assert new["facts"]["rto_code"]["source"] == "user", "the answer is stored as a user-provided fact, not policy evidence"


def test_missing_engine_cc_is_asked_for_segments_that_depend_on_it():
    res = result_for("pvt-car-satp-go-digit", **{**GJ13, "cc": None})
    assert res["rating"]["status"] == "ambiguous"
    assert [q["dimension"] for q in clarify.requested(res["rating"])] == ["cc"]
    new, _, _ = clarify.apply(res, {"cc": {"cc": 1197}}, "tester")
    assert new["rating"]["status"] == "resolved" and float(new["rating"]["tp"]["rate_pct"]) == 47.5


def test_a_wrong_or_unusable_answer_is_rejected_not_guessed():
    res = result_for("pvt-car-satp-go-digit", **{**GJ13, "registration_number": None, "rto_location": None})
    with pytest.raises(clarify.ClarificationError):
        clarify.apply(res, {"rto_code": {"rto_code": "not a code"}}, "tester")
    with pytest.raises(clarify.ClarificationError):
        clarify.apply(res, {"rto_code": {"rto_code": "ZZ99"}}, "tester")             # not an Indian state code
    new, _, _ = clarify.apply(res, {"rto_code": {"rto_code": "GJ99"}}, "tester")        # plausible, but the grid does not list it
    assert new["rating"]["status"] == "unsupported", "an unlisted RTO is refused, never mapped to a nearby cluster"


def test_other_missing_inputs_and_unsupported_insurers_behave_as_before():
    res = result_for("pvt-car-satp-go-digit", **{**GJ13, "insurer": "ICICI Lombard General Insurance Company Limited"})
    assert res["rating"]["status"] == "unsupported" and clarify.requested(res["rating"]) == []
    res = result_for("pvt-car-satp-go-digit", **{**GJ13, "fuel": None})
    assert [q["dimension"] for q in clarify.requested(res["rating"])] == ["fuel"]
    res = result_for("pvt-car-satp-go-digit", **GJ13)
    assert res["rating"]["status"] == "resolved" and clarify.requested(res["rating"]) == []
