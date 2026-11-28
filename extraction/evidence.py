"""Label–value association check (local, deterministic).

A model value for a labelled field is accepted with high confidence only if, on the cited page, the printed label
and the printed value are found together: in the same line, in the nearest box to the right on the same row,
directly below the label, or continuing onto the next line of that cell. If both are printed on the page but not
together, the value is rejected as mis-attributed (e.g. 'Year of Regn. 2019' returned as manufacture year).
Geometry comes from local OCR (scanned pages) or the PDF text layer (text pages); nothing is sent anywhere.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

# fields whose value must sit next to a printed label
LABELLED = {"previous_insurer", "make", "model", "variant", "fuel", "cc", "mfg_year", "mfg_month",
            "registration_prefix", "rto_location", "rto_state", "ncb_percent", "od_premium", "tp_premium",
            "net_premium", "gross_premium", "policy_start", "issue_date", "od_term_years", "cpa_opted"}


def norm(s) -> str:
    return re.sub(r"[^0-9a-z]", "", str(s).casefold())


def _glyph(text: str) -> bool:
    """Boxes that carry no value: currency/unit glyphs and punctuation such as '(₹)', '( )', ':'."""
    n = norm(text)
    return n in ("", "rs", "inr") or (len(n) == 1 and not n.isdigit())


def _same_row(a, b) -> bool:
    return abs((a.y0 + a.y1) - (b.y0 + b.y1)) / 2 < max(a.h, 1) * 0.6


def _row_right(ln, lines):
    row = sorted((o for o in lines if o is not ln and o.x0 > ln.x1 - 5 and _same_row(ln, o)), key=lambda o: o.x0)
    return next((o for o in row if not _glyph(o.text)), None)


def _row_left(ln, lines):
    row = sorted((o for o in lines if o is not ln and o.x1 < ln.x0 + 5 and _same_row(ln, o)), key=lambda o: -o.x1)
    return next((o for o in row if not _glyph(o.text)), None)


def _below(ln, lines, n=2):
    out, cur = [], ln
    for _ in range(n):
        cand = [o for o in lines if o is not cur and o.y0 >= cur.y1 - 2 and o.y0 - cur.y1 <= 1.6 * max(cur.h, 1)
                and o.x0 < cur.x1 + 5 and o.x1 > cur.x0 - 5]
        if not cand:
            break
        cur = min(cand, key=lambda o: (o.y0, abs(o.x0 - ln.x0)))
        out.append(cur)
    return out


def _above(ln, lines):
    cand = [o for o in lines if o is not ln and o.y1 <= ln.y0 + 2 and ln.y0 - o.y1 <= 1.6 * max(ln.h, 1)
            and o.x0 < ln.x1 + 5 and o.x1 > ln.x0 - 5]
    return [max(cand, key=lambda o: o.y1)] if cand else []


def _label_lines(label: str, lines):
    nl = norm(label)
    if len(nl) < 2:
        return []
    hits = []
    for i, ln in enumerate(lines):
        t = norm(ln.text)
        right = _row_right(ln, lines)
        if nl in t:
            hits.append((ln, t.split(nl, 1)[1]))           # remainder of the line after the label
        elif right and t and nl.startswith(t) and nl in t + norm(right.text):
            hits.append((right, (t + norm(right.text)).split(nl, 1)[1]))   # label printed across two boxes
        elif len(nl) >= 6 and SequenceMatcher(None, nl, t).ratio() >= 0.85:
            hits.append((ln, ""))
        else:                                               # label wrapped onto two lines ("Seating / Capacity")
            nxt = _below(ln, lines, 1)
            if nxt and nl in t + norm(nxt[0].text) and t and nl.startswith(t[: max(2, len(t) // 2)]):
                hits.append((nxt[0], ""))
    return hits


MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _date_forms(value) -> list[str]:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(value))
    if not m:
        return []
    y, mo, d = m[1], int(m[2]), int(m[3])
    mon = MONTHS[mo - 1]
    return [f"{d:02d}{mon}{y}", f"{d}{mon}{y}", f"{d:02d}{mo:02d}{y}", f"{d}{mo}{y}", f"{d:02d}{mon}{y[2:]}",
            f"{d:02d}{mo:02d}{y[2:]}", f"{y}{mo:02d}{d:02d}"]


def value_candidates(quote: str, label: str | None, value) -> list[str]:
    """Printed forms of the value: the quote without the label (whole and first token), printed date forms, and
    the value itself."""
    nq, nl = norm(quote), norm(label or "")
    out = []
    if nl and nl in nq:
        out += [nq.split(nl, 1)[1], nq.replace(nl, "", 1)]
        rest_words = re.split(r"\s+", re.sub(re.escape(label or ""), "", quote, count=1, flags=re.I).strip())
        if rest_words and len(norm(rest_words[0])) >= 4:
            out.append(norm(rest_words[0]))                  # e.g. '25-Mar-2026' of '25-Mar-2026 00:00:01'
    else:
        out.append(nq)
    out += _date_forms(value)
    if not isinstance(value, (list, bool)) and value is not None:
        v = str(value)
        out.append(norm(v[:-3] if re.fullmatch(r"\d+\.00", v) else v))
        out.append(norm(v))
    return [c for c in dict.fromkeys(out) if len(c) >= 1]


# What a printed label must look like to own a value of each field (case-insensitive). Used to decide WHICH field a
# printed value belongs to, independently of the label the model claimed.
FIELD_VOCAB = {
    "previous_insurer": r"previous|prev\b|expir|name of (?:the )?insurer",
    "make": r"\bmake\b|manufacturer(?! *year)",
    "model": r"model|variant",
    "variant": r"variant|model",
    "fuel": r"fuel",
    "cc": r"cubic|\bcc\b|capacity",
    "mfg_year": r"mfg|manufactur|make year|year of make",
    "mfg_month": r"mfg|manufactur",
    "registration_prefix": r"regist(?!.*date)|\breg\b|vehicle no|registration no",
    "rto_location": r"\brto\b|registering|authority|location",
    "rto_state": r"state|\brto\b",
    "ncb_percent": r"ncb|no claim|bonus",
    "od_premium": r"own damage|\bod\b|section i\b",
    "tp_premium": r"liability|third|\btp\b|section ii|net premium",
    "net_premium": r"\bnet\b|package premium|taxable|before",
    "gross_premium": r"gross|final|payable|total (?:policy )?premium|including|premium amount",
    "policy_start": r"period|from|valid|start|inception|commence",
    "issue_date": r"issu|invoice date|receipt date|\bdate\b",
    "od_term_years": r"term|year",
    "cpa_opted": r"\bpa\b|personal accident|\bcpa\b|owner.?driver",
}
# labels of facts that are NOT the field being checked (e.g. a registration year offered as manufacture year)
OTHER_FIELD = {"mfg_year": r"regn|registration|issu|expir|inception|period",
               "mfg_month": r"regn|registration|issu|expir",
               "od_premium": r"liability|third|\btp\b|gst|tax",
               "tp_premium": r"own damage|\bod\b|gst|tax",
               "policy_start": r"expir|issu|regn|registration|previous|\bprev\b|prior",
               "issue_date": r"expir|regn|registration|from|period",
               "ncb_percent": r"previous|prior|preceding|consecutive|allowed under|slab"}
# values printed inside a previous-policy section describe the OLD policy, not this one
PREVIOUS_SECTION = re.compile(r"previous\s*(?:year\s*)?(?:policy|insurance|insurer)|prev\.?\s*policy|expiring policy",
                              re.I)
THIS_POLICY_FIELDS = {"policy_start", "issue_date", "ncb_percent", "od_premium", "tp_premium", "net_premium",
                      "gross_premium", "cpa_opted"}


def _in_previous_section(vl, lines) -> bool:
    if PREVIOUS_SECTION.search(vl.text):
        return True
    h = max(vl.h, 1)
    return any(PREVIOUS_SECTION.search(o.text) for o in lines
               if o is not vl and o.y1 <= vl.y0 + 2 and vl.y0 - o.y1 <= 3 * h and o.x0 < vl.x1 + 5)


def _owners(vl, lines, cands) -> list:
    """Printed labels that own a value line: its own text before the value, the nearest label to its left, the first
    box of its row, and the line above it."""
    t = norm(vl.text)
    out = []
    for c in cands:
        if c and len(c) >= 2 and c in t:
            prefix = vl.text[: max(0, len(vl.text) * t.index(c) // max(len(t), 1))]
            if re.search(r"[A-Za-z]{3}", prefix):
                out.append(prefix)
                out.append(vl.text)       # label text around the value ('Deduct 25 % for NCB')
            break
    left = _row_left(vl, lines)
    if left:
        out.append(left.text)
    row = sorted((o for o in lines if _same_row(vl, o) and o.x1 <= vl.x0 + 5 and not _glyph(o.text)),
                 key=lambda o: o.x0)
    if row:
        out.append(row[0].text)
    out += [o.text for o in _above(vl, lines)]
    return [o for o in out if re.search(r"[A-Za-z]{3}", o)]


FALSY = {"", "na", "nil", "no", "notopted", "notapplicable", "none"}
TRUTHY = {"yes", "y", "opted", "included", "covered"}
# fields that change the geography or the vehicle age (and so the rate): without proven ownership they are rejected
STRICT = {"rto_state", "mfg_year", "mfg_month"}


def _bool_check(label, value, lines) -> tuple[str, str] | None:
    """True/false fields: the printed value next to the label is '--'/'NA'/'No' or 'Yes'/an amount."""
    for ln, rest in _label_lines(label or "", lines):
        right = _row_right(ln, lines)
        texts = [rest, norm(right.text) if right else ""]
        if value is False and any(t in FALSY for t in texts) and (right is None or norm(right.text) in FALSY):
            return "associated", f"'{label}' printed as not opted"
        if value is True and any(t in TRUTHY or re.fullmatch(r"\d+(00)?", t or "x") for t in texts):
            return "associated", f"'{label}' printed as opted"
    return None


# grouped labels ('Make / Model / Variant  MARUTI / ZEN ESTILO / LXI CNG'): the value must sit in its own field's slot
SLOT_VOCAB = {"make": r"\bmake\b|manufacturer", "model": r"\bmodel\b", "variant": r"\bvariant\b",
              "fuel": r"\bfuel\b", "cc": r"\bcc\b|cubic|capacity"}


def slot_check(label: str | None, quote: str | None, value, field: str | None) -> bool | None:
    """True/False when a grouped label and its grouped values line up one-to-one; None when it cannot be told
    (single label, or label/value counts differ) - then the ordinary association rules decide."""
    rx = SLOT_VOCAB.get(field or "")
    parts = [x.strip() for x in re.split(r"\s*/\s*", label or "") if x.strip()]
    if not rx or len(parts) < 2 or not quote:
        return None
    slots = [i for i, x in enumerate(parts) if re.search(rx, x, re.I)]
    m = re.match(r"\s*" + r"\s*/\s*".join(map(re.escape, parts)) + r"\s*[:\-]?\s*", quote, re.I)
    if len(slots) != 1 or not m:
        return None
    values = [x.strip() for x in quote[m.end():].split("/")]
    if len(values) != len(parts):
        return None
    return norm(str(value)) == norm(values[slots[0]])


def check(label: str | None, quote: str, value, lines, field: str | None = None) -> tuple[str, str]:
    """-> (status, detail). status: associated | not_associated (value belongs to another field, or a STRICT field
    without proven ownership: reject) | value_not_adjacent | label_not_found | value_not_found (kept, low confidence)
    | unchecked."""
    if slot_check(label, quote, value, field) is False:
        return "not_associated", f"grouped label '{label}': the value is not in the '{field}' position"
    status, detail = _check(label, quote, value, lines, field)
    if status == "value_not_adjacent":
        # label and value both printed but apart (e.g. a slab table under a header): unsupported -> reject
        return "not_associated", detail
    if field in STRICT and status not in ("associated", "unchecked", "not_associated"):
        return "not_associated", f"{detail}; '{field}' changes the rating, so it needs a proven label"
    return status, detail


def _check(label, quote, value, lines, field):
    if not lines:
        return "unchecked", "no local geometry for this page"
    if isinstance(value, bool) and (b := _bool_check(label, value, lines)):
        return b
    cands = value_candidates(quote, label, value)
    vocab, other = FIELD_VOCAB.get(field or ""), OTHER_FIELD.get(field or "")
    value_lines = [o for o in lines if any(c and len(c) >= 2 and c in norm(o.text) for c in cands)]
    if vocab:
        if field in THIS_POLICY_FIELDS and value_lines and all(_in_previous_section(vl, lines) for vl in value_lines):
            return "not_associated", "value is printed in a previous-policy section, not for this policy"
        for vl in value_lines:
            owners = _owners(vl, lines, cands)           # nearest first: own box prefix / left / row start / above
            nearest = owners[0] if owners else ""
            if other and re.search(other, nearest, re.I):
                # precise conflict list (e.g. 'Year of Regn.' as manufacture year, 'allowed under previous policy'
                # as this policy's NCB): the conflict wins even if the label also mentions the field
                return "not_associated", f"value is printed next to a different field's label ('{nearest[:40]}')"
            if any(re.search(vocab, o, re.I) and not (other and re.search(other, o, re.I)) for o in owners):
                return "associated", f"value printed under a '{field}' label ('{nearest[:40]}')"
    if not label:
        return ("value_not_found", "value not found on the cited page") if not value_lines else \
            ("label_not_found", "no printed label given with the value")
    if vocab and not re.search(vocab, label, re.I):
        # the model's own label must describe the field ('Type of Cover' is not evidence for CPA)
        return "not_associated", f"label '{label}' does not describe '{field}'"
    hits = _label_lines(label, lines)
    for ln, rest in hits:
        right = _row_right(ln, lines)
        below = _below(ln, lines)
        texts = [rest, norm(right.text) if right else "", *(norm(b.text) for b in below)]
        if right:
            texts.append(norm(right.text) + "".join(norm(b.text) for b in _below(right, lines)))
        if below:
            texts.append("".join(norm(b.text) for b in below))
        if any(c and c in t for c in cands for t in texts if t):
            return "associated", f"value found next to label '{label}'"
    if hits and value_lines:
        return "value_not_adjacent", f"label '{label}' and the value are printed, but not adjacent"
    if not hits:
        return "label_not_found", f"label '{label}' not found on the cited page"
    return "value_not_found", "value not found on the cited page"
