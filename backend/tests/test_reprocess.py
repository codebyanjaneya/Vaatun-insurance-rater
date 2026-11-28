"""Reprocess: a COMPLETED document runs the current pipeline again on its stored PDF. Explicit
confirmation, ownership, authorization, one active job per document, fresh provider calls, a new linked version only
on success, history (analyses + clarifications) never modified, user answers never carried forward as extracted facts.
Scripted providers only (no Groq)."""
import dataclasses

import pytest

from backend.worker.main import Worker

from .conftest import BOTH, PAGE1, ScriptedProvider, policy_pdf, upload
from extraction.provider import ProviderOutputTruncated, ProviderTimeout


def run(db, storage, settings, provider):
    return Worker(db, storage, provider, settings, "w1", extract_kw={"sleep": lambda s: None}).run_once()


def rows(db, sql, *args):
    with db.service_tx() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


@pytest.fixture
def ext_settings(settings):
    return dataclasses.replace(settings, allow_external_uploads=True)


@pytest.fixture
def ext_client(db, storage, ext_settings):
    from fastapi.testclient import TestClient
    from backend.app.api import create_app
    from backend.app.auth import TokenVerifier
    from .conftest import ISSUER_BASE, JWT_SECRET
    return TestClient(create_app(ext_settings, db=db, storage=storage,
                                 verifier=TokenVerifier(ISSUER_BASE, JWT_SECRET)))


@pytest.fixture
def completed(ext_client, make_user, db, storage, ext_settings):
    """An authorised user's document whose first extraction completed (v1)."""
    def make(salt=""):
        uid, h = make_user(external=True)
        body = upload(ext_client, h, policy_pdf(salt=salt)).json()
        assert run(db, storage, ext_settings, ScriptedProvider([BOTH], external=True))
        [a] = rows(db, "select * from public.analyses where document_id = %s", body["document"]["id"])
        return uid, h, body["document"]["id"], str(a["id"])
    return make


def reprocess(client, h, doc_id, confirm=True):
    return client.post(f"/v1/documents/{doc_id}/reprocess", headers=h, json={"confirm": confirm} if confirm is not None
                       else {})


def test_requires_explicit_confirmation_and_ownership(ext_client, completed, make_user):
    _, h, doc_id, _ = completed()
    assert reprocess(ext_client, h, doc_id, confirm=None).status_code == 422
    assert reprocess(ext_client, h, doc_id, confirm=False).status_code == 422
    _, other = make_user(external=True)
    r = reprocess(ext_client, other, doc_id)
    assert r.status_code == 404                                   # another account's document is not revealed
    assert ext_client.post(f"/v1/documents/{doc_id}/reprocess", json={"confirm": True}).status_code == 401


def test_only_completed_documents_and_not_while_active(ext_client, make_user, completed):
    _, h2, doc2, _ = completed(salt="c")
    uid, h = make_user(external=True)
    doc_id = upload(ext_client, h, policy_pdf(salt="queued")).json()["document"]["id"]
    r = reprocess(ext_client, h, doc_id)                          # first job still queued
    assert r.status_code == 409 and r.json()["detail"]["code"] == "already_active"
    first = reprocess(ext_client, h2, doc2)
    assert first.status_code == 202 and first.json()["kind"] == "reprocess"
    dup = reprocess(ext_client, h2, doc2)                          # double click / second tab
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "already_active"


def test_failed_document_cannot_be_reprocessed_retry_is_separate(ext_client, make_user, db, storage, ext_settings):
    uid, h = make_user(external=True)
    body = upload(ext_client, h, policy_pdf(salt="f")).json()
    with db.service_tx() as cur:
        cur.execute("update public.jobs set status = 'failed' where id = %s", (body["job"]["id"],))
    r = reprocess(ext_client, h, body["document"]["id"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_reprocessable"
    assert ext_client.post(f"/v1/jobs/{body['job']['id']}/retry", headers=h).json()["kind"] == "extract"


def test_external_authorization_is_enforced(client, completed, db):
    _, h, doc_id, _ = completed(salt="auth")
    r = reprocess(client, h, doc_id)                               # server switch off (default settings)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "external_processing_not_authorized"


def test_daily_limit(ext_client, completed, db, ext_settings):
    uid, h, doc_id, _ = completed(salt="lim")
    with db.service_tx() as cur:
        for _ in range(ext_settings.max_reprocess_per_day):
            cur.execute("insert into public.jobs (document_id, owner_id, kind, status) "
                        "values (%s, %s, 'reprocess', 'completed')", (doc_id, uid))
    r = reprocess(ext_client, h, doc_id)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "reprocess_limit"


def test_success_adds_a_linked_version_with_fresh_calls_and_keeps_history(ext_client, completed, db, storage,
                                                                         ext_settings):
    uid, h, doc_id, v1 = completed(salt="ok")
    # v2: the user answers the fuel question on v1
    q = ext_client.get(f"/v1/analyses/{v1}", headers=h).json()["clarification_questions"]
    asked = [x["question"] for x in q]
    pt = next(x for x in q if x["fields"][0]["name"] == "policy_type")
    r = ext_client.post(f"/v1/analyses/{v1}/clarifications", headers=h,
                        json={"answers": {pt["dimension"]: {"policy_type": "satp"}}})
    assert r.status_code == 201, r.text
    v2 = r.json()["id"]
    before = {str(a["id"]): a["result"] for a in rows(db, "select * from public.analyses where document_id = %s",
                                                       doc_id)}
    assert reprocess(ext_client, h, doc_id).status_code == 202
    fresh = ScriptedProvider([BOTH], external=True)
    assert run(db, storage, ext_settings, fresh)
    assert fresh.calls == 1                                       # not served from v1's saved checkpoints
    analyses = rows(db, "select * from public.analyses where document_id = %s order by created_at", doc_id)
    assert [a["source"] for a in analyses] == ["extraction", "clarification", "reprocess"]
    v3 = analyses[-1]
    assert str(v3["reprocess_of"]) == v2 and v3["is_final"] and v3["job_id"]
    for a in analyses[:2]:                                        # earlier versions untouched
        assert a["result"] == before[str(a["id"])]
    assert len(rows(db, "select * from public.clarifications where document_id = %s", doc_id)) == 1
    # the user's answer is NOT carried forward as an extracted fact: the fresh extraction asks again
    assert v3["result"]["facts"]["policy_type"]["values"] == []
    assert v3["result"]["facts"]["policy_type"].get("source") != "user"
    detail = ext_client.get(f"/v1/analyses/{v3['id']}", headers=h).json()
    assert [x["question"] for x in detail["clarification_questions"]] == asked
    assert ext_client.get(f"/v1/analyses/{v2}", headers=h).json()["clarification_questions"] == []  # stale now
    doc = ext_client.get(f"/v1/documents/{doc_id}", headers=h).json()
    assert doc["jobs"][0]["kind"] == "reprocess" and doc["analyses"][0]["source"] == "reprocess"


def test_failed_or_incomplete_reprocess_never_replaces_the_completed_analysis(ext_client, completed, db, storage,
                                                                              ext_settings):
    uid, h, doc_id, v1 = completed(salt="bad")
    assert reprocess(ext_client, h, doc_id).status_code == 202
    job_id = ext_client.get(f"/v1/documents/{doc_id}", headers=h).json()["jobs"][0]["id"]
    for attempt in range(3):                                      # page 2 keeps timing out -> partial
        run(db, storage, ext_settings, ScriptedProvider(([ProviderOutputTruncated("cap"), PAGE1] if attempt == 0
                                                         else []) + [ProviderTimeout("t")] * 4,
                                                        external=True))
        with db.service_tx() as cur:
            cur.execute("update public.jobs set next_attempt_at = now() where id = %s", (job_id,))
    [j] = rows(db, "select * from public.jobs where id = %s", job_id)
    assert j["status"] == "partial" and "previous analysis is kept" in j["error_message"]
    [a] = rows(db, "select * from public.analyses where document_id = %s", doc_id)
    assert str(a["id"]) == v1                                     # still the only (and current) version
    assert rows(db, "select * from public.withheld_ratings") == []
    # Retry of the incomplete reprocess stays a reprocess and resumes its finished page (no repeat call for page 1)
    retry = ext_client.post(f"/v1/jobs/{job_id}/retry", headers=h).json()
    assert retry["kind"] == "reprocess"
    from .conftest import PAGE2
    p = ScriptedProvider([PAGE2], external=True)
    assert run(db, storage, ext_settings, p)
    assert p.calls == 1
    analyses = rows(db, "select * from public.analyses where document_id = %s order by created_at", doc_id)
    assert [x["source"] for x in analyses] == ["extraction", "reprocess"] and str(analyses[1]["reprocess_of"]) == v1


def test_deleting_the_document_removes_reprocess_checkpoints(ext_client, completed, db, storage, ext_settings):
    uid, h, doc_id, _ = completed(salt="del")
    reprocess(ext_client, h, doc_id)
    run(db, storage, ext_settings, ScriptedProvider([BOTH], external=True))
    assert rows(db, "select key from public.extraction_checkpoints where document_id = %s and key like 'reprocess:%%'",
                doc_id)
    assert ext_client.delete(f"/v1/documents/{doc_id}", headers=h).status_code == 204
    assert rows(db, "select * from public.extraction_checkpoints where document_id = %s", doc_id) == []
    assert rows(db, "select * from public.analyses where document_id = %s", doc_id) == []
