"""Local OCR redaction. Rule tests are pure; one test runs REAL RapidOCR on a small synthetic page (~10 s)."""
import fitz
import pytest

from extraction.localocr import OcrLine, _spans, find_masks, ocr, scan_page, triage


def masked(text):
    return [(text[s:e], why) for s, e, why in _spans(text)]


@pytest.mark.parametrize("text,secret", [
    ("Mobile 9876543210", "9876543210"),
    ("applicant.75d2f5b7@example.com", "applicant.75d2f5b7@example.com"),
    ("Policy No. D240744942 / 24031550", "D240744942"),
    ("MALAF51CLKM049328", "MALAF51CLKM049328"),
    ("Dear Mr. RAJESH PATEL", "Mr. RAJESH PATEL"),
    ("HARYANA - 122002 Tel", "HARYANA - 122002 Tel"),
])
def test_personal_data_spans(text, secret):
    assert any(secret in t for t, _ in masked(text))


@pytest.mark.parametrize("text", ["SANTRONEW/1.1MTCORPORATE", "BOLERO NEO-N10 (R)", "29/03/2025 to 28/03/2026",
                                  "Total Package Premium (a+b) 11869", "Cubic Capacity 1493", "NCB 25%",
                                  "TATA AIG GENERAL INSURANCE CO.LTD."])
def test_rating_facts_are_not_masked(text):
    assert masked(text) == []


def test_registration_keeps_state_and_rto():
    assert masked("UP78FZ1372") == [("FZ1372", "registration suffix")]
    assert masked("HR-26-FB-8239") == [("-FB-8239", "registration suffix")]


def test_label_value_on_same_row_and_address_block():
    lines = [OcrLine("Name", 90, 280, 140, 300), OcrLine("REENA KUMARI", 220, 281, 330, 301),
             OcrLine("21/45 RAMA GARDEN", 220, 322, 400, 340), OcrLine("Address", 95, 345, 160, 363),
             OcrLine("COMPLEX, KANPUR", 220, 342, 560, 360), OcrLine("Vehicle Registration No.", 636, 280, 830, 300)]
    boxes = {why for why, _ in find_masks(lines)}
    rects = [b for _, b in find_masks(lines)]
    assert "value of 'Name'" in boxes and "address block" in boxes
    covered = lambda l: any(x0 <= l.x0 + 1 and x1 >= l.x1 - 1 and y0 <= l.y0 + 1 for x0, y0, x1, y1 in rects)
    assert covered(lines[1]) and covered(lines[2]) and covered(lines[4])
    assert not covered(lines[5])                         # a field label is not personal data


def test_triage_terms():
    assert len(triage("Registration No. UP16  Fuel Type Petrol  Total Premium 8535")) >= 2
    assert triage("Grievance redressal: contact the ombudsman") == []


def test_real_ocr_redacts_synthetic_page():
    doc = fitz.open()
    page = doc.new_page(width=600, height=300)
    for y, t in enumerate(["Insured Name: Arjun Mehta", "Mobile: 9876543210", "Registration No: UP16CS5830",
                           "Fuel Type: Petrol", "Cubic Capacity: 999"]):
        page.insert_text((40, 50 + 45 * y), t, fontsize=18)
    png = page.get_pixmap(dpi=150).tobytes("png")
    scan = scan_page(png)
    assert "Petrol" in scan.text and scan.masks
    _, after = ocr(scan.png)
    seen = " ".join(l.text for l in after)
    assert "9876543210" not in seen and "Mehta" not in seen and "5830" not in seen
    assert "Petrol" in seen and "UP16" in seen.replace(" ", "")


def test_collect_names_accepts_people_and_companies_not_table_headers():
    from extraction.localocr import collect_names
    lines = [OcrLine("Name of", 100, 670, 160, 690), OcrLine("Mobile", 200, 670, 260, 690),
             OcrLine("Nominee Details", 100, 640, 260, 660),
             OcrLine("InSured Name:Mr.SANDEEPYADAV", 40, 200, 400, 220),
             OcrLine("Name", 90, 280, 140, 300), OcrLine("REENA KUMARI", 220, 281, 330, 301),
             OcrLine("M/S GLOBAL SOLUTIONS CO. LTD.", 40, 240, 300, 256),
             OcrLine("Name of the Insurer: TATA AIG GENERAL INSURANCE CO.LTD.", 40, 900, 600, 920),
             OcrLine("Compulsory PA cover to OWNER DRIVER", 40, 950, 400, 970)]
    names = collect_names(lines)
    assert {"SANDEEPYADAV", "REENAKUMARI", "GLOBALSOLUTIONSCO.LTD"} <= names
    assert not any(n.lower() in ("mobile", "details", "nomineedetails") for n in names)
    assert not any("TATA" in n or "IVER" in n for n in names)


def test_known_names_are_masked_wherever_they_recur():
    assert masked("CREENA KUMARI", ) == []                        # no rule fires without the document's names
    assert [w for _, _, w in _spans("CREENA KUMARI", ("REENAKUMARI",))] == ["known name"]


def test_watermark_erasure_keeps_recognised_light_text():
    import numpy as np
    from extraction.localocr import erase_watermarks
    img = np.full((100, 200, 3), 255, np.uint8)
    img[10:20, 10:60] = 215                       # light-gray synthetic value inside a recognised line
    img[60:70, 120:180] = 215                     # light-gray watermark stroke outside any line
    img[40:45, 10:60] = 20                        # dark text
    n = erase_watermarks(img, [OcrLine("UP78", 10, 10, 60, 20), OcrLine("Petrol", 10, 38, 60, 47)])
    assert n == 600 and (img[60:70, 120:180] == 255).all()
    assert (img[10:20, 10:60] == 215).all() and (img[40:45, 10:60] == 20).all()


def test_ocr_merged_labels_and_glued_numbers_are_masked():
    assert any("Rajesh Sharma" in t for t, _ in masked("Payer NameRajesh Sharma"))
    assert any("HOUSENO418" in t for t, _ in masked("CommunicationAddress&PlaceofSupply:HOUSENO418CHIPIYANA"))
    assert any(t == "130422523110188351" for t, _ in masked("Policy Number130422523110188351"))
    assert any("6206113525" in t for t, _ in masked("Your Policy Number is i6206113525"))
    assert masked("Name of the Insurer: TATA AIG GENERAL INSURANCE CO.LTD.") == []      # insurer kept


def test_header_then_row_names_and_insurer_guard():
    from extraction.localocr import collect_names
    lines = [OcrLine("PA-Nominee Details", 35, 187, 191, 207), OcrLine("Age", 693, 182, 737, 214),
             OcrLine("Anil Kumar Singh", 291, 213, 398, 235), OcrLine("74", 700, 213, 720, 235),
             OcrLine("Father", 917, 213, 970, 235),
             OcrLine("Name", 40, 300, 90, 318), OcrLine("TATA AIG GENERAL", 40, 322, 220, 340),
             OcrLine("Address", 40, 400, 110, 418), OcrLine("New Delhi Delhi, DELHI", 40, 422, 260, 440)]
    names = collect_names(lines)
    assert "AnilKumarSingh" in names
    assert not any("TATA" in n or "Delhi" in n or "Father" in n for n in names)


def test_addressee_block_under_a_name_is_masked():
    lines = [OcrLine("M/S GLOBAL SOLUTIONS CO. LTD.", 50, 331, 238, 348), OcrLine("TECH PARK A 2 UNIT 12", 49, 350, 184, 367),
             OcrLine("URGAONGURUGRAMHARYANA", 60, 369, 200, 386), OcrLine("Make", 490, 331, 530, 348)]
    rects = [b for _, b in find_masks(lines, ("GLOBALSOLUTIONSCO.LTD",))]
    covered = lambda l: any(x0 <= l.x0 + 1 and x1 >= l.x1 - 1 and y0 <= l.y0 + 1 and y1 >= l.y1 - 1
                            for x0, y0, x1, y1 in rects)
    assert covered(lines[1]) and covered(lines[2]) and not covered(lines[3])


def test_barcode_regions_never_cover_recognised_text():
    """Real HDFC page-1 render (no OCR needed): the printed policy barcode is found; any region containing a
    recognised text line is never treated as a barcode."""
    import cv2
    import numpy as np
    from extraction.document import load_pdf
    from extraction.localocr import _bar_regions
    from rater.registry import BUNDLE_DIR
    doc = load_pdf((BUNDLE_DIR / "sample-policies" / "pvt-car-comprehensive-hdfc-ergo.pdf").read_bytes(), "h.pdf")
    img = cv2.imdecode(np.frombuffer(doc.pages[0].png, np.uint8), cv2.IMREAD_COLOR)
    found = _bar_regions(img, [])
    assert len(found) == 1 and found[0][1] < 250                     # the barcode above the schedule table
    x0, y0, x1, y1 = found[0]
    assert _bar_regions(img, [OcrLine("text", x0 + 10, y0 + 5, x0 + 60, y0 + 15)]) == []



def test_date_glued_to_time_is_not_an_address():
    from extraction.localocr import _spans
    whys = [w for _, _, w in _spans("Periodof Insurance:From18-Mar-202600:00To17-Mar-202723:59", [])]
    assert "address" not in whys
    assert "address" in [w for _, _, w in _spans("A-12, Green Park, Delhi - 110059", [])]       # real PIN still masked


def test_registration_suffix_mask_covers_first_series_character():
    from extraction.localocr import OcrLine, find_masks
    text = "Registration No.: GA07 ZZ 0001"
    ln = OcrLine(text, 81, 457, 382, 481)
    [box] = [b for why, b in find_masks([ln], [], 1240) if why == "registration suffix"]
    cw = (ln.x1 - ln.x0) / len(text)
    first_z = ln.x0 + cw * text.index("ZZ")
    prefix_end = ln.x0 + cw * (text.index("GA07") + 4)
    assert box[0] <= first_z and box[0] > prefix_end          # covers 'Z', never clips 'GA07'



def test_label_value_mask_starts_before_the_value_when_ocr_merges_words():
    from extraction.localocr import OcrLine, find_masks
    text = "Insured Name:TESTPERSON"
    ln = OcrLine(text, 418, 177, 711, 205)
    [box] = [b for why, b in find_masks([ln], [], 1240) if why.startswith("value of")]
    cw = (ln.x1 - ln.x0) / len(text)
    assert box[0] <= ln.x0 + cw * text.index("TEST")            # first letter of the value is covered

def _registration_page(box_error_px: int):
    """Light-gray 'UP78FZ1372' on white (as printed on the Go Digit sample) and an OCR line whose box is slightly
    too narrow, which makes the character-width interpolation put the mask start inside the '8'."""
    import cv2
    import numpy as np
    text, font, scale, thick = "UP78FZ1372", cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2
    img = np.full((70, 420, 3), 255, np.uint8)
    org = (20, 45)
    cv2.putText(img, text, org, font, scale, (205, 205, 205), thick, cv2.LINE_AA)
    (w_all, h), _ = cv2.getTextSize(text, font, scale, thick)
    prefix_only = np.full_like(img, 255)
    cv2.putText(prefix_only, "UP78", org, font, scale, (205, 205, 205), thick, cv2.LINE_AA)
    prefix_last_ink = int(np.flatnonzero((prefix_only < 250).any(axis=(0, 2))).max())
    ink_cols = np.flatnonzero((img < 250).any(axis=(0, 2)))
    series_first_ink = int(ink_cols[ink_cols > prefix_last_ink][0])
    ln = OcrLine(text, org[0], org[1] - h, org[0] + w_all - box_error_px, org[1] + 4)
    return img, ln, prefix_last_ink, series_first_ink


@pytest.mark.parametrize("box_error_px", [0, 4, 8])
def test_registration_mask_starts_in_the_real_gap_not_at_an_interpolated_guess(box_error_px):
    img, ln, prefix_last_ink, series_first_ink = _registration_page(box_error_px)
    [box] = [b for why, b in find_masks([ln], [], 420, img) if why == "registration suffix"]
    assert box[0] > prefix_last_ink, "the kept prefix must not be clipped ('UP78' -> 'UP7')"
    assert box[0] <= series_first_ink, "the series must be covered from its first character"


def test_registration_mask_without_an_image_keeps_the_interpolated_estimate():
    _, ln, _, _ = _registration_page(0)
    assert [b for why, b in find_masks([ln], [], 420) if why == "registration suffix"]

def test_registration_mask_never_moves_into_the_prefix_for_a_hyphenated_mark_with_touching_glyphs():
    """Production case (HDFC sample): 'HR-26-FB-8239' in small print where '6' touches the hyphen. The only blank
    column near the boundary is between the digits '2' and '6'; choosing it would clip 'HR-26' to 'HR-2'."""
    import cv2
    import numpy as np
    text, font, scale, thick = "HR-26-FB-8239", cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1
    img = np.full((50, 300, 3), 255, np.uint8)
    org = (20, 30)
    cv2.putText(img, text, org, font, scale, (190, 190, 190), thick, cv2.LINE_AA)
    (w_all, h), _ = cv2.getTextSize(text, font, scale, thick)
    prefix_only = np.full_like(img, 255)
    cv2.putText(prefix_only, "HR-26", org, font, scale, (190, 190, 190), thick, cv2.LINE_AA)
    prefix_last_ink = int(np.flatnonzero((prefix_only < 250).any(axis=(0, 2))).max())
    ln = OcrLine(text, org[0], org[1] - h, org[0] + w_all, org[1] + 3)
    [box] = [b for why, b in find_masks([ln], [], 300, img) if why == "registration suffix"]
    assert box[0] > prefix_last_ink

