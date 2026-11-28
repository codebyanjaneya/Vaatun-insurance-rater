from conftest import SAMPLES, make_facts
from rater import rate_policy
from rater.schemas import Applicability as A, Status


def test_unknown_insurer_is_unsupported():
    r = rate_policy(make_facts("pvt-car-satp-go-digit", insurer="Acme General Insurance"))
    assert r.status == Status.unsupported and r.confidence.level == "high"
    assert "No commission grid" in r.trace[-1].description


def test_non_private_car_is_unsupported():
    r = rate_policy(make_facts("pvt-car-satp-go-digit", vehicle_category="two_wheeler"))
    assert r.status == Status.unsupported


def test_missing_insurer_asks_for_clarification():
    r = rate_policy(make_facts("pvt-car-satp-go-digit", insurer=None))
    assert r.status == Status.ambiguous and r.clarifications


def test_conflicting_insurer_is_ambiguous():
    r = rate_policy(make_facts("pvt-car-satp-go-digit", insurer=("Go Digit General Insurance", "TATA AIG")))
    assert r.status == Status.ambiguous


def test_same_insurer_previous_policy_is_renewal_else_rollover():
    r = rate_policy(make_facts("pvt-car-satp-go-digit"))
    assert "renewal (derived)" in next(s for s in r.trace if s.stage == "enumeration").data["dimensions"]["business_type"]
    r = rate_policy(make_facts("pvt-car-satp-go-digit", previous_insurer="ICICI Lombard"))
    assert "rollover (derived)" in next(s for s in r.trace if s.stage == "enumeration").data["dimensions"]["business_type"]


def test_standalone_tp_od_is_never_zero():
    for name in SAMPLES:
        r = rate_policy(make_facts(name, policy_type="satp"))
        for comp in [r.od] + [c.od for c in r.candidates if c.outcome == "rate"]:
            if r.status == Status.resolved or comp is not r.od:
                assert comp.applicability == A.not_applicable and comp.rate_pct is None


def test_missing_policy_type_enumerates_all_types():
    r = rate_policy(make_facts("pvt-car-satp-tata-aig", policy_type=None))
    assert r.status == Status.ambiguous and "policy_type" in r.decisive_unknowns
