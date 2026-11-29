"""Structured model output -> validated PolicyFacts.

The model only transcribes: every value comes with a page and a verbatim quote. All typing/normalisation is done
here deterministically; anything that does not parse is dropped and recorded, never guessed.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from rater.normalize import insurer_id, rto_code_from_registration

from .identity import IDENTITY_FIELDS, check_identity
from rater.schemas import Citation, FuelType, PolicyFacts, PolicyType

from .evidence import LABELLED, check

FIELDS = (
    "insurer", "previous_insurer", "brand_new", "policy_type", "vehicle_category", "make", "model", "variant",
    "fuel", "cc", "mfg_year", "mfg_month", "registration_prefix", "rto_location", "rto_state", "ncb_percent",
    "od_premium", "tp_premium", "net_premium", "gross_premium", "policy_start", "issue_date", "od_term_years",
    "addons", "cpa_opted",
)
FieldName = Literal[FIELDS]                       # type: ignore[valid-type]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExtractedValue(_Strict):
    value: str | int | float | bool | list[str] | None
    page: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=300)
    label: str | None = Field(default=None, max_length=120)


class ExtractedField(_Strict):
    values: list[ExtractedValue] = Field(default_factory=list, max_length=10)
    note: str | None = Field(default=None, max_length=300)


class ExtractionResponse(_Strict):
    document_type: Literal["motor_policy", "other", "unclear"]
    fields: dict[FieldName, ExtractedField]
    warnings: list[str] = Field(default_factory=list, max_length=20)


def from_compact(d: dict) -> dict:
    """Compact model output {"t","f","n","w"} with values as [value, page, label, quote] -> ExtractionResponse
    input. Shape errors are left for Pydantic validation (and the repair round) to report."""
    fields: dict = {}
    for name, vals in (d.get("f") or {}).items():
        out = []
        if isinstance(vals, list) and len(vals) in (3, 4) and isinstance(vals[1], int) \
                and not isinstance(vals[0], (list, dict)) and isinstance(vals[-1], str):
            vals = [vals]                         # one flat [value, page, label, quote] instead of a list of them
        for v in vals if isinstance(vals, list) else [vals]:
            if isinstance(v, list) and len(v) == 4:
                out.append({"value": v[0], "page": v[1], "label": v[2], "quote": v[3]})
            elif isinstance(v, list) and len(v) == 3:
                out.append({"value": v[0], "page": v[1], "quote": v[2]})
            else:
                out.append(v)                     # invalid shape: validation reports it
        fields[name] = {"values": out}
    for name, note in (d.get("n") or {}).items():
        fields.setdefault(name, {"values": []})["note"] = note
    return {"document_type": d.get("t"), "fields": fields, "warnings": d.get("w") or []}


class ExtractionIssue(_Strict):
    field: str
    page: int | None = None
    detail: str


# --------------------------------------------------------------------------- value parsers

class ParseError(ValueError):
    pass


def _s(v, limit=120) -> str:
    if not isinstance(v, str) or not v.strip():
        raise ParseError("expected non-empty text")
    v = re.sub(r"\s+", " ", v.strip())
    if len(v) > limit:
        raise ParseError("text too long")
    return v


def _int(v, lo, hi) -> int:
    if isinstance(v, bool):
        raise ParseError("expected a number")
    m = re.fullmatch(r"\s*(\d+)\s*(?:cc|kw)?\s*", str(v), re.I)
    if not m or not lo <= int(m[1]) <= hi:
        raise ParseError(f"invalid value (expected {lo}..{hi})")
    return int(m[1])


def _money(v) -> Decimal:
    s = re.sub(r"(rs\.?|inr|₹|,|\s)", "", str(v), flags=re.I)
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ParseError("not an amount") from None
    if d < 0 or d > Decimal("100000000"):
        raise ParseError("amount out of range")
    return d


def _pct(v) -> Decimal:
    s = str(v).strip().rstrip("%").strip()
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ParseError("not a percentage") from None
    if not 0 <= d <= 65:
        raise ParseError("NCB outside 0..65%")
    return d


def _date(v) -> date:
    try:
        return datetime.strptime(str(v).strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ParseError("date must be ISO YYYY-MM-DD") from None


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    raise ParseError("expected true/false")


FUEL = {"petrol": FuelType.petrol, "gasoline": FuelType.petrol, "diesel": FuelType.diesel, "cng": FuelType.cng,
        "lpg": FuelType.lpg, "electric": FuelType.electric, "ev": FuelType.electric, "battery": FuelType.electric,
        "bev": FuelType.electric, "hybrid": FuelType.hybrid}
POLICY = {"comprehensive": PolicyType.comprehensive, "package": PolicyType.comprehensive,
          "saod": PolicyType.saod, "satp": PolicyType.satp}
CATEGORY = {"private_car", "two_wheeler", "commercial_vehicle", "other"}
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}


def _enum(table):
    def parse(v):
        key = str(v).strip().casefold()
        if key not in table:
            raise ParseError(f"unrecognised value (accepted: {sorted(table)})")
        return table[key]
    return parse


def _month(v):
    if isinstance(v, int) and 1 <= v <= 12:
        return v
    key = str(v).strip().casefold()[:3]
    if key in MONTHS:
        return MONTHS[key]
    return _int(v, 1, 12)


def _registration(v):
    s = _s(v, 20)
    if not rto_code_from_registration(s):
        raise ParseError("not a registration state + RTO prefix")
    return s


def addon_name(raw: str) -> str:
    """Canonical add-on name; the printed text stays in the citation. Drops product codes in parentheses (also
    truncated ones such as '(R...'), option suffixes ('- A. Purchase invoice value') and trailing punctuation."""
    s = re.sub(r"\s+", " ", raw).strip()
    s = re.sub(r"\s*\((?:[^)]*\)|[^)]*$)", "", s)                 # (IRDAN...), '(R...' cut off by the layout
    s = re.sub(r"\s+-\s+(?:[A-Z]\.\s.*|IRDAN.*|)$", "", s)        # '- A. Purchase invoice value', '- IRDAN…'
    return s.strip(" -:;,.") or re.sub(r"\s+", " ", raw).strip()


def _addons(v):
    if isinstance(v, str) and 0 < len(v) <= 120:
        v = [v]                                   # one add-on per value: merged per page below
    if not isinstance(v, list) or not all(isinstance(x, str) and 0 < len(x) <= 120 for x in v):
        raise ParseError("expected a list of add-on names")
    return [addon_name(x) for x in v]


def _category(v):
    key = str(v).strip().casefold()
    if key not in CATEGORY:
        raise ParseError(f"unrecognised vehicle category (accepted: {sorted(CATEGORY)})")
    return key


PARSERS = {
    "insurer": _s, "previous_insurer": _s, "make": _s, "model": _s, "variant": _s, "rto_location": _s,
    "rto_state": _s, "brand_new": _bool, "cpa_opted": _bool, "policy_type": _enum(POLICY),
    "vehicle_category": _category, "fuel": _enum(FUEL), "cc": lambda v: _int(v, 50, 10000),
    "mfg_year": lambda v: _int(v, 1950, date.today().year + 1), "mfg_month": _month,
    "registration_prefix": _registration, "ncb_percent": _pct, "od_premium": _money, "tp_premium": _money,
    "net_premium": _money, "gross_premium": _money, "policy_start": _date, "issue_date": _date,
    "od_term_years": lambda v: _int(v, 1, 5), "addons": _addons,
}
TARGET = {"registration_prefix": "registration_number"}       # response field -> PolicyFacts field


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().casefold()


def _alnum(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", s.casefold())


def _words_found(quote: str, text: str) -> float:
    """Share of the quote's words present in the page text (quotes may span several printed lines)."""
    words = [w for w in (_alnum(x) for x in re.split(r"[\s/|,;:]+", quote)) if len(w) >= 2]
    t = _alnum(text)
    return sum(w in t for w in words) / len(words) if words else 0.0


def _ocr_match(quote: str, ocr_text: str, contiguous: bool = False) -> str:
    """OCR drops/merges spaces and misreads characters: compare alphanumerics; exact -> medium (OCR itself is
    uncertain), long partial overlap -> medium, otherwise low (possible hallucination).

    contiguous=True is for HEADING evidence (the quote is its own label: a title such as '... Policy - Schedule').
    A heading is one printed string, so it must be present as one contiguous string in the page's OCR text: words
    that merely occur somewhere on a dense page ('private', 'car', 'liability', 'policy'...) prove nothing and would
    otherwise let a faint background watermark pass as a policy heading."""
    from difflib import SequenceMatcher
    q, t = _alnum(quote), _alnum(ocr_text)
    if not q:
        return "low"
    if q in t:
        return "medium"
    m = SequenceMatcher(None, q, t, autojunk=False).find_longest_match(0, len(q), 0, len(t))
    if contiguous:
        return "medium" if m.size >= max(4, 0.85 * len(q)) else "low"
    if m.size >= max(4, 0.6 * len(q)) or _words_found(quote, ocr_text) >= 0.8:
        return "medium"
    return "low"


CPA_LABEL = re.compile(r"\bcpa\b|compulsory\s+(?:p\.?\s?a\b|personal\s+accident)|owner[\s-]*driver|"
                       r"(?:personal\s+accident|\bp\.?\s?a\b)[^\n]{0,40}\bowner", re.I)
NOT_CPA = re.compile(r"passenger|paid\s+driver|unnamed|employee|deductible|cleaner|conductor|legal\s+liability|"
                     r"\bl\.\s*l\.", re.I)


def describes_cpa(label: str) -> bool:
    """The printed label must be the owner-driver compulsory PA cover (not passenger/paid-driver PA etc.)."""
    return bool(CPA_LABEL.search(label)) and not NOT_CPA.search(label)


def to_policy_facts(resp: ExtractionResponse, doc) -> tuple[PolicyFacts, list[ExtractionIssue]]:
    issues: list[ExtractionIssue] = []
    data: dict[str, Any] = {"document": doc.name}
    pages = {p.number: p for p in doc.pages}
    for name in FIELDS:
        f = resp.fields.get(name)
        if f is None:                     # omitted = not printed on the pages sent (normal when batching)
            continue
        evidence, levels, rejected = [], [], []
        for v in f.values:
            page = pages.get(v.page)
            if page is None:
                issues.append(ExtractionIssue(field=name, page=v.page, detail="cited page does not exist"))
                continue
            if v.value is None:
                continue
            try:
                value = PARSERS[name](v.value)
            except ParseError as e:
                issues.append(ExtractionIssue(field=name, page=v.page, detail=f"value rejected: {e}"))
                rejected.append(f"page {v.page}: {e}")
                continue
            if name in IDENTITY_FIELDS and isinstance(value, str) and (page.ocr_text or page.text):
                src_lines = [getattr(l, "text", str(l)) for l in (getattr(page, "lines", None) or [])] or \
                    (page.ocr_text or page.text or "").splitlines()
                verdict, new_value, why = check_identity(value, v.quote, src_lines,
                                                         "\n".join([page.ocr_text or "", page.text or ""]))
                if verdict == "rejected":
                    issues.append(ExtractionIssue(field=name, page=v.page, detail=f"value rejected: '{value}': {why}"))
                    rejected.append(f"page {v.page}: identity not printed exactly")
                    continue
                if verdict == "corrected":
                    issues.append(ExtractionIssue(field=name, page=v.page,
                                                  detail=f"value corrected to the printed text: {why}"))
                    value = new_value
            if name == "cpa_opted" and not describes_cpa(v.label or ""):
                # passenger / paid-driver / employee PA, deductibles and legal liability are not owner-driver CPA
                issues.append(ExtractionIssue(field=name, page=v.page, detail=f"value rejected: '{v.label}' does not "
                                              "describe compulsory personal accident cover for the owner-driver"))
                rejected.append(f"page {v.page}: not owner-driver CPA")
                continue
            if name in LABELLED and getattr(page, "lines", None):
                status, detail = check(v.label, v.quote, v.value, page.lines, name)
                if status == "not_associated":           # printed elsewhere: mis-attributed, never accepted
                    issues.append(ExtractionIssue(field=name, page=v.page, detail=f"value rejected: {detail}"))
                    rejected.append(f"page {v.page}: {detail}")
                    continue
                if status == "associated":
                    levels.append("high")
                else:
                    levels.append("low")
                    issues.append(ExtractionIssue(field=name, page=v.page, detail=detail))
            elif page.kind in ("text", "mixed") and page.text_chars:
                if _norm(v.quote) in _norm(page.text):
                    levels.append("high")
                else:
                    levels.append("low")
                    issues.append(ExtractionIssue(field=name, page=v.page,
                                                  detail="quote not found in the page text layer"))
            elif name == "addons" and value and v.label and not re.search(r"add[\s-]*on|cover", v.label, re.I):
                issues.append(ExtractionIssue(field=name, page=v.page, detail=f"value rejected: '{v.label}' is not "
                                                                              "an add-on cover list"))
                rejected.append(f"page {v.page}: not an add-on list")
                continue
            elif name == "addons" and isinstance(value, list) and (page.ocr_text or page.text):
                found = [a for a in value if _words_found(a, page.ocr_text or page.text) >= 0.8]
                levels.append("medium" if len(found) == len(value) else "low")
                if len(found) != len(value):
                    issues.append(ExtractionIssue(field=name, page=v.page, detail="add-ons not found in page text: "
                                                  f"{sorted(set(value) - set(found))}"))
            elif page.ocr_text:
                heading = not v.label or _alnum(v.label) == _alnum(v.quote)         # no separate printed field label
                if _ocr_match(v.quote, page.ocr_text, contiguous=heading) == "low":
                    # quote not on the page (e.g. read from a faint watermark): unsupported -> reject
                    issues.append(ExtractionIssue(field=name, page=v.page, detail="value rejected: quote not found "
                                                                                  "in local OCR text of the page"))
                    rejected.append(f"page {v.page}: quote not found on the page")
                    continue
                levels.append("medium")
            else:
                levels.append("medium")        # scanned page without OCR: quote cannot be checked locally
            evidence.append({"value": value, "citations": [Citation(
                source=doc.name, kind="policy", page=v.page, field=v.label, quote=v.quote)]})
        fact = {"values": evidence, "source": "extracted",
                "confidence": "low" if "low" in levels else "medium" if "medium" in levels else "high"}
        if not evidence and (f.note or rejected):
            fact["note"] = "; ".join(x for x in [f.note, *rejected] if x)[:300]
        data[TARGET.get(name, name)] = fact
    _merge_addons(data)
    _merge_contained_text(data)
    _merge_equivalent_text(data)
    _cross_checks(data, issues)
    _derive_rto_code(data)
    return PolicyFacts.model_validate(data), issues


def _derive_rto_code(data: dict) -> None:
    """Show the RTO code the engine derives from the printed registration ('GA-07' -> GA07) as a derived fact with the
    registration's citations. Only one unambiguous, valid code; never from an address; never over a printed code."""
    if (data.get("rto_code") or {}).get("values"):
        return
    regs = (data.get("registration_number") or {}).get("values") or []
    codes = {rto_code_from_registration(str(e["value"])) for e in regs}
    if len(codes) != 1 or None in codes:
        return
    code = codes.pop()
    data["rto_code"] = {"values": [{"value": code, "citations": [c for e in regs for c in e["citations"]]}],
                        "source": "derived", "confidence": data["registration_number"].get("confidence", "medium"),
                        "note": f"derived from the printed registration number ({', '.join(str(e['value']) for e in regs)})"}


EQUIVALENT_TEXT_FIELDS = ("rto_state", "rto_location", "make", "model", "variant", "insurer", "previous_insurer")


def _merge_equivalent_text(data: dict) -> None:
    """'UTTAR PRADESH' and 'Uttar Pradesh' (or extra spaces) are the same printed value: keep the first spelling with
    every citation instead of reporting a conflict. Values that differ in any other way remain separate (conflict)."""
    for f in EQUIVALENT_TEXT_FIELDS:
        fact = data.get(f)
        if not fact or len(fact["values"]) < 2:
            continue
        kept: dict = {}
        for e in fact["values"]:
            if not isinstance(e["value"], str):
                kept[id(e)] = dict(e)
                continue
            k = _norm(e["value"])
            if f in ("insurer", "previous_insurer"):
                # N3: spellings of one SUPPORTED insurer ('... COMPANY LIMITED' / '... CO.LTD.') are one fact (all
                # citations kept, first spelling shown); unknown insurers are compared by their exact text only
                iid = insurer_id(e["value"])
                k = k if iid is None or iid.startswith("other:") else "insurer:" + iid
            if k in kept:
                kept[k]["citations"] = kept[k]["citations"] + e["citations"]
            else:
                kept[k] = dict(e)
        fact["values"] = list(kept.values())


def _merge_contained_text(data: dict) -> None:
    """'Noida' and 'UTTAR PRADESH - Noida' are one fact printed more or less fully: keep the longer text and all
    citations instead of reporting a conflict."""
    for f in ("rto_location", "make", "model", "variant"):
        fact = data.get(f)
        if not fact or len(fact["values"]) < 2:
            continue
        vals = sorted(fact["values"], key=lambda e: -len(e["value"]))
        kept = []
        for e in vals:
            host = next((k for k in kept if _norm(e["value"]) in _norm(k["value"])), None)
            if host:
                host["citations"] = host["citations"] + e["citations"]
            else:
                kept.append(dict(e))
        fact["values"] = kept


def _merge_addons(data: dict) -> None:
    """Add-ons may arrive one per value: combine non-empty lists of the same page into one list (all citations
    kept), so that separate items are not mistaken for conflicting lists."""
    fact = data.get("addons")
    if not fact or len(fact["values"]) < 2:
        return
    by_page: dict = {}
    for e in fact["values"]:
        page = e["citations"][0].page
        tgt = by_page.setdefault(page, {"value": [], "citations": []})
        tgt["value"] += [a for a in e["value"] if a not in tgt["value"]]
        tgt["citations"] += e["citations"]
    fact["values"] = list(by_page.values())


def _cross_checks(data: dict, issues: list) -> None:
    """Deterministic consistency checks; inconsistent values are dropped (never replaced):
    a manufacture year after the policy start; a 'net premium' equal to the gross premium while OD + TP differ."""
    vals = lambda f: [e["value"] for e in data.get(f, {}).get("values", [])]
    od, tp, gross = vals("od_premium"), vals("tp_premium"), set(vals("gross_premium"))
    if len(od) == 1 and len(tp) == 1 and data.get("net_premium"):
        total = od[0] + tp[0]
        net = data["net_premium"]
        bad = [e for e in net["values"] if e["value"] in gross and abs(e["value"] - total) > 1]
        for e in bad:
            issues.append(ExtractionIssue(field="net_premium", detail=f"value rejected: {e['value']} equals the gross "
                                                                      f"premium but OD + TP = {total}"))
        net["values"] = [e for e in net["values"] if e not in bad]
        if bad and not net["values"]:
            net["note"] = "net premium inconsistent with OD + TP"
    starts = [e["value"] for e in data.get("policy_start", {}).get("values", [])]
    mfg = data.get("mfg_year")
    if starts and mfg:
        keep = [e for e in mfg["values"] if e["value"] <= max(starts).year]
        for e in mfg["values"]:
            if e not in keep:
                issues.append(ExtractionIssue(field="mfg_year", detail=f"value rejected: invalid manufacture year "
                                                                       f"{e['value']} is after the policy start"))
        if len(keep) != len(mfg["values"]):
            mfg["values"] = keep
            if not keep:
                mfg["note"] = "invalid manufacture year after the policy start"
