"""Regression tests for the brief review: unknown vs user-provided facts, derived renewal, traced lookups verified
against the original workbook, grid applicability, grid-wording ambiguity, compatible add-on evidence."""
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import openpyxl
import pytest

from conftest import load_facts, make_facts
from rater import rate_policy
from rater.registry import BUNDLE_DIR
from rater.schemas import Applicability as A, Citation, Evidence, Fact, PolicyFacts, Status

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import clarify  # noqa: E402

REL = "pvt-car-comprehensive-reliance"
GRID = BUNDLE_DIR / "raters" / "reliance-indusind" / "feb-2026" / "Reliance Broking Premier  FEB 26 Grid.xlsx"
JAN = date(2026, 1, 15)
PC = "PRIVATE CAR COMP, SAOD & STP"


def rel(**kw):
    return rate_policy(make_facts(REL, **{"policy_start": JAN, "issue_date": JAN, **kw}))


def answer(facts: PolicyFacts, rating, dim_answers):
    new, _, _ = clarify.apply({"facts": facts.model_dump(mode="json"), "rating": rating.model_dump(mode="json")},
                              dim_answers, "the reviewer")
    return PolicyFacts.model_validate(new["facts"]), new["rating"]


# ---- 2/4: lookups verified against the ORIGINAL workbook, independent of the engine ---------------------------

@pytest.fixture(scope="module")
def wb():
    return openpyxl.load_workbook(GRID, data_only=True)


def test_reliance_rto_zone_and_row_mapping_match_the_workbook(wb):
    rto = {str(r[1].value): (r[2].value, r[4].value) for r in wb["RTO List"].iter_rows(min_row=2, max_col=5)}
    assert rto["UP16"] == ("Delhi", "NORTH")                       # the source itself maps UP16 to Delhi / NORTH
    pc = wb[PC]
    row = next(r for r in range(3, 18) if pc.cell(r, 2).value == "Delhi")
    assert (row, pc.cell(row, 1).value or "NORTH", pc.cell(row, 3).value, pc.cell(row, 4).value) == (11, "NORTH", 22.5, 10)
    r = rel(fuel="petrol", cc=1200)
    assert r.status == Status.resolved and r.od.rate_pct == D("22.5")
    mapping = [s.description for s in r.trace if s.stage == "mapping"]
    assert "UP16" in mapping[0] and "Delhi" in mapping[0] and "NORTH" in mapping[0]
    assert "PC row 'Delhi'" in mapping[1]
    cells = [c.cells for c in r.od.citations if c.sheet == PC]
    assert "C11" in cells                                          # the selected rate cell, cited


def test_reliance_h3_wording_and_both_readings_match_the_workbook(wb):
    pc = wb[PC]
    assert pc["H3"].value == "Payout for < 1000 CC, PO will be 5% lesser than the above Grid"
    base = D(str(pc["C11"].value))
    expected = {(base - 5).quantize(D("0.0001")), (base * D("0.95")).quantize(D("0.0001"))}   # 17.5 and 21.375
    r = rel(fuel="petrol", cc=999)
    assert r.status == Status.ambiguous and r.decisive_unknowns == ["interp_H3"]
    assert {c.od.rate_pct for c in r.candidates} == expected
    for c in r.candidates:                                         # the calculation is shown, with the footnote cell
        assert any("H3 applies: 22.5%" in s.description for s in c.trace)
    assert r.od.rate_pct is None and r.od.applicability == A.undetermined      # no single rate is given
    assert any("H3" in u for u in r.unresolved_interpretations)


def test_od_tp_applicability_is_separate_from_whether_the_rule_pays_commission():
    r = rel(fuel="petrol", cc=1200)
    assert r.od.applicability == A.applicable                      # OD cover present and the grid pays on it
    assert r.tp.applicability == A.not_payable and "OD premium" in (r.tp.note or "")   # TP cover present, no payout
    assert A.not_payable != A.not_applicable


def test_checked_but_unapplied_footnotes_are_traced():
    r = rel(fuel="petrol", cc=1200)
    text = " | ".join(s.description for s in r.trace)
    assert "H3 checked, not applied: engine capacity 1200 cc is not below 1000 cc" in text
    assert "A47 checked, not applied" in text and "A44:A48" in text


def test_ambiguous_result_still_shows_the_steps_every_candidate_shares():
    r = rel(fuel="petrol", cc=999)
    stages = [s.stage for s in r.trace]
    assert stages.index("mapping") < stages.index("lookup") < stages.index("ambiguity")
    assert "normalization" in stages
    norm = next(s for s in r.trace if s.stage == "normalization")
    assert norm.data["inputs"]["rto_code"]["value"] == "UP16" and norm.data["inputs"]["cc"]["origin"] == "stated in the policy"


# ---- 1: unknown stays unknown; a user answer stays visibly the user's, and rates carry the condition ------------

def test_fuel_not_in_the_policy_stays_unknown_and_is_asked_not_assumed():
    r = rel(fuel=None, cc=1200)
    assert r.status == Status.ambiguous and "fuel" in r.decisive_unknowns
    assert any("fuel" in q.lower() for q in r.clarifications)
    assert r.od.rate_pct is None and r.conditions == []            # nothing was assumed
    assert {a["fuel"] for c in r.candidates for a in c.assumptions} >= {"petrol", "diesel"}


def test_manual_fuel_is_attributed_to_the_user_and_every_rate_depending_on_it_says_so():
    f = make_facts(REL, policy_start=JAN, issue_date=JAN, fuel=None, cc=1200)
    r0 = rate_policy(f)
    f2, r = answer(f, r0, {"fuel": {"fuel": "petrol"}})
    assert f2.fuel.source == "user" and f2.fuel.values[0].citations[0].kind == "reference"
    assert "provided by" in f2.fuel.note
    assert r["status"] == "resolved" and r["od"]["rate_pct"] == "22.5000"
    assert any("fuel type = petrol (provided by you" in c for c in r["conditions"])
    assert r["confidence"]["level"] == "medium"
    assert any("you provided" in e for e in r["confidence"]["explanation"])
    norm = next(s for s in r["trace"] if s["stage"] == "normalization")
    assert norm["data"]["inputs"]["fuel"]["origin"] == "provided by you"


def test_manual_fuel_candidates_carry_the_user_condition_and_the_h3_reading():
    f = make_facts(REL, policy_start=JAN, issue_date=JAN, fuel=None, cc=999)
    _, r = answer(f, rate_policy(f), {"fuel": {"fuel": "petrol"}})
    assert r["status"] == "ambiguous" and len(r["candidates"]) == 2
    for c in r["candidates"]:
        assert any("provided by you" in x for x in c["conditions"])
        assert "interp_H3" in c["assumptions"][0]


# ---- 1: Renewal derived from the two insurers, both pages cited ---------------------------------------------

def _with_insurers(base, cur, prev):
    d = load_facts(base).model_dump(mode="json")
    cite = lambda p, q: [{"source": "x.pdf", "kind": "policy", "page": p, "field": "insurer", "quote": q}]  # noqa: E731
    d["insurer"] = {"values": [{"value": cur, "citations": cite(2, cur)}], "source": "extracted"}
    d["previous_insurer"] = {"values": [{"value": prev, "citations": cite(13, prev)}], "source": "extracted"}
    d["business_type"] = {"values": []}
    return PolicyFacts.model_validate(d)


@pytest.mark.parametrize("base", ["pvt-car-comprehensive-reliance", "pvt-car-satp-go-digit", "pvt-car-satp-tata-aig"])
def test_renewal_is_derived_after_normalization_citing_both_pages(base):
    f = _with_insurers(base, "Go Digit General Insurance Limited", "Go Digit General Insurance Ltd.")
    bt = f.business_type
    assert bt.source == "derived" and bt.values[0].value == "renewal"
    assert {c.page for c in bt.values[0].citations} == {2, 13}
    assert "same insurer after normalization" in bt.note
    other = _with_insurers(base, "Go Digit General Insurance Limited", "Bajaj Allianz General Insurance Co. Ltd.")
    assert other.business_type.values[0].value == "rollover"


def test_derived_business_type_follows_the_insurers_and_is_not_left_stale():
    f = _with_insurers(REL, "Reliance General Insurance Company Limited", "Reliance General Insurance Company Ltd.")
    d = f.model_dump(mode="json")
    d["previous_insurer"]["values"][0]["value"] = "ICICI Lombard General Insurance Company Limited"
    assert PolicyFacts.model_validate(d).business_type.values[0].value == "rollover"
    d["previous_insurer"] = {"values": []}
    assert PolicyFacts.model_validate(d).business_type.values == []


def test_engine_uses_the_derived_business_type_and_labels_it_derived():
    r = rate_policy(load_facts("pvt-car-satp-go-digit"))
    dims = next(s for s in r.trace if s.stage == "enumeration").data["dimensions"]
    assert dims["business_type"] == ["renewal (derived)"]


# ---- 3: grid applicability is evaluated before a rate is confirmed ----------------------------------------------

def test_rate_is_withheld_and_only_a_conditional_candidate_remains_when_the_grid_period_is_inconsistent():
    r = rel(fuel="petrol", cc=1200, policy_start=date(2025, 12, 23), issue_date=date(2025, 12, 12))
    assert r.grid_applicability.status == "label_conflict"
    assert r.status == Status.ambiguous and r.od.rate_pct is None and "withheld" in r.od.note
    [cand] = r.candidates
    assert cand.od.rate_pct == D("22.5")
    assert any("applicability" in c and "label_conflict" in c for c in cand.conditions)
    assert "withheld" in " ".join(s.description for s in r.trace if s.stage == "grid_validity")


def test_sheet_label_and_commercial_sheet_label_are_kept_apart(wb):
    assert wb[PC]["A1"].value == "Pvt Car Old Business Grid- Jan-26"              # the private-car grid's own label
    assert "FEB '26" in str(wb["FEB'26 - Grid"]["A1"].value)                      # a different (CV) sheet's label
    g = rel(fuel="petrol", cc=1200, policy_start=date(2026, 2, 10), issue_date=date(2026, 2, 10))
    assert g.grid_applicability.status == "label_conflict"
    assert "is the CV grid" in g.grid_applicability.detail


# ---- 5: compatible partial evidence is not a conflict ----------------------------------------------------------

def _addon_facts(*lists):
    d = load_facts(REL).model_dump(mode="json")
    d["addons"] = {"values": [{"value": v, "citations": [{"source": "x.pdf", "kind": "policy", "page": p,
                                                         "field": "Add-ons", "quote": ", ".join(v)}]}
                              for p, v in lists]}
    return PolicyFacts.model_validate(d)


def test_one_page_confirming_nil_depreciation_agrees_with_the_schedule_list():
    f = _addon_facts((2, ["Nil Depreciation", "Consumable Expenses", "Engine Protector"]), (11, ["Nil Depreciation Cover"]))
    assert len(f.addons.distinct()) == 1 and len(f.addons.values[0].value) == 3
    assert {c.page for c in f.addons.values[0].citations} == {2, 11}               # both pages remain cited
    assert not [i for i in rate_policy(f).fact_issues if i.field == "addons"]


def test_genuinely_different_addon_lists_remain_a_conflict():
    f = _addon_facts((2, ["Nil Depreciation", "Engine Protector"]), (11, ["Tyre Protect"]))
    assert len(f.addons.distinct()) == 2
    assert [i for i in rate_policy(f).fact_issues if i.field == "addons"]
