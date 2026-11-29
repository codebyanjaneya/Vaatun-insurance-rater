"""Local OCR (RapidOCR, ONNX, CPU) used before anything leaves the machine:

1. image redaction — personal data is painted black; light-gray watermark ink outside horizontal text is erased;
2. page triage — pages with no rating facts (wordings, T&C) are not sent;
3. quote verification — model quotes on scanned pages are checked against local OCR text.

Redaction is heuristic (patterns, field labels, layout, contrast), not a guarantee (see docs/ARCHITECTURE.md, privacy boundaries).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .privacy import _PATTERNS, _REG


@dataclass
class OcrLine:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def h(self):
        return self.y1 - self.y0


@dataclass
class PageScan:
    lines: list[OcrLine]
    text: str                                    # raw OCR text (local only)
    masks: list[tuple[str, tuple[int, int, int, int]]] = field(default_factory=list)
    png: bytes | None = None                     # redacted image
    triage_hits: list[str] = field(default_factory=list)
    erased_px: int = 0                           # watermark pixels whitened
    img: np.ndarray | None = None                # decoded original (local only)


# default: the performance cores of the development machine, but never more threads than the host has CPUs (the 2-vCPU
# production instance was oversubscribed with 4)
OCR_THREADS = int(os.environ.get("RATER_OCR_THREADS") or min(4, os.cpu_count() or 4))
OCR_BATCH = int(os.environ.get("RATER_OCR_BATCH", "8"))
OCR_ARENA = os.environ.get("RATER_OCR_ARENA", "shrink")         # "1" | "0" | "shrink"
OCR_VERSION = f"rapidocr-v3-noangle-b{OCR_BATCH}"        # cache key component: change when OCR output may change


@lru_cache(maxsize=1)
def _engine():
    """RapidOCR with explicitly sized ONNX Runtime sessions. The default thread pool used every logical core of a
    hybrid P/E-core CPU and was 3–7x slower and erratic (measured during development)."""
    import onnxruntime as ort
    import rapidocr_onnxruntime
    from rapidocr_onnxruntime import RapidOCR
    eng = RapidOCR()      # constructor kwargs are broken in this release; tune attributes instead
    eng.use_angle_cls = False                    # rendered policy pages are upright; halves the time
    eng.text_recognizer.rec_batch_num = OCR_BATCH
    models = Path(rapidocr_onnxruntime.__file__).parent / "models"
    so = ort.SessionOptions()
    so.intra_op_num_threads, so.inter_op_num_threads = OCR_THREADS, 1
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    # the CPU arena keeps the largest page's intermediate tensors allocated for the whole process (memory):
    # "1" keep it, "0" no arena, "shrink" keep it within a run and release it after every run
    so.enable_cpu_mem_arena = so.enable_mem_pattern = OCR_ARENA != "0"
    for wrapper, name in ((eng.text_recognizer.session, "ch_PP-OCRv3_rec_infer.onnx"),
                          (eng.text_detector.infer, "ch_PP-OCRv3_det_infer.onnx")):
        if (models / name).exists():
            sess = ort.InferenceSession(str(models / name), so, providers=["CPUExecutionProvider"])
            wrapper.session = _ShrinkingSession(sess, ort) if OCR_ARENA == "shrink" else sess
    return eng


class _ShrinkingSession:
    """Passes ONNX Runtime's arena-shrinkage run option on every run (same results, memory returned after a run)."""

    def __init__(self, sess, ort):
        self._sess = sess
        self._opts = ort.RunOptions()
        self._opts.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")

    def run(self, output_names, input_feed, run_options=None):
        return self._sess.run(output_names, input_feed, run_options or self._opts)

    def __getattr__(self, name):
        return getattr(self._sess, name)


_MEM_CACHE: dict[str, list[OcrLine]] = {}


def _cache_file(key: str) -> Path | None:
    d = os.environ.get("RATER_OCR_CACHE_DIR")     # opt-in: cached OCR text contains personal data
    return Path(d) / f"{key}.json" if d else None


def decode(png: bytes) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)


def ocr(png: bytes) -> tuple[np.ndarray, list[OcrLine]]:
    """OCR lines for a page image, reused by image hash (in memory; on disk only if RATER_OCR_CACHE_DIR is set)."""
    img = decode(png)
    key = hashlib.sha256(png).hexdigest()[:32] + "-" + OCR_VERSION
    if key in _MEM_CACHE:
        return img, [OcrLine(**vars(l)) for l in _MEM_CACHE[key]]
    f = _cache_file(key)
    if f and f.exists():
        lines = [OcrLine(**x) for x in json.loads(f.read_text(encoding="utf-8"))]
    else:
        result, _ = _engine()(img)
        lines = []
        for box, text, _score in result or []:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            lines.append(OcrLine(str(text), float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))))
        lines.sort(key=lambda l: (round(l.y0 / 8), l.x0))
        if f:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps([vars(l) for l in lines]), encoding="utf-8")
    if len(_MEM_CACHE) > 256:
        _MEM_CACHE.clear()
    _MEM_CACHE[key] = lines
    return img, [OcrLine(**vars(l)) for l in lines]


# --------------------------------------------------------------------------- what counts as personal data

NAME_LABEL = (r"insured(?:'s)?\s*name|name\s+of\s+(?:the\s+)?(?:insured|proposer|nominee|owner|appointee|payer)|"
              r"proposer(?:\s*name)?|nominee(?:\s*name)?|registered\s+owner|policy\s*holder|payer\s*name|name")
# OCR often glues words together ("CommunicationAddress", "Payer NameRajesh"): a label may start at a word
# boundary or at a lower->upper case join, and must not continue with a lower-case letter.
_B = r"(?:\b|(?-i:(?<=[a-z])(?=[A-Z])))"
_E = r"(?-i:(?![a-z]))"
PII_LABEL = re.compile(
    rf"{_B}({NAME_LABEL}|(?:communication\s*)?address|mobile|phone|contact\s*(?:no|number)|tel|e-?mail(?:\s*id)?|"
    r"chassis|engine\s*(?:no|number)|aadhaa?r|pan\b|gstin|date\s+of\s+birth|dob|"
    r"(?:bank\s+)?account|ifsc|cheque|signature|pin\s*code|pincode|"
    r"(?:policy|proposal|receipt|invoice|certificate|covernote)\s*(?:no|number)|customer\s*id|client\s*id)"
    rf"{_E}", re.I)
IS_NAME_LABEL = re.compile(rf"{_B}({NAME_LABEL}){_E}", re.I)
# Insurer / intermediary / vehicle wording keeps its value: insurer names are rating facts. Company names of the
# insured are NOT exempt (they are policyholder data).
NOT_PERSONAL = re.compile(r"insurer|insurance|broker|partner|intermediar|agent|make|model|variant|bank name|product|plan|"
                          r"branch|office", re.I)


def _exempt(text: str, lab) -> bool:
    """Only the label's own surroundings decide (OCR may merge two columns into one line)."""
    return bool(NOT_PERSONAL.search(text[max(0, lab.start() - 25): lab.end() + 20]))
# title then a dot or a space ("Mr.SANDEEP" occurs when OCR drops spaces; "DRIVER" must not match "Dr")
HONORIFIC = re.compile(r"\b(?i:Mr|Mrs|Ms|Miss|Dr|Shri|Smt|Kumari|M/s)(?:\.\s*|\s+)([A-Z][\w.&]*(?:\s+[A-Z][\w.&]*){0,4})")
SALUTATION = re.compile(r"\bDear\s+(?:(?i:Mr|Mrs|Ms|Dr|Sir|Madam)\.?\s+)?([A-Z][\w.]*(?:\s+[A-Z][\w.]*){0,3})")
ADDRESS_LINE = re.compile(r"(pin\s*code|pincode)\s*[:\-]?\s*\d{6}|[A-Za-z,]\s*[-,]\s*\d{6}\b|\b\d{6}\s*,?\s*india\b",
                          re.I)
MONTH_DIGITS = re.compile(r"(?i)\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s*[-/]\s*\d{6}")
# Field labels that start the next column (bound an address block).
FIELD_LABEL = re.compile(r"\b(make|model|vehicle|registration|partner|policy|period|rto|proposal|tax\s+invoice|"
                         r"issuing|insurer|details|premium|idv)\b", re.I)
# Identifiers: 8+ chars of capitals/digits with at least 4 digits (policy, proposal, receipt, chassis, engine
# numbers). OCR often drops spaces, so model names ("SANTRONEW/1.1MT") must not qualify.
ID_TOKEN = re.compile(r"\b(?=(?:[A-Z/\-]*\d){4})(?=[A-Z0-9/\-]*[A-Z0-9]{8})[A-Z0-9/\-]{8,}\b")
LONG_DIGITS = re.compile(r"(?<![\d.,])\d{9,}(?![\d.,])")     # no \b: OCR glues numbers to words
DATE = re.compile(r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b")
NAME_STOP = {"NA", "NIL", "N/A", "--", "SELF"}


def _spans(text: str, names: tuple[str, ...] = ()) -> list[tuple[int, int, str]]:
    """Character spans of a line to mask, with the reason."""
    spans: list[tuple[int, int, str]] = []
    keep = [(m.start(), m.end()) for m in DATE.finditer(text)]
    regs = []
    for m in _REG.finditer(text):                       # keep 'UP16' / 'HR-26', mask series + number
        keep.append((m.start(), m.start(3) + len(m[3])))
        regs.append((m.start(), m.end()))
        spans.append((m.start(3) + len(m[3]), m.end(), "registration suffix"))
    for pat, label in _PATTERNS:
        spans += [(m.start(), m.end(), label.strip("[]").lower()) for m in pat.finditer(text)]
    spans += [(m.start(), m.end(), "long number") for m in LONG_DIGITS.finditer(text)]
    for m in ID_TOKEN.finditer(text):
        s, e = m.start(), m.end()
        if any(rs <= s and e <= re_ for rs, re_ in regs):   # registration handled above (with prefix slack)
            continue
        for ks, ke in keep:                             # never swallow a kept registration prefix or a date
            if ks <= s < ke:
                s = ke
            if s < ks < e:
                e = ks
        if e - s >= 6:
            spans.append((s, e, "identifier"))
    spans += [(m.start(), m.end(), "name") for m in HONORIFIC.finditer(text)]
    spans += [(m.start(1), m.end(1), "name") for m in SALUTATION.finditer(text)]
    for n in names:                                     # names found elsewhere in the document
        m = re.search(r"\s*".join(map(re.escape, n)), text, re.I)
        if m:
            spans.append((m.start(), m.end(), "known name"))
    m_addr = ADDRESS_LINE.search(text)
    # OCR glues dates to times ('18-Mar-2026 00:00' -> 'Mar-202600'): six digits right after a month name are a date,
    # not a PIN code, so such a line is not an address (over-redaction would hide policy dates)
    if m_addr and not MONTH_DIGITS.search(text[max(0, m_addr.start() - 12):m_addr.end()]):
        spans.append((0, len(text), "address"))
    lab = PII_LABEL.search(text)
    if lab and not _exempt(text, lab):
        spans.append((lab.end(), len(text), f"value of '{lab[0].strip()}'"))
    return spans


def _right_value(ln: OcrLine, lines: list[OcrLine]) -> OcrLine | None:
    row = [o for o in lines if o is not ln and o.x0 > ln.x1 - 2
           and abs((o.y0 + o.y1) - (ln.y0 + ln.y1)) / 2 < ln.h * 0.6]
    return min(row, key=lambda o: o.x0) if row else None


FORM_WORDS = {"details", "detail", "mobile", "number", "no", "nominee", "name", "names", "of", "the", "with",
              "insured", "address", "email", "id", "contact", "relationship", "percentage", "claim", "amount",
              "bank", "account", "date", "birth", "age", "appointee", "minor", "person", "authorized", "present",
              "permanent", "required", "same", "as", "if", "is", "not", "policy", "holder", "owner", "proposer",
              "registered", "vehicle", "and", "for", "to", "in", "nil", "na", "self", "signature", "payer", "full", "s",
              "proposal", "form", "transcript", "letter", "declare", "persons", "listed", "insurance", "general",
              "company", "limited", "liability", "only", "communication", "location", "second", "hand", "new",
              "used", "father", "mother", "spouse", "son", "daughter", "wife", "husband"}


# Safety guard only (never a rating input): words of Indian general-insurer brands. A candidate "name" containing
# one is rejected, so an insurer name can never be masked as if it were a policyholder.
INSURER_TOKENS = {"tata", "aig", "hdfc", "ergo", "reliance", "digit", "icici", "lombard", "bajaj", "allianz",
                  "oriental", "united", "national", "sbi", "kotak", "iffco", "tokio", "royal", "sundaram",
                  "cholamandalam", "chola", "future", "generali", "liberty", "magma", "raheja", "acko", "navi", "zuno",
                  "edelweiss", "shriram", "universal", "sompo", "insurer", "insurance"}


def _next_row(ln: OcrLine, lines: list[OcrLine]) -> list[OcrLine]:
    """Lines of the row directly below (header-then-values tables)."""
    h = max(ln.h, 1)
    cand = [o for o in lines if o is not ln and ln.y1 - 2 <= o.y0 <= ln.y1 + 2 * h]
    if not cand:
        return []
    top = min(o.y0 for o in cand)
    return [o for o in cand if o.y0 - top < 0.6 * h]


def _clean_name(s: str, titled: bool = False, strict: bool = False) -> str | None:
    """Accept only text shaped like a person/company name: >= 2 alphabetic words, no form vocabulary
    (table headers such as 'Name of | Mobile | number' must not become 'names')."""
    s = re.sub(r"^[\s:.\-]+|[\s:.\-]+$", "", s)
    if not s[:1].isupper():                         # names start with a capital ('abilyOnyPohe' is OCR noise)
        return None
    if strict and not re.fullmatch(r"[A-Za-z][A-Za-z .]*", s):   # bare table cells: letters/spaces/dots only
        return None
    words = re.findall(r"[A-Za-z][A-Za-z.&'/]*", s)
    if len(words) == 1:            # OCR-merged run ("SANDEEPYADAV", "RohanSharma"): split on capitals if possible
        words = re.findall(r"[A-Z][a-z]+|[A-Z]{2,}(?![a-z])", words[0]) if re.fullmatch(r"[A-Za-z]+", words[0]) \
            else words
    # a title ('Mr.', 'M/s', 'Dear') is strong evidence: one long word suffices there
    if len(words) < (1 if titled else 2) or sum(c.isdigit() for c in s) > 2 or s.upper() in NAME_STOP:
        return None
    if any(w.strip(".").lower() in FORM_WORDS | INSURER_TOKENS for w in words):
        return None                 # form vocabulary, or an insurer brand (insurer names are rating facts)
    return re.sub(r"\s+", "", s) if len(re.sub(r"[^A-Za-z]", "", s)) >= 5 else None


def collect_names(lines: list[OcrLine]) -> set[str]:
    """Policyholder / nominee / payer names stated with a label, honorific or salutation (spaces removed)."""
    found = set()
    for ln in lines:
        for m in list(HONORIFIC.finditer(ln.text)) + list(SALUTATION.finditer(ln.text)):
            found.add(_clean_name(m[1], titled=True))
        lab = IS_NAME_LABEL.search(ln.text)
        if lab and not _exempt(ln.text, lab):
            rest = ln.text[lab.end():]
            v = _right_value(ln, lines)
            if _clean_name(rest):
                found.add(_clean_name(rest))
            elif v and not NOT_PERSONAL.search(v.text) and _clean_name(v.text):
                found.add(_clean_name(v.text))
            else:                                   # header-then-values table: look in the next row
                found.update(_clean_name(o.text, strict=True) for o in _next_row(ln, lines)
                             if not NOT_PERSONAL.search(o.text))
    return {n for n in found if n}


def _box(o: OcrLine, pad=2) -> tuple[int, int, int, int]:
    return int(o.x0) - pad, int(o.y0) - pad, int(o.x1) + pad, int(o.y1) + pad


def _is_field(text: str) -> bool:
    return bool(FIELD_LABEL.search(text) or triage(text) or re.search(r"insur|broker", text, re.I))


def _block_below(ln: OcrLine, lines: list[OcrLine], n: int = 4) -> list[OcrLine]:
    """An addressee block: the lines directly under a name, in the same column, until a field label appears.
    (Schedules often print 'M/S X LTD.' followed by the address with no 'Address' label.)"""
    out, cur = [], ln
    for _ in range(n):
        cand = [o for o in lines if o is not cur and o not in out and 0 <= o.y0 - cur.y0 and
                o.y0 - cur.y1 <= 1.2 * max(cur.h, 1) and o.x0 < ln.x1 and o.x1 > ln.x0 - 10]
        if not cand:
            break
        row_y = min(o.y0 for o in cand)
        row = [o for o in cand if o.y0 - row_y < 0.6 * max(cur.h, 1)]
        if any(_is_field(o.text) for o in row):
            break
        out += row
        cur = min(row, key=lambda o: o.x0)
    return out


def _snap_to_gap(img, ln: OcrLine, x_est: float, cw: float) -> float | None:
    """Where a kept registration prefix ('UP78') really ends: the lowest-ink column near the interpolated position.

    The estimate (line width / character count) drifts with proportional fonts and with the OCR engine's box
    geometry, which clipped 'UP78' to 'UP7' on the production server. The ink between the last prefix glyph and the
    first series glyph is minimal, so the mask is started there. Returns None when no image is available or no
    clear gap exists (the caller then keeps the interpolated estimate)."""
    if img is None or cw <= 0:
        return None
    h, w = img.shape[:2]
    y0, y1 = max(int(ln.y0), 0), min(int(ln.y1) + 1, h)
    # Search mostly to the right of the estimate: interpolation under-estimates the width of the prefix, and a mask
    # that starts too far left clips it. A gap to the LEFT of the estimate (e.g. between the two digits of 'HR-26')
    # is never the prefix boundary, so only a small allowance is made on that side.
    lo, hi = max(int(x_est - 0.15 * cw), 0), min(int(x_est + 0.8 * cw) + 1, w)
    if y1 <= y0 or hi - lo < 4:
        return None
    crop = img[y0:y1, lo:hi]
    gray = crop if crop.ndim == 2 else crop.mean(axis=2)
    ink = (255.0 - gray).clip(min=0).sum(axis=0)             # darkness per column (light-gray print included)
    if ink.max() <= 0:
        return None
    if ink.min() > 0.35 * float(np.median(ink)):
        return None                                           # glyphs touch: no trustworthy gap
    quiet = np.flatnonzero(ink <= ink.min() + 0.05 * ink.max())
    best = int(quiet[np.argmin(np.abs(quiet + lo - x_est))])  # of the quietest columns, the one nearest the estimate
    return float(lo + best)


def find_masks(lines: list[OcrLine], names=(), width: float | None = None, img=None):
    masks = []
    names = tuple(sorted(names))
    width = width or max((l.x1 for l in lines), default=0) + 50
    for ln in lines:
        n = max(len(ln.text), 1)
        cw = (ln.x1 - ln.x0) / n
        for s, e, why in _spans(ln.text, names):
            if e <= s:
                continue
            # x positions are interpolated from character index; leave one character of slack after a kept
            # registration prefix so 'UP78' is never clipped to 'UP7'
            # (a space always separates prefix and series, so a third of a character protects the prefix while the
            # series' first character is still covered; a full character left it visible with proportional fonts)
            x0 = ln.x0 + cw * s + (0.3 * cw if why == "registration suffix" else 0)
            if why == "registration suffix":
                snapped = _snap_to_gap(img, ln, ln.x0 + cw * s, cw)
                if snapped is not None:
                    x0 = snapped
            if why.startswith("value of"):
                x0 -= 0.5 * cw          # OCR-merged 'Name:TESTPERSON': interpolation drifts right; covering ':' is harmless
            x1 = ln.x0 + cw * e
            if why in ("name", "known name"):
                # synthetic/overprinted documents can carry offset duplicate copies of a name that OCR reads only
                # once: widen name masks by ~one line vertically and 60% of their width sideways
                dx, dy = 0.6 * (x1 - x0), 1.2 * max(ln.h, 1)
                masks.append((why, (int(x0 - dx), int(ln.y0 - dy), int(x1 + dx), int(ln.y1 + dy))))
            else:
                # no left padding on a registration suffix: it would cut into the kept prefix ('UP78' -> 'UP7')
                pad_l = 0 if why == "registration suffix" else 2
                masks.append((why, (int(x0) - pad_l, int(ln.y0) - 2, int(x1) + 2, int(ln.y1) + 2)))
        if any(why in ("name", "known name") for _, _, why in _spans(ln.text, names)):
            masks += [("address under name", _box(o)) for o in _block_below(ln, lines)]
        lab = PII_LABEL.search(ln.text)
        if not lab or _exempt(ln.text, lab):
            continue
        if lab.end() >= len(ln.text.rstrip(" :.-")) - 1:       # label stands alone: value is the box to the right
            v = _right_value(ln, lines)
            if v and not NOT_PERSONAL.search(v.text):
                masks.append((f"value of '{lab[0].strip()}'", _box(v)))
        if "address" in lab[0].lower():
            # the whole address block: lines around the label, from the label's column up to the next column's
            # field label (cells are often taller than their label, so look above too)
            band = [o for o in lines if o is not ln and ln.y0 - 3 * ln.h <= o.y1 and o.y0 <= ln.y1 + 5 * ln.h]
            nxt = [o.x0 for o in band if o.x0 > ln.x1 + 40 and FIELD_LABEL.search(o.text)]
            right = min(nxt) if nxt else width
            for o in band:
                if not (ln.x0 - 10 <= o.x0 < right) or re.search(r"insur|broker", o.text, re.I):
                    continue
                if FIELD_LABEL.search(o.text) or triage(o.text) or (PII_LABEL.search(o.text) and
                                                                    "address" not in o.text.lower()):
                    continue        # another field (its own rules apply) — never erase rating facts
                masks.append(("address block", _box(o)))
    masks += _address_column_masks(lines)
    return masks


ADDRESS_ANYWHERE = re.compile(r"address", re.I)          # also OCR-glued headers: 'AddressforCommunication'
ADDRESS_COMPANY = re.compile(r"insurer|insurance|broker|branch|office|intermediar|partner|company|agent|dealer|"
                             r"e-?mail|web", re.I)
ADDRESS_ROWS_BELOW = 6                                      # header heights searched below for its values
ADDRESS_ALIGN_PX = 30                                       # a value starts under the left edge of its header


def _address_column_masks(lines: list[OcrLine]) -> list:
    """Form layouts put an address under a column header ('Address for Communication') or beside a label; OCR often
    glues the header words together, so the word-boundary label rule misses it and the VALUES stay readable. Mask the
    consecutive lines that start under such a header (same left edge), except rating facts, labels and numbering."""
    out = []
    for ln in lines:
        if not ADDRESS_ANYWHERE.search(ln.text) or ADDRESS_COMPANY.search(ln.text) or len(ln.text) > 60:
            continue
        below = sorted((o for o in lines if o is not ln and abs(o.x0 - ln.x0) <= ADDRESS_ALIGN_PX
                        and ln.y1 - 2 <= o.y0 <= ln.y1 + ADDRESS_ROWS_BELOW * max(ln.h, 12)), key=lambda o: o.y0)
        last = ln
        for o in below:
            if o.y0 - last.y1 > 2.5 * max(ln.h, 12):          # a gap: the address block has ended
                break
            if (FIELD_LABEL.search(o.text) or triage(o.text) or PII_LABEL.search(o.text)
                    or ADDRESS_ANYWHERE.search(o.text) or o.text.rstrip().endswith(":") or len(o.text.strip()) <= 3
                    or ADDRESS_COMPANY.search(o.text)):
                break                                          # a rating fact, the next field's label, numbering...
            out.append(("address column", _box(o)))
            last = o
    return out


def _bar_regions(img, lines: list[OcrLine]) -> list[tuple[int, int, int, int]]:
    """1-D barcodes: regions dominated by vertical bar edges that contain NO recognised text line (so this can
    never hide a rating fact). OpenCV's barcode detector misses the printed policy barcodes."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gx = cv2.convertScaleAbs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=-1))
    gy = cv2.convertScaleAbs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=-1))
    grad = cv2.blur(cv2.subtract(gx, gy), (9, 9))
    _, th = cv2.threshold(grad, 200, 255, cv2.THRESH_BINARY)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (21, 7)))
    th = cv2.dilate(cv2.erode(th, None, iterations=3), None, iterations=3)
    out = []
    for c in cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        if w < 80 or h < 15 or w < 2 * h:
            continue
        if any(o.x0 < x + w and o.x1 > x and o.y0 < y + h and o.y1 > y for o in lines):
            continue                                    # contains recognised text: not a barcode
        out.append((x - 4, y - 4, x + w + 4, y + h + 4))
    return out


def _codes(img) -> list[tuple[int, int, int, int]]:
    """QR codes and barcodes encode policy numbers; mask them."""
    out = []
    for det in (cv2.QRCodeDetector, getattr(cv2, "QRCodeDetectorAruco", None)):
        if det is None:
            continue
        try:
            ok, pts = det().detectMulti(img)
            if ok and pts is not None:
                out += [tuple(int(v) for v in (p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()))
                        for p in pts]
        except cv2.error:
            pass
    try:
        ok, pts = cv2.barcode.BarcodeDetector().detect(img)[:2]
        if ok and pts is not None:
            out += [tuple(int(v) for v in (p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max())) for p in pts]
    except (cv2.error, AttributeError):
        pass
    return [(x0 - 4, y0 - 4, x1 + 4, y1 + 4) for x0, y0, x1, y1 in out]


# --------------------------------------------------------------------------- watermark erasure

WM_OUTSIDE = 180        # outside text boxes: whiten unsaturated pixels lighter than this
WM_INSIDE = 185         # inside dark-text boxes: whiten unsaturated pixels lighter than this
WM_SATURATION = 30      # colourful pixels (logos, banners) are left alone


def erase_watermarks(img: np.ndarray, lines: list[OcrLine]) -> int:
    """Faint, unsaturated ink that is not part of a recognised horizontal text line is watermark/background:
    whiten it. Inside lines printed in dark ink, whiten only very light strokes crossing them. Lines printed in
    light ink (e.g. replaced synthetic values) are left untouched, so no recognised text is erased."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    sat = (img.max(axis=2).astype(np.int16) - img.min(axis=2).astype(np.int16))
    grayish = sat < WM_SATURATION
    protect = np.zeros(g.shape, bool)
    dark_box = np.zeros(g.shape, bool)
    for o in lines:
        x0, y0, x1, y1 = (max(int(v), 0) for v in _box(o, 3))
        protect[y0:y1, x0:x1] = True
        ink = g[y0:y1, x0:x1][g[y0:y1, x0:x1] < 245]
        if ink.size and np.percentile(ink, 10) < 120:
            dark_box[y0:y1, x0:x1] = True
    erase = grayish & (((~protect) & (g >= WM_OUTSIDE) & (g < 250)) |
                       (dark_box & (g >= WM_INSIDE) & (g < 250)))
    img[erase] = 255
    return int(erase.sum())


# --------------------------------------------------------------------------- triage

TRIAGE_TERMS = {
    "registration": r"regist(?:ration|ering)\s*(?:no|number|mark|authority)",
    "cc": r"cubic\s*capacity|\bcc\s*/|\bcc\b",
    "fuel": r"fuel\s*type",
    "manufacture": r"manufactur|mfg",
    "rto": r"\brto\b",
    "ncb": r"no\s*claim\s*bonus|\bncb\b",
    "previous policy": r"previous\s*(?:policy|insur)",
    "premium": r"(?:total|net|gross|liability|own\s*damage|od|tp)\s*premium|premium\s*(?:summary|details)",
    "make/model": r"\bmake\b|\bmodel\b",
    "period": r"period\s*of\s*(?:insurance|policy)|valid\s*(?:from|till)",
    "idv": r"\bidv\b|insured'?s?\s*declared\s*value",
}
TRIAGE_MIN_HITS = 2


def triage(text: str) -> list[str]:
    return [k for k, p in TRIAGE_TERMS.items() if re.search(p, text, re.I)]


# --------------------------------------------------------------------------- page / document entry points

def scan(png: bytes) -> PageScan:
    """OCR only (no redaction yet): redaction needs names collected from the whole document."""
    img, lines = ocr(png)
    text = "\n".join(l.text for l in lines)
    return PageScan(lines=lines, text=text, triage_hits=triage(text), img=img)


def redact(sc: PageScan, names=()) -> PageScan:
    img = sc.img.copy()
    sc.erased_px = erase_watermarks(img, sc.lines)
    sc.masks = (find_masks(sc.lines, names, img.shape[1], sc.img) + [("qr/barcode", b) for b in _codes(sc.img)]
                + [("barcode", b) for b in _bar_regions(sc.img, sc.lines)])
    for _, (x0, y0, x1, y1) in sc.masks:
        cv2.rectangle(img, (max(x0, 0), max(y0, 0)), (x1, y1), (0, 0, 0), thickness=-1)
    ok, buf = cv2.imencode(".png", img)
    sc.png = buf.tobytes() if ok else None
    return sc


def scan_page(png: bytes, names=()) -> PageScan:
    """Single-page convenience: OCR + redaction using names found on this page only."""
    sc = scan(png)
    return redact(sc, set(names) | collect_names(sc.lines))
