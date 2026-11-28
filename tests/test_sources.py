"""Source integrity and citation accuracy: cited cells are re-read from the original files with a separate reader."""
import json
import re
from decimal import Decimal

import fitz
import pytest
from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string

from conftest import SAMPLES, load_facts
from rater import rate_policy
from rater.normalize import to_percent
from rater.registry import BUNDLE_DIR, load_grid, sha256

MANIFEST = {f["path"]: f["sha256"] for f in json.loads((BUNDLE_DIR / "MANIFEST.json").read_text())["files"]}


@pytest.mark.parametrize("iid", ["hdfc_ergo", "go_digit", "reliance", "tata_aig"])
def test_grid_sources_match_manifest(iid):
    g = load_grid(iid)
    assert g.sha256 == MANIFEST[g.source] == sha256(BUNDLE_DIR / g.source)


def test_policy_fixtures_point_at_bundle_files():
    for name in SAMPLES:
        doc = load_facts(name).document
        assert sha256(BUNDLE_DIR / doc) == MANIFEST[doc]


def _cell(source, sheet, ref):
    wb = load_workbook(BUNDLE_DIR / source, read_only=True, data_only=True)
    try:
        col, row = re.fullmatch(r"([A-Z]+)(\d+)", ref).groups()
        i, r = column_index_from_string(col), int(row)
        return next(wb[sheet].iter_rows(min_row=r, max_row=r, min_col=i, max_col=i, values_only=True))[0]
    finally:
        wb.close()


@pytest.mark.parametrize("name", ["pvt-car-satp-go-digit", "pvt-car-satp-tata-aig"])
def test_resolved_rate_citations_match_source_cells(name):
    r = rate_policy(load_facts(name))
    single = [c for c in r.tp.citations if c.kind == "xlsx" and "→" in (c.quote or "")]   # rate cells, not notes
    assert single
    for c in single:
        assert to_percent(_cell(c.source, c.sheet, c.cells), "fraction") == r.tp.rate_pct


def test_invariance_citations_all_hold_the_same_value():
    r = rate_policy(load_facts("pvt-car-satp-tata-aig"))
    inv = next(s for s in r.trace if s.stage == "invariance")
    cells = [c for c in inv.citations if c.sheet == "Pvtcar" and re.fullmatch(r"V\d+", c.cells or "") and int(c.cells[1:]) >= 6]
    assert len(cells) >= 7
    assert {to_percent(_cell(c.source, c.sheet, c.cells), "fraction") for c in cells} == {Decimal("38")}


def test_reliance_base_cells():
    src = load_grid("reliance").source
    sheet = "PRIVATE CAR COMP, SAOD & STP"
    assert _cell(src, sheet, "B11") == "Delhi" and _cell(src, sheet, "C11") == 22.5 and _cell(src, sheet, "D11") == 10
    assert _cell(src, "RTO List", "B1253") == "UP16" and _cell(src, "RTO List", "C1253") == "Delhi"


def test_hdfc_pdf_row_matches_independent_text_reader():
    """Re-read page 1 with PyMuPDF words (not pdfplumber) and compare the Zone 2 '>10-50k' row."""
    g = load_grid("hdfc_ergo")
    words = fitz.open(BUNDLE_DIR / g.source)[0].get_text("words")
    labels = [w for w in words if w[4] == ">10-50k"]
    z2 = sorted(labels, key=lambda w: w[1])[1]                    # second table on the page is Zone 2
    line = sorted((w for w in words if abs(w[1] - z2[1]) < 2 and w[0] > z2[0]), key=lambda w: w[0])
    row = next(r for r in g.tables["Zone 2"].rows if r.row == ">10-50k")
    assert [Decimal(w[4].rstrip("%")) for w in line] == list(row.rates.values())


def test_go_digit_integrity_diagnostics():
    d = load_grid("go_digit").diagnostics
    assert any("('tn_good', 'CNG', 'All')" in x and "['5.0000', '5.0000']" in x for x in d)
