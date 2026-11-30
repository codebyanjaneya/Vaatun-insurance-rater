from datetime import date
from decimal import Decimal as D

from conftest import load_facts, make_facts
from rater import rate_policy
from rater.schemas import Applicability as A, Status

BASE = "pvt-car-satp-tata-aig"


def tata(**kw):
    return rate_policy(make_facts(BASE, **kw))


def test_location_that_is_not_a_cluster_header_is_unsupported():
    r = tata(rto_location="KANPUR")
    assert r.status == Status.unsupported and "no RTO→cluster mapping" in r.candidates[0].reason


def test_type_dependent_rate_is_ambiguous_not_guessed():
    r = tata(brand_new=True, fuel="diesel")                  # Brand New Diesel SATP differs by Type in DELHI
    assert r.status == Status.ambiguous
    assert "tata_type" in r.decisive_unknowns
    assert len({c.tp.rate_pct for c in r.candidates}) > 1


def test_package_type_invariant_resolves_with_tp_not_payable():
    r = tata(policy_type="comprehensive", fuel="diesel", ncb_percent=D(20), addons=["Zero Dep"])
    assert r.status == Status.resolved
    assert r.od.applicability == A.applicable and r.od.premium_basis.startswith("OD premium")
    assert r.tp.applicability == A.not_payable


def test_package_with_unknown_ncb_enumerates_both():
    r = tata(policy_type="comprehensive", fuel="diesel", ncb_percent=None, addons=["Zero Dep"])
    assert any(s.stage == "enumeration" and len(s.data["dimensions"]["has_ncb"]) == 2 for s in r.trace)


def test_zero_rate_cluster_reports_zero_with_warning():
    r = tata(rto_location="HARYANA")
    assert r.status == Status.resolved and r.tp.rate_pct == D("0") and r.warnings


def test_policy_before_effective_date_is_not_resolved():
    r = tata(policy_start=date(2025, 10, 1))
    assert r.status == Status.ambiguous and r.grid_applicability.status == "not_covered"
    assert r.tp.rate_pct is None and "withheld" in r.tp.note       # the confirmed rate is withheld ...
    [cand] = r.candidates                                          # ... and survives only as a conditional candidate
    assert cand.tp.rate_pct == D("38") and any("applicability" in c for c in cand.conditions)


def test_every_tata_rate_carries_the_base_commission_warning_and_the_rate_is_unchanged():
    """The workbook says its rates are the base commission and that GWP-based conditions may apply on top. The result
    must say so; no additional commission is calculated."""
    from rater.insurers.tata_aig import GWP_WARNING
    r = rate_policy(load_facts("pvt-car-satp-tata-aig"))
    assert r.status.value == "resolved" and str(r.tp.rate_pct) == "38.0000"
    assert GWP_WARNING in r.warnings and "base commission" in GWP_WARNING and "GWP-based" in GWP_WARNING
    assert "not included in this rate" in GWP_WARNING


def test_no_other_insurer_gets_the_tata_warning():
    r = rate_policy(load_facts("pvt-car-satp-go-digit"))
    assert not any("GWP" in w for w in r.warnings)
