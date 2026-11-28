"""Groq adapter tests against a FAKE client object (no network, no API key). They check request shape, budget
pacing, error mapping and batching; they say nothing about the real model's extraction quality."""
import json
from types import SimpleNamespace as NS

import groq
import httpx
import pytest

from extraction import analyze_pdf
from extraction.groq_provider import GroqProvider, _duration
from extraction.prompt import build_request
from extraction.provider import (ProviderQuotaExhausted, ProviderRateLimited, ProviderRequestTooLarge,
                                 ProviderResult, StaticProvider, create_provider)
from mock_responses import mock_output
from test_extraction import POLICY_TEXT, text_pdf, load_pdf

HDRS = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "7000",
        "x-ratelimit-reset-tokens": "7.5s", "x-ratelimit-limit-requests": "1000",
        "x-ratelimit-remaining-requests": "999"}


class FakeRaw:
    def __init__(self, content, headers=HDRS, finish="stop", usage=(5000, 900)):
        self.headers = headers
        self._resp = NS(model="qwen/qwen3.8-27b", usage=NS(prompt_tokens=usage[0], completion_tokens=usage[1]),
                        choices=[NS(finish_reason=finish, message=NS(content=content))])

    def parse(self):
        return self._resp


class FakeClient:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), []
        self.chat = NS(completions=NS(with_raw_response=NS(create=self._create)))
        self.models = NS(list=lambda: NS(data=[NS(id="qwen/qwen3.8-27b", owned_by="Alibaba", active=True,
                                                     context_window=131072)]))

    def _create(self, **kw):
        self.calls.append(kw)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def err(cls, status, message, headers=None):
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    resp = httpx.Response(status, headers=headers or {}, request=req)
    return cls(message, response=resp, body={"error": {"message": message}})


def provider(outcomes, **kw):
    kw.setdefault("tpm_limit", 8000)            # known limits (as confirmed by preflight) unless a test overrides
    clock = {"t": 0.0}
    waits = []
    p = GroqProvider("gsk_TESTSECRET", client=FakeClient(outcomes), sleep=lambda s: (waits.append(s),
                     clock.__setitem__("t", clock["t"] + s)), clock=lambda: clock["t"], **kw)
    return p, waits


def test_duration_parser():
    assert _duration("7.66s") == pytest.approx(7.66)
    assert _duration("2m59.56s") == pytest.approx(179.56)
    assert _duration("350ms") == pytest.approx(0.35)
    assert _duration(None) is None


def test_request_shape_json_mode_and_images():
    doc = load_pdf(text_pdf(POLICY_TEXT, image_page=True), "x.pdf")
    p, _ = provider([FakeRaw('{"document_type":"motor_policy","fields":{}}')])
    res = p.complete(build_request(doc), timeout_s=30)
    call = p.client.calls[0]
    assert call["response_format"] == {"type": "json_object"} and call["temperature"] == 0
    assert call["model"] == "qwen/qwen3.8-27b" and call["reasoning_effort"] == "none"
    content = call["messages"][1]["content"]
    assert any(c["type"] == "image_url" and c["image_url"]["url"].startswith("data:image/png;base64,")
               for c in content)
    assert any("PAGE 2 (image follows)" in c.get("text", "") for c in content)
    assert isinstance(res, ProviderResult) and res.input_tokens == 5000 and res.output_tokens == 900
    assert res.cost_usd == pytest.approx((5000 * 0.80 + 900 * 4.00) / 1e6)
    assert p.tpm_limit == 8000 and p.last_limits["remaining_requests_today"] == "999"


def test_reasoning_param_dropped_if_rejected():
    p, _ = provider([err(groq.BadRequestError, 400, "reasoning_effort is not supported for this model"),
                     FakeRaw('{"document_type":"motor_policy","fields":{}}')])
    p.complete(build_request(load_pdf(text_pdf(POLICY_TEXT), "x.pdf")), timeout_s=30)
    assert "reasoning_effort" not in p.client.calls[1] and p.reasoning_effort is None


def test_images_per_request_follow_tpm_budget():
    p, _ = provider([], tpm_limit=8000)
    assert p.max_images_for(3000) == 2           # 8000 - ~1000 prompt - 2500 output -> 2 x 2048
    p.tpm_limit = 250_000
    assert p.max_images_for(3000) == 3           # hard maximum of 3 images per request
    p.tpm_limit = 4000
    with pytest.raises(ProviderRequestTooLarge):
        p.max_images_for(3000)


def test_pacing_waits_for_token_window():
    p, waits = provider([FakeRaw("{}", headers={**HDRS, "x-ratelimit-remaining-tokens": "100"}), FakeRaw("{}")])
    req = build_request(load_pdf(text_pdf(POLICY_TEXT), "x.pdf"))
    p.complete(req, timeout_s=30)
    p.complete(req, timeout_s=30)
    # own 60 s window (conservative) or the header reset, whichever demands more; never less than the header
    assert waits and waits[0] >= 8.0


@pytest.mark.parametrize("exc,expected", [
    (err(groq.RateLimitError, 429, "Rate limit reached on tokens per minute (TPM): Limit 8000",
         {"retry-after": "6"}), ProviderRateLimited),
    (err(groq.RateLimitError, 429, "Rate limit reached on tokens per day (TPD): Limit 200000",
         {"retry-after": "4000"}), ProviderQuotaExhausted),
    (err(groq.APIStatusError, 413, "Request too large for model"), ProviderRequestTooLarge),
])
def test_rate_limit_and_size_errors_are_classified(exc, expected):
    p, _ = provider([exc])
    with pytest.raises(expected) as e:
        p.complete(build_request(load_pdf(text_pdf(POLICY_TEXT), "x.pdf")), timeout_s=30)
    assert "gsk_" not in str(e.value)
    if expected is ProviderRateLimited:
        assert e.value.retry_after == 6


def test_auth_error_never_reveals_key():
    p, _ = provider([err(groq.AuthenticationError, 401, "Invalid API Key gsk_TESTSECRET")])
    with pytest.raises(Exception) as e:
        p.complete(build_request(load_pdf(text_pdf(POLICY_TEXT), "x.pdf")), timeout_s=30)
    assert "TESTSECRET" not in str(e.value)


def test_truncated_output_is_reported_not_parsed():
    p, _ = provider([FakeRaw('{"document_type": "motor_pol', finish="length")])
    with pytest.raises(ProviderRequestTooLarge):
        p.complete(build_request(load_pdf(text_pdf(POLICY_TEXT), "x.pdf")), timeout_s=30)


def test_missing_key_gives_configuration_error(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(Exception, match="GROQ_API_KEY is not set"):
        create_provider("groq")


def test_model_is_configurable(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
    monkeypatch.setenv("GROQ_MODEL", "some/other-model")
    assert create_provider("groq").model == "some/other-model"


# --------------------------------------------------------------------------- batching + merge (mocked provider)

def multipage(n):
    return text_pdf(*([POLICY_TEXT] * 0), image_page=False) if n == 0 else _image_pages(n)


def _image_pages(n):
    import fitz
    doc = fitz.open()
    for _ in range(n):
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 140), 0)
        pix.set_rect(pix.irect, (230, 230, 230))
        page = doc.new_page()
        page.insert_image(page.rect, pixmap=pix)
    return doc.tobytes()


def test_batches_keep_original_page_numbers_and_merge_conflicts():
    def answer(req):                     # each batch reports an NCB value from its first page
        page = req.pages[0]
        return json.dumps({"document_type": "motor_policy", "fields": {
            "insurer": {"values": [{"value": "Go Digit General Insurance", "page": page, "quote": "Go Digit"}]},
            "ncb_percent": {"values": [{"value": "20" if page == 1 else "25", "page": page, "quote": "NCB"}]}}})
    p = StaticProvider([answer, answer, answer], max_images=2)
    r = analyze_pdf(_image_pages(5), "x.pdf", p, privacy="none", sleep=lambda s: None)
    assert [q.pages for q in p.requests] == [[1, 2], [3, 4], [5]]
    assert all(q.image_count() <= 2 for q in p.requests)
    assert sorted(e.value for e in r.facts.ncb_percent.distinct()) == [20, 25]      # conflict kept
    assert {c.page for e in r.facts.insurer.values for c in e.citations} == {1, 3, 5}
    assert r.extraction.usage.batches == 3 and r.extraction.usage.api_calls == 3


def test_value_citing_a_page_outside_its_batch_is_dropped():
    def answer(req):
        return json.dumps({"document_type": "motor_policy", "fields": {
            "cc": {"values": [{"value": 1200, "page": 5, "quote": "1200"}]}}})
    p = StaticProvider([answer, answer, answer], max_images=2)
    r = analyze_pdf(_image_pages(5), "x.pdf", p, privacy="none", sleep=lambda s: None)
    assert [c.page for e in r.facts.cc.values for c in e.citations] == [5]
    assert sum("was not sent" in i.detail for i in r.extraction.issues) == 2


def test_unredacted_images_never_go_to_external_provider_without_approval():
    class External(StaticProvider):
        external = True
    p = External([mock_output("pvt-car-satp-go-digit")])
    r = analyze_pdf(_image_pages(1), "x.pdf", p, privacy="none", sleep=lambda s: None)
    assert r.status == "extraction_failed" and "refused" in r.error and not p.requests


def test_redaction_step_replaces_images_before_sending():
    from extraction.localocr import PageScan
    seen = {}

    def fake_scan(png):
        return PageScan(lines=[], text="Registration No HR-26 Fuel Type Petrol Total Premium",
                        triage_hits=["registration", "fuel", "premium"])

    def fake_redact(sc, names):
        seen["names"] = names
        sc.png, sc.masks = b"PNG-redacted", [("x", (0, 0, 1, 1))]
        return sc
    p = StaticProvider([mock_output("pvt-car-satp-go-digit")])
    r = analyze_pdf(_image_pages(1), "x.pdf", p, privacy="redact", scanner=fake_scan, redactor=fake_redact,
                    sleep=lambda s: None)
    assert p.requests[0].parts[-1].png == b"PNG-redacted"
    assert r.extraction.pages[0].redactions == 1 and "names" in seen


def test_triage_skips_pages_and_drops_their_images():
    from extraction.localocr import PageScan
    calls = {"n": 0}

    def fake_scan(png):
        calls["n"] += 1
        hits = ["premium", "registration"] if calls["n"] == 2 else []
        # realistic OCR output: pages with no recognised text are never sent, which is not what this tests
        return PageScan(lines=[], text="Recognised page text long enough for redaction checks", triage_hits=hits)

    def fake_redact(sc, names):
        sc.png = b"PNG-redacted"
        return sc
    p = StaticProvider([mock_output("pvt-car-satp-go-digit", insurer={"values": []})])
    r = analyze_pdf(_image_pages(3), "x.pdf", p, privacy="redact", scanner=fake_scan, redactor=fake_redact,
                    sleep=lambda s: None)
    assert p.requests[0].pages == [2]
    assert r.extraction.usage.pages_sent == 1 and r.extraction.usage.pages_total == 3


def test_names_found_on_one_page_are_masked_in_text_elsewhere():
    from extraction.privacy import redact
    assert redact("Footer: CREENA KUMARI UP78", ["REENAKUMARI"]).count("[NAME]") == 1


def test_external_provider_refuses_non_sample_documents(monkeypatch):
    """Real-user transmission stays disabled: only bundle sample PDFs (by SHA-256) may reach an external provider."""
    class External(StaticProvider):
        external = True
    monkeypatch.delenv("RATER_ALLOW_EXTERNAL_UPLOADS", raising=False)
    p = External([mock_output("pvt-car-satp-go-digit")])
    r = analyze_pdf(_image_pages(1), "upload.pdf", p, sleep=lambda s: None)
    assert r.status == "extraction_failed" and "non-sample documents" in r.error and not p.requests



def test_input_tokens_per_minute_limit_is_learned_from_413_and_used_for_batching():
    p, _ = provider([err(groq.APIStatusError, 413, "Request too large for model on input tokens per minute (ITPM): "
                                                   "Limit 7000, Requested 7059")])
    with pytest.raises(ProviderRequestTooLarge):
        p.complete(build_request(load_pdf(text_pdf(POLICY_TEXT), "x.pdf")), timeout_s=30)
    assert p.itpm_limit == 7000
    assert p.max_images_for(3000) == 2                # (7000 - ~1000 prompt) // 2048


def test_too_large_batch_is_split_not_failed():
    def answer(req):
        if req.image_count() > 1:
            raise ProviderRequestTooLarge("too large")
        return mock_output("pvt-car-satp-go-digit")
    p = StaticProvider([answer] * 5, max_images=3)
    r = analyze_pdf(_image_pages(3), "x.pdf", p, privacy="none", sleep=lambda s: None)
    assert r.status == "rated"
    assert [q.pages for q in p.requests] == [[1, 2, 3], [1], [2, 3], [2], [3]]
    assert r.extraction.usage.pages_sent == 3 and r.extraction.usage.failed_calls == 2
