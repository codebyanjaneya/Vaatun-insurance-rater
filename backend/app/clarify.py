"""Clarification answers -> user-provided facts -> deterministic re-rating (no extraction, no Groq).

Integrity rules:
* only the questions the engine asked (rating.clarifications) can be answered, each mapped to fixed fact fields;
* grid-wording ambiguities are never questions (rater/engine.py), so they cannot be "answered" away;
* answers become separate facts with source="user" and a reference citation (never a policy/PDF citation);
* a field that already has extracted values is never overwritten (rejected instead);
* commission rates cannot be supplied: the engine computes them from the facts and the grids.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

from rater import rate_policy
from rater.engine import CLARIFY
from rater.normalize import insurer_id, normalize_rto_code
from rater.schemas import Citation, Evidence, Fact, FuelType, PolicyFacts, PolicyType

INSURER_QUESTION = "Which insurer issued this policy?"

# dimension -> inputs the UI shows (name, type, options/limits); the frontend renders exactly this
SPEC: dict[str, list[dict]] = {
    "fuel": [{"name": "fuel", "type": "choice", "options": [f.value for f in FuelType]}],
    "cc": [{"name": "cc", "type": "integer", "min": 50, "max": 10000}],
    "rto_code": [{"name": "rto_code", "type": "rto_code"}],
    "business_type": [{"name": "business_type", "type": "choice", "options": ["new", "renewal", "rollover"]},
                      {"name": "previous_insurer", "type": "text", "required_if": {"business_type": "rollover"}}],
    "has_ncb": [{"name": "ncb_percent", "type": "choice", "options": ["0", "20", "25", "35", "45", "50"]}],
    "has_addons": [{"name": "addons", "type": "list"}],
    "age": [{"name": "mfg_year", "type": "integer", "min": 1980, "max": dt.date.today().year},
            {"name": "mfg_month", "type": "integer", "min": 1, "max": 12}],
    "cpa_opted": [{"name": "cpa_opted", "type": "boolean"}],
    "od_term_years": [{"name": "od_term_years", "type": "integer", "min": 1, "max": 5}],
    "hdfc_zone": [{"name": "rto_location", "type": "text"}],
    "insurer": [{"name": "insurer", "type": "text"}],
    "policy_type": [{"name": "policy_type", "type": "choice", "options": [p.value for p in PolicyType]}],
}
QUESTION_TO_DIM = {**{q: k for k, q in CLARIFY.items()}, INSURER_QUESTION: "insurer"}


class ClarificationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def requested(rating: dict | None) -> list[dict]:
    """The questions this rating asks, with their input specs (only dimensions we know how to apply)."""
    out = []
    for q in (rating or {}).get("clarifications") or []:
        dim = QUESTION_TO_DIM.get(q)
        if dim in SPEC:
            out.append({"dimension": dim, "question": q, "fields": SPEC[dim]})
    return out


def _text(v, name, max_len=120) -> str:
    if not isinstance(v, str) or not v.strip() or len(v.strip()) > max_len or re.search(r"[\x00-\x1f]", v):
        raise ClarificationError("invalid_value", f"{name}: enter a short text value")
    return " ".join(v.split())


def _int(v, spec) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, str)) or not re.fullmatch(r"\d{1,6}", str(v).strip()):
        raise ClarificationError("invalid_value", f"{spec['name']}: enter a whole number")
    n = int(str(v).strip())
    if not spec["min"] <= n <= spec["max"]:
        raise ClarificationError("invalid_value", f"{spec['name']}: must be between {spec['min']} and {spec['max']}")
    return n


def _validate_dim(dim: str, answer: dict, facts: PolicyFacts) -> dict[str, object]:
    """One dimension's answer -> {fact_field: typed value}. Raises ClarificationError."""
    if not isinstance(answer, dict):
        raise ClarificationError("invalid_value", f"{dim}: answer must be an object")
    allowed = {f["name"] for f in SPEC[dim]}
    extra = set(answer) - allowed
    if extra:
        raise ClarificationError("unexpected_field", f"{dim}: unexpected field(s) {sorted(extra)}")
    get = lambda n: answer.get(n)  # noqa: E731
    if dim == "fuel":
        v = get("fuel")
        if v not in SPEC["fuel"][0]["options"]:
            raise ClarificationError("invalid_value", "fuel: choose one of the listed fuel types")
        return {"fuel": FuelType(v)}
    if dim == "cc":
        return {"cc": _int(get("cc"), SPEC["cc"][0])}
    if dim == "rto_code":
        code = normalize_rto_code(_text(get("rto_code"), "rto_code", 20))
        if not code:
            raise ClarificationError("invalid_value", "rto_code: enter a code such as DL01 or HR26")
        return {"rto_code": code}
    if dim == "business_type":
        bt = get("business_type")
        if bt not in ("new", "renewal", "rollover"):
            raise ClarificationError("invalid_value", "business_type: choose new, renewal or rollover")
        if bt == "new":
            return {"brand_new": True}
        current = facts.insurer.distinct()
        if len(current) != 1:
            raise ClarificationError("invalid_value", "business_type: the current insurer is not known, so renewal "
                                                      "or rollover cannot be applied; answer the insurer question")
        if bt == "renewal":
            return {"brand_new": False, "previous_insurer": current[0].value}
        prev = _text(get("previous_insurer"), "previous_insurer")
        if insurer_id(prev) == insurer_id(current[0].value):
            raise ClarificationError("invalid_value", "previous_insurer: that is the current insurer, which makes "
                                                      "this a renewal, not a rollover")
        return {"brand_new": False, "previous_insurer": prev}
    if dim == "has_ncb":
        v = get("ncb_percent")
        if str(v) not in SPEC["has_ncb"][0]["options"]:
            raise ClarificationError("invalid_value", "ncb_percent: choose one of the listed NCB percentages")
        return {"ncb_percent": Decimal(str(v))}
    if dim == "has_addons":
        v = get("addons")
        if not isinstance(v, list) or len(v) > 30:
            raise ClarificationError("invalid_value", "addons: provide a list (empty if there are none)")
        return {"addons": [_text(x, "addons", 80) for x in v]}
    if dim == "age":
        year, month = _int(get("mfg_year"), SPEC["age"][0]), _int(get("mfg_month"), SPEC["age"][1])
        if dt.date(year, month, 1) > dt.date.today():
            raise ClarificationError("invalid_value", "manufacture date cannot be in the future")
        return {"mfg_year": year, "mfg_month": month}
    if dim == "cpa_opted":
        v = get("cpa_opted")
        if not isinstance(v, bool):
            raise ClarificationError("invalid_value", "cpa_opted: answer yes or no")
        return {"cpa_opted": v}
    if dim == "od_term_years":
        return {"od_term_years": _int(get("od_term_years"), SPEC["od_term_years"][0])}
    if dim == "hdfc_zone":
        return {"rto_location": _text(get("rto_location"), "rto_location", 60)}
    if dim == "insurer":
        return {"insurer": _text(get("insurer"), "insurer")}
    if dim == "policy_type":
        v = get("policy_type")
        if v not in SPEC["policy_type"][0]["options"]:
            raise ClarificationError("invalid_value", "policy_type: choose comprehensive, stand-alone third party "
                                                      "or stand-alone own damage")
        return {"policy_type": PolicyType(v)}
    raise ClarificationError("unexpected_field", f"{dim}: not answerable")


def apply(result: dict, answers: dict, user_label: str) -> tuple[dict, dict, list[dict]]:
    """Validate answers against the questions of `result` and return (new_result_json, normalized_answers,
    questions_answered). The original result dict is not modified."""
    rating = result.get("rating")
    asked = {r["dimension"]: r for r in requested(rating)}
    if not isinstance(answers, dict) or not answers:
        raise ClarificationError("no_answers", "answer at least one question")
    unknown = set(answers) - set(asked)
    if unknown:
        raise ClarificationError("not_requested", f"not asked by this analysis: {sorted(unknown)}")
    facts = PolicyFacts.model_validate(result["facts"])
    data = facts.model_dump()
    normalized: dict = {}
    for dim, ans in answers.items():
        values = _validate_dim(dim, ans, facts)
        for field, value in values.items():
            existing = getattr(facts, field).distinct()
            if existing:
                if len(existing) == 1 and existing[0].value == value:
                    continue                       # the policy already says the same: keep the extracted evidence
                # extracted evidence says something else (or conflicts): never overwrite it silently
                raise ClarificationError("conflicts_with_extracted",
                                         f"{field}: the policy already provides a different value; it is not replaced")
            cite = Citation(source="user clarification", kind="reference", field=field, quote=asked[dim]["question"])
            data[field] = Fact(values=[Evidence(value=value, citations=[cite])], source="user", confidence="medium",
                               note=f"provided by {user_label} in answer to a clarification question").model_dump()
        normalized[dim] = {k: (v.value if hasattr(v, "value") else str(v) if isinstance(v, Decimal) else v)
                           for k, v in values.items()}
    new_facts = PolicyFacts.model_validate(data)
    new_rating = rate_policy(new_facts)                    # deterministic; no extraction, no provider
    new_result = {**result, "facts": new_facts.model_dump(mode="json"), "rating": new_rating.model_dump(mode="json")}
    return new_result, normalized, [asked[d] for d in answers]
