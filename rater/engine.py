"""Deterministic rating engine.

Pipeline: validate facts -> route insurer -> derive business type -> check grid applicability ->
enumerate every combination of uncertain decisive values (missing facts, conflicting evidence, unresolved
source interpretations) -> let the insurer adapter evaluate each concrete scenario -> collapse.

A result is `resolved` only when every scenario yields the same rates (rate invariance, all cited), `unsupported`
when every scenario is outside grid coverage, otherwise `ambiguous` with the distinct candidates.
No LLM is involved anywhere in this module.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from . import normalize as N
from .schemas import (
    Applicability, Candidate, Citation, CompiledGrid, ComponentRate, Confidence, Fact, FactIssue,
    GridApplicability, PolicyFacts, PolicyType, RatingResult, Status, TraceStep,
)

ENGINE_VERSION = "0.1.0"
MAX_SCENARIOS = 20_000


@dataclass(frozen=True)
class Option:
    value: Any
    provenance: str                     # fact | conflict | unknown | derived | interpretation
    citations: tuple[Citation, ...] = ()
    label: str | None = None

    def text(self) -> str:
        return self.label or (self.value.value if hasattr(self.value, "value") else str(self.value))


@dataclass
class Outcome:
    kind: str                           # rate | unsupported | undeterminable
    od: ComponentRate
    tp: ComponentRate
    reason: str | None = None
    steps: list[TraceStep] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    needs: str | None = None            # a missing policy fact (CLARIFY key) that blocked the lookup: it can be asked

    def signature(self):
        return (self.kind, self.od.applicability, self.od.rate_pct, self.tp.applicability, self.tp.rate_pct,
                None if self.kind == "rate" else self.reason)


def undetermined(reason: str, steps=None, citations=(), needs: str | None = None) -> Outcome:
    c = ComponentRate(applicability=Applicability.undetermined, citations=list(citations))
    return Outcome("undeterminable", c, c.model_copy(), reason, steps or [], needs=needs)


def unsupported(reason: str, steps=None, citations=()) -> Outcome:
    c = ComponentRate(applicability=Applicability.undetermined, citations=list(citations))
    return Outcome("unsupported", c, c.model_copy(), reason, steps or [])


def step(stage: str, description: str, citations=(), **data) -> TraceStep:
    return TraceStep(stage=stage, description=description, citations=list(citations), data=data)


class Ctx:
    """Facts plus helpers adapters use to turn facts into scenario options."""

    def __init__(self, facts: PolicyFacts, grid: CompiledGrid):
        self.facts, self.grid = facts, grid
        self.cache: dict = {}      # adapters keep per-option evidence here

    def options(self, name: str, domain: list | None = None, fn: Callable | None = None) -> list[Option]:
        fact: Fact = getattr(self.facts, name)
        vals = fact.distinct()
        if not vals:
            return [Option(v, "unknown") for v in domain] if domain else [Option(None, "unknown")]
        prov = self._prov(fact, len(vals))
        return [Option(fn(ev.value) if fn else ev.value, prov, tuple(ev.citations)) for ev in vals]

    @staticmethod
    def _prov(fact: Fact, n_values: int) -> str:
        """Where an input came from: the policy text, the user's clarification answer, or a derivation."""
        if n_values > 1:
            return "conflict"
        return {"user": "user", "derived": "derived"}.get(fact.source, "fact")

    def flag(self, name: str, test: Callable[[Any], bool]) -> list[Option]:
        """Boolean dimension derived from a fact; unknown -> both branches."""
        vals = getattr(self.facts, name).distinct()
        if not vals:
            return [Option(True, "unknown"), Option(False, "unknown")]
        out: dict[bool, list[Citation]] = {}
        for ev in vals:
            out.setdefault(bool(test(ev.value)), []).extend(ev.citations)
        prov = self._prov(getattr(self.facts, name), len(out))
        return [Option(k, prov, tuple(v)) for k, v in out.items()]

    def rto_codes(self) -> list[Option]:
        src = self.facts.rto_code if self.facts.rto_code.distinct() else self.facts.registration_number
        fact = src.distinct()
        if not fact:
            return [Option(None, "unknown")]
        codes: dict[str, list[Citation]] = {}
        for ev in fact:
            c = N.normalize_rto_code(ev.value)
            if c:
                codes.setdefault(c, []).extend(ev.citations)
        if not codes:
            return [Option(None, "unknown")]
        prov = self._prov(src, len(codes))
        return [Option(k, prov, tuple(v)) for k, v in sorted(codes.items())]

    def ages(self) -> list[Option]:
        starts = [e for e in self.facts.policy_start.distinct()]
        years = [e for e in self.facts.mfg_year.distinct()]
        months = [e.value for e in self.facts.mfg_month.distinct()]
        if not starts or not years:
            return [Option(None, "unknown")]
        ages: dict[int, list[Citation]] = {}
        for s, y in itertools.product(starts, years):
            for a in N.possible_ages(s.value, y.value, months[0] if len(months) == 1 else None):
                ages.setdefault(a, []).extend(s.citations + y.citations)
        prov = "fact" if len(ages) == 1 else "derived"
        if any(getattr(self.facts, n).source == "user" for n in ("mfg_year", "mfg_month")):
            prov = "user"
        return [Option(a, prov, tuple(c)) for a, c in sorted(ages.items())]


# --------------------------------------------------------------------------- fact validation

def validate_facts(f: PolicyFacts) -> list[FactIssue]:
    issues = []
    for name in PolicyFacts.model_fields:
        if name == "document":
            continue
        fact: Fact = getattr(f, name)
        vals = fact.distinct()
        if name in ("insurer", "previous_insurer") and len({N.insurer_id(v.value) for v in vals}) == 1:
            vals = vals[:1]          # spelling variants of one insurer ('CO.LTD.' / 'COMPANY LIMITED'): no conflict
        if len(vals) > 1:
            issues.append(FactIssue(field=name, kind="conflict",
                                    detail=f"conflicting values: {N.names(v.value for v in vals)}",
                                    citations=[c for v in vals for c in v.citations]))
        elif not vals and fact.note:
            issues.append(FactIssue(field=name, kind="invalid" if "invalid" in fact.note.casefold() else "missing",
                                    detail=fact.note))
    return issues


# --------------------------------------------------------------------------- grid applicability

TIERS = ("explicit", "content_label", "file_label")
TIER_TEXT = {"explicit": "explicit effective-date statement in the grid",
             "content_label": "period label inside the grid content (not an effective-date statement)",
             "file_label": "file-name period label only"}
RESOLVABLE = ("covered", "label_consistent")


def grid_applicability(grid: CompiledGrid, facts: PolicyFacts) -> GridApplicability:
    """The strongest evidence tier present decides. Only an explicit statement can establish coverage; labels can
    at most be consistent with the policy dates. Weaker tiers that disagree are reported, never ignored."""
    dates = {n: [e.value for e in getattr(facts, n).distinct()] for n in ("issue_date", "policy_start")}
    all_dates: list[date] = [d for v in dates.values() for d in v]
    shown = {k: [d.isoformat() for d in v] for k, v in dates.items() if v}
    if not grid.validity:
        return GridApplicability(status="unknown", detail="grid states no period", policy_dates=shown)
    if not all_dates:
        return GridApplicability(status="unknown", detail="policy issue/start date missing",
                                 windows=grid.validity, policy_dates=shown)

    def inside(d, w):
        return (w.start is None or d >= w.start) and (w.end is None or d <= w.end)

    def verdict(ws):
        if any(all(inside(d, w) for d in all_dates) for w in ws):
            return "in"
        return "partial" if any(inside(d, w) for w in ws for d in all_dates) else "out"

    by_tier = {t: [w for w in grid.validity if w.basis == t] for t in TIERS}
    tier = next(t for t in TIERS if by_tier[t])
    v = verdict(by_tier[tier])
    notes = [f"{TIER_TEXT[t]} {'is consistent with' if verdict(by_tier[t]) == 'in' else 'does not cover'} the "
             f"policy dates ({', '.join(w.citation.quote or '' for w in by_tier[t])})"
             for t in TIERS[TIERS.index(tier) + 1:] if by_tier[t]]
    if tier == "explicit":
        status = {"in": "covered", "out": "not_covered", "partial": "unknown"}[v]
        open_end = v == "in" and any(w.end is None for w in by_tier[tier])
        detail = {"covered": "policy dates fall within the explicitly stated grid period",
                  "not_covered": "policy dates fall outside the explicitly stated grid period",
                  "unknown": "policy dates straddle the explicitly stated grid period"}[status]
        detail += "; the grid states no end date" if open_end else ""
    else:
        status = "label_consistent" if v == "in" else "label_conflict"
        detail = (f"only a {TIER_TEXT[tier].removesuffix(' only')} is available; it is "
                  + ("consistent with the policy dates but does not establish applicability"
                     if v == "in" else "inconsistent with the policy dates"))
    if notes:
        detail += ". Also: " + "; ".join(notes)
    return GridApplicability(status=status, detail=detail, windows=grid.validity, policy_dates=shown)


# --------------------------------------------------------------------------- main entry

def _na(note: str | None = None) -> ComponentRate:
    return ComponentRate(applicability=Applicability.undetermined, note=note)


def _finish(facts, status, od, tp, trace, *, insurer_id=None, grid=None, ga=None, candidates=(), issues=(),
            decisive=(), clar=(), warnings=(), confidence=None, unresolved=(), conditions=()) -> RatingResult:
    for i, s in enumerate(trace, 1):
        s.order = i
    return RatingResult(
        engine_version=ENGINE_VERSION, document=facts.document, insurer_id=insurer_id,
        grid_source=grid.source if grid else None, status=status, od=od, tp=tp, grid_applicability=ga,
        candidates=list(candidates), fact_issues=list(issues), decisive_unknowns=list(decisive),
        clarifications=list(clar), unresolved_interpretations=list(unresolved), warnings=sorted(set(warnings)),
        conditions=list(conditions), confidence=confidence, trace=trace)


CLARIFY = {
    "fuel": "What is the vehicle's fuel type (petrol, diesel, CNG, LPG, electric or hybrid)?",
    "cc": "What is the engine cubic capacity (cc)?",
    "rto_code": "What is the vehicle's registration (RTO) code?",
    "business_type": "Is this a new vehicle, a renewal with the same insurer, or a rollover from another insurer?",
    "has_ncb": "Does the policy carry a No Claim Bonus?",
    "has_addons": "Does the policy include any add-on covers?",
    "age": "What is the vehicle's exact manufacture month and year?",
    "cpa_opted": "Is compulsory personal accident (CPA) cover included?",
    "od_term_years": "What is the own-damage policy term in years?",
    "hdfc_zone": "In which city is the vehicle registered (the HDFC ERGO zone map splits this state by city)?",
    "policy_type": "What type of policy is this: comprehensive (package, OD + TP), stand-alone third party, or "
                   "stand-alone own damage?",
}


INPUT_LABELS = {"fuel": "fuel type", "cc": "engine capacity", "rto_code": "RTO code", "cpa_opted": "compulsory PA cover",
                "addons": "add-on covers", "age": "vehicle age", "business_type": "business type",
                "policy_type": "policy type", "hdfc_zone": "registration city"}


def _input_label(k: str) -> str:
    return INPUT_LABELS.get(k, k.replace("_", " "))


def _normalization_step(names, dims) -> TraceStep | None:
    """Policy text -> normalized value for every decisive input that is known, with where it came from."""
    lines, data = [], {}
    for k in names:
        opts = dims[k]
        if k.startswith("interp_") or len(opts) != 1 or opts[0].provenance in ("unknown", "conflict") or opts[0].value is None:
            continue
        o = opts[0]
        pol = [c for c in o.citations if c.kind == "policy" and c.quote]
        pages = ", ".join(str(p) for p in sorted({c.page for c in pol if c.page}))
        raw = f"{pol[0].field + ': ' if pol[0].field else ''}'{pol[0].quote[:90]}' (p.{pages})" if pol else None
        origin = {"user": "provided by you", "derived": "derived"}.get(o.provenance, "stated in the policy")
        shown = ", ".join(map(str, o.value)) if isinstance(o.value, (tuple, list)) else o.text()
        lines.append(f"{_input_label(k)} = {shown} [{origin}{' - policy shows ' + raw if raw else ''}]")
        data[k] = {"value": shown, "origin": origin, "policy_text": raw, "pages": pages or None}
    cites = [c for k in names for o in dims[k] if len(dims[k]) == 1 for c in o.citations]
    return step("normalization", "Decisive inputs: " + " | ".join(lines), cites[:40], inputs=data) if lines else None


def _common_prefix(step_lists: list[list[TraceStep]]) -> list[TraceStep]:
    """Steps every candidate outcome shares (RTO mapping, row selection...): shown once in the main trace."""
    out = []
    for group in zip(*step_lists):
        if len({(s.stage, s.description) for s in group}) != 1:
            break
        out.append(group[0].model_copy())
    return out


def rate_policy(facts: PolicyFacts, registry=None) -> RatingResult:
    from .registry import default_registry
    registry = registry or default_registry()
    trace: list[TraceStep] = []
    issues = validate_facts(facts)
    fact_cites = [c for n in PolicyFacts.model_fields if n != "document"
                  for ev in getattr(facts, n).values for c in ev.citations]
    trace.append(step("facts", f"Received policy facts for {facts.document}", fact_cites[:40],
                      facts={n: [e.value if not hasattr(e.value, "value") else e.value.value
                                 for e in getattr(facts, n).distinct()]
                             for n in PolicyFacts.model_fields if n != "document" and getattr(facts, n).values}))
    if issues:
        trace.append(step("validation", f"{len(issues)} fact issue(s) recorded",
                          issues=[i.model_dump(exclude={"citations"}) for i in issues]))

    def refuse(reason: str, cites=(), status=Status.unsupported, **kw):
        trace.append(step("routing", reason, cites))
        conf = Confidence(level="high" if status == Status.unsupported else "low", explanation=[reason])
        return _finish(facts, status, _na(reason), _na(reason), trace, issues=issues, confidence=conf, **kw)

    # vehicle category
    cats = facts.vehicle_category.distinct()
    if cats and all(c.value != "private_car" for c in cats):
        return refuse(f"Vehicle category {N.names(c.value for c in cats)} is not rated: only private-car grids are implemented",
                      [c for e in cats for c in e.citations])

    # insurer routing
    ins = facts.insurer.distinct()
    ids = {N.insurer_id(e.value) for e in ins}
    if not ins:
        return refuse("Insurer not found in the policy facts; no grid can be selected",
                      status=Status.ambiguous, clar=["Which insurer issued this policy?"])
    if len(ids) > 1:
        return refuse(f"Conflicting insurer evidence: {N.names(sorted(ids))}", [c for e in ins for c in e.citations],
                      status=Status.ambiguous)
    iid = ids.pop()
    ins_cites = [c for e in ins for c in e.citations]
    if iid not in registry:
        return refuse(f"No commission grid is supplied for insurer '{ins[0].value}'", ins_cites, insurer_id=iid)
    grid, adapter = registry[iid]
    trace.append(step("routing", f"Insurer '{ins[0].value}' → {grid.insurer_name} grid", ins_cites +
                      [Citation(source=grid.source, kind="xlsx" if grid.source.endswith("xlsx") else "pdf",
                                quote=f"sha256 {grid.sha256[:16]}…")], insurer_id=iid))

    # applicability of the grid to the policy dates
    ga = grid_applicability(grid, facts)
    trace.append(step("grid_validity", f"Grid applicability: {ga.status} — {ga.detail}",
                      [w.citation for w in ga.windows],
                      windows=[{"start": str(w.start), "end": str(w.end), "basis": w.basis} for w in ga.windows],
                      policy_dates=ga.policy_dates))

    # scenario dimensions
    ctx = Ctx(facts, grid)
    dims: dict[str, list[Option]] = {"policy_type": ctx.options("policy_type", list(PolicyType))}
    dims["business_type"] = business_type_options(facts)
    dims.update(adapter.dimensions(ctx))
    names = sorted(dims)
    conditions = [f"{_input_label(k)} = {dims[k][0].text()} (provided by you; the policy does not state it)"
                  for k in names if len(dims[k]) == 1 and dims[k][0].provenance == "user"]
    user_conditions = list(conditions)
    if ga.status not in RESOLVABLE:
        conditions.append(f"the grid's applicability to this policy's dates is not established ({ga.status}): {ga.detail}")
    if (norm := _normalization_step(names, dims)):
        trace.append(norm)
    n = 1
    for k in names:
        n *= len(dims[k])
    if n > MAX_SCENARIOS:
        return refuse(f"Too many unknown facts to enumerate ({n} scenarios); clarification required",
                      status=Status.ambiguous, insurer_id=iid, grid=grid, ga=ga)
    trace.append(step("enumeration", f"Evaluating {n} scenario(s) over decisive dimensions",
                      [c for k in names for o in dims[k] for c in o.citations if o.provenance != "fact"],
                      dimensions={k: [f"{o.text()} ({o.provenance})" for o in dims[k]] for k in names}))

    groups: dict[tuple, tuple[Outcome, list[dict[str, Option]]]] = {}
    group_cites: dict[tuple, list[Citation]] = {}
    for combo in itertools.product(*(dims[k] for k in names)):
        sc = dict(zip(names, combo))
        out = adapter.evaluate({k: o.value for k, o in sc.items()}, ctx)
        sig = out.signature()
        if sig not in groups:
            groups[sig] = (out, [])
            group_cites[sig] = []
        groups[sig][1].append(sc)
        group_cites[sig].extend(c for st in out.steps for c in st.citations)   # every scenario's evidence

    ordered = sorted(groups.values(), key=lambda g: (g[0].kind != "rate", str(g[0].signature())))
    varying = [k for k in names if len(dims[k]) > 1]
    decisive = [k for k in varying if any({o.text() for s in g[1] for o in [s[k]]} != {o.text() for o in dims[k]}
                                          for g in ordered)] if len(ordered) > 1 else []
    candidates = [Candidate(outcome=o.kind, od=o.od, tp=o.tp, reason=o.reason,
                            assumptions=[{k: s[k].text() for k in (decisive or varying)} for s in scs][:50],
                            conditions=list(conditions), trace=_number(o.steps)) for o, scs in ordered]
    warnings = sorted({w for o, _ in ordered for w in o.warnings})
    conf_notes: list[str] = []

    if len(ordered) == 1:
        out, scs = ordered[0]
        status = {"rate": Status.resolved, "unsupported": Status.unsupported,
                  "undeterminable": Status.ambiguous}[out.kind]
        trace.extend(out.steps)
        if len(scs) > 1:
            all_cites = _dedupe(group_cites[out.signature()])
            trace.append(step("invariance", f"All {len(scs)} scenarios over {N.names(varying)} give the same outcome; "
                              "the unknown values cannot change the result", all_cites))
            conf_notes.append(f"resolved by rate invariance over {N.names(varying)}")
        od, tp = out.od, out.tp
    else:
        status = Status.unsupported if all(o.kind == "unsupported" for o, _ in ordered) else Status.ambiguous
        trace.extend(_common_prefix([o.steps for o, _ in ordered]))
        trace.append(step("ambiguity", f"{len(ordered)} distinct outcomes depending on {N.names(decisive or varying)}",
                          candidates=[{"outcome": o.kind, "od": N.fmt_pct(o.od.rate_pct),
                                       "tp": N.fmt_pct(o.tp.rate_pct), "reason": o.reason,
                                       "scenarios": len(s)} for o, s in ordered]))
        od = tp = _na("see candidates")

    if status == Status.resolved and ga.status not in RESOLVABLE:
        status = Status.ambiguous
        trace.append(step("grid_validity", "Rates found, but the grid's applicability to this policy's dates is "
                          f"unresolved ({ga.status}); the rate is withheld, not confirmed", [w.citation for w in ga.windows]))
        # the rate is withheld, not confirmed: it survives only as a conditional candidate (condition: grid period)
        held = f"rate withheld: the grid's applicability to the policy dates is not established ({ga.status})"
        od, tp = _na(held), _na(held)

    prov = {k: {o.provenance for o in dims[k]} for k in decisive}
    missing = [k for k in decisive if "unknown" in prov[k]]
    clar = [CLARIFY[k] for k in missing if k in CLARIFY]
    # a fact a grid lookup could not proceed without (e.g. the RTO code or the engine cc was not readable): ask for it
    if status == Status.ambiguous:
        clar += [CLARIFY[k] for k in sorted({o.needs for o, _ in ordered if o.needs})
                 if k in CLARIFY and CLARIFY[k] not in clar]
    # Grid-wording ambiguities are reported with their source, never turned into questions for the user.
    unresolved = [f"{k}: {', '.join(o.text() for o in dims[k])} — " + "; ".join(c.label() for c in dims[k][0].citations)
                  for k in decisive if "interpretation" in prov[k]]
    # a decisive fact the policy does not state and that cannot be asked: a missing POLICY fact, not grid wording
    warnings += [f"missing policy fact: {k} is not stated in the policy and decides the outcome "
                 f"({', '.join(o.text() for o in dims[k])}); no clarification question is available for it"
                 for k in decisive if "unknown" in prov[k] and k not in CLARIFY]

    confidence = _confidence(status, ga, facts, warnings, conf_notes, decisive, prov, ordered, issues, user_conditions)
    trace.append(step("result", f"Status {status.value}: OD {od.applicability.value} {N.fmt_pct(od.rate_pct)}, "
                      f"TP {tp.applicability.value} {N.fmt_pct(tp.rate_pct)}", od.citations + tp.citations))
    return _finish(facts, status, od, tp, trace, insurer_id=iid, grid=grid, ga=ga, candidates=candidates,
                   issues=issues, decisive=decisive, clar=clar, warnings=warnings, confidence=confidence,
                   unresolved=unresolved, conditions=conditions)


def business_type_options(f: PolicyFacts) -> list[Option]:
    new = f.brand_new.distinct()
    if any(e.value for e in new):
        return [Option("new", "fact", tuple(c for e in new for c in e.citations))]
    stated = f.business_type.distinct()
    if stated:                                   # derived from the two insurers (both pages cited) or user-provided
        prov = "conflict" if len(stated) > 1 else ("user" if f.business_type.source == "user" else "derived")
        return [Option(e.value, prov, tuple(e.citations), label=e.value) for e in stated]
    prev, cur = f.previous_insurer.distinct(), f.insurer.distinct()
    if not prev or not cur:
        return [Option(v, "unknown") for v in ("new", "renewal", "rollover")]
    out: dict[str, list[Citation]] = {}
    for p in prev:
        bt = N.business_type(cur[0].value, p.value)
        out.setdefault(bt, []).extend(p.citations + cur[0].citations)
    prov = "derived" if len(out) == 1 else "conflict"
    return [Option(k, prov, tuple(v), label=k) for k, v in out.items()]


def _confidence(status, ga, facts, warnings, notes, decisive, prov, ordered, issues, user_conditions=()) -> Confidence:
    if status == Status.unsupported:
        reasons = sorted({o.reason for o, _ in ordered if o.reason})
        return Confidence(level="high", explanation=["grid evidence does not cover this policy: " + "; ".join(reasons)])
    if status == Status.ambiguous:
        exp = [f"outcome depends on: {', '.join(f'{k} ({sorted(prov[k])[0]})' for k in decisive)}"] if decisive else []
        exp += [o.reason for o, _ in ordered if o.reason][:5]
        if ga.status not in RESOLVABLE:
            exp.append(f"grid applicability {ga.status}: {ga.detail}")
        return Confidence(level="low", explanation=exp or ["evidence does not determine a single rate"])
    exp, level = list(notes), "high"
    if user_conditions:
        level, exp = "medium", exp + ["the rate depends on input(s) you provided, not on the policy: "
                                      + "; ".join(user_conditions)]
    low_conf = [n for n in PolicyFacts.model_fields if n != "document"
                and getattr(facts, n).values and getattr(facts, n).confidence != "high"]
    if low_conf:
        level, exp = "medium", exp + [f"some extracted facts have reduced confidence: {N.names(low_conf)}"]
    if ga.status == "label_consistent":
        level, exp = "medium", exp + [f"grid applicability not established: {ga.detail}"]
    if warnings:
        level, exp = "medium", exp + warnings
    if issues:
        exp.append(f"{len(issues)} non-decisive fact issue(s) recorded")
    return Confidence(level=level, explanation=exp or ["single matching grid row; all decisive facts known"])


def _number(steps: list[TraceStep]) -> list[TraceStep]:
    out = [s.model_copy() for s in steps]
    for i, s in enumerate(out, 1):
        s.order = i
    return out


def _dedupe(cites: list[Citation]) -> list[Citation]:
    seen, out = set(), []
    for c in cites:
        k = c.model_dump_json()
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out
