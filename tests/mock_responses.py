"""Builds MOCK model outputs from the hand-verified fixture facts. Test data only — never used by production code.
A mock output proves the pipeline wiring, not that any model can read the PDFs."""
import json

from conftest import FIXTURES
from extraction.response import FIELDS
from rater.normalize import rto_code_from_registration


def mock_output(name: str, **overrides) -> str:
    raw = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["facts"]
    fields = {}
    for f in FIELDS:
        src = "registration_number" if f == "registration_prefix" else f
        spec = raw.get(src)
        if spec is None:
            fields[f] = {"values": [], "note": "not printed"}
        elif isinstance(spec, dict):
            fields[f] = {"values": [], "note": spec["missing"]}
        else:
            vals = []
            for e in spec:
                v = rto_code_from_registration(e["value"]) if f == "registration_prefix" else e["value"]
                vals.append({"value": v, "page": e["page"], "label": e.get("field"),
                             "quote": str(v) if f == "registration_prefix" else (e.get("quote") or str(v))})
            fields[f] = {"values": vals}
    fields.update(overrides)
    return json.dumps({"document_type": "motor_policy", "fields": fields, "warnings": []})
