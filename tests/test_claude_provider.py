"""Claude provider: request shape, cost accounting, error mapping and the spending limits. A fake client replaces
the Anthropic SDK client, so these tests never touch the network and never need a key."""
import json
from types import SimpleNamespace as NS

import pytest

from extraction import extract
from extraction.claude_provider import ClaudeProvider, SpendLedger, _strip_fences
from extraction.prompt import ExtractionRequest, ImagePart, TextPart
from extraction.provider import (PROVIDERS, ProviderBudgetExceeded, ProviderError, ProviderOutputTruncated,
                                 ProviderQuotaExhausted, ProviderRateLimited, ProviderRequestTooLarge,
                                 ProviderTimeout, ProviderUnavailable)
from mock_responses import mock_output
from test_extraction import POLICY_TEXT, text_pdf

try:
    import httpx2 as httpx             # anthropic 1.x+ is built on httpx2
except ImportError:                    # pragma: no cover - older SDKs
    import httpx


class FakeMessages:
    def __init__(self, text='{"document_type":"motor_policy","fields":{}}', stop="end_turn", tin=1000, tout=200):
        self.calls, self.text, self.stop, self.tin, self.tout, self.raise_ = [], text, stop, tin, tout, None

    def create(self, **kw):
        self.calls.append(kw)
        if self.raise_:
            raise self.raise_
        return NS(stop_reason=self.stop, model="claude-opus-5-5",
                  content=[NS(type="thinking", thinking=""), NS(type="text", text=self.text)],
                  usage=NS(input_tokens=self.tin, output_tokens=self.tout, cache_read_input_tokens=0,
                           cache_creation_input_tokens=0))


def provider(messages=None, **kw):
    messages = messages or FakeMessages()
    return ClaudeProvider("sk-ant-test", client=NS(messages=messages), **kw), messages


def request(images=1, chars=200):
    parts = [TextPart(page=1, text="x" * chars)] + [ImagePart(page=1, png=b"\x89PNG") for _ in range(images)]
    return ExtractionRequest(system="SYS", parts=parts, response_schema={}, pages=[1])


# --------------------------------------------------------------------------- request shape and result

def test_request_shape_and_result():
    p, m = provider()
    p.max_output_tokens = 8000
    r = p.complete(request(), timeout_s=30)
    call = m.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["max_tokens"] == 8000 and call["output_config"] == {"effort": "medium"}
    assert not {"temperature", "top_p", "top_k"} & set(call), "current Claude models reject sampling parameters"
    assert call["system"].startswith("SYS") and "JSON object" in call["system"]
    assert [c["type"] for c in call["messages"][0]["content"]] == ["text", "image"]
    assert call["messages"][0]["content"][1]["source"]["media_type"] == "image/png"
    assert json.loads(r.text)["document_type"] == "motor_policy"
    assert (r.input_tokens, r.output_tokens) == (1000, 200)
    assert r.cost_usd == pytest.approx((1000 * 4.00 + 200 * 20.00) / 1e6)


def test_registered_and_fences_are_stripped():
    assert "claude" in PROVIDERS
    assert _strip_fences('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert _strip_fences('{"a": 1}') == '{"a": 1}'


def test_truncated_and_refused_outputs_raise_but_are_still_billed():
    p, m = provider()
    m.stop = "max_tokens"
    with pytest.raises(ProviderOutputTruncated):
        p.complete(request(), timeout_s=30)
    m.stop = "refusal"
    with pytest.raises(ProviderError):
        p.complete(request(), timeout_s=30)
    assert p.ledger.total() == pytest.approx(2 * (1000 * 4.00 + 200 * 20.00) / 1e6)


def test_key_is_required_and_unknown_price_is_refused(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        ClaudeProvider.from_env()
    with pytest.raises(ProviderError, match="no known price"):       # cost would be 0 and the limits meaningless
        ClaudeProvider("sk-ant-test", "claude-future-9", client=object())
    ClaudeProvider("sk-ant-test", "claude-future-9", client=object(), price_in=1.0, price_out=2.0)


# --------------------------------------------------------------------------- error mapping

def _status_error(cls, status, headers=None, body=None):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx.Response(status, headers=headers or {}, request=req), body=body)


@pytest.mark.parametrize("build,expected", [
    (lambda a, req: a.APITimeoutError(request=req), ProviderTimeout),
    (lambda a, req: a.APIConnectionError(request=req), ProviderUnavailable),
    (lambda a, req: _status_error(a.RateLimitError, 429, {"retry-after": "7"}), ProviderRateLimited),
    (lambda a, req: _status_error(a.RateLimitError, 429, {"retry-after": "900"}), ProviderQuotaExhausted),
    (lambda a, req: _status_error(a.InternalServerError, 529), ProviderUnavailable),
    (lambda a, req: _status_error(a.AuthenticationError, 401), ProviderError),
    (lambda a, req: _status_error(a.BadRequestError, 400, body={"error": {"message": "prompt is too long"}}),
     ProviderRequestTooLarge),
])
def test_errors_map_onto_provider_exceptions(build, expected):
    import anthropic
    p, m = provider()
    m.raise_ = build(anthropic, httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    with pytest.raises(expected) as e:
        p.complete(request(), timeout_s=30)
    assert "sk-ant" not in str(e.value)
    if expected is ProviderTimeout:        # a timed-out request may still have been billed: its worst case counts
        assert p.ledger.total() == pytest.approx(p.worst_case_cost(request()), abs=1e-5)
    else:                                  # an error answer, or a connection that never reached the API, costs nothing
        assert p.ledger.total() == 0, "a failed call records no spend"


def test_rate_limit_carries_retry_after():
    import anthropic
    p, m = provider()
    m.raise_ = _status_error(anthropic.RateLimitError, 429, {"retry-after": "7"})
    with pytest.raises(ProviderRateLimited) as e:
        p.complete(request(), timeout_s=30)
    assert e.value.retry_after == 7


# --------------------------------------------------------------------------- spending limits

def test_per_document_limit_is_enforced_before_the_request_is_sent():
    p, m = provider(max_document_usd=0.30)
    need = p.worst_case_cost(request())
    assert 0.15 < need < 0.30                             # one worst-case call (8k reserved output) fits the cap...
    p.complete(request(), timeout_s=30)                   # ...so a first call is allowed; its actual cost is tiny
    p.ledger.add(0.20, doc="doc-A")                       # but with $0.20 already spent another worst case cannot fit
    p.begin_document("doc-A")
    calls_before = len(m.calls)
    with pytest.raises(ProviderBudgetExceeded, match="per-document"):
        p.complete(request(), timeout_s=30)
    assert len(m.calls) == calls_before, "nothing may be sent once the limit would be exceeded"


def test_per_document_count_survives_a_restart_and_is_separate_per_document(tmp_path):
    path = tmp_path / "l.jsonl"
    p1, _ = provider(ledger=SpendLedger(path), max_document_usd=0.30, daily_usd=99, total_usd=99)
    p1.begin_document("doc-A")
    p1.complete(request(), timeout_s=30)
    spent = p1.doc_spent
    assert spent > 0
    p2, m2 = provider(ledger=SpendLedger(path), max_document_usd=0.30, daily_usd=99, total_usd=99)   # "restart"
    p2.begin_document("doc-A")                                       # the retry of the same document run
    assert p2.doc_spent == pytest.approx(spent), "a crash and retry must not reset the per-document count"
    p2.begin_document("doc-B")
    assert p2.doc_spent == 0, "another document starts from zero"


def test_worst_case_reservation_uses_the_full_output_cap():
    p, _ = provider(max_output_tokens=8000)
    one_image = p.worst_case_cost(request(images=1))
    assert one_image >= 8000 * 20.0 / 1e6                 # the whole output allowance is reserved
    assert p.worst_case_cost(request(images=4)) > one_image


def test_daily_limit_pauses_like_a_quota_and_reports_when_room_returns():
    now = [1_000_000.0]
    ledger = SpendLedger(None, clock=lambda: now[0])
    ledger.add(2.90)
    now[0] += 3600
    ledger.add(0.05)
    p, m = provider(ledger=ledger, daily_usd=3.00)
    with pytest.raises(ProviderQuotaExhausted) as e:
        p.complete(request(), timeout_s=30)
    assert m.calls == []
    assert 0 < e.value.retry_after <= 86400 - 3600 + 2    # the first (2.90) entry ages out ~23 h from now
    now[0] += 86400                                        # a day later the window is empty again
    p.complete(request(), timeout_s=30)
    assert len(m.calls) == 1


def test_lifetime_limit_is_enforced():
    ledger = SpendLedger(None)
    ledger.add(9.95)
    p, m = provider(ledger=ledger, total_usd=10.00, daily_usd=100.0)
    with pytest.raises(ProviderBudgetExceeded, match="lifetime"):
        p.complete(request(), timeout_s=30)
    assert m.calls == []


def test_ledger_persists_across_restarts_and_ignores_damaged_lines(tmp_path):
    path = tmp_path / "spend.jsonl"
    a = SpendLedger(path)
    a.add(0.5)
    a.add(0.25, note="x")
    with open(path, "a") as fh:
        fh.write("not json\n{\"t\": \"bad\"}\n")
    b = SpendLedger(path)
    assert b.total() == pytest.approx(0.75) and b.window() == pytest.approx(0.75)
    p, _ = provider(ledger=b, total_usd=0.76)
    with pytest.raises(ProviderBudgetExceeded):
        p.complete(request(), timeout_s=30)


def test_from_env_reads_limits_and_defaults_are_conservative(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    for k in ("ANTHROPIC_MODEL", "ANTHROPIC_MAX_DOCUMENT_USD", "ANTHROPIC_DAILY_BUDGET_USD",
              "ANTHROPIC_TOTAL_BUDGET_USD", "ANTHROPIC_MAX_OUTPUT_TOKENS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ANTHROPIC_LEDGER_PATH", str(tmp_path / "l.jsonl"))
    p = ClaudeProvider.from_env(client=object())
    assert (p.max_document_usd, p.daily_usd, p.total_usd, p.max_output_tokens) == (0.75, 3.00, 10.00, 8000)
    monkeypatch.setenv("ANTHROPIC_DAILY_BUDGET_USD", "1.5")
    assert ClaudeProvider.from_env(client=object()).daily_usd == 1.5


# --------------------------------------------------------------------------- through the real pipeline

def _pipeline_provider(**kw):
    out = mock_output("pvt-car-satp-go-digit")
    p, m = provider(FakeMessages(text=out, tin=3000, tout=900), **kw)
    return p, m


def test_pipeline_stops_cleanly_when_the_document_limit_is_reached():
    p, m = _pipeline_provider(max_document_usd=0.02)       # below even one worst-case call
    from extraction.document import load_pdf
    rep, facts = extract(load_pdf(text_pdf(POLICY_TEXT), "x.pdf"), p, privacy="none", allow_unredacted=True,
                         external_authorized=True, sleep=lambda s: None)
    assert m.calls == [], "no request may be sent"
    assert rep.status in ("failed", "partial") and "spending limit" in (rep.error or "") + " ".join(rep.incomplete)
    assert rep.usage.est_cost_usd == 0 and p.ledger.total() == 0


def test_pipeline_records_actual_cost_in_the_report_and_the_ledger():
    p, m = _pipeline_provider(max_document_usd=5.0)
    from extraction.document import load_pdf
    rep, facts = extract(load_pdf(text_pdf(POLICY_TEXT), "x.pdf"), p, privacy="none", allow_unredacted=True,
                         external_authorized=True, sleep=lambda s: None)
    assert len(m.calls) == rep.usage.api_calls >= 1
    assert rep.usage.est_cost_usd > 0
    assert rep.usage.est_cost_usd == pytest.approx(p.ledger.total(), abs=1e-5)
    assert rep.usage.input_tokens == 3000 * rep.usage.api_calls


# --------------------------------------------------------------------------- durability and concurrency

def test_two_processes_share_one_view_of_the_spend(tmp_path):
    path = tmp_path / "l.jsonl"
    a, ma = provider(ledger=SpendLedger(path), total_usd=1.00, daily_usd=99, max_document_usd=99)
    b, mb = provider(ledger=SpendLedger(path), total_usd=1.00, daily_usd=99, max_document_usd=99)
    spent = 0.0
    for who in (a, b) * 30:                       # alternate: each sees the other's spend because every check re-reads
        try:
            who.complete(request(), timeout_s=5)
            spent += (1000 * 4.00 + 200 * 20.00) / 1e6
        except ProviderBudgetExceeded:
            pass
    assert len(ma.calls) + len(mb.calls) > 0
    assert a.ledger.total() <= 1.00 + 1e-9 and spent <= 1.00 + 1e-9, "the lifetime cap holds across processes"


def test_a_killed_request_still_counts_at_its_worst_case(tmp_path):
    path = tmp_path / "l.jsonl"
    p, m = provider(ledger=SpendLedger(path))
    m.create = lambda **kw: (_ for _ in ()).throw(SystemExit("killed mid-request"))
    with pytest.raises(SystemExit):
        p.complete(request(), timeout_s=5)
    fresh = SpendLedger(path)                     # a new process after the crash
    assert fresh.total() == pytest.approx(p.worst_case_cost(request()), abs=1e-5)
    assert len(fresh.unsettled()) == 1


def test_reservation_is_atomic_under_threads(tmp_path):
    import threading
    path = tmp_path / "l.jsonl"
    caps = {"document": 99, "daily": 99, "total": 0.50}
    ledger = SpendLedger(path)
    granted, refused = [], []

    def worker():
        try:
            granted.append(SpendLedger(path).reserve(0.20, "d", 0, caps))
        except ProviderBudgetExceeded:
            refused.append(1)
    threads = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(granted) == 2 and len(refused) == 10, "0.50 allows exactly two 0.20 reservations, never three"
    assert ledger.total() == pytest.approx(0.40)


def test_seeding_is_idempotent(tmp_path):
    path = tmp_path / "l.jsonl"
    assert SpendLedger(path).record_once("pre-ledger", 0.73, note="estimate before the ledger") is True
    assert SpendLedger(path).record_once("pre-ledger", 0.73) is False        # second run: no double counting
    assert SpendLedger(path).record_once("pre-ledger", 9.99) is False        # even with another amount
    assert SpendLedger(path).total() == pytest.approx(0.73)


def test_seed_script_is_idempotent_and_reports(tmp_path, capsys):
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "scripts"))
    import seed_spend_ledger as seed
    path = str(tmp_path / "l.jsonl")
    assert seed.main(["--path", path, "--usd", "0.73", "--key", "k1", "--at", "2026-11-29T16:50:00Z"]) == 0
    assert seed.main(["--path", path, "--usd", "0.73", "--key", "k1", "--at", "2026-11-29T16:50:00Z"]) == 0
    out = capsys.readouterr().out
    assert "added" in out and "already recorded" in out
    assert SpendLedger(path).total() == pytest.approx(0.73)
