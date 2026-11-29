"""Pure normalisation helpers. No I/O."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

QUANT = Decimal("0.0001")


def to_percent(value, unit: str) -> Decimal:
    """Normalise a source rate to Decimal percent.

    unit: "fraction" (0.295 -> 29.5), "percent" (22.5 -> 22.5), "percent_text" ("17.50%" -> 17.5).
    Float artefacts such as 0.29999999999999993 are rounded to 4 decimal places of percent.
    """
    if unit == "fraction":
        d = Decimal(repr(float(value))) * 100
    elif unit == "percent":
        d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    elif unit == "percent_text":
        s = str(value).strip()
        if not re.fullmatch(r"\d+(\.\d+)?%", s):
            raise ValueError(f"not a percentage text: {value!r}")
        d = Decimal(s[:-1])
    else:
        raise ValueError(f"unknown unit {unit}")
    if d < 0 or d > 100:
        raise ValueError(f"rate out of range: {value!r} ({unit})")
    return d.quantize(QUANT, rounding=ROUND_HALF_UP)


def names(items) -> str:
    """Readable list for explanations: 'a, b' rather than a Python list repr."""
    return ", ".join(str(x) for x in items)


def fmt_pct(d: Decimal | None) -> str:
    if d is None:
        return "—"
    s = format(d.quantize(QUANT), "f").rstrip("0").rstrip(".")
    return f"{s}%"


_RTO = re.compile(r"^\s*([A-Z]{2})[\s\-]*0*(\d{1,2})(?!\d)", re.I)


# Indian state / union-territory registration codes (incl. legacy OR, DD, DN and 'BH' Bharat series excluded)
STATE_CODES = {"AN", "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "DN", "GA", "GJ", "HP", "HR", "JH", "JK", "KA",
               "KL", "LA", "LD", "MH", "ML", "MN", "MP", "MZ", "NL", "OD", "OR", "PB", "PY", "RJ", "SK", "TN", "TR",
               "TS", "UK", "UA", "UP", "WB"}


def rto_code_from_registration(reg: str) -> str | None:
    """'UP16CS5830' -> 'UP16', 'DL 9C AB 2893' -> 'DL09', 'HR-26-FB-8239' -> 'HR26'. BH-series etc -> None."""
    m = _RTO.match(reg or "")
    if not m:
        return None
    if m.group(1).upper() not in STATE_CODES:
        return None                       # not an Indian state/UT code: never invent an RTO
    return f"{m.group(1).upper()}{int(m.group(2)):02d}"


def normalize_rto_code(code: str) -> str | None:
    return rto_code_from_registration(code)


INSURER_ALIASES = {
    "hdfc_ergo": ("hdfc ergo",),
    "go_digit": ("go digit", "godigit"),
    "reliance": ("reliance general", "reliance"),
    "tata_aig": ("tata aig",),
}


def insurer_id(name: str | None) -> str | None:
    if not name:
        return None
    n = re.sub(r"\s+", " ", name.casefold())
    for iid, aliases in INSURER_ALIASES.items():
        if any(a in n for a in aliases):
            return iid
    return "other:" + re.sub(r"[^a-z0-9]+", "_", n).strip("_")


def business_type(current_insurer: str | None, previous_insurer: str | None) -> str:
    """Challenge rule: same current and previous insurer -> renewal; a different previous insurer -> rollover."""
    return "renewal" if insurer_id(current_insurer) == insurer_id(previous_insurer) else "rollover"


def possible_ages(start: date, mfg_year: int, mfg_month: int | None) -> list[int]:
    """Completed years of vehicle age at policy start; two values when the evidence cannot pin it down."""
    full = start.year - mfg_year
    if mfg_month is None:
        return sorted({full - 1, full})
    if start.month > mfg_month:
        return [full]
    if start.month < mfg_month:
        return [full - 1]
    return sorted({full - 1, full})      # same month, day of manufacture unknown


_UNIT = {"k": 1_000, "l": 100_000, "": 1}


def parse_amount_band(label: str) -> tuple[Decimal | None, bool, Decimal | None, bool]:
    """'<10k' -> (None,_,10000,False); '>10-50k' -> (10000,False,50000,True); '>2L' -> (200000,False,None,_).

    Returns (low, low_inclusive, high, high_inclusive). '>a-b' is read as a < x <= b because the next band
    starts with '>b'; '<a' excludes a. A value equal to a lower bound of '>a' therefore falls in no band.
    """
    s = label.strip().replace(" ", "")
    num = r"(\d+(?:\.\d+)?)([kKlL]?)"
    if m := re.fullmatch(rf"<{num}", s):
        return None, False, Decimal(m[1]) * _UNIT[m[2].lower()], False
    if m := re.fullmatch(rf">{num}-{num}", s):
        hi_unit = _UNIT[m[4].lower()]
        lo_unit = _UNIT[m[2].lower()] if m[2] else hi_unit
        return Decimal(m[1]) * lo_unit, False, Decimal(m[3]) * hi_unit, True
    if m := re.fullmatch(rf">{num}", s):
        return Decimal(m[1]) * _UNIT[m[2].lower()], False, None, False
    raise ValueError(f"unrecognised band label {label!r}")


def in_band(x: Decimal, band: tuple) -> bool:
    lo, lo_inc, hi, hi_inc = band
    if lo is not None and (x < lo or (x == lo and not lo_inc)):
        return False
    if hi is not None and (x > hi or (x == hi and not hi_inc)):
        return False
    return True


# Statutory registration-mark state codes (Central Motor Vehicles Rules / MoRTH). Reference data, not insurer data;
# used only where a grid is keyed by state name (HDFC ERGO). Names are matched case-insensitively against the grid.
STATE_CODES = {
    "AN": ("Andaman and Nicobar Islands",), "AP": ("Andhra Pradesh",), "AR": ("Arunachal Pradesh",),
    "AS": ("Assam",), "BR": ("Bihar",), "CG": ("Chhattisgarh",), "CH": ("Chandigarh",),
    "DD": ("Dadra and Nagar Haveli and Daman and Diu",), "DN": ("Dadra and Nagar Haveli and Daman and Diu",),
    "DL": ("Delhi",), "GA": ("Goa",), "GJ": ("Gujarat",), "HP": ("Himachal Pradesh",), "HR": ("Haryana",),
    "JH": ("Jharkhand",), "JK": ("Jammu and Kashmir", "J&K"), "KA": ("Karnataka",), "KL": ("Kerala",),
    "LA": ("Ladakh",), "LD": ("Lakshadweep",), "MH": ("Maharashtra",), "ML": ("Meghalaya",), "MN": ("Manipur",),
    "MP": ("Madhya Pradesh",), "MZ": ("Mizoram",), "NL": ("Nagaland",), "OD": ("Odisha",), "OR": ("Odisha",),
    "PB": ("Punjab",), "PY": ("Puducherry",), "RJ": ("Rajasthan",), "SK": ("Sikkim",), "TN": ("Tamil Nadu",),
    "TG": ("Telangana",), "TS": ("Telangana",), "TR": ("Tripura",), "UK": ("Uttarakhand",), "UA": ("Uttarakhand",),
    "UP": ("Uttar Pradesh",), "WB": ("West Bengal",),
}
STATE_CODES_REFERENCE = "Statutory vehicle registration-mark state codes (CMVR / MoRTH)"
