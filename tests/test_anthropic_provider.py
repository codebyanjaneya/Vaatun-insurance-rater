"""Anthropic adapter and spending ledger. No network: a fake SDK client returns prepared responses or raises real
`anthropic` exception types; ledgers live in tmp_path."""
import json
import logging
import threading
from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

from extraction import analyze_pdf
from extraction.anthropic_provider import (IMAGE_TOKEN_CAP, PRICES, SCHEMA, AnthropicProvider, image_tokens,
                                           schema_to_compact)
from extraction.ledger import BudgetExceeded, Ledger
from extraction.pipeline import ckpt_key, parse_response
from extraction.prompt import build_request
from extraction.provider import (RETRYABLE, ProviderError, ProviderOutputTruncated, ProviderQuotaExhausted,
                                 ProviderRateLimited, ProviderRequestTooLarge, ProviderTimeout, ProviderUnavailable,
                                 StaticProvider, create_provider)
from test_extraction import POLICY_TEXT, load_pdf, text_pdf
from test_groq_provider import _image_pages

KEY = "sk-ant-test-TESTSECRET-not-a-real-key"
OK = json.dumps({"t": "motor_policy", "f": {"fuel": [["diesel", 1, "Fuel Type", "Fuel Type: Diesel"]]}})


def resp(text=OK, usage=(3000, 400), stop="end_turn", model="claude-haiku-5-5", thinking=True):
    blocks = ([NS(type="thinking", thinking="", signature="sig")] if thinking else []) + [NS(type="text", text=text)]
    return NS(content=blocks, stop_reason=stop, model=model, stop_details=NS(category="general_harms"),
              usage=NS(input_tokens=usage[0], output_tokens=usage[1], cache_creation_input_tokens=0,
                       cache_read_input_tokens=0))


def http_err(cls, status, message, headers=None):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message, response=httpx.Response(status, headers=headers or {}, request=req),
               body={"type": "error", "error": {"type": "x", "message": message}})


class FakeClient:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        out = self.outcomes.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out


def ledger(tmp_path, total=1.0, doc=0.5, run="t"):
    return Ledger(tmp_path / "ledger.jsonl", total, doc, run=run)


def make(tmp_path, outcomes, model="claude-haiku-5-5", led=None, **kw):
    return AnthropicProvider(KEY, model, led or ledger(tmp_path), client=FakeClient(outcomes), **kw)


def _req(pdf=None):
    return build_request(load_pdf(pdf or text_pdf(POLICY_TEXT), "x.pdf"))


# --------------------------------------------------------------------------- request shape

def test_request_has_no_sampling_params_or_prefill_and_reads_text_blocks_by_type(tmp_path):
    p = make(tmp_path, [resp()])
    r = p.complete(_req(), timeout_s=30)
    call = p.client.calls[0]
    assert "temperature" not in call and "top_p" not in call and "top_k" not in call
    assert call["messages"][-1]["role"] == "user" and len(call["messages"]) == 1          # no assistant prefill
    assert call["output_config"] == {"effort": "low"} and "thinking" not in call             # adaptive by default
    assert call["max_tokens"] == 8000 and isinstance(call["system"], str)
    assert r.text == OK                                    # thinking block skipped, text block used
    assert r.input_tokens == 3000 and r.output_tokens == 400


def test_images_are_base64_png_and_optionally_downscaled(tmp_path):
    pdf = _image_pages(1)
    p = make(tmp_path, [resp(), resp()], max_image_px=50)
    p.complete(_req(pdf), timeout_s=30)
    img = [c for c in p.client.calls[0]["messages"][0]["content"] if c["type"] == "image"]
    assert img and img[0]["source"]["media_type"] == "image/png"
    import base64
    import cv2
    import numpy as np
    a = cv2.imdecode(np.frombuffer(base64.b64decode(img[0]["source"]["data"]), np.uint8), cv2.IMREAD_COLOR)
    assert max(a.shape[:2]) == 50


def test_thinking_off_uses_the_model_specific_switch(tmp_path):
    h = make(tmp_path, [resp()], thinking="off")
    h.complete(_req(), timeout_s=30)
    assert h.client.calls[0]["thinking"] == {"type": "disabled"}
    s = make(tmp_path, [resp(model="claude-sonnet-5-5")], model="claude-sonnet-5-5", thinking="off")
    s.complete(_req(), timeout_s=30)
    assert s.client.calls[0]["thinking"] == {"type": "between_tools"}


def test_unapproved_models_are_refused_before_any_call(tmp_path):
    for m in ("claude-opus-5-5", "claude-fable-5-2", "claude-haiku-4-5", "gpt-x"):
        with pytest.raises(ProviderError, match="not approved"):
            make(tmp_path, [], model=m)
    assert set(PRICES) == {"claude-haiku-5-5", "claude-sonnet-5-5"}


def test_from_env_requires_key_and_both_budgets(tmp_path, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_BUDGET_USD", "ANTHROPIC_DOC_BUDGET_USD", "ANTHROPIC_MODEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ANTHROPIC_LEDGER", str(tmp_path / "l.jsonl"))
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        create_provider("anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    with pytest.raises(ProviderError, match="BUDGET"):
        create_provider("anthropic")
    monkeypatch.setenv("ANTHROPIC_BUDGET_USD", "1.00")
    with pytest.raises(ProviderError, match="BUDGET"):
        create_provider("anthropic")
    monkeypatch.setenv("ANTHROPIC_DOC_BUDGET_USD", "0.25")
    p = create_provider("anthropic")
    assert p.model == "claude-haiku-5-5" and p.ledger.total_limit == 1.0 and p.external


# --------------------------------------------------------------------------- structured outputs

def test_schema_mode_sends_the_schema_and_converts_to_the_shared_format(tmp_path):
    structured = json.dumps({"t": "motor_policy", "e": [
        {"field": "fuel", "v": "diesel", "p": 1, "l": "Fuel Type", "q": "Fuel Type: Diesel"},
        {"field": "cc", "v": 1497, "p": 1, "l": "Cubic Capacity", "q": "Cubic Capacity: 1497"},
        {"field": "fuel", "v": "petrol", "p": 1, "l": "Fuel", "q": "Fuel: Petrol"}],
        "n": [{"field": "mfg_year", "note": "invalid year 0001"}], "w": []})
    p = make(tmp_path, [resp(structured)], mode="schema")
    r = p.complete(_req(), timeout_s=30)
    call = p.client.calls[0]
    assert call["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
    assert any("constrained by a JSON schema" in c.get("text", "") for c in call["messages"][0]["content"])
    parsed = parse_response(r.text)
    assert [v.value for v in parsed.fields["fuel"].values] == ["diesel", "petrol"]       # conflicts kept
    assert parsed.fields["cc"].values[0].quote == "Cubic Capacity: 1497"
    assert parsed.fields["mfg_year"].note == "invalid year 0001"


def test_schema_is_closed_everywhere_and_lists_exactly_the_shared_fields():
    from extraction.response import FIELDS

    def objects(s):
        if isinstance(s, dict):
            if s.get("type") == "object":
                yield s
            for v in s.values():
                yield from objects(v)
        elif isinstance(s, list):
            for v in s:
                yield from objects(v)
    assert all(o.get("additionalProperties") is False and set(o["required"]) == set(o["properties"])
               for o in objects(SCHEMA))
    assert SCHEMA["properties"]["e"]["items"]["properties"]["field"]["enum"] == list(FIELDS)


def test_unparseable_schema_text_goes_to_the_normal_repair_path():
    assert schema_to_compact("not json") == "not json"
    assert schema_to_compact('{"t": "motor_policy"}') == '{"t": "motor_policy"}'


# --------------------------------------------------------------------------- cost and ledger

def test_cost_is_computed_from_actual_usage_and_settled(tmp_path):
    led = ledger(tmp_path)
    p = make(tmp_path, [resp(usage=(3000, 400))], led=led)
    r = p.complete(_req(), timeout_s=30)
    assert r.cost_usd == pytest.approx((3000 * 0.10 + 400 * 0.50) / 1e6)
    s = led.summary()
    assert s["spent_usd"] == pytest.approx(r.cost_usd, abs=1e-6) and s["open_reservations"] == 0


def test_long_prompt_tier_and_sonnet_prices(tmp_path):
    h = make(tmp_path, [])
    assert h.price(100_000, 0) == pytest.approx(0.01)
    assert h.price(100_001, 1000) == pytest.approx((100_001 * 0.50 + 1000 * 2.50) / 1e6)
    s = make(tmp_path, [], model="claude-sonnet-5-5")
    # three recovery calls of 8K input + 4K output: 3 * (0.016 + 0.040)
    assert 3 * s.price(8000, 4000) == pytest.approx(0.168)


def test_image_token_estimate_follows_the_28px_patch_formula():
    assert image_tokens(1240, 1754) == 45 * 63
    assert image_tokens(8000, 8000) == IMAGE_TOKEN_CAP


def test_request_over_the_overall_budget_is_never_sent(tmp_path):
    p = make(tmp_path, [resp()], led=ledger(tmp_path, total=0.001, doc=0.001))
    with pytest.raises(BudgetExceeded, match="overall budget"):
        p.complete(_req(), timeout_s=30)
    assert p.client.calls == []                            # refused before transmission
    assert not isinstance(BudgetExceeded("x"), RETRYABLE)


def test_per_document_limit_is_separate_per_document_and_run(tmp_path):
    led = ledger(tmp_path, total=1.0, doc=0.006)
    led.reserve("docA", 0.005, model="m", est_input=1, max_output=1)
    with pytest.raises(BudgetExceeded, match="per-document"):
        led.reserve("docA", 0.002, model="m", est_input=1, max_output=1)
    led.reserve("docB", 0.005, model="m", est_input=1, max_output=1)
    other_run = Ledger(led.path, 1.0, 0.006, run="sonnet")
    other_run.reserve("docA", 0.005, model="m", est_input=1, max_output=1)   # own per-document allowance
    with pytest.raises(BudgetExceeded, match="overall"):
        Ledger(led.path, 0.016, 0.5, run="x").reserve("docC", 0.002, model="m", est_input=1, max_output=1)


def test_unsettled_reservations_survive_a_restart_and_torn_lines_are_ignored(tmp_path):
    led = ledger(tmp_path, total=0.010)
    led.reserve("d", 0.008, model="m", est_input=1, max_output=1)            # process "crashes" before settling
    with open(led.path, "a", encoding="utf-8") as fh:
        fh.write('{"ev":"reserve","id":"torn","sc')                        # torn write during the crash
    again = ledger(tmp_path, total=0.010)
    assert again.summary()["open_reservations"] == 1
    assert again.summary()["spent_usd"] == pytest.approx(0.008)
    with pytest.raises(BudgetExceeded):
        again.reserve("d2", 0.003, model="m", est_input=1, max_output=1)


def test_concurrent_reservations_never_exceed_the_limit(tmp_path):
    ok, refused = [], []

    def worker():
        try:
            Ledger(tmp_path / "ledger.jsonl", 0.05, 1.0, run="c").reserve("d", 0.01, model="m", est_input=1,
                                                                           max_output=1)
            ok.append(1)
        except BudgetExceeded:
            refused.append(1)
    threads = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(ok) == 5 and len(refused) == 7


def test_actual_cost_above_the_estimate_is_recorded_not_hidden(tmp_path):
    led = ledger(tmp_path)
    p = make(tmp_path, [resp(usage=(900_000, 10))], led=led)     # far above the local input estimate
    r = p.complete(_req(), timeout_s=30)
    lines = [json.loads(x) for x in led.path.read_text().splitlines()]
    settle = [x for x in lines if x["ev"] == "settle"][0]
    assert settle["usd"] == pytest.approx(r.cost_usd) and "estimate" in settle["note"]
    assert led.summary()["spent_usd"] == pytest.approx(r.cost_usd, abs=1e-6)


def test_ledger_lines_hold_no_document_content_or_key(tmp_path):
    led = ledger(tmp_path)
    make(tmp_path, [resp()], led=led).complete(_req(), timeout_s=30)
    raw = led.path.read_text()
    assert "Diesel" not in raw and "PUNE" not in raw and KEY not in raw and "sk-ant" not in raw


# --------------------------------------------------------------------------- errors, retries, uncertain billing

@pytest.mark.parametrize("exc,expected,billing", [
    (lambda: anthropic.APITimeoutError(request=httpx.Request("POST", "https://x")), ProviderTimeout, "uncertain"),
    (lambda: anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")), ProviderUnavailable,
     "uncertain"),
    (lambda: http_err(anthropic.InternalServerError, 500, "boom"), ProviderUnavailable, "uncertain"),
    (lambda: http_err(anthropic.APIStatusError, 529, "Overloaded"), ProviderUnavailable, "uncertain"),
    (lambda: http_err(anthropic.RateLimitError, 429, "rate limited", {"retry-after": "7"}), ProviderRateLimited,
     "rejected"),
    (lambda: http_err(anthropic.RateLimitError, 429, "slow down", {"retry-after": "900"}), ProviderQuotaExhausted,
     "rejected"),
    (lambda: http_err(anthropic.BadRequestError, 400, "prompt is too long: 1200000 tokens"),
     ProviderRequestTooLarge, "rejected"),
    (lambda: http_err(anthropic.BadRequestError, 400, "invalid schema"), ProviderError, "rejected"),
])
def test_error_mapping_and_billing_status(tmp_path, exc, expected, billing):
    led = ledger(tmp_path)
    p = make(tmp_path, [exc()], led=led)
    with pytest.raises(expected) as info:
        p.complete(_req(), timeout_s=30)
    assert type(info.value) is expected
    settle = [json.loads(x) for x in led.path.read_text().splitlines()][-1]
    assert settle["status"] == billing
    spent = led.summary()["spent_usd"]
    if billing == "uncertain":
        assert spent > 0 and info.value.cost_usd == pytest.approx(spent, abs=1e-6)   # stays counted
    else:
        assert spent == 0


def test_rate_limit_carries_retry_after(tmp_path):
    p = make(tmp_path, [http_err(anthropic.RateLimitError, 429, "rate limited", {"retry-after": "7"})])
    with pytest.raises(ProviderRateLimited) as info:
        p.complete(_req(), timeout_s=30)
    assert info.value.retry_after == 7


def test_account_spend_limit_is_not_retried(tmp_path):
    p = make(tmp_path, [http_err(anthropic.RateLimitError, 429, "You have reached your specified API usage "
                                                                 "limits (spend limit)")])
    with pytest.raises(ProviderError) as info:
        p.complete(_req(), timeout_s=30)
    assert not isinstance(info.value, RETRYABLE)


def test_refusal_and_truncation_are_billed_and_never_parsed(tmp_path):
    led = ledger(tmp_path)
    p = make(tmp_path, [resp(stop="refusal", usage=(3000, 5)), resp('{"t": "motor_po', stop="max_tokens",
                                                                    usage=(3000, 8000))], led=led)
    with pytest.raises(ProviderError, match="declined") as a:
        p.complete(_req(), timeout_s=30)
    with pytest.raises(ProviderOutputTruncated) as b:
        p.complete(_req(), timeout_s=30)
    assert a.value.cost_usd > 0 and b.value.cost_usd == pytest.approx((3000 * 0.1 + 8000 * 0.5) / 1e6)
    assert led.summary()["spent_usd"] == pytest.approx(a.value.cost_usd + b.value.cost_usd, abs=1e-6)


def test_key_never_appears_in_errors_or_logs(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    p = make(tmp_path, [http_err(anthropic.AuthenticationError, 401, f"invalid x-api-key {KEY}"),
                        http_err(anthropic.BadRequestError, 400, f"bad request {KEY}")])
    for _ in range(2):
        with pytest.raises(ProviderError) as info:
            p.complete(_req(), timeout_s=30)
        assert KEY not in str(info.value) and "TESTSECRET" not in str(info.value)
    assert "TESTSECRET" not in caplog.text


# --------------------------------------------------------------------------- pipeline integration

def test_pipeline_retries_are_each_reserved_and_failed_billed_cost_is_reported(tmp_path):
    led = ledger(tmp_path)
    p = make(tmp_path, [anthropic.APITimeoutError(request=httpx.Request("POST", "https://x")), resp()], led=led)
    r = analyze_pdf(text_pdf(POLICY_TEXT), "x.pdf", p, external_authorized=True, sleep=lambda s: None)
    assert r.status == "rated" and r.extraction.usage.api_calls == 1 and r.extraction.usage.failed_calls == 1
    s = led.summary()
    assert s["uncertain"] == 1 and r.extraction.usage.est_cost_usd == pytest.approx(s["spent_usd"], abs=1e-5)
    assert [e.value.value for e in r.facts.fuel.values] == ["diesel"]


def test_truncated_output_splits_the_request(tmp_path):
    p = make(tmp_path, [resp('{"t":', stop="max_tokens"), resp(), resp()], max_images=4)
    r = analyze_pdf(_image_pages(2), "x.pdf", p, privacy="none", allow_unredacted=True, external_authorized=True,
                    sleep=lambda s: None)
    assert len(p.client.calls) == 3 and r.extraction.usage.batches == 2


def test_external_gate_and_redaction_still_apply(tmp_path):
    p = make(tmp_path, [resp()])
    r = analyze_pdf(text_pdf(POLICY_TEXT), "x.pdf", p, sleep=lambda s: None)        # not a sample, not authorised
    assert r.status == "extraction_failed" and r.extraction.stop_reason == "refused" and p.client.calls == []
    r = analyze_pdf(text_pdf(POLICY_TEXT), "x.pdf", p, external_authorized=True, sleep=lambda s: None)
    sent = " ".join(c.get("text", "") for c in p.client.calls[0]["messages"][0]["content"])
    assert "someone@example.com" not in sent and "9876543210" not in sent and "ABCDE1234F" not in sent
    assert "123456789012" not in sent


def test_checkpoint_keys_are_isolated_per_provider_model_and_mode(tmp_path):
    doc = load_pdf(text_pdf(POLICY_TEXT), "x.pdf")
    req = build_request(doc)
    keys = {ckpt_key(doc, make(tmp_path, [], model=m, mode=mo), req)
            for m in PRICES for mo in ("json", "schema")}
    groq_like = NS(name="groq", model="qwen/qwen3.8-27b")
    keys.add(ckpt_key(doc, groq_like, req))
    assert len(keys) == 5
    # Groq keys are unchanged by the new optional tag (saved replay checkpoints stay valid)
    import hashlib
    from extraction.prompt import PROMPT_VERSION
    h = hashlib.sha256()
    for part in (doc.sha256, PROMPT_VERSION, "groq", "qwen/qwen3.8-27b", repr(req.pages), repr(req.fields)):
        h.update(str(part).encode())
    for part in req.parts:
        h.update(getattr(part, "png", None) or getattr(part, "text", "").encode())
    assert ckpt_key(doc, groq_like, req) == h.hexdigest()[:40]


def test_recovery_can_use_a_different_explicit_provider(tmp_path):
    doc_pdf = text_pdf("Premium details\nTotal Package Premium 7,233.00\nTotal Premium Payable 8,535.00")
    primary = StaticProvider([json.dumps({"t": "motor_policy", "f": {}})])
    rec_answer = json.dumps({"t": "motor_policy", "f": {"net_premium": [[7233, 1, "Total Package Premium",
                                                                        "Total Package Premium 7,233.00"]]}})
    sonnet = make(tmp_path, [resp(rec_answer, model="claude-sonnet-5-5")], model="claude-sonnet-5-5")
    r = analyze_pdf(doc_pdf, "x.pdf", primary, recover_fields=("net_premium",), recovery_provider=sonnet,
                    external_authorized=True, sleep=lambda s: None)
    assert len(sonnet.client.calls) == 1 and primary.outputs == []
    assert [float(e.value) for e in r.facts.net_premium.values] == [7233]
    assert any("claude-sonnet-5-5" in n for n in r.extraction.recovery)
    assert r.extraction.usage.est_cost_usd > 0              # recovery cost included in the document's usage


def test_recovery_provider_alone_triggers_the_external_gate(tmp_path):
    sonnet = make(tmp_path, [], model="claude-sonnet-5-5")
    r = analyze_pdf(text_pdf(POLICY_TEXT), "x.pdf", StaticProvider([]), recover_fields=("net_premium",),
                    recovery_provider=sonnet, sleep=lambda s: None)
    assert r.extraction.stop_reason == "refused" and sonnet.client.calls == []
