"""Shared helpers. Fixture facts are MANUALLY transcribed from the policy PDFs (rating-engine fixture tests);
they are not produced by an extractor. End-to-end PDF extraction is not implemented yet."""
import json
from pathlib import Path

import pytest

from rater.schemas import PolicyFacts

FIXTURES = Path(__file__).parent / "fixtures" / "policies"
SAMPLES = ["pvt-car-comprehensive-hdfc-ergo", "pvt-car-satp-go-digit",
           "pvt-car-comprehensive-reliance", "pvt-car-satp-tata-aig"]


def _fact(doc, spec):
    if isinstance(spec, dict) and "missing" in spec:
        return {"values": [], "note": spec["missing"]}
    return {"values": [{"value": e["value"],
                        "citations": [{"source": doc, "kind": "policy", "page": e.get("page"),
                                       "field": e.get("field"), "quote": e.get("quote")}]} for e in spec]}


def load_facts(name: str) -> PolicyFacts:
    raw = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    doc = raw["document"]
    return PolicyFacts.model_validate({"document": doc, **{k: _fact(doc, v) for k, v in raw["facts"].items()}})


def make_facts(base: str | None = None, **fields) -> PolicyFacts:
    """Synthetic facts. A field value of None removes the fact; a tuple gives conflicting values."""
    data = load_facts(base).model_dump() if base else {"document": "synthetic.pdf"}
    for k, v in fields.items():
        if v is None:
            data[k] = {"values": []}
        else:
            vals = v if isinstance(v, tuple) else (v,)
            data[k] = {"values": [{"value": x, "citations": [{"source": "synthetic.pdf", "kind": "policy",
                                                               "page": 1, "field": k}]} for x in vals]}
    return PolicyFacts.model_validate(data)


@pytest.fixture(scope="session")
def registry():
    from rater.registry import default_registry
    return default_registry()
