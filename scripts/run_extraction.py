"""Run REAL extraction (Groq) on sample PDFs with local redaction, save results and score them against the
hand-verified fixture facts. Sends redacted page images to Groq: run only with approval.

Usage: python scripts/run_extraction.py pvt-car-satp-go-digit [more names | all]
Output: docs/extraction-results/<name>.json and a printed accuracy table.
"""
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(Path(__file__).parent)]
from _env import load_env  # noqa: E402

load_env()
from conftest import SAMPLES, load_facts  # noqa: E402
from extraction import analyze_pdf  # noqa: E402
from extraction.recovery import GUIDANCE as RECOVERABLE  # noqa: E402  (fields with a recovery definition)
from extraction.provider import create_provider  # noqa: E402
from rater import rate_policy  # noqa: E402
from rater.normalize import fmt_pct, insurer_id, rto_code_from_registration  # noqa: E402
from rater.registry import BUNDLE_DIR  # noqa: E402

FIELDS = ["insurer", "previous_insurer", "policy_type", "vehicle_category", "make", "model", "fuel", "cc", "mfg_year",
          "mfg_month", "registration_number", "rto_location", "ncb_percent", "od_premium", "tp_premium",
          "net_premium", "gross_premium", "policy_start", "issue_date", "addons", "cpa_opted", "brand_new"]


def norm(field, v):
    if field == "registration_number":
        return rto_code_from_registration(v)
    if field in ("insurer", "previous_insurer"):
        return insurer_id(v)
    if isinstance(v, str):
        return " ".join(v.casefold().replace(".", "").split())
    if isinstance(v, list):
        return tuple(sorted(norm(field, x) for x in v))
    return float(v) if hasattr(v, "as_tuple") else v


def model_equivalent(got_models, got_variants, want_models) -> bool:
    """A verified model printed as one string ("KWID 1.0 RXT O") equals an extraction that split it into model
    ("KWID") + variant ("1.0 RXT O"). Only exact token-sequence equality counts; nothing is fuzzily matched."""
    want = {norm("model", m) for m in want_models}
    combos = {norm("model", f"{m} {v}") for m in got_models for v in got_variants} | {norm("model", m) for m in got_models}
    return bool(want) and want <= combos


def score(got, want):
    rows = []
    for f in FIELDS:
        g = {norm(f, e.value): {c.page for c in e.citations} for e in getattr(got, f).values}
        w = {norm(f, e.value): {c.page for c in e.citations} for e in getattr(want, f).values}
        if not w and not g:
            status = "absent (both)"
        elif not g:
            status = "MISSING"
        elif not w:
            status = "EXTRA (not in verified facts)"
        elif set(g) == set(w):
            status = "correct" + ("" if all(g[k] & w[k] for k in g) else " (page differs)")
        elif set(g) & set(w):
            status = "PARTIAL"
        elif f == "model" and model_equivalent([e.value for e in got.model.values], [e.value for e in got.variant.values],
                                               [e.value for e in want.model.values]):
            status = "correct (model + variant)"
        else:
            status = "WRONG"
        rows.append((f, status, sorted(map(str, g)), sorted(map(str, w))))
    return rows


def main(names):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    provider = create_provider("groq")
    out_dir = ROOT / "docs" / "extraction-results"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in names:
        pdf = BUNDLE_DIR / "sample-policies" / f"{name}.pdf"
        r = analyze_pdf(pdf.read_bytes(), f"{name}.pdf", provider, recover_fields=tuple(RECOVERABLE))
        target = out_dir / f"{name}.json"
        complete = r.status == "rated" and r.extraction and r.extraction.status == "ok"
        try:
            old = json.loads(target.read_text(encoding="utf-8"))
            old_complete = old.get("status") == "rated" and (old.get("extraction") or {}).get("status") == "ok"
        except (OSError, ValueError):
            old_complete = False
        if old_complete and not complete:
            # never replace a complete artifact with an incomplete one: keep the new result alongside
            target = out_dir / f"{name}.incomplete.json"
            print(f"  (kept the complete artifact; incomplete result written to {target.name})")
        target.write_text(r.model_dump_json(indent=2), encoding="utf-8")
        u = r.extraction.usage if r.extraction else None
        print(f"\n=== {name}: {r.status} {r.error or ''}")
        if u:
            print(f"pages {u.pages_sent}/{u.pages_total} sent, images {u.images_sent}, batches {u.batches}, "
                  f"calls {u.api_calls} (+{u.failed_calls} failed), tokens in {u.input_tokens} out {u.output_tokens},"
                  f" est cost ${u.est_cost_usd:.4f}, OCR {u.ocr_seconds}s, provider {u.provider_seconds}s, "
                  f"total {u.total_seconds}s, redactions {sum(p.redactions for p in r.extraction.pages)}")
        if r.status != "rated":
            continue
        for f, status, g, w in score(r.facts, load_facts(name)):
            print(f"  {f:20s} {status:32s} got={g} verified={w}")
        exp = rate_policy(load_facts(name))
        print(f"  RATING extracted: {r.rating.status.value} OD {fmt_pct(r.rating.od.rate_pct)} "
              f"TP {fmt_pct(r.rating.tp.rate_pct)} | from verified facts: {exp.status.value} "
              f"OD {fmt_pct(exp.od.rate_pct)} TP {fmt_pct(exp.tp.rate_pct)}")
        for i in r.extraction.issues:
            print(f"  issue: {i.field} p{i.page}: {i.detail}")


if __name__ == "__main__":
    args = sys.argv[1:] or ["pvt-car-satp-go-digit"]
    main(SAMPLES if args == ["all"] else args)
