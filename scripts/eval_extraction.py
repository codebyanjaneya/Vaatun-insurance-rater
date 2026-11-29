"""Provider evaluation: Groq baseline vs Anthropic configurations on the four supplied samples and the two synthetic
unseen PDFs, scored against independently verified facts (tests/fixtures/policies, runtime/unseen-test/facts).

  python scripts/eval_extraction.py --dry-run                    # no calls: plan, request counts, cost reservations
  python scripts/eval_extraction.py --config haiku-json [...]    # LIVE (paid): only with owner approval
  python scripts/eval_extraction.py --baseline                   # score the saved Groq artifacts (no calls)

Live runs need ANTHROPIC_API_KEY, ANTHROPIC_BUDGET_USD and ANTHROPIC_DOC_BUDGET_USD in a git-ignored env file
(RATER_ENV_FILE). Every request is reserved in the ledger first; each configuration has its own ledger scope and
its own checkpoints (runtime/eval/checkpoints), so a re-run never pays twice for a finished request and the hybrid
configuration reuses the Haiku primary results. Results: runtime/eval/<config>/<doc>.json + summary (private).
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT), str(Path(__file__).parent)]   # tests/conftest, not the root one
from _env import load_env  # noqa: E402

load_env()
from conftest import SAMPLES, _fact, load_facts  # noqa: E402
from extraction import analyze_pdf  # noqa: E402
from extraction.anthropic_provider import AnthropicProvider  # noqa: E402
from extraction.document import load_pdf  # noqa: E402
from extraction.ledger import Ledger  # noqa: E402
from extraction.pipeline import FileCheckpoints, plan_batches, prepare  # noqa: E402
from extraction.prompt import build_request  # noqa: E402
from extraction.recovery import GUIDANCE as RECOVERABLE  # noqa: E402
from rater import rate_policy  # noqa: E402
from rater.normalize import fmt_pct  # noqa: E402
from rater.registry import BUNDLE_DIR  # noqa: E402
from rater.schemas import PolicyFacts  # noqa: E402
from run_extraction import score  # noqa: E402

UNSEEN = ["synthetic-unseen-go-digit-goa", "synthetic-unseen-go-digit-goa-nofuel"]
OUT = ROOT / "runtime" / "eval"
CRITICAL = {"insurer", "policy_type", "vehicle_category", "make", "model", "fuel", "cc", "mfg_year",
            "registration_number", "rto_location", "ncb_percent", "od_premium", "tp_premium", "net_premium",
            "policy_start", "cpa_opted"}
# config -> (primary model, mode, recovery model); recovery fields = those with a recovery definition
CONFIGS = {
    "haiku-json": ("claude-haiku-5-5", "json", "claude-haiku-5-5"),
    "haiku-schema": ("claude-haiku-5-5", "schema", "claude-haiku-5-5"),
    "sonnet-json": ("claude-sonnet-5-5", "json", "claude-sonnet-5-5"),
    "sonnet-schema": ("claude-sonnet-5-5", "schema", "claude-sonnet-5-5"),
    "haiku-json+sonnet-recovery": ("claude-haiku-5-5", "json", "claude-sonnet-5-5"),
    "haiku-schema+sonnet-recovery": ("claude-haiku-5-5", "schema", "claude-sonnet-5-5"),
}


def pdf_path(name):
    return (ROOT / "runtime" / "unseen-test" / f"{name}.pdf") if name in UNSEEN else \
        BUNDLE_DIR / "sample-policies" / f"{name}.pdf"


def truth(name) -> PolicyFacts:
    if name not in UNSEEN:
        return load_facts(name)
    raw = json.loads((ROOT / "runtime" / "unseen-test" / "facts" / f"{name}.json").read_text(encoding="utf-8"))
    return PolicyFacts.model_validate({"document": raw["document"],
                                       **{k: _fact(raw["document"], v) for k, v in raw["facts"].items()}})


def metrics(name, r) -> dict:
    want = truth(name)
    exp = rate_policy(want)
    m = {"doc": name, "status": r.status}
    if r.extraction:
        u = r.extraction.usage
        m.update(calls=u.api_calls, failed=u.failed_calls, cached=u.cached_calls, input_tokens=u.input_tokens,
                 output_tokens=u.output_tokens, cost_usd=u.est_cost_usd, seconds=u.total_seconds,
                 provider_seconds=u.provider_seconds, images=u.images_sent,
                 rejected_evidence=len(r.extraction.issues), recovery=r.extraction.recovery)
    if r.status != "rated":
        return m
    rows = score(r.facts, want)
    count = lambda pred, only=None: sum(1 for f, s, *_ in rows if pred(s) and (only is None or f in only))  # noqa
    m["fields"] = {f: s for f, s, *_ in rows}
    m["correct"] = count(lambda s: s.startswith("correct"))
    m["correct_critical"] = count(lambda s: s.startswith("correct"), CRITICAL)
    m["page_differs"] = count(lambda s: "page differs" in s)
    m["missing"] = count(lambda s: s == "MISSING")
    m["wrong_or_partial"] = count(lambda s: s in ("WRONG", "PARTIAL"))
    m["unsupported_extra"] = count(lambda s: s.startswith("EXTRA"))
    m["scored_fields"] = count(lambda s: s != "absent (both)")
    m["rating"] = f"{r.rating.status.value} OD {fmt_pct(r.rating.od.rate_pct)} TP {fmt_pct(r.rating.tp.rate_pct)}"
    m["rating_expected"] = f"{exp.status.value} OD {fmt_pct(exp.od.rate_pct)} TP {fmt_pct(exp.tp.rate_pct)}"
    m["rating_match"] = m["rating"] == m["rating_expected"]
    return m


def dry_run(names, args):
    """Plans every primary request exactly as a live run would (local OCR, triage, redaction, batching) and prints
    the ledger reservation per request. Nothing is sent; no key needed."""
    led = Ledger(OUT / "dry-run-ledger.jsonl", 1e9, 1e9, run="dry")
    total = {}
    for name in names:
        doc = load_pdf(pdf_path(name).read_bytes(), f"{name}.pdf")
        selected, _ = prepare(doc, "redact", True)
        for model in ("claude-haiku-5-5", "claude-sonnet-5-5"):
            for mode in ("json", "schema"):
                p = AnthropicProvider(None, model, led, client=object(), mode=mode, max_images=args.max_images,
                                      max_image_px=args.max_image_px, max_output_tokens=args.max_output_tokens)
                batches = plan_batches(doc, selected, p)
                est = [p._content(build_request(doc, pages=b))[1] for b in batches]
                reserve = sum(p.price(e, p.max_output_tokens) for e in est)
                likely = sum(p.price(e / 1.15, args.likely_output) for e in est)
                key = f"{model}/{mode}"
                t = total.setdefault(key, [0, 0, 0.0, 0.0])
                t[0] += len(batches)
                t[1] += sum(est)
                t[2] += reserve
                t[3] += likely
                if mode == "json":
                    print(f"{name:40s} {model:18s} pages {selected} -> {len(batches)} request(s), "
                          f"est input {sum(est)} tok, reservation ${reserve:.4f}, likely ${likely:.4f}")
    print("\nper configuration (primary pass only; recovery adds at most 2 pages per missing recoverable field):")
    for k, (n, tin, res, likely) in total.items():
        print(f"  {k:26s} requests {n:3d}  est input {tin:7d} tok  max reservation ${res:.3f}  "
              f"likely (~{args.likely_output} output tok/request) ${likely:.3f}")


def run(config, names, args):
    model, mode, rec_model = CONFIGS[config]
    os.environ["ANTHROPIC_BUDGET_RUN"] = config
    store = FileCheckpoints(OUT / "checkpoints")
    kw = dict(mode=mode, max_images=args.max_images, max_image_px=args.max_image_px,
              max_output_tokens=args.max_output_tokens)
    primary = AnthropicProvider.from_env(model=model, **kw)
    recovery = primary if rec_model == model else AnthropicProvider.from_env(model=rec_model, **kw)
    out = OUT / config
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for name in names:
        t = time.monotonic()
        r = analyze_pdf(pdf_path(name).read_bytes(), f"{name}.pdf", primary, checkpoints=store,
                        recover_fields=tuple(RECOVERABLE), recovery_provider=recovery,
                        external_authorized=name in UNSEEN)     # samples pass the MANIFEST gate on their own
        (out / f"{name}.json").write_text(r.model_dump_json(indent=2), encoding="utf-8")
        m = metrics(name, r)
        m["wall_seconds"] = round(time.monotonic() - t, 1)
        results.append(m)
        print(json.dumps({k: v for k, v in m.items() if k not in ("fields", "recovery")}))
    (out / "summary.json").write_text(json.dumps({"config": config, "ledger": primary.ledger.summary(),
                                                  "results": results}, indent=2), encoding="utf-8")
    print("ledger:", json.dumps(primary.ledger.summary()))


def baseline(names):
    from extraction.pipeline import AnalysisResult
    res = []
    for name in names:
        f = ROOT / "docs" / "extraction-results" / f"{name}.json"
        if not f.exists():
            print(f"{name}: no saved Groq artifact")
            continue
        m = metrics(name, AnalysisResult.model_validate_json(f.read_text(encoding="utf-8")))
        res.append(m)
        print(json.dumps({k: v for k, v in m.items() if k not in ("fields", "recovery")}))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "groq-baseline.json").write_text(json.dumps(res, indent=2), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", action="append", choices=sorted(CONFIGS))
    ap.add_argument("--docs", nargs="*", default=SAMPLES + UNSEEN)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--max-images", type=int, default=int(os.environ.get("ANTHROPIC_MAX_IMAGES") or 4))
    ap.add_argument("--max-image-px", type=int, default=int(os.environ.get("ANTHROPIC_MAX_IMAGE_PX") or 0) or None)
    ap.add_argument("--max-output-tokens", type=int, default=8000)
    ap.add_argument("--likely-output", type=int, default=2500)
    a = ap.parse_args()
    if a.dry_run:
        dry_run(a.docs, a)
    elif a.baseline:
        baseline(a.docs)
    else:
        if not a.config:
            sys.exit("choose --config (live, paid: owner approval required), --dry-run or --baseline")
        for c in a.config:
            run(c, a.docs, a)
