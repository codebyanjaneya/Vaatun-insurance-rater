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


def redact(text: str, names=()) -> str:
    for n in names:                    # names found elsewhere in the document (spaces may be dropped by OCR)
        text = re.sub(r"\s*".join(map(re.escape, n)), "[NAME]", text, flags=re.I)
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    text = _REG.sub(lambda m: f"{m[1]}{m[2]}{m[3]} [REG-SUFFIX]", text)
    return _LONG_NUMBER.sub("[NUMBER]", text)


def log_safe(doc) -> dict:
    """Metadata that may be logged: no text, no file name."""
    return {"sha256": doc.sha256[:12], "pages": doc.page_count,
            "kinds": [p.kind for p in doc.pages]}
