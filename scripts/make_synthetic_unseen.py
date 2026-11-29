"""Generate a fresh SYNTHETIC motor policy PDF that is not one of the four supplied samples, together with its
independently calculated expected result.

    python scripts/make_synthetic_unseen.py [--out-dir DIR]

Everything printed on the PDF is fictional (name, address, phone, e-mail, chassis and engine numbers use reserved
or obviously invalid values). The expected rate is read straight from the Go Digit workbook cells with openpyxl:
RTO code -> 'PLR cluster' in sheet '4W  RTO' (column C), then (cluster, fuel/CC segment, age bucket) -> the 'Max CD2'
column of sheet '4W SATP'. It does NOT call the rating engine, so comparing the engine (or a live extraction) with it
is a real cross-check. Nothing here talks to any external service.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT)]

import fitz  # noqa: E402
import openpyxl  # noqa: E402

from rater.registry import BUNDLE_DIR  # noqa: E402

GRID = BUNDLE_DIR / "raters" / "godigit" / "march-2026" / "Large Insurance Brokers Mar'26 - Shared.xlsx"
NAME = "synthetic-unseen-go-digit-gj13"

# The policy as printed. Chosen so that the rate depends on the vehicle's age (Guj_Bad / Petrol>1000: '<10' = 51%,
# '>10' = 47.5%) and the vehicle is 11.8 years old at inception, well clear of the 10-year boundary.
POLICY = {
    "insurer": "Go Digit General Insurance Ltd.",
    "title": "Digit Private Car Liability Only Policy",
    "issue_date": dt.date(2026, 3, 17), "policy_start": dt.date(2026, 3, 18), "policy_end": dt.date(2027, 3, 17),
    "insured_name": "SYNTHETIC TESTCASE", "address": "99 Fictional Lane, Sample Nagar, Ahmedabad, GUJARAT - 380001",
    "mobile": "9000000001", "email": "synthetic.testcase@example.invalid",
    "make": "MARUTI SUZUKI", "model": "SWIFT VXI", "fuel": "Petrol", "cc": 1197, "mfg_year": 2014, "mfg_month": 6,
    "registration": "GJ13QX4821", "rto_location": "Ahmedabad,GUJARAT",
    "chassis": "MA3SYNTHE00000001", "engine": "K12MSYN000001",
    "previous_insurer": "Bajaj Allianz General Insurance Co. Ltd.",
    "net_premium": "3416.00", "addon_premium": "0.00", "final_premium": "4030.88",
}


def _segment(fuel: str, cc: int) -> str:
    if fuel == "Petrol":
        return "Petrol<1000" if cc <= 1000 else "Petrol>1000"
    if fuel == "Diesel":
        return "Diesel<1500" if cc < 1500 else "Diesel>1500"
    raise ValueError(f"fuel {fuel} not handled by this independent calculation")


def expected() -> dict:
    """Independent expected result, read from the workbook cells (no rating engine involved)."""
    p = POLICY
    wb = openpyxl.load_workbook(GRID, data_only=True)
    rto_ws, satp_ws = wb["4W  RTO"], wb["4W SATP"]
    code = p["registration"][:4]
    cluster = next(r[1].value for r in rto_ws.iter_rows(min_row=3, min_col=2, max_col=3) if r[0].value == code)
    age_years = (p["policy_start"] - dt.date(p["mfg_year"], p["mfg_month"], 1)).days / 365.25
    bucket = "<10" if age_years < 10 else ">10"
    segment = _segment(p["fuel"], p["cc"])
    for row in satp_ws.iter_rows(min_row=3, min_col=2, max_col=5):
        cl, seg, age, rate = (c.value for c in row)
        if cl == cluster and seg == segment and age in (bucket, "All"):
            return {"document": f"{NAME}.pdf", "insurer": "go_digit", "rto_code": code, "cluster": cluster,
                    "segment": segment, "age_years": round(age_years, 2), "age_bucket": bucket,
                    "grid_cell": f"E{row[0].row}", "grid_value": rate, "tp_rate_pct": round(float(rate) * 100, 4),
                    "od_applicability": "not_applicable", "tp_applicability": "applicable",
                    "status": "resolved", "grid_file": GRID.name}
    raise LookupError("no grid row found")


def ideal_facts() -> dict:
    """The facts a perfect extraction would return (used to test the rating engine offline)."""
    p = POLICY
    return {"insurer": p["insurer"], "previous_insurer": p["previous_insurer"], "policy_type": "satp",
            "vehicle_category": "private car", "make": p["make"], "model": p["model"], "fuel": p["fuel"].lower(),
            "cc": p["cc"], "mfg_year": p["mfg_year"], "mfg_month": p["mfg_month"],
            "registration_number": p["registration"], "rto_location": p["rto_location"],
            "net_premium": p["net_premium"], "tp_premium": p["net_premium"], "gross_premium": p["final_premium"],
            "policy_start": p["policy_start"].isoformat(), "issue_date": p["issue_date"].isoformat()}


def _fmt(d: dt.date) -> str:
    return d.strftime("%d-%b-%Y")


def build_pdf() -> bytes:
    p = POLICY
    doc = fitz.open()

    def text(page, x, y, s, size=9.5, bold=False):
        page.insert_text((x, y), s, fontsize=size, fontname="hebo" if bold else "helv")

    p1 = doc.new_page()
    text(p1, 40, 50, p["insurer"], 13, True)
    text(p1, 40, 72, p["title"], 12, True)
    rows1 = [("Policy Issue Date", _fmt(p["issue_date"])),
             ("Period of Policy", f"From {_fmt(p['policy_start'])} 00:00:01 To {_fmt(p['policy_end'])} 23:59:59"),
             ("Insured Name", p["insured_name"]), ("Address", p["address"]), ("Mobile", p["mobile"]),
             ("Email", p["email"]), ("Make", p["make"]), ("Model/Vehicle Variant (Sub-Type)", p["model"]),
             ("Fuel Type", p["fuel"]), ("Cubic Capacity", f"{p['cc']} CC"), ("Year of Mfg.", str(p["mfg_year"])),
             ("Vehicle Registration No.", p["registration"]), ("RTO Location", p["rto_location"]),
             ("Chassis No.", p["chassis"]), ("Engine No.", p["engine"]), ("Previous Insurer", p["previous_insurer"]),
             ("PA cover for Owner-Driver (Rs)", "--")]
    y = 110
    for label, value in rows1:
        text(p1, 40, y, label + ":")
        text(p1, 250, y, value)
        y += 22
    text(p1, 40, 800, "SYNTHETIC TEST DOCUMENT - fictional data, not a real policy", 8)

    p2 = doc.new_page()                      # one page at a time: earlier page objects may be invalidated
    text(p2, 40, 50, p["insurer"], 13, True)
    text(p2, 40, 72, p["title"], 12, True)
    rows2 = [("Premium Summary", ""), ("Third Party Premium (Rs)", p["net_premium"]),
             ("Total Own Damage Premium (Rs)", "Not applicable (liability only policy)"),
             ("No Claim Bonus Discount", "Not applicable"), ("Net Premium (Rs)", p["net_premium"]),
             ("Addon Premium (Rs)", p["addon_premium"]), ("GST @ 18%", "614.88"),
             ("Final Premium (Rs)", p["final_premium"]), ("Previous Policy Details", ""),
             ("Previous Insurer", p["previous_insurer"]), ("Previous Policy Type", "Liability Only")]
    y = 110
    for label, value in rows2:
        text(p2, 40, y, label, bold=not value)
        if value:
            text(p2, 300, y, value)
        y += 22
    text(p2, 40, 800, "SYNTHETIC TEST DOCUMENT - fictional data, not a real policy", 8)
    doc.set_metadata({"title": NAME, "producer": "make_synthetic_unseen.py"})
    return doc.tobytes()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out-dir", default=str(ROOT / "build" / "synthetic"))
    out = Path(ap.parse_args(argv).out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pdf = build_pdf()
    (out / f"{NAME}.pdf").write_bytes(pdf)
    exp = expected()
    exp["pdf_sha256"] = hashlib.sha256(pdf).hexdigest()
    (out / f"{NAME}.expected.json").write_text(json.dumps(exp, indent=2), encoding="utf-8")
    print(f"wrote {out / (NAME + '.pdf')} ({len(pdf)} bytes, sha256 {exp['pdf_sha256'][:16]}...)")
    print(json.dumps({k: exp[k] for k in ("rto_code", "cluster", "segment", "age_bucket", "grid_cell", "tp_rate_pct",
                                          "od_applicability", "status")}))


if __name__ == "__main__":
    main()
