"""Rating-engine fixture tests for the four supplied policies.

Inputs are manually verified policy facts (tests/fixtures/policies), NOT extractor output. Expected values were
re-checked against the original grid cells when the adapters were written."""
from decimal import Decimal

import pytest

from conftest import SAMPLES, load_facts
from rater import rate_policy
from rater.schemas import Applicability as A, Status

D = Decimal


def cells(result_or_list):
    items = result_or_list if isinstance(result_or_list, list) else [result_or_list]
    out = set()
    for x in items:
        for st in x.trace:
            out |= {f"{c.sheet}!{c.cells}" for c in st.citations if c.cells}
    return out


def test_go_digit_satp_resolved():
    r = rate_policy(load_facts("pvt-car-satp-go-digit"))
    assert r.status == Status.resolved
    assert r.od.applicability == A.not_applicable and r.od.rate_pct is None
    assert r.tp.applicability == A.applicable and r.tp.rate_pct == D("29.5")
    got = cells(r)
    assert "4W  RTO!B1609:F1609" in got           # UP78 -> UP_Bad
    assert "4W SATP!E293" in got                  # UP_Bad / Petrol>1000 / All
    assert r.grid_applicability.status == "label_consistent"   # only the file name says "Mar'26"
    assert r.confidence.level == "medium"
    assert any(i.field == "mfg_year" and i.kind == "invalid" for i in r.fact_issues)
    assert "age" not in r.decisive_unknowns       # Age band is "All" for this row


def test_tata_satp_resolved_by_exhaustive_type_invariance():
    r = rate_policy(load_facts("pvt-car-satp-tata-aig"))
    assert r.status == Status.resolved
    assert r.od.applicability == A.not_applicable and r.od.rate_pct is None
    assert r.tp.applicability == A.applicable and r.tp.rate_pct == D("38")
    assert r.tp.premium_basis.startswith("Net Premium")
    inv = next(s for s in r.trace if s.stage == "invariance")
    cited = {c.cells for c in inv.citations if c.sheet == "Pvtcar"}
    # every Type row for Renewal x CNG x SATP in the DELHI column (V) is cited
    assert {"V511", "V515", "V519", "V523", "V527", "V531", "V535"} <= cited
    assert "tata_type" in next(s for s in r.trace if s.stage == "enumeration").data["dimensions"]
    # medium, not high: the workbook says additional GWP-based conditions may apply on top of this base commission,
    # and any warning caps confidence at medium (the rate itself is unchanged)
    assert r.confidence.level == "medium" and any("base commission" in e for e in r.confidence.explanation)


def test_hdfc_comprehensive_is_ambiguous_with_candidates():
    r = rate_policy(load_facts("pvt-car-comprehensive-hdfc-ergo"))
    assert r.status == Status.ambiguous
    assert r.od.applicability == A.undetermined and r.tp.applicability == A.undetermined
    assert set(r.decisive_unknowns) == {"interp_rate_base", "interp_slab_basis"}
    by = {(c.outcome, c.od.rate_pct, c.tp.applicability, c.tp.rate_pct) for c in r.candidates}
    assert ("rate", D("17.5"), A.not_published, None) in by          # OD-only reading: no TP rate invented
    assert ("rate", D("17.5"), A.applicable, D("17.5")) in by        # whole-package reading
    assert any(c.outcome == "undeterminable" and "aggregate" in c.reason for c in r.candidates)
    assert ("rate", D("15"), A.not_published, None) in by            # OD-premium slab reading: '<10k'
    rate_c = next(c for c in r.candidates if c.outcome == "rate" and c.od.rate_pct == D("17.5"))
    rows = {c.row for st in rate_c.trace for c in st.citations if c.row}
    assert "Zone 2 rate table · row '>10-50k' · column 'Package / Petrol / NCB & N-NCB'" in rows
    assert any("Haryana" in (c.row or "") and c.page == 2 for st in rate_c.trace for c in st.citations)
    assert "fuel" not in r.decisive_unknowns       # Zone 2 Package Petrol == Non-Petrol NCB on every row
    assert any(i.field == "ncb_percent" and i.kind == "conflict" for i in r.fact_issues)


def test_reliance_comprehensive_is_ambiguous_on_fuel_and_deduction_reading():
    r = rate_policy(load_facts("pvt-car-comprehensive-reliance"))
    assert r.status == Status.ambiguous
    assert {"fuel", "interp_H3"} <= set(r.decisive_unknowns)
    rates = {(c.assumptions[0]["fuel"], c.assumptions[0]["interp_H3"]): c.od.rate_pct
             for c in r.candidates if c.outcome == "rate"}
    assert rates[("petrol", "percentage_points")] == D("17.5")
    assert rates[("petrol", "relative")] == D("21.375")
    assert rates[("diesel", "percentage_points")] == D("5")
    assert rates[("diesel", "relative")] == D("9.5")
    assert all(c.tp.applicability == A.not_payable for c in r.candidates if c.outcome == "rate")
    got = cells(r.candidates)
    assert "RTO List!A1253:E1253" in got            # UP16 -> Region_City 'Delhi'
    assert "PRIVATE CAR COMP, SAOD & STP!C11" in got
    assert r.grid_applicability.status == "label_conflict"   # Dec-2025 policy vs PC!A1 "Jan-26"
    assert any("fuel" in q for q in r.clarifications)


@pytest.mark.parametrize("name", SAMPLES)
def test_deterministic(name):
    a = rate_policy(load_facts(name)).model_dump_json()
    b = rate_policy(load_facts(name)).model_dump_json()
    assert a == b


@pytest.mark.parametrize("name", SAMPLES)
def test_trace_is_ordered_and_cited(name):
    r = rate_policy(load_facts(name))
    assert [s.order for s in r.trace] == list(range(1, len(r.trace) + 1))
    assert r.trace[0].stage == "facts" and r.trace[-1].stage == "result"
    assert any(c.kind == "policy" and c.page for c in r.trace[0].citations)
    assert r.confidence.explanation
