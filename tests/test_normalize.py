from datetime import date
from decimal import Decimal as D

import pytest

from rater import normalize as N


@pytest.mark.parametrize("value,unit,expected", [
    (0.295, "fraction", "29.5"),
    (0.29999999999999993, "fraction", "30"),       # float artefact in Go Digit 4W SATP!E84
    (0.24000000000000002, "fraction", "24"),
    (22.5, "percent", "22.5"),
    (0, "percent", "0"),
    ("17.50%", "percent_text", "17.5"),
])
def test_percent_normalisation(value, unit, expected):
    assert N.to_percent(value, unit) == D(expected)


@pytest.mark.parametrize("bad,unit", [(1.5, "fraction"), ("17.5", "percent_text"), (-1, "percent")])
def test_percent_rejects_bad_values(bad, unit):
    with pytest.raises(ValueError):
        N.to_percent(bad, unit)


@pytest.mark.parametrize("reg,code", [
    ("UP16CS5830", "UP16"), ("DL 9C AB 2893", "DL09"), ("HR-26-FB-8239", "HR26"), ("UP78FZ1372", "UP78"),
    ("MH 01 AB 1234", "MH01"), ("22BH1234AA", None), ("", None),
])
def test_rto_code(reg, code):
    assert N.rto_code_from_registration(reg) == code


def test_insurer_alias_and_business_type():
    assert N.insurer_id("TATA AIG GENERAL INSURANCE CO.LTD.") == "tata_aig"
    assert N.insurer_id("Go Digit General Insurance Ltd.") == "go_digit"
    assert N.business_type("Reliance General Insurance Company Limited", "Reliance General Insurance Company Ltd.") \
        == "renewal"
    assert N.business_type("HDFC ERGO General Insurance", "TATA AIG GENERAL INSURANCE CO.LTD.") == "rollover"
    assert N.insurer_id("Acme Insurance").startswith("other:")


def test_possible_ages():
    start = date(2026, 3, 25)
    assert N.possible_ages(start, 2016, None) == [9, 10]
    assert N.possible_ages(start, 2016, 1) == [10]
    assert N.possible_ages(start, 2016, 6) == [9]
    assert N.possible_ages(start, 2016, 3) == [9, 10]


@pytest.mark.parametrize("label,x,inside", [
    ("<10k", D(9999), True), ("<10k", D(10000), False),
    (">10-50k", D(10000), False), (">10-50k", D(10001), True), (">10-50k", D(50000), True),
    (">50k-1L", D(50000), False), (">1L-2L", D(200000), True), (">2L", D(200000), False), (">2L", D(200001), True),
])
def test_amount_bands(label, x, inside):
    assert N.in_band(x, N.parse_amount_band(label)) is inside
