from decimal import Decimal as D

from conftest import make_facts
from rater import rate_policy
from rater.schemas import Applicability as A, Status

BASE = "pvt-car-comprehensive-hdfc-ergo"


def hdfc(**kw):
    return rate_policy(make_facts(BASE, **kw))


def rate_candidates(r, basis="policy_net_premium"):
    """Rate candidates under one slab-basis reading (all readings are kept by the engine)."""
    return {(c.od.rate_pct, c.tp.applicability) for c in r.candidates if c.outcome == "rate"
            and any(a.get("interp_slab_basis", basis) == basis for a in c.assumptions)}


def test_satp_is_unsupported():
    r = hdfc(policy_type="satp")
    assert r.status == Status.unsupported and "no stand-alone TP" in r.candidates[0].reason


def test_never_resolved_because_slab_basis_may_be_aggregate():
    r = hdfc(fuel="petrol", ncb_percent=D(25))
    assert r.status == Status.ambiguous and "interp_slab_basis" in r.decisive_unknowns


def test_delhi_uses_zone_1():
    r = hdfc(registration_number="DL01AB1234", rto_location="DELHI", fuel="petrol")
    assert (D("19.5"), A.not_published) in rate_candidates(r)      # Zone 1 Package Petrol >10-50k


def test_karnataka_without_city_lists_both_zones():
    r = hdfc(registration_number="KA05AB1234", rto_location="MYSORE", fuel="petrol")
    assert "hdfc_zone" in r.decisive_unknowns
    assert {D("19.5"), D("17.5")} <= {x for x, _ in rate_candidates(r)}
    assert any("city" in q for q in r.clarifications)


def test_karnataka_bangalore_is_zone_1():
    r = hdfc(registration_number="KA05AB1234", rto_location="BANGALORE NORTH", fuel="petrol")
    assert "hdfc_zone" not in r.decisive_unknowns
    assert {x for x, _ in rate_candidates(r)} == {D("19.5")}


def test_slab_boundary_gap_is_undeterminable_for_that_basis():
    r = hdfc(fuel="petrol", net_premium=D(10000), gross_premium=D(11800))
    reasons = [c.reason or "" for c in r.candidates]
    assert any("2 slabs" in x or "0 slabs" in x for x in reasons)


def test_non_petrol_without_ncb_uses_n_ncb_column():
    r = hdfc(fuel="diesel", ncb_percent=D(0))
    assert {x for x, _ in rate_candidates(r)} == {D("10")}             # Zone 2 Package Non-Petrol N-NCB >10-50k


def test_new_business_diesel_uses_ncb_column():
    r = hdfc(fuel="diesel", ncb_percent=D(0), brand_new=True)
    assert {x for x, _ in rate_candidates(r)} == {D("17.5")}
    assert any("New Business" in (c.quote or "") for c0 in r.candidates for s in c0.trace for c in s.citations)


def test_ev_maps_to_petrol_grid_with_footnote():
    r = hdfc(fuel="electric", ncb_percent=D(0))
    assert {x for x, _ in rate_candidates(r)} == {D("17.5")}
    assert any("EV and Hybrid" in (c.quote or "") for c0 in r.candidates for s in c0.trace for c in s.citations)


def test_od_premium_slab_reading_is_kept():
    r = hdfc()                                   # OD 8,053 -> '<10k'; package 11,869 -> '>10-50k'
    assert (D("15"), A.not_published) in rate_candidates(r, "policy_od_premium")
    assert (D("17.5"), A.not_published) in rate_candidates(r, "policy_net_premium")


def test_state_printed_in_rto_location_beats_registration_code():
    r = hdfc(registration_number="HR26AB1234", rto_location="DELHI", fuel="petrol")
    assert {x for x, _ in rate_candidates(r)} == {D("19.5")}              # Delhi row (Zone 1), not Haryana
    assert not any("external reference" in w for w in r.warnings)


def test_statutory_state_code_is_flagged_as_external():
    r = hdfc()                                   # sample prints RTO 'GURGAON' only
    assert any("external reference" in w for w in r.warnings)


def test_ncr_row_only_when_policy_says_ncr():
    r = hdfc(registration_number="UP16AB1234", rto_location="NOIDA (NCR)", fuel="petrol")
    cites = {c.row for c0 in r.candidates for s in c0.trace for c in s.citations if c.row}
    assert any("'NCR'" in x for x in cites)
    r = hdfc(registration_number="UP16AB1234", rto_location="NOIDA", fuel="petrol")
    cites = {c.row for c0 in r.candidates for s in c0.trace for c in s.citations if c.row}
    assert not any("'NCR'" in x for x in cites)
