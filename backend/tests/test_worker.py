"""Durable jobs with scripted mock providers (no Groq): completion with verbatim results, quota-aware resumption
with zero repeated calls, crash recovery via lease expiry, retries/backoff, partial results that never show rates,
server-side authorization of external processing, fencing and deletion during processing."""
import json

import pytest

from backend.app.api import job_view
from backend.worker import queue
from backend.worker.main import Worker
from backend.worker.run_job import process
from extraction import analyze_pdf
from extraction.provider import (ProviderOutputTruncated, ProviderQuotaExhausted, ProviderTimeout)

from .conftest import BOTH, PAGE1, PAGE2, ScriptedProvider, policy_pdf, upload


@pytest.fixture
def uploaded(client, make_user):
    def make(external_ok=False, salt=""):
        uid, h = make_user(external=external_ok)
        body = upload(client, h, policy_pdf(salt=salt)).json()
        return uid, h, body["document"]["id"], body["job"]["id"]
    return make


def job(db, job_id):
    with db.service_tx() as cur:
        cur.execute("select * from public.jobs where id = %s", (job_id,))
        return cur.fetchone()


def analyses(db, doc_id):
    with db.service_tx() as cur:
        cur.execute("select * from public.analyses where document_id = %s order by created_at", (doc_id,))
        return cur.fetchall()


def run(db, storage, settings, provider, worker_id="w1"):
    return Worker(db, storage, provider, settings, worker_id, extract_kw={"sleep": lambda s: None}).run_once()


def make_due(db, job_id):
    with db.service_tx() as cur:
        cur.execute("update public.jobs set next_attempt_at = now() - interval '1 second' where id = %s", (job_id,))
        cur.execute("delete from public.provider_quota")


# ------------------------------------------------------------------ completion

def test_completed_job_stores_the_analysis_result_verbatim(db, storage, settings, client, uploaded):
    _, h, doc_id, job_id = uploaded()
    provider = ScriptedProvider([BOTH])
    assert run(db, storage, settings, provider)
    j = job(db, job_id)
    assert j["status"] == "completed" and j["attempts"] == 1 and j["lease_owner"] is None and j["finished_at"]
    [a] = analyses(db, doc_id)
    assert a["is_final"] and a["outcome"] == "rated"
    # the stored result is exactly what the engines produced: evidence, candidates, trace, interpretations
    with db.service_tx() as cur:
        cur.execute("select storage_path from public.documents where id = %s", (doc_id,))
        pdf = storage.get(cur.fetchone()["storage_path"])
    expected = analyze_pdf(pdf, "policy.pdf", ScriptedProvider([BOTH])).model_dump(mode="json")
    stored = a["result"]
    for volatile in ("extraction",):              # timings differ run to run; compare the rest exactly
        stored, expected = {**stored, volatile: None}, {**expected, volatile: None}
    assert stored == expected
    assert a["result"]["rating"]["trace"] and "candidates" in a["result"]["rating"]
    body = client.get(f"/v1/analyses/{a['id']}", headers=h).json()
    assert body["display_status"] == "final" and body["result"]["rating"] == a["result"]["rating"]
    assert body["rating_withheld"] is None
    assert not run(db, storage, settings, ScriptedProvider([]))      # nothing left to do


def test_progress_is_recorded(db, storage, settings, uploaded):
    _, _, _, job_id = uploaded()
    seen = []

    def spy(request):
        seen.append(job(db, job_id)["progress"])
        return BOTH
    run(db, storage, settings, ScriptedProvider([spy]))
    assert seen and seen[-1]["stage"] in ("ocr", "extract")


# ------------------------------------------------------------------ quota-aware resumption

def test_quota_stop_keeps_finished_tasks_and_resumes_with_no_repeated_calls(db, storage, settings, client, uploaded):
    _, h, doc_id, job_id = uploaded()
    first = ScriptedProvider([ProviderOutputTruncated("cap"), PAGE1,
                              ProviderQuotaExhausted("tokens per day (TPD)", retry_after=393.5)])
    assert run(db, storage, settings, first)
    j = job(db, job_id)
    assert j["status"] == "quota_blocked" and j["error_code"] == "provider_quota" and j["attempts"] == 1
    assert 393 < (j["resume_at"] - j["updated_at"]).total_seconds() < 600
    assert analyses(db, doc_id) == []                               # nothing shown as a result yet
    with db.service_tx() as cur:
        cur.execute("select count(*) n from public.extraction_checkpoints where document_id = %s", (doc_id,))
        assert cur.fetchone()["n"] == 2                             # the split marker + page 1
    api_job = client.get(f"/v1/jobs/{job_id}", headers=h).json()
    assert api_job["status"] == "quota_blocked" and api_job["resume_at"]

    idle = ScriptedProvider([PAGE2])
    assert not run(db, storage, settings, idle) and idle.calls == 0  # provider blocked: no claim, no call

    make_due(db, job_id)                                             # the reset time has passed
    second = ScriptedProvider([PAGE2])
    assert run(db, storage, settings, second)
    assert second.calls == 1                                         # only the unfinished page was sent
    j = job(db, job_id)
    assert j["status"] == "completed" and j["attempts"] == 1        # waiting for quota is not a failed attempt
    [a] = analyses(db, doc_id)
    assert a["is_final"]
    facts = a["result"]["facts"]
    assert facts["make"]["values"] and facts["insurer"]["values"]   # both halves merged


def test_quota_before_any_work_blocks_new_jobs_too(db, storage, settings, uploaded):
    _, _, _, job1 = uploaded(salt="1")
    _, _, _, job2 = uploaded(salt="2")
    assert run(db, storage, settings, ScriptedProvider([ProviderQuotaExhausted("RPD")]))
    statuses = {job(db, job1)["status"], job(db, job2)["status"]}
    assert statuses == {"quota_blocked", "queued"}
    assert not run(db, storage, settings, ScriptedProvider([BOTH]))  # the queued one waits for the reset


# ------------------------------------------------------------------ crash recovery and fencing

def test_crashed_worker_lease_expires_and_another_worker_finishes(db, storage, settings, uploaded):
    _, _, doc_id, job_id = uploaded()
    with db.service_tx() as cur:
        crashed = queue.claim(cur, "dead-worker", settings.lease_s)   # claimed, then the process died
    assert str(crashed["id"]) == job_id
    assert not run(db, storage, settings, ScriptedProvider([BOTH]), "w2")   # lease still valid: not stolen
    with db.service_tx() as cur:
        cur.execute("update public.jobs set lease_expires_at = now() - interval '1 second' where id = %s", (job_id,))
    assert run(db, storage, settings, ScriptedProvider([BOTH]), "w2")
    j = job(db, job_id)
    assert j["status"] == "completed" and j["attempts"] == 2
    with db.service_tx() as cur:                                     # the dead worker can no longer write
        assert not queue.finish(cur, job_id, "dead-worker", "failed")
        assert not queue.renew(cur, job_id, "dead-worker", 60)


def test_repeated_crashes_end_in_failed_not_an_endless_loop(db, storage, settings, uploaded):
    _, _, _, job_id = uploaded()
    for _ in range(3):
        with db.service_tx() as cur:
            queue.claim(cur, "dying", settings.lease_s)
            cur.execute("update public.jobs set lease_expires_at = now() - interval '1 second' where id = %s",
                        (job_id,))
    provider = ScriptedProvider([BOTH])
    assert run(db, storage, settings, provider)
    j = job(db, job_id)
    assert j["status"] == "failed" and j["error_code"] == "worker_lost" and provider.calls == 0


def test_checkpoints_survive_a_crash_mid_extraction(db, storage, settings, uploaded):
    _, _, _, job_id = uploaded()

    class Crash(BaseException):                                     # like SIGKILL: nothing gets to clean up
        pass
    with pytest.raises(Crash):
        run(db, storage, settings, ScriptedProvider([ProviderOutputTruncated("cap"), PAGE1, Crash()]), "w1")
    with db.service_tx() as cur:
        cur.execute("update public.jobs set lease_expires_at = now() - interval '1 second' where id = %s", (job_id,))
    resumed = ScriptedProvider([PAGE2])
    assert run(db, storage, settings, resumed, "w2")
    assert resumed.calls == 1 and job(db, job_id)["status"] == "completed"


# ------------------------------------------------------------------ retries, partial, failed

def test_transient_errors_retry_with_backoff_then_fail(db, storage, settings, uploaded):
    _, _, doc_id, job_id = uploaded()
    timeouts = [ProviderTimeout("t")] * 4                            # pipeline gives up after 3 retries
    assert run(db, storage, settings, ScriptedProvider(timeouts))
    j = job(db, job_id)
    assert j["status"] == "queued" and j["error_code"] == "retry_timeout"
    assert (j["next_attempt_at"] - j["updated_at"]).total_seconds() >= settings.retry_backoff_s[0] - 1
    for _ in range(2):
        make_due(db, job_id)
        run(db, storage, settings, ScriptedProvider(list(timeouts)))
    j = job(db, job_id)
    assert j["status"] == "failed" and j["attempts"] == 3 and analyses(db, doc_id) == []


def test_partial_extraction_is_never_shown_as_a_rating(db, storage, settings, client, uploaded):
    uid, h, doc_id, job_id = uploaded()
    for attempt in range(3):                                         # page 2 keeps timing out
        outputs = ([ProviderOutputTruncated("cap"), PAGE1] if attempt == 0 else []) + [ProviderTimeout("t")] * 4
        run(db, storage, settings, ScriptedProvider(outputs))
        if job(db, job_id)["status"] == "queued":
            make_due(db, job_id)
    j = job(db, job_id)
    assert j["status"] == "partial" and j["error_code"] == "incomplete_extraction"
    [a] = analyses(db, doc_id)
    assert not a["is_final"] and a["od_rate"] is None and a["tp_rate"] is None and a["rating_status"] is None
    assert a["result"]["rating"] is None                             # not even in the stored, client-readable row
    with db.service_tx() as cur:                                     # kept for audit where no client can read it
        cur.execute("select rating from public.withheld_ratings where analysis_id = %s", (a["id"],))
        assert cur.fetchone()["rating"]["confidence"]["level"] == "low"
    for url in (f"/v1/analyses/{a['id']}", f"/v1/analyses/{a['id']}?include_provisional=true",
                f"/v1/analyses/{a['id']}?provisional=1&final=true", f"/v1/documents/{doc_id}", "/v1/documents"):
        body = client.get(url, headers=h).json()
        assert "rate_pct" not in json.dumps(body) and '"rating_status": "' not in json.dumps(body), url
    body = client.get(f"/v1/analyses/{a['id']}", headers=h).json()
    assert body["display_status"] == "incomplete" and body["is_final"] is False
    assert body["od"] is None and body["tp"] is None and body["rating_status"] is None
    assert body["result"]["rating"] is None and "incomplete" in body["rating_withheld"]
    hist = client.get("/v1/documents", headers=h).json()["items"][0]
    assert hist["analysis"]["display_status"] == "incomplete" and hist["analysis"]["od"] is None
    with db.user_tx(uid) as cur:                                     # direct database read as the owner (RLS role)
        cur.execute("select result from public.analyses where id = %s", (a["id"],))
        assert cur.fetchone()["result"]["rating"] is None
    import psycopg
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.user_tx(uid) as cur:
            cur.execute("select * from public.withheld_ratings")
    # the user can retry an incomplete result: a new job, checkpoints reused
    r = client.post(f"/v1/jobs/{job_id}/retry", headers=h)
    assert r.status_code == 202 and r.json()["status"] == "queued"
    assert client.post(f"/v1/jobs/{job_id}/retry", headers=h).json()["detail"]["code"] == "already_active"
    retry = ScriptedProvider([PAGE2])
    run(db, storage, settings, retry)
    assert retry.calls == 1 and [x["is_final"] for x in analyses(db, doc_id)] == [False, True]
    assert client.get("/v1/documents", headers=h).json()["items"][0]["analysis"]["display_status"] == "final"


def test_completed_jobs_cannot_be_retried(db, storage, settings, client, uploaded):
    _, h, _, job_id = uploaded()
    run(db, storage, settings, ScriptedProvider([BOTH]))
    assert client.post(f"/v1/jobs/{job_id}/retry", headers=h).json()["detail"]["code"] == "not_retryable"


def test_not_a_policy_is_a_completed_refusal(db, storage, settings, uploaded):
    _, _, doc_id, job_id = uploaded()
    run(db, storage, settings, ScriptedProvider([json.dumps({"document_type": "other", "fields": {}})]))
    assert job(db, job_id)["status"] == "completed"
    [a] = analyses(db, doc_id)
    assert a["outcome"] == "not_a_policy" and a["is_final"] and a["od_rate"] is None


# ------------------------------------------------------------------ authorization of external processing

def test_external_processing_needs_server_switch_and_account_approval_not_just_consent(db, storage, settings,
                                                                                       uploaded):
    cases = [(False, False), (False, True), (True, False)]          # (server switch, account approval)
    for i, (switch, approved) in enumerate(cases):
        settings.allow_external_uploads = switch
        _, _, doc_id, job_id = uploaded(external_ok=approved, salt=str(i))
        provider = ScriptedProvider([BOTH], external=True)
        run(db, storage, settings, provider)
        j = job(db, job_id)
        assert j["status"] == "failed" and j["error_code"] == "external_processing_not_authorized", (switch, approved)
        assert provider.calls == 0                                   # nothing was sent anywhere
    settings.allow_external_uploads = True
    _, _, _, job_id = uploaded(external_ok=True, salt="ok")
    provider = ScriptedProvider([BOTH], external=True)
    run(db, storage, settings, provider)
    assert job(db, job_id)["status"] == "completed" and provider.calls == 1


def test_sample_policies_are_authorised_by_the_challenge(db, storage, settings, client, make_user, monkeypatch):
    import backend.app.api as api
    monkeypatch.setattr(api, "is_sample_sha256", lambda sha: True)
    _, h = make_user()
    body = upload(client, h, policy_pdf()).json()
    assert body["document"]["is_sample"] is True
    provider = ScriptedProvider([BOTH], external=True)
    run(db, storage, settings, provider)
    assert job(db, body["job"]["id"])["status"] == "completed" and provider.calls == 1


# ------------------------------------------------------------------ deletion during processing

def test_document_deleted_while_processing_stops_quietly(db, storage, settings, client, uploaded):
    _, h, doc_id, job_id = uploaded()

    def delete_then_answer(request):
        assert client.delete(f"/v1/documents/{doc_id}", headers=h).status_code == 204
        return BOTH
    assert run(db, storage, settings, ScriptedProvider([delete_then_answer]))
    assert job(db, job_id) is None and analyses(db, doc_id) == []


def test_job_view_hides_internal_lease_fields(db, uploaded):
    _, _, _, job_id = uploaded()
    v = job_view(job(db, job_id))
    assert "lease_owner" not in v and "lease_expires_at" not in v
