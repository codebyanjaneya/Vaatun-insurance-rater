"""Offline checks for the fresh synthetic unseen policy (scripts/make_synthetic_unseen.py). No provider, no network:
the expected result is read from the Go Digit workbook cells independently of the rating engine, then compared
with the stored expectation and with what the engine returns for the facts a perfect extraction would produce."""
import json
import sys
from pathlib import Path

import fitz
import pytest

from conftest import make_facts
from extraction.privacy import redact
from rater import rate_policy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import make_synthetic_unseen as gen  # noqa: E402

STORED = json.loads((ROOT / "tests" / "fixtures" / "synthetic" / "synthetic-unseen-go-digit-gj13.expected.json")
                    .read_text(encoding="utf-8"))


def test_independent_calculation_reproduces_the_stored_expectation():
    got = gen.expected()
    assert got == STORED
    # the numbers, spelled out: GJ13 -> Guj_Bad; 1197 cc petrol -> 'Petrol>1000'; 11.8 years -> '>10'; cell E93 = 0.475
    assert (got["cluster"], got["segment"], got["age_bucket"], got["grid_cell"]) == ("Guj_Bad", "Petrol>1000", ">10", "E93")
    assert got["tp_rate_pct"] == 47.5 and got["od_applicability"] == "not_applicable"


def test_engine_agrees_with_the_independent_expectation_for_ideal_facts():
    facts = make_facts("pvt-car-satp-go-digit", **{k: v for k, v in gen.ideal_facts().items()
                                                    if k not in ("insurer", "previous_insurer", "policy_type",
                                                                 "vehicle_category", "make", "model", "net_premium",
                                                                 "tp_premium", "gross_premium")})
    r = rate_policy(facts).model_dump(mode="json")
    assert r["status"] == STORED["status"] and r["confidence"]["level"] == "medium"
    assert float(r["tp"]["rate_pct"]) == STORED["tp_rate_pct"] and r["tp"]["applicability"] == "applicable"
    assert r["od"]["applicability"] == STORED["od_applicability"] and r["od"]["rate_pct"] is None
    assert [c["cells"] for c in r["tp"]["citations"] if c["kind"] == "xlsx"][0] == STORED["grid_cell"]


def test_the_policy_is_not_one_of_the_supplied_samples_and_carries_only_fictional_data():
    assert gen.POLICY["registration"] not in ("UP78FZ1372",)
    assert gen.POLICY["email"].endswith("@example.invalid") and "SYNTHETIC" in gen.POLICY["insured_name"]
    pdf = gen.build_pdf()
    doc = fitz.open(stream=pdf, filetype="pdf")
    text = "\n".join(page.get_text() for page in doc)
    assert doc.page_count == 2 and "SYNTHETIC TEST DOCUMENT" in text
    for needle in ("Digit Private Car Liability Only Policy", "Fuel Type", "Cubic Capacity", "1197 CC", "GJ13QX4821",
                   "Net Premium", "3416.00", "Final Premium"):
        assert needle in text, needle


def test_outgoing_request_masks_the_personal_lines_and_keeps_the_rating_facts():
    """The exact text a provider would receive (no provider is called): load -> local privacy step -> request."""
    from extraction.document import load_pdf
    from extraction.pipeline import prepare
    from extraction.prompt import TextPart, build_request
    doc = load_pdf(gen.build_pdf(), "synthetic.pdf")
    selected, _ = prepare(doc, "redact", True)
    assert selected == [1, 2], "both pages (schedule and premium) are sent"
    sent = "\n".join(part.text for part in build_request(doc, pages=selected).parts if isinstance(part, TextPart))
    for secret in ("9000000001", "synthetic.testcase@example.invalid", "MA3SYNTHE00000001", "K12MSYN000001",
                   "99 Fictional Lane", "380001", "SYNTHETIC TESTCASE", "QX4821"):
        assert secret not in sent, secret
    assert "GJ13 [REG-SUFFIX]" in sent, "state + RTO prefix kept, series and number masked"
    for kept in ("Petrol", "1197 CC", "Ahmedabad,GUJARAT", "Year of Mfg.", "2014", "3416.00", "Previous Insurer"):
        assert kept in sent, kept
