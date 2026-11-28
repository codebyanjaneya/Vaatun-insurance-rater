"""Go Digit adapter edge cases. RTO codes are looked up from the parsed `4W  RTO` sheet, never hardcoded."""
from datetime import date
from decimal import Decimal as D

import pytest

from conftest import make_facts
from rater import rate_policy
from rater.registry import load_grid
from rater.schemas import Applicability as A, Status

BASE = "pvt-car-satp-go-digit"


def rto(column: str, cluster: str) -> str:
    g = load_grid("go_digit")
    return next(e.key for e in g.mappings["4W  RTO"].entries if (e.value[column] or "").casefold() == cluster.casefold())


def satp(**kw):
    kw.setdefault("policy_start", date(2026, 3, 25))
    return rate_policy(make_facts(BASE, **kw))


def test_cc_on_segment_boundary_is_ambiguous():
    r = satp(registration_number=rto("4WTP", "UP_Bad"), cc=1000)      # UP_Bad has Petrol<1000 and Petrol>1000
    assert r.status == Status.ambiguous
    assert "boundary" in r.candidates[0].reason


@pytest.mark.parametrize("mfg_year,mfg_month,expected", [(2021, 1, D("20")), (2014, 1, D("46"))])
def test_age_bands(mfg_year, mfg_month, expected):
    r = satp(registration_number=rto("4WTP", "Andaman"), fuel="diesel", cc=1200, mfg_year=mfg_year,
             mfg_month=mfg_month)
    assert r.status == Status.resolved and r.tp.rate_pct == expected


def test_age_exactly_ten_is_ambiguous():
    r = satp(registration_number=rto("4WTP", "Andaman"), fuel="diesel", cc=1200, mfg_year=2016, mfg_month=1)
    assert r.status == Status.ambiguous
    assert "exactly 10" in r.candidates[0].reason


def test_age_needed_but_unknown_is_ambiguous():
    r = satp(registration_number=rto("4WTP", "Andaman"), fuel="diesel", cc=1200, mfg_year=None)
    assert r.status == Status.ambiguous and "age" in r.candidates[0].reason


def test_duplicate_rows_with_equal_rates_resolve_citing_both():
    r = satp(registration_number=rto("4WTP", "TN_Good"), fuel="cng", cc=1200)
    assert r.status == Status.resolved and r.tp.rate_pct == D("5")
    assert {c.cells for c in r.tp.citations} == {"E264", "E265"}


def test_certain_decline_note_is_unsupported():
    # 4W SATP!F120 (HR_Bad, Petrol>1000): "1000-1500CC and <10 age is declined"
    r = satp(registration_number=rto("4WTP", "HR_Bad"), cc=1200, mfg_year=2022, mfg_month=1)
    assert r.status == Status.unsupported
    assert "declined" in r.candidates[0].reason
    assert any(c.cells == "F120" for c in r.candidates[0].od.citations)


def test_decline_note_not_triggered_when_condition_false():
    r = satp(registration_number=rto("4WTP", "HR_Bad"), cc=1200, mfg_year=2012, mfg_month=1)
    assert r.status == Status.resolved and r.tp.rate_pct == D("5")
    assert any(s.stage == "exclusion" for s in r.trace)


def test_few_rtos_declined_note_is_ambiguous():
    # 4W SATP!F70 (Delhi/NCR, Petrol<1000): "Few RTOs for <10 age are declined"
    r = satp(registration_number=rto("4WTP", "DELHI"), cc=900, mfg_year=2022, mfg_month=1)
    assert r.status == Status.ambiguous and "may decline" in r.candidates[0].reason


def test_zero_published_rate_is_reported_with_warning():
    r = satp(registration_number=rto("4WTP", "UP_Bad"), fuel="cng", cc=1200)
    assert r.status == Status.resolved and r.tp.rate_pct == D("0")
    assert r.warnings and r.confidence.level == "medium"


def test_unsupported_fuel_and_product():
    assert satp(fuel="lpg").status == Status.unsupported
    r = rate_policy(make_facts(BASE, policy_type="comprehensive"))
    assert r.status == Status.unsupported and "no private-car comprehensive grid" in r.candidates[0].reason


def test_brand_new_package_rate_found_but_component_not_stated():
    r = rate_policy(make_facts(BASE, policy_type="comprehensive", brand_new=True, od_term_years=1))
    assert r.status == Status.ambiguous
    c = r.candidates[0]
    assert c.od.rate_pct == D("25") and c.od.applicability == A.undetermined   # UP cluster x Hyundai (E30)
    assert any(x.cells == "E30" for s in c.trace for x in s.citations)


def test_make_listed_in_two_groups_is_ambiguous():
    r = rate_policy(make_facts(BASE, policy_type="comprehensive", brand_new=True, od_term_years=1, make="RENAULT"))
    assert r.status == Status.ambiguous and "2 make-group columns" in r.candidates[0].reason


def test_missing_rto_is_ambiguous():
    r = satp(registration_number=None, rto_code=None)
    assert r.status == Status.ambiguous
    assert "RTO code missing" in r.candidates[0].reason
