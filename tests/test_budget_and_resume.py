"""Regressions: Groq output-token limit (OTPM), replanning, partial results, resumability, compact output,
insurer variants, add-on names and evidence for dates/booleans/strict fields. No network: fake client / mocks."""
import json

import groq
import pytest

from conftest import make_facts
from extraction import analyze_pdf
from extraction.evidence import check
from extraction.localocr import OcrLine as L
from extraction.pipeline import parse_response
from extraction.prompt import build_request
from extraction.provider import ProviderError, ProviderOutputTruncated, ProviderRequestTooLarge, StaticProvider
from extraction.response import addon_name
from mock_responses import mock_output
from rater import rate_policy
from test_extraction import POLICY_TEXT, load_pdf, text_pdf
from test_groq_provider import FakeRaw, _image_pages, err, provider

OTPM_MSG = ("Request too large for model `qwen/qwen3.8-27b` on output tokens per minute (OTPM): Limit 1000, "
            "Requested 1889. The request's expected output tokens exceed the enforced limit; reduce max_tokens")
OK = '{"t": "motor_policy", "f": {}}'


def _req():
    return build_request(load_pdf(text_pdf(POLICY_TEXT), "x.pdf"))


# --------------------------------------------------------------------------- OTPM in the adapter

def test_otpm_error_is_a_size_problem_learned_and_retried_once_smaller():
    p, _ = provider([err(groq.RateLimitError, 429, OTPM_MSG, {"retry-after": "4"}), FakeRaw(OK)],
                    max_output_tokens=2500)
    p.complete(_req(), timeout_s=30)
    assert p.otpm_limit == 1000
    assert [c["max_completion_tokens"] for c in p.client.calls] == [2500, 950]


def test_otpm_error_that_persists_is_not_retried_as_a_rate_limit():
    p, _ = provider([err(groq.RateLimitError, 429, OTPM_MSG), err(groq.RateLimitError, 429, OTPM_MSG)],
                    max_output_tokens=2500)
    with pytest.raises(ProviderRequestTooLarge):
        p.complete(_req(), timeout_s=30)
    assert len(p.client.calls) == 2                      # original + one replanned attempt, never 7 retries


def test_configured_output_limit_caps_requests_and_paces_output():
    p, waits = provider([FakeRaw(OK, usage=(4000, 900)), FakeRaw(OK)], max_output_tokens=2500, otpm_limit=1000)
    p.complete(_req(), timeout_s=30)
    p.complete(_req(), timeout_s=30)
    assert p.client.calls[0]["max_completion_tokens"] == 950
    assert waits and waits[0] >= 59                      # 900 output + 950 reserved > 1000 per minute: wait


def test_truncated_output_is_never_parsed():
    p, _ = provider([FakeRaw('{"t": "motor_pol', finish="length")], otpm_limit=1000)
    with pytest.raises(ProviderOutputTruncated):
        p.complete(_req(), timeout_s=30)


# --------------------------------------------------------------------------- replanning, partial, resume

def test_truncation_replans_pages_then_fields():
    def answer(req):
        if len(req.pages) > 1 or req.fields is None:
            raise ProviderOutputTruncated("cap")
        return mock_output("pvt-car-satp-go-digit")
    p = StaticProvider([answer] * 8, max_images=2)
    r = analyze_pdf(_image_pages(2), "x.pdf", p, privacy="none", sleep=lambda s: None)
    plan = [(q.pages, None if q.fields is None else len(q.fields)) for q in p.requests]
    assert plan[0] == ([1, 2], None) and plan[1] == ([1], None)        # pages split first
    assert plan[2][0] == [1] and plan[2][1] and plan[3][0] == [1]       # then the fields of page 1
    assert r.status == "rated" and r.extraction.status == "ok"


def test_values_outside_the_requested_fields_are_ignored():
    resp = parse_response(json.dumps({"t": "motor_policy", "f": {"cc": [[1086, 1, "Cubic Capacity", "Cubic Capacity 1086"]],
                                                                 "fuel": [["petrol", 1, "Fuel Type", "Fuel Type Petrol"]]}}))
    from extraction.pipeline import merge
    merged, issues = merge([([1], ["cc"], resp)])
    assert set(merged.fields) == {"cc"} and any(i.field == "fuel" for i in issues)


def test_later_failure_keeps_completed_batches_and_resume_reuses_them(tmp_path, monkeypatch):
    monkeypatch.setenv("RATER_EXTRACTION_CACHE_DIR", str(tmp_path))
    out = mock_output("pvt-car-satp-go-digit")
    pdf = _image_pages(2)                                   # same bytes for both runs
    first = StaticProvider([out, ProviderError("auth failed")], max_images=1)
    r1 = analyze_pdf(pdf, "x.pdf", first, privacy="none", sleep=lambda s: None)
    assert r1.status == "rated" and r1.extraction.status == "partial"
    assert r1.extraction.incomplete and "pages [2]" in r1.extraction.incomplete[0]
    assert r1.facts.cc.values                              # page-1 work kept
    assert r1.rating.confidence.level == "low" and any("extraction incomplete" in w for w in r1.rating.warnings)

    second = StaticProvider([out], max_images=1)            # only page 2 should be asked again
    r2 = analyze_pdf(pdf, "x.pdf", second, privacy="none", sleep=lambda s: None)
    assert r2.extraction.status == "ok" and r2.extraction.usage.cached_calls == 1
    assert [q.pages for q in second.requests] == [[2]]


def test_nothing_extracted_is_a_failure_not_a_partial():
    r = analyze_pdf(_image_pages(1), "x.pdf", StaticProvider([ProviderError("auth failed")]), privacy="none",
                    sleep=lambda s: None)
    assert r.status == "extraction_failed"


# --------------------------------------------------------------------------- formats and normalisation

def test_compact_output_is_parsed_and_malformed_shapes_rejected():
    resp = parse_response('{"t": "motor_policy", "f": {"cc": [[1086, 1, "Cubic Capacity", "Cubic Capacity 1086 CC"]]},'
                          ' "n": {"mfg_year": "printed as 0001-01-01"}}')
    assert resp.fields["cc"].values[0].label == "Cubic Capacity" and resp.fields["mfg_year"].note
    with pytest.raises(Exception):
        parse_response('{"t": "motor_policy", "f": {"cc": [[1086]]}}')


def test_insurer_spelling_variants_are_not_conflicts():
    r = rate_policy(make_facts("pvt-car-satp-tata-aig",
                               insurer=("TATA AIG GENERAL INSURANCE COMPANY LIMITED", "TATA AIG GENERAL INSURANCE CO.LTD.")))
    assert not any(i.field == "insurer" for i in r.fact_issues)
    r = rate_policy(make_facts("pvt-car-satp-tata-aig", insurer=("TATA AIG GENERAL INSURANCE", "HDFC ERGO General")))
    assert r.status.value == "ambiguous"                     # genuinely different insurers still conflict


@pytest.mark.parametrize("raw,name", [
    ("Zero Depreciation (IRDAN125A0021V01201415)", "Zero Depreciation"),
    ("Return to Invoice - A. Purchase invoice value", "Return to Invoice"),
    ("Loss of Personal Belonging - (R...", "Loss of Personal Belonging"),
    ("Assistance cover- 24/7 RSA", "Assistance cover- 24/7 RSA"),
])
def test_addon_names_are_normalised(raw, name):
    assert addon_name(raw) == name


def test_dates_booleans_and_strict_fields_in_evidence():
    p1 = [L("Period of Policy", 97, 1068, 213, 1086), L("From", 288, 1058, 326, 1074),
          L("25-Mar-2026", 417, 1056, 500, 1072), L("00:00:01", 593, 1058, 656, 1074)]
    assert check("Period of Policy From", "Period of Policy From 25-Mar-2026 00:00:01", "2026-03-25", p1,
                 "policy_start")[0] == "associated"
    pa = [L("PA cover for Owner-Driver", 668, 330, 860, 346), L("( )", 870, 330, 885, 346), L("--", 1100, 330, 1112, 346)]
    assert check("PA cover for Owner-Driver", "PA cover for Owner-Driver --", False, pa, "cpa_opted")[0] == "associated"
    addr = [L("RTO", 485, 189, 515, 205), L("GURGAON", 640, 189, 715, 205),
            L("URGAON GURUGRAM HARYANA", 230, 222, 475, 240)]
    assert check("RTO", "RTO UGRAM HARYANA", "HARYANA", addr, "rto_state")[0] == "not_associated"


def test_json_mode_generation_failure_is_treated_as_truncation():
    e = err(groq.BadRequestError, 400, "Failed to generate JSON. Please adjust your prompt. See 'failed_generation'")
    e.body = {"error": {"message": "Failed to generate JSON.", "code": "json_validate_failed",
                        "failed_generation": '{"t": "motor_policy", "f": {"cc": [[999, 2, "CC'}}
    p, _ = provider([e], otpm_limit=1000)
    with pytest.raises(ProviderOutputTruncated):
        p.complete(_req(), timeout_s=30)


def test_one_task_that_cannot_be_shrunk_does_not_stop_the_others():
    def answer(req):
        if 2 in req.pages:
            raise ProviderOutputTruncated("cap")           # page 2 never fits, even with 1-2 fields
        return mock_output("pvt-car-satp-go-digit")
    p = StaticProvider([answer] * 40, max_images=1)
    r = analyze_pdf(_image_pages(3), "x.pdf", p, privacy="none", sleep=lambda s: None)
    assert r.status == "rated" and r.extraction.status == "partial"
    assert any(q.pages == [3] for q in p.requests)        # page 3 still processed after page 2 gave up
    assert all("pages [2]" in x for x in r.extraction.incomplete)


def test_batches_are_sized_by_output_budget_too():
    p, _ = provider([], otpm_limit=1000, itpm_limit=7000)
    assert p.max_images_for(3000) == 1          # 950 output tokens ~ one dense page
    p.otpm_limit = None
    assert p.max_images_for(3000) == 2          # input-bound again when output is unconstrained


def test_addons_one_per_value_are_merged_and_flat_compact_values_accepted():
    from types import SimpleNamespace as NS
    from extraction.response import to_policy_facts
    lines = [L("Add on Cover/s Opted", 30, 470, 230, 488), L("Nil Depreciation", 30, 520, 180, 536),
             L("Engine Protector", 30, 560, 170, 576)]
    page = NS(number=2, kind="image", text="", text_chars=0, ocr_text=" ".join(l.text for l in lines), lines=lines)
    resp = parse_response(json.dumps({"t": "motor_policy", "f": {
        "addons": [["Nil Depreciation", 2, "Add on Cover/s Opted", "Nil Depreciation"],
                   ["Engine Protector", 2, "Add on Cover/s Opted", "Engine Protector"]],
        "cc": [999, 2, "CC", "CC 999"]}}))                     # flat single value for cc
    facts, _ = to_policy_facts(resp, NS(name="x.pdf", pages=[page]))
    assert [e.value for e in facts.addons.values] == [["Nil Depreciation", "Engine Protector"]]
    assert len(facts.addons.values[0].citations) == 2


def test_table_values_under_a_header_are_rejected_as_unsupported():
    table = [L("% of NCB on OD Premium", 385, 625, 600, 641), L("Preceding Year", 30, 640, 160, 656),
             L("20%", 385, 640, 420, 656), L("Preceding Five Consecutive Years", 30, 700, 260, 716),
             L("50%", 385, 700, 420, 716)]
    assert check("% of NCB on OD Premium", "50%", 50, table, "ncb_percent")[0] == "not_associated"


def test_net_premium_equal_to_gross_while_od_plus_tp_differ_is_rejected():
    from types import SimpleNamespace as NS
    from extraction.response import to_policy_facts
    page = NS(number=2, kind="image", text="", text_chars=0, ocr_text="", lines=[])
    v = lambda x, q: [[x, 2, None, q]]
    resp = parse_response(json.dumps({"t": "motor_policy", "f": {
        "od_premium": v("4714.00", "TOTAL OWN DAMAGE PREMIUM 4,714.00"),
        "tp_premium": v("2519.00", "TOTAL LIABILITY PREMIUM 2,519.00"),
        "net_premium": v("8535.00", "Total Premium 8,535.00"),
        "gross_premium": v("8535.00", "TOTAL PREMIUM PAYABLE 8,535.00")}}))
    facts, issues = to_policy_facts(resp, NS(name="x.pdf", pages=[page]))
    assert facts.net_premium.values == [] and any("OD + TP" in i.detail for i in issues)


def test_previous_policy_section_values_are_not_this_policys():
    sec = [L("Previous Policy Details", 20, 366, 220, 382), L("Period of Insurance", 183, 383, 300, 399),
           L("From: 23/12/2024 To: 22/12/2025 midnight", 183, 398, 480, 414)]
    assert check("From:", "From: 23/12/2024 To: 22/12/2025 midnight", "2024-12-23", sec,
                 "policy_start")[0] == "not_associated"
    prev_ncb = [L("NO CLAIM BONUS allowed under previous policy (%)", 80, 300, 500, 318), L("20", 530, 300, 545, 318)]
    assert check("NO CLAIM BONUS allowed under previous policy (%)", "NO CLAIM BONUS allowed under previous policy (%) 20",
                 20, prev_ncb, "ncb_percent")[0] == "not_associated"
    slab = [L("% of NCB on OD Premium", 385, 625, 600, 641), L("The Preceding Year", 30, 640, 160, 656),
            L("20%", 385, 640, 420, 656)]
    assert check("% of NCB on OD Premium", "% of NCB on OD Premium 20%", 20, slab, "ncb_percent")[0] == "not_associated"
    this = [L("Deduct 25 % for NCB", 38, 428, 210, 444), L("-350.01", 650, 428, 710, 444)]
    assert check("Deduct 25 % for NCB", "Deduct 25 % for NCB -350.00", 25, this, "ncb_percent")[0] == "associated"


def test_a_label_that_does_not_describe_the_field_is_not_evidence():
    lines = [L("Type of Cover", 80, 700, 200, 716), L("Package Policy", 330, 700, 450, 716)]
    assert check("Type of Cover", "Type of Cover Package Policy", False, lines, "cpa_opted")[0] == "not_associated"


def test_unsupported_quotes_watermarks_and_non_addon_lists_are_rejected():
    from types import SimpleNamespace as NS
    from extraction.response import to_policy_facts
    lines = [L("Special Conditions", 20, 248, 160, 264), L("Key Protect Sum Insured Rs. 20,000", 220, 248, 600, 264),
             L("RTO Location", 30, 580, 160, 596), L("UTTAR PRADESH - Noida", 310, 580, 470, 596)]
    page = NS(number=3, kind="image", text="", text_chars=0, ocr_text=" ".join(l.text for l in lines), lines=lines)
    resp = parse_response(json.dumps({"t": "motor_policy", "f": {
        "policy_type": [["satp", 3, "Private Car Liability Only Policy", "Private Car Liability Only Policy"]],
        "addons": [["Key Protect", 3, "Special Conditions", "Key Protect Sum Insured Rs. 20,000"]],
        "rto_location": [["UTTAR PRADESH - Noida", 3, "RTO Location", "RTO Location UTTAR PRADESH - Noida"],
                         ["Noida", 3, "RTO Location", "RTO Location UTTAR PRADESH - Noida"]]}}))
    facts, issues = to_policy_facts(resp, NS(name="x.pdf", pages=[page]))
    assert facts.policy_type.values == [] and any("quote not found" in i.detail for i in issues)
    assert facts.addons.values == [] and any("not an add-on" in i.detail for i in issues)
    assert [e.value for e in facts.rto_location.values] == ["UTTAR PRADESH - Noida"]      # contained text merged
    assert len(facts.rto_location.values[0].citations) == 2


def test_resume_remembers_oversized_tasks_and_makes_no_wasted_call(tmp_path, monkeypatch):
    monkeypatch.setenv("RATER_EXTRACTION_CACHE_DIR", str(tmp_path))
    pdf = _image_pages(1)

    def answer(req):
        if req.fields is None:
            raise ProviderOutputTruncated("cap")
        return mock_output("pvt-car-satp-go-digit")
    first = StaticProvider([answer] * 3)
    analyze_pdf(pdf, "x.pdf", first, privacy="none", sleep=lambda s: None)
    assert len(first.requests) == 3                          # full request failed, two halves succeeded
    second = StaticProvider([])                              # resume: everything known, no call at all
    r = analyze_pdf(pdf, "x.pdf", second, privacy="none", sleep=lambda s: None)
    assert second.requests == [] and r.extraction.status == "ok" and r.extraction.usage.cached_calls == 2
