"""Exact evidence for identity facts (insurer, previous insurer, make, model).

A model value for these fields must appear on the cited page exactly, after case / whitespace / punctuation
normalization. If it does not, it may be corrected ONLY to a unique near-identical text on the line the model quoted
(the source it says it read); the correction is recorded. Otherwise the proposal is rejected and the fact stays
missing (or conflicting) - an unknown insurer is never mapped to the nearest supported one.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

IDENTITY_FIELDS = ("insurer", "previous_insurer", "make", "model")
MIN_SIMILARITY = 0.85          # one OCR/model slip in a short name ('I20' vs '120', 'Digi' vs 'Digit')


def norm(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", str(s).casefold())


def _best_line(quote: str, lines: list[str]) -> str | None:
    """The page line the model quoted (normalized containment or high similarity)."""
    q = norm(quote)
    if not q:
        return None
    scored = []
    for ln in lines:
        n = norm(ln)
        if q in n or n in q:
            scored.append((1.0, ln))
        else:
            scored.append((_partial(q, n), ln))
    best = max(scored, default=(0, None))
    return best[1] if best[0] >= MIN_SIMILARITY else None


def _partial(q: str, n: str) -> float:
    """Best similarity of q against any same-length window of n (a quote is usually part of a printed line)."""
    if len(n) <= len(q):
        return SequenceMatcher(None, q, n).ratio()
    return max(SequenceMatcher(None, q, n[i:i + len(q)]).ratio() for i in range(len(n) - len(q) + 1))


def _candidates(value: str, line: str) -> set[str]:
    """The printed text on the source line most similar to the value. Sub-phrases of the same printed text are not
    rivals; two DIFFERENT texts tying for the best similarity are (returned together -> ambiguous)."""
    words = line.split()
    target = norm(value)
    k = max(1, len(str(value).split()))
    found = {}
    for size in {k - 1, k, k + 1} - {0}:
        for i in range(0, len(words) - size + 1):
            gram = " ".join(words[i:i + size]).strip(" :;,.-")
            g = norm(gram)
            r = SequenceMatcher(None, target, g).ratio() if g else 0
            if r >= MIN_SIMILARITY:
                found.setdefault(g, (r, gram))
    if not found:
        return set()
    best = max(r for r, _ in found.values())
    return {gram for r, gram in found.values() if r >= best - 1e-9}


def check_identity(value: str, quote: str | None, page_lines: list[str], page_text: str):
    """Returns ("ok", value, None) | ("corrected", new_value, reason) | ("rejected", None, reason)."""
    if norm(value) and norm(value) in norm(page_text):
        return "ok", value, None
    line = _best_line(quote or value, page_lines)
    if line is None:
        return "rejected", None, "value is not printed on the cited page and no quoted source line was found"
    cands = _candidates(value, line)
    if len(cands) == 1:
        new = next(iter(cands))
        return "corrected", new, (f"model value '{value}' is not printed; the quoted line prints '{new}' "
                                  f"(unique near-identical text, similarity >= {MIN_SIMILARITY})")
    if len(cands) > 1:
        return "rejected", None, f"value not printed; several different near matches on the quoted line {sorted(cands)}"
    return "rejected", None, "value is not printed on the cited page (no exact or unique near-identical text)"
