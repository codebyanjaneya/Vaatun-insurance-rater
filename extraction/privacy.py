"""Data minimisation for text sent to providers. Images are redacted by the local OCR step (extraction/localocr.py)."""
from __future__ import annotations

import re

_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]\b"), "[GSTIN]"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[PAN]"),
    (re.compile(r"\b[A-HJ-NPR-Z\d]{17}\b"), "[VIN]"),
    (re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b"), "[AADHAAR]"),
    (re.compile(r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b"), "[PHONE]"),
]
# Indian registration mark: keep the state + RTO prefix (rating fact), mask series and number.
_REG = re.compile(r"\b([A-Z]{2})([\s-]?)(\d{1,2})[\s-]?[A-Z]{1,3}(?:[\s-]?[A-Z]{1,2})?[\s-]?\d{1,4}\b")
_LONG_NUMBER = re.compile(r"(?<![\d.,])\d{9,}(?![\d.,])")        # policy / account / receipt numbers
# Text-layer pages have no line geometry (images are masked by box in localocr.py), so a postal address is masked by
# its label: the value on the same line and the lines that continue it, up to the next 'Label:' line or a blank one.
# Best effort, deliberately narrow; labels naming the insurer, broker or an office are company addresses, not personal.
_ADDRESS_LABEL = re.compile(r"(?i)\b(?:(?:communication|correspondence|permanent|residential|registered|insured'?s?|"
                            r"owner'?s?|customer|proposer|mailing|billing)\s+)?address(?:\s+of\s+the\s+\w+)?\s*[:\-]?")
_COMPANY_ADDRESS = re.compile(r"(?i)\b(insurer|insurance|broker|branch|office|company|intermediary|agent|dealer)\b")
_NEW_LABEL = re.compile(r"^\s*[A-Za-z][\w ./()&'-]{1,40}\s*:")
ADDRESS_CONTINUATION_LINES = 4
# Identifier values by label (the image path masks the same labels by box): engine / chassis / policy / proposal /
# receipt numbers, customer and account identifiers, bank codes, pin code and date of birth. The label stays and only
# the value token is replaced (on the same line, or the next non-empty line when the label stands alone).
_ID_LABEL = re.compile(
    r"(?i)\b(?:(?:engine|chassis)\s*(?:no|number)|(?:policy|proposal|receipt|invoice|certificate|covernote)\s*"
    r"(?:no|number)|customer\s*id|client\s*id|(?:bank\s+)?account\s*(?:no|number)|ifsc(?:\s*code)?|pin\s*code|"
    r"pincode|date\s+of\s+birth|dob)\b\.?\s*[:\-]?")
_ID_VALUE = re.compile(r"(\s*)\S+(?:\s*/\s*\S+)*")


def _mask_addresses(text: str) -> str:
    lines, out, i = text.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        m = _ADDRESS_LABEL.search(line)
        if not m or _COMPANY_ADDRESS.search(line[:m.start()]) or _COMPANY_ADDRESS.search(m[0]):
            out.append(line)
            i += 1
            continue
        out.append(line[:m.end()].rstrip() + " [ADDRESS]")      # the label stays, so the field is still visible
        i += 1
        taken = 0
        while i < len(lines) and taken < ADDRESS_CONTINUATION_LINES:
            nxt = lines[i]
            if not nxt.strip() or _NEW_LABEL.match(nxt):
                break
            taken += 1
            i += 1                                     # continuation of the address: dropped
    return "\n".join(out)


def _mask_ids(text: str) -> str:
    lines = text.split("\n")
    for i, line in enumerate(lines):
        m = _ID_LABEL.search(line)
        if not m:
            continue
        if line[m.end():].strip():
            lines[i] = line[:m.end()] + _ID_VALUE.sub(r"\1[ID]", line[m.end():], count=1)
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j < len(lines) and not _NEW_LABEL.match(lines[j]) and not _ID_LABEL.search(lines[j]):
            lines[j] = _ID_VALUE.sub(r"\1[ID]", lines[j], count=1)
    return "\n".join(lines)


def redact(text: str, names=()) -> str:
    for n in names:                    # names found elsewhere in the document (spaces may be dropped by OCR)
        text = re.sub(r"\s*".join(map(re.escape, n)), "[NAME]", text, flags=re.I)
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    text = _REG.sub(lambda m: f"{m[1]}{m[2]}{m[3]} [REG-SUFFIX]", text)
    text = _mask_addresses(text)
    text = _mask_ids(text)
    return _LONG_NUMBER.sub("[NUMBER]", text)


def log_safe(doc) -> dict:
    """Metadata that may be logged: no text, no file name."""
    return {"sha256": doc.sha256[:12], "pages": doc.page_count,
            "kinds": [p.kind for p in doc.pages]}
