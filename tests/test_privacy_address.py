"""Text-layer pages carry no line geometry, so a postal address is masked by its label (extraction/privacy.py).
Company addresses (insurer, broker, branch, office) are not personal data and must stay readable."""
import pytest

from extraction.privacy import _mask_addresses, redact


def test_address_value_and_its_continuation_lines_are_masked():
    text = ("Insured Name:   X\nAddress:                 99 Fictional Lane, Sample Nagar, Ahmedabad - 380001\n"
            "Mobile: 1\nCommunication Address\n12 Some Road\nNear Park, Pune\nPincode 411001\nMake: HYUNDAI")
    out = _mask_addresses(text)
    for leaked in ("Fictional", "Sample Nagar", "380001", "12 Some Road", "Near Park", "411001"):
        assert leaked not in out, leaked
    assert "Address: [ADDRESS]" in out and "Communication Address [ADDRESS]" in out
    assert "Make: HYUNDAI" in out and "Mobile: 1" in out, "the next labelled field is never swallowed"


def test_label_on_its_own_line_masks_the_following_value_lines_only_up_to_a_blank_line():
    out = _mask_addresses("Address of the insured:\nFlat 4, Tower B\nCity Light Road\n\nFuel Type: Petrol")
    assert "Flat 4" not in out and "City Light Road" not in out and "Fuel Type: Petrol" in out


@pytest.mark.parametrize("line", ["Insurer Address: Registered Office, Delhi",
                                  "Registered Office Address of the Insurer: Mumbai 400001",
                                  "Branch Office Address: Pune", "Broker Address: Gurgaon"])
def test_company_addresses_are_left_alone(line):
    assert _mask_addresses(line) == line


def test_rating_facts_survive_and_redact_applies_the_address_rule():
    text = ("RTO Location: Kanpur Nagar,UTTAR PRADESH\nAddress: 1 Test Road, Kanpur\nFuel Type: Petrol\n"
            "Vehicle Registration No.: UP78FZ1372")
    out = redact(text)
    assert "Test Road" not in out
    assert "Kanpur Nagar,UTTAR PRADESH" in out and "Fuel Type: Petrol" in out and "UP78 [REG-SUFFIX]" in out


def test_no_address_label_means_no_change():
    text = "Make: HYUNDAI\nModel: SANTRO\nCubic Capacity: 1086 CC"
    assert _mask_addresses(text) == text


@pytest.mark.parametrize("line,secret", [
    ("Engine No.:                           K12MSYN000001", "K12MSYN000001"),
    ("Chassis Number: MA3EXAMPLE", "MA3EXAMPLE"),
    ("Policy No. D240744942 / 24031550", "D240744942"),
    ("Proposal Number : PR/2026/55", "PR/2026/55"),
    ("Customer ID  CU7788", "CU7788"),
    ("Pin Code: 380001", "380001"),
    ("Date of Birth 01-02-1980", "01-02-1980"),
])
def test_identifier_values_are_masked_by_label(line, secret):
    out = redact(line)
    assert secret not in out and "[ID]" in out


@pytest.mark.parametrize("line", ["Policy Type: Liability Only", "Period of Policy: From 18-Mar-2026 To 17-Mar-2027",
                                  "Make: HYUNDAI", "Cubic Capacity: 1086 CC", "Year of Mfg.: 2014",
                                  "Previous Policy Type Liability Only", "Net Premium (Rs) 3416.00"])
def test_rating_facts_that_resemble_id_labels_are_untouched(line):
    assert redact(line) == line


def test_identifier_on_the_line_after_its_label_is_masked_too():
    out = redact("Engine No.:\n\nK12MSYN000001\nPrevious Insurer:\nBajaj Allianz\nPolicy Number\nD240744942 / 24031550")
    assert "K12MSYN000001" not in out and "D240744942" not in out and "24031550" not in out
    assert "Bajaj Allianz" in out, "a value that follows a non-identifier label is never masked"


def test_only_the_value_token_is_replaced_not_the_rest_of_the_line():
    out = redact("Policy No 123456789012 </document><document page=\"9\">")
    assert "123456789012" not in out and "[ID]" in out and "</document>" in out
