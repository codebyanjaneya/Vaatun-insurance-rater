"""Targeted recovery of missing fields after the primary extraction.

For each requested field that ended up with NO accepted value, the pages whose local text mentions the field's label
vocabulary (evidence.FIELD_VOCAB) are re-asked for just those fields, with a precise definition of each field.
Everything else is the primary path: the same redacted page images, the same response parsing, and the same
to_policy_facts validation (quote verification, label-value association, CPA label rule) decides what is kept.

Recovery has its own version and its own checkpoint keys, so it never invalidates primary checkpoints. It only adds
values for fields that had none; it never replaces or removes existing evidence (conflicts stay conflicts).
"""
from __future__ import annotations

import dataclasses
import hashlib
import logging
import re

from .evidence import FIELD_VOCAB
from .prompt import TextPart, build_request
from .response import TARGET, ExtractedField
from .provider import (RETRYABLE, ProviderError, ProviderQuotaExhausted, ProviderRequestTooLarge, ProviderResult)

log = logging.getLogger("extraction.recovery")
SUPPLEMENT_VERSION = "supp-2026-11-29.1"
MAX_PAGES_PER_FIELD = 2

# Field definitions for the supplementary request: general meaning, never document-specific answers.
GUIDANCE = {
    "net_premium": (
        "net_premium = the total premium BEFORE taxes (GST/IGST/CGST/SGST), i.e. the sum the taxes are calculated on. "
        "Typical labels: 'Net Premium', 'Total Package Premium', 'Total Premium (before tax)', 'Taxable Value', "
        "'Premium excl. GST'. Never return an amount labelled payable, final, gross, or including GST/taxes. "
        "Return it only if such a pre-tax total is printed; do not add amounts up yourself."),
    "cpa_opted": (
        "cpa_opted = whether compulsory personal accident (PA) cover for the OWNER-DRIVER is included. Use only a row "
        "or statement about the owner-driver (not passengers, paid driver, unnamed persons or employees). Return true "
        "if a premium or sum insured is printed for owner-driver PA, or the document states it is included. Return "
        "false only if the document explicitly states it is not opted, excluded or not applicable, and quote that "
        "statement. If the owner-driver row is blank or shows only '-' / '--' without any explanation, return no "
        "value (a dash alone is not evidence)."),
    "registration_prefix": (
        "registration_prefix = the vehicle registration number exactly as printed, including the state code and the "
        "RTO number at its start (for example two letters, two digits, then any printed series and number). Use the "
        "row labelled registration number / vehicle number. Return it only if the state code and RTO number are "
        "legible; some characters may be masked for privacy, which is fine. If it is not legible, return no value."),
}


def _candidate_pages(doc, field: str) -> list[int]:
    """Sent pages (redacted image or text layer available) ranked by how often the field's labels appear."""
    vocab = FIELD_VOCAB.get(field)
    if not vocab:
        return []
    scored = []
    for p in doc.pages:
        if not (p.png or p.kind == "text"):
            continue                              # unsent pages have no redacted image: never send them now
        hits = len(re.findall(vocab, f"{p.ocr_text}\n{p.text}", re.I))
        if hits:
            scored.append((hits, p.number))
    return [n for _, n in sorted(scored, key=lambda x: (-x[0], x[1]))[:MAX_PAGES_PER_FIELD]]


def _key(doc, provider, page: int, fields: list[str], req) -> str:
    h = hashlib.sha256()
    for part in (SUPPLEMENT_VERSION, doc.sha256, provider.name, provider.model, page, ",".join(fields)):
        h.update(str(part).encode())
    if tag := getattr(provider, "cache_tag", None):
        h.update(tag.encode())
    for part in req.parts:
        h.update(getattr(part, "png", None) or getattr(part, "text", "").encode())
    return "supp-" + h.hexdigest()[:36]


def recover_missing(doc, provider, merged, facts, fields, *, store=None, usage=None, timeout_s=120, sleep=None):
    """Returns (new merged response or None, list of notes). Stops quietly on quota exhaustion or provider errors;
    whatever was already extracted is kept."""
    from .pipeline import parse_response             # local import: pipeline imports this module lazily
    missing = [f for f in fields if f in GUIDANCE and facts is not None and not getattr(facts, TARGET.get(f, f)).values]
    if not missing:
        return None, []
    plan: dict[int, list[str]] = {}
    for f in missing:
        for n in _candidate_pages(doc, f):
            plan.setdefault(n, []).append(f)
    notes, added = [], {}
    for page, fs in sorted(plan.items()):
        req = build_request(doc, pages=[page], fields=fs)
        guidance = " ".join(GUIDANCE[f] for f in fs)
        if req.parts and isinstance(req.parts[0], TextPart):
            req.parts[0] = dataclasses.replace(req.parts[0], text=req.parts[0].text + " FIELD DEFINITIONS: " + guidance)
        req.prompt_version = SUPPLEMENT_VERSION
        key = _key(doc, provider, page, fs, req)
        text = store.load(key) if store else None
        if text is None:
            try:
                try:
                    out = provider.complete(req, timeout_s=timeout_s)
                except ProviderError as e:
                    if usage is not None:            # a failed request can still be billed (paid providers)
                        usage.failed_calls += 1
                        usage.est_cost_usd = round(usage.est_cost_usd + e.cost_usd, 6)
                    raise
            except ProviderQuotaExhausted as e:
                notes.append(f"recovery stopped: provider quota exhausted ({str(e)[:120]})")
                break
            except ProviderRequestTooLarge:
                notes.append(f"recovery skipped page {page}: request too large")
                continue
            except RETRYABLE as e:
                notes.append(f"recovery skipped page {page}: {type(e).__name__}")
                continue
            except ProviderError as e:
                notes.append(f"recovery stopped: {type(e).__name__}")
                break
            res = out if isinstance(out, ProviderResult) else ProviderResult(text=out)
            if usage is not None:
                usage.api_calls += 1
                usage.input_tokens += res.input_tokens
                usage.output_tokens += res.output_tokens
                usage.est_cost_usd = round(usage.est_cost_usd + res.cost_usd, 6)
            text = res.text
        try:
            resp = parse_response(text)
        except Exception:
            notes.append(f"recovery page {page}: malformed response ignored")
            continue
        if store:
            store.save(key, resp.model_dump_json())
        for name in fs:
            f = resp.fields.get(name)
            vals = [v for v in (f.values if f else []) if v.page == page]
            if vals:
                added.setdefault(name, []).extend(vals)
        notes.append(f"recovery asked page {page} for {', '.join(fs)} ({provider.model})")
    if not added:
        return None, notes
    fields_out = dict(merged.fields)
    for name, vals in added.items():
        cur = fields_out.get(name)
        # the field has no ACCEPTED value (checked above); earlier proposals stay and are re-validated alongside
        keep = list(cur.values) if cur is not None else []
        merged_vals = (keep + vals)[:10]
        fields_out[name] = cur.model_copy(update={"values": merged_vals}) if cur is not None else ExtractedField(values=merged_vals)
    notes.append(f"recovery proposed values for: {', '.join(sorted(added))} (validated like primary extraction)")
    return merged.model_copy(update={"fields": fields_out}), notes
