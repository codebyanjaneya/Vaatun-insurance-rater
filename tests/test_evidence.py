"""Regression tests for smoke-test errors (label-value association, invalid manufacture years,
TP premium definition, explicit vs missing add-ons). Geometry mirrors the real Go Digit page-1 layout."""
from datetime import date
from types import SimpleNamespace as NS

from conftest import make_facts
from extraction.evidence import check
from extraction.localocr import OcrLine as L
from extraction.prompt import SYSTEM
from extraction.response import ExtractionResponse, to_policy_facts
from rater import rate_policy
from rater.schemas import Status

# Go Digit page 1, vehicle-details rows (coordinates from local OCR)
DIGIT = [L("Fuel Type", 100, 1287, 172, 1304), L("Petrol", 237, 1287, 279, 1304),
         L("Year of Mfg.", 521, 1287, 612, 1304), L("0001-01-01", 648, 1287, 736, 1304),
         L("Year of Regn.", 869, 1287, 966, 1304), L("2019", 996, 1287, 1033, 1304),
         L("Cubic Capacity", 869, 1252, 981, 1269), L("1086 CC", 996, 1252, 1057, 1269)]


def test_registration_year_is_not_accepted_as_manufacture_year():
    status, _ = check("Year of Mfg.", "2019", 2019, DIGIT, "mfg_year")
    assert status == "not_associated"
    assert check("Year of Regn.", "Year of Regn. 2019", 2019, DIGIT)[0] == "associated"


def test_value_to_the_right_below_inline_and_multiline():
    assert check("Cubic Capacity", "Cubic Capacity 1086 CC", 1086, DIGIT)[0] == "associated"
    below = [L("Policy Issue Date", 480, 1030, 610, 1047), L("24-Mar-2026", 482, 1052, 577, 1069)]
    assert check("Policy Issue Date", "Policy Issue Date 24-Mar-2026", "2026-03-24", below)[0] == "associated"
    inline = [L("Less: No Claim Bonus (35%)", 50, 700, 300, 716), L("852", 560, 700, 590, 716)]
    assert check("No Claim Bonus", "Less: No Claim Bonus (35%)", 35, inline)[0] == "associated"
    wrapped = [L("RTO Location", 40, 580, 160, 596), L("UTTAR PRADESH -", 310, 580, 470, 596),
               L("Noida", 310, 600, 360, 616)]
    assert check("RTO Location", "RTO Location UTTAR PRADESH - Noida", "UTTAR PRADESH - Noida",
                 wrapped)[0] == "associated"


def test_missing_label_or_value_is_kept_but_flagged():
    assert check("Seating Capacity", "Seating Capacity 5", 5, DIGIT)[0] == "label_not_found"
    assert check("Cubic Capacity", "Cubic Capacity 1500", 1500, DIGIT)[0] == "value_not_found"


def _doc(lines):
    page = NS(number=1, kind="image", text="", text_chars=0, ocr_text=" ".join(l.text for l in lines), lines=lines)
    return NS(name="x.pdf", pages=[page])


def _resp(**fields):
    return ExtractionResponse.model_validate({"document_type": "motor_policy", "fields": fields})


def test_misattributed_and_invalid_manufacture_values_are_dropped_not_replaced():
    resp = _resp(mfg_year={"values": [{"value": 2019, "page": 1, "quote": "2019", "label": "Year of Mfg."}]},
                 fuel={"values": [{"value": "petrol", "page": 1, "quote": "Fuel Type Petrol", "label": "Fuel Type"}]})
    facts, issues = to_policy_facts(resp, _doc(DIGIT))
    assert facts.mfg_year.values == [] and "label ('Year of Regn.')" in facts.mfg_year.note
    assert facts.fuel.values[0].value.value == "petrol" and facts.fuel.confidence == "high"
    assert any(i.field == "mfg_year" and "rejected" in i.detail for i in issues)


def test_manufacture_year_after_policy_start_is_rejected():
    lines = [L("Mfg. Year", 10, 10, 80, 25), L("2027", 90, 10, 130, 25),
             L("Valid From", 10, 40, 80, 55), L("01/04/2026", 90, 40, 170, 55)]
    resp = _resp(mfg_year={"values": [{"value": 2027, "page": 1, "quote": "Mfg. Year 2027", "label": "Mfg. Year"}]},
                 policy_start={"values": [{"value": "2026-04-01", "page": 1, "quote": "Valid From 01/04/2026",
                                           "label": "Valid From"}]})
    facts, issues = to_policy_facts(resp, _doc(lines))
    assert facts.mfg_year.values == [] and any("after the policy start" in i.detail for i in issues)


def test_prompt_defines_tp_premium_manufacture_and_addons():
    assert "SECTION TOTAL" in SYSTEM and 'NOT the "Basic Third Party Liability" line' in SYSTEM
    assert "Never use a registration year" in SYSTEM and "do not substitute another year" in SYSTEM
    assert "Return [] only when the page shows add-ons are absent" in SYSTEM


def test_explicitly_absent_addons_differ_from_missing_addons():
    lines = [L("Addon Premium", 10, 10, 120, 25), L("0.00", 400, 10, 440, 25)]
    resp = _resp(addons={"values": [{"value": [], "page": 1, "quote": "Addon Premium 0.00"}]})
    facts, _ = to_policy_facts(resp, _doc(lines))
    assert [e.value for e in facts.addons.values] == [[]]                      # explicitly none
    facts2, _ = to_policy_facts(_resp(), _doc(lines))
    assert facts2.addons.values == []                                           # unknown
    # Reliance T&C H6 (Tyre/RTI bonus): explicit none resolves, unknown stays ambiguous
    jan = date(2026, 1, 15)
    base = dict(policy_start=jan, issue_date=jan, fuel="petrol", cc=1200)
    r_none = rate_policy(make_facts("pvt-car-comprehensive-reliance", addons=[], **base))
    r_unknown = rate_policy(make_facts("pvt-car-comprehensive-reliance", addons=None, **base))
    assert r_none.status == Status.resolved
    assert r_unknown.status == Status.ambiguous
    assert any("add-on list missing" in (c.reason or "") for c in r_unknown.candidates)


def test_glyph_boxes_and_two_box_labels_do_not_cause_false_rejections():
    p2 = [L("Final Premium", 97, 580, 205, 598), L("( )", 218, 582, 232, 598), L("4089.88", 1050, 580, 1112, 598)]
    assert check("Final Premium", "Final Premium 4089.88", "4089.88", p2, "gross_premium")[0] == "associated"
    p1 = [L("Period of Policy", 97, 1068, 213, 1086), L("From", 288, 1058, 326, 1074),
          L("25-Mar-2026", 417, 1056, 500, 1072)]
    assert check("Period of Policy From", "Period of Policy From 25-Mar-2026", "2026-03-25", p1,
                 "policy_start")[0] == "associated"


def test_value_printed_apart_from_its_label_is_rejected_not_kept():
    """label and value both printed but not together = unsupported."""
    lines = [L("Net Premium", 90, 480, 190, 498), L("Some note", 300, 520, 400, 538), L("3466.00", 1050, 560, 1110, 578)]
    assert check("Net Premium", "Net Premium 3466.00", "3466.00", lines)[0] == "not_associated"


def test_field_ownership_accepts_row_labels_and_rejects_known_conflicts():
    hdfc = [L("Previous Policy No.", 50, 995, 180, 1012), L("6202728231 78 62", 210, 995, 330, 1012),
            L("Valid", 440, 995, 480, 1012),
            L("29/03/2025 to 28/03/2026 of TATA AIG GENERAL INSURANCE CO.LTD.", 500, 995, 960, 1012)]
    assert check("Previous Policy No", "of TATA AIG GENERAL INSURANCE CO.LTD.", "TATA AIG GENERAL INSURANCE CO.LTD.",
                 hdfc, "previous_insurer")[0] == "associated"
    assert check("Year of Mfg.", "2019", 2019, DIGIT, "mfg_year")[0] == "not_associated"
    od = [L("Net Liability Premium (b)", 620, 450, 800, 466), L("3816", 1190, 450, 1225, 466)]
    assert check("Net Own Damage Premium", "3816", 3816, od, "od_premium")[0] == "not_associated"


def test_hdfc_ignores_state_codes_given_as_state_names():
    from conftest import make_facts
    r = rate_policy(make_facts("pvt-car-comprehensive-hdfc-ergo", rto_state="HR"))
    assert r.status == Status.ambiguous                      # Haryana via the registration code, not 'unsupported'
    r = rate_policy(make_facts("pvt-car-comprehensive-hdfc-ergo", rto_state="Puducherry"))
    assert r.status == Status.unsupported                    # a real state the zone map does not list



def test_cpa_label_must_be_owner_driver_compulsory_pa():
    from extraction.response import describes_cpa
    for ok in ("PA cover for Owner-Driver", "Compulsory PA Cover (Owner Driver)", "CPA", "Owner Driver PA Cover",
               "Compulsory Personal Accident"):
        assert describes_cpa(ok), ok
    for bad in ("PA cover for 5 passengers", "PA cover for Paid Driver", "Compulsory Deductible",
                "L.L. for Employees of Insured", "Legal Liability to Paid Driver", "Unnamed PA cover", "Type of Cover"):
        assert not describes_cpa(bad), bad
