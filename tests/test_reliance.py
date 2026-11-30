from datetime import date
from decimal import Decimal as D

from conftest import make_facts
from rater import rate_policy
from rater.registry import load_grid
from rater.schemas import Applicability as A, Status

BASE = "pvt-car-comprehensive-reliance"
JAN = date(2026, 1, 15)      # inside the sheet's own period label PC!A1 'Jan-26'


def rto(city: str) -> str:
    return next(e.key for e in load_grid("reliance").mappings["RTO List"].entries if str(e.value["Region_City"]) == city)


def rel(**kw):
    kw = {"policy_start": JAN, "issue_date": JAN, "fuel": "petrol", "cc": 1200, **kw}
    return rate_policy(make_facts(BASE, **kw))


def test_resolves_when_all_facts_known_and_period_covered():
    r = rel()
    assert r.status == Status.resolved
    assert r.od.applicability == A.applicable and r.od.rate_pct == D("22.5")
    assert r.od.premium_basis.startswith("OD premium")
    assert r.tp.applicability == A.not_payable and r.tp.rate_pct == D("0")
    assert r.confidence.level == "medium"          # a label is consistent but does not establish applicability
    assert r.grid_applicability.status == "label_consistent"
    assert "file-name period label only does not cover" in r.grid_applicability.detail   # 'FEB 26' disagrees


def test_february_policy_conflicts_with_sheet_label_despite_file_name():
    r = rel(policy_start=date(2026, 2, 10), issue_date=date(2026, 2, 10))
    assert r.status == Status.ambiguous and r.grid_applicability.status == "label_conflict"


def test_policy_outside_grid_period_is_not_resolved():
    r = rel(policy_start=date(2025, 12, 23), issue_date=date(2025, 12, 12))
    assert r.status == Status.ambiguous
    assert r.grid_applicability.status == "label_conflict"
    assert "withheld" in r.od.note and "applicability" in r.od.note


def test_under_1000cc_both_readings_kept():
    r = rel(cc=999)
    assert r.status == Status.ambiguous and r.decisive_unknowns == ["interp_H3"]
    assert {c.od.rate_pct for c in r.candidates} == {D("17.5"), D("21.375")}


def test_exactly_1000cc_has_no_deduction():
    assert rel(cc=1000).od.rate_pct == D("22.5")


def test_diesel_and_ev_column():
    assert rel(fuel="diesel").od.rate_pct == D("10")
    assert rel(fuel="electric").od.rate_pct == D("10")


def test_cng_is_not_named_in_headers():
    r = rel(fuel="cng")
    assert r.status == Status.ambiguous and "not named" in r.candidates[0].reason


def test_unmapped_region_city_is_unsupported():
    r = rel(registration_number=rto("Up1"), rto_location=None)
    assert r.status == Status.unsupported and "Region_City 'Up1'" in r.candidates[0].reason


def test_cpa_absent_deduction_both_readings():
    r = rel(cpa_opted=False)
    assert {c.od.rate_pct for c in r.candidates} == {D("21.5"), D("22.275")}


def test_cpa_unknown_is_decisive():
    r = rel(cpa_opted=None)
    assert r.status == Status.ambiguous and "cpa_opted" in r.decisive_unknowns


def test_tyre_and_rti_bundle_bonus():
    r = rel(addons=["Tyre Protect", "Return to Invoice"])
    assert {c.od.rate_pct for c in r.candidates} == {D("25"), D("23.0625")}
    assert rel(addons=["Tyre Protect"]).status == Status.ambiguous


def test_satp_tp_zero_is_applicable_and_od_not_applicable():
    r = rel(policy_type="satp")
    assert r.status == Status.resolved
    assert r.tp.applicability == A.applicable and r.tp.rate_pct == D("0")
    assert r.od.applicability == A.not_applicable and r.od.rate_pct is None


def test_new_business_is_unsupported():
    r = rel(brand_new=True)
    assert r.status == Status.unsupported and "Old Business" in r.candidates[0].reason
