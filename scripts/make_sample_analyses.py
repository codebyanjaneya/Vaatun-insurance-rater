"""Reviewer-readable sample deliverables from the validated extraction artifacts (docs/extraction-results).

    python scripts/make_sample_analyses.py

Writes docs/sample-analyses/<policy>.json (facts + rating, no raw model response, no runtime data) and
docs/sample-analyses/<policy>.md (facts, issues, OD/TP, confidence, evidence, grid references, decision trace,
clarifications, unresolved interpretations). No model or network calls: everything comes from the saved artifacts.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "extraction-results"
OUT = ROOT / "docs" / "sample-analyses"
NAMES = ["pvt-car-satp-go-digit", "pvt-car-satp-tata-aig", "pvt-car-comprehensive-hdfc-ergo",
         "pvt-car-comprehensive-reliance"]


def cite(c: dict) -> str:
    if c.get("kind") == "policy":
        q = f" - “{c['quote']}”" if c.get("quote") else ""
        return f"{c['source']} p.{c.get('page')}{q}"
    loc = "!".join(x for x in (c.get("sheet"), c.get("cells")) if x) or (f"page {c.get('page')}" if c.get("page") else "")
    row = f" row {c['row']}" if c.get("row") else ""
    return f"{c['source']} · {loc}{row}".strip()


def rate(comp: dict) -> str:
    pct = comp.get("rate_pct")
    pct = f"{float(pct):g}%" if pct is not None else "-"
    return f"{comp['applicability']} | {pct} | {comp.get('premium_basis') or '-'} | {comp.get('note') or '-'}"


def md(name: str, a: dict) -> str:
    f, r, ext = a["facts"], a["rating"], a["extraction"]
    L = [f"# {name}.pdf", "",
         f"Status **{r['status']}** · insurer `{r['insurer_id']}` · confidence **{r['confidence']['level']}**  ",
         f"Extraction: {ext['provider']} `{ext['model']}`, prompt {ext['prompt_version']}, privacy `{ext['privacy']}`, "
         f"completeness `{ext['status']}`. Engine {r['engine_version']}. Grid: `{r['grid_source']}`.", "",
         "## Commission rates", "", "| Component | Applicability | Rate | Applied to | Note |", "|---|---|---|---|---|",
         f"| OD | {rate(r['od'])} |", f"| TP | {rate(r['tp'])} |", ""]
    for comp in ("od", "tp"):
        for c in r[comp]["citations"]:
            L.append(f"- {comp.upper()} rate cell: {cite(c)}")
    L += ["", "## Confidence", ""] + [f"- {x}" for x in r["confidence"]["explanation"]]
    if r["status"] == "ambiguous":
        L += ["", "## Candidate outcomes (none is the answer)", ""]
        for i, cand in enumerate(r["candidates"], 1):
            seen = []                                    # distinct assumption sets that lead to this outcome
            for asm in cand.get("assumptions") or []:
                t = ", ".join(f"{k}={v}" for k, v in asm.items())
                if t not in seen:
                    seen.append(t)
            conds = " | ".join(seen[:4]) + (" | ..." if len(seen) > 4 else "") or (cand.get("reason") or "-")
            od, tp = cand.get("od") or {}, cand.get("tp") or {}
            L.append(f"{i}. when {conds}: OD {od.get('applicability')} {od.get('rate_pct') or ''}, "
                     f"TP {tp.get('applicability')} {tp.get('rate_pct') or ''} ({cand.get('outcome')})")
    L += ["", "## Clarification questions", ""] + ([f"- {q}" for q in r["clarifications"]] or ["- none"])
    L += ["", "## Unresolved grid interpretations", ""]
    L += [f"- {u if isinstance(u, str) else u.get('question') or u.get('detail') or json.dumps(u, ensure_ascii=False)}"
          for u in r["unresolved_interpretations"]] or ["- none"]
    L += ["", "## Missing, conflicting or rejected facts", ""]
    issues = [f"- `{i['field']}` ({i['kind']}): {i['detail']}" for i in r["fact_issues"]]
    issues += [f"- `{i['field']}` p.{i.get('page')}: {i['detail']}" for i in ext.get("issues", [])]
    issues += [f"- missing: `{k}`" for k, v in f.items() if isinstance(v, dict) and "values" in v and not v["values"]]
    L += issues or ["- none"]
    if r["warnings"]:
        L += ["", "## Warnings", ""] + [f"- {w}" for w in r["warnings"]]
    L += ["", "## Extracted policy facts (with evidence)", "", "| Fact | Value | Source | Evidence |", "|---|---|---|---|"]
    for k, v in f.items():
        if not isinstance(v, dict) or not v.get("values"):
            continue
        for e in v["values"]:
            val = e["value"] if not isinstance(e["value"], list) else ", ".join(map(str, e["value"]))
            ev = "; ".join(cite(c) for c in e["citations"][:3]).replace("|", "/")
            L.append(f"| {k} | {str(val).replace('|', '/')} | {v.get('source')} | {ev} |")
    L += ["", "## Decision trace", ""]
    for s in r["trace"]:
        cs = "; ".join(cite(c) for c in s.get("citations", [])[:4])
        L.append(f"{s['order']}. **{s['stage']}** - {s['description']}" + (f"  \n   _cites: {cs}_" if cs else ""))
    return "\n".join(L) + "\n"


ORG_ID = re.compile(r"\borg_[A-Za-z0-9]{6,}\b")


def scrub(v):
    """Provider account details (e.g. an organisation id inside a recorded quota error) never reach the docs."""
    if isinstance(v, str):
        return ORG_ID.sub("[organisation id removed]", v)
    if isinstance(v, list):
        return [scrub(x) for x in v]
    if isinstance(v, dict):
        return {k: scrub(x) for k, x in v.items()}
    return v


def rerate(a: dict) -> dict:
    """Re-rate the stored, validated facts with the current deterministic engine (offline, no model call) so the
    docs carry the engine's current wording; the outcome must be identical to the validated one."""
    sys.path.insert(0, str(ROOT))
    from rater import rate_policy
    from rater.schemas import PolicyFacts
    new = rate_policy(PolicyFacts.model_validate(a["facts"])).model_dump(mode="json")
    old = a["rating"]
    key = lambda r: (r["status"], r["od"]["applicability"], r["od"]["rate_pct"], r["tp"]["applicability"],
                     r["tp"]["rate_pct"])
    assert key(new) == key(old), f"{a['document']}: outcome changed {key(old)} -> {key(new)}"
    return new


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    index = ["# Sample policy analyses", "",
             "Generated by `scripts/make_sample_analyses.py` from the validated real-extraction artifacts in "
             "`docs/extraction-results/` (kept private: raw model output; no new model calls). The stored facts are "
             "re-rated offline with the current deterministic engine (the script fails if any outcome differs from "
             "the validated one). JSON files hold the facts and the full engine result; the raw model response, "
             "runtime data and provider account identifiers are omitted.", "",
             "| Policy | Status | OD | TP | Confidence | Details |", "|---|---|---|---|---|---|"]
    for name in NAMES:
        a = json.loads((SRC / f"{name}.json").read_text(encoding="utf-8"))
        a["rating"] = rerate(a)
        a = scrub(a)
        ext = {k: v for k, v in a["extraction"].items() if k not in ("model_response", "pages")}
        public = {"document": a["document"], "sha256": a["sha256"], "status": a["status"], "extraction": ext,
                  "facts": a["facts"], "rating": a["rating"]}
        (OUT / f"{name}.json").write_text(json.dumps(public, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (OUT / f"{name}.md").write_text(md(name, a), encoding="utf-8")
        r = a["rating"]
        show = lambda c: f"{c['applicability']} {float(c['rate_pct']):g}%" if c["rate_pct"] else c["applicability"]
        index.append(f"| {name}.pdf | {r['status']} | {show(r['od'])} | {show(r['tp'])} | {r['confidence']['level']} "
                     f"| [trace]({name}.md) · [json]({name}.json) |")
    (OUT / "README.md").write_text("\n".join(index) + "\n", encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
