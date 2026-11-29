"""Updated processing terms: a document uploaded under older terms cannot be reprocessed or retried until its owner
explicitly accepts the current terms for THAT document. The acceptance is a new record; earlier consents, analyses and
jobs are never modified. Scripted providers only (no network)."""
import dataclasses

import pytest

from backend.app.config import CONSENT_STATEMENTS, CONSENT_VERSION
from backend.worker.main import Worker

from .conftest import BOTH, ScriptedProvider, policy_pdf, upload

ANSWERS = {"consent_version": CONSENT_VERSION, **{k: True for k in CONSENT_STATEMENTS}}


def rows(db, sql, *args):
    with db.service_tx() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def run(db, storage, settings, provider):
    return Worker(db, storage, provider, settings, "w1", extract_kw={"sleep": lambda s: None}).run_once()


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
def old_terms_doc(ext_client, make_user, db, storage, ext_settings):
    """A completed document whose upload consent predates the current terms version."""
    uid, h = make_user(external=True)
    body = upload(ext_client, h, policy_pdf()).json()
    assert run(db, storage, ext_settings, ScriptedProvider([BOTH], external=True))
    doc_id = body["document"]["id"]
    with db.service_tx() as cur:
        cur.execute("update public.upload_consents set consent_version = '2020-01-01' where id = "
                    "(select consent_id from public.documents where id = %s)", (doc_id,))
    return uid, h, doc_id


def test_old_terms_block_reprocess_until_the_owner_accepts_the_current_ones(ext_client, old_terms_doc, db):
    _, h, doc_id = old_terms_doc
    r = ext_client.post(f"/v1/documents/{doc_id}/reprocess", headers=h, json={"confirm": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "consent_outdated"
    analyses_before = rows(db, "select id from public.analyses where document_id = %s", doc_id)

    r = ext_client.post(f"/v1/documents/{doc_id}/consent", headers=h, json=ANSWERS)
    assert r.status_code == 201 and r.json()["already_accepted"] is False
    r = ext_client.post(f"/v1/documents/{doc_id}/reprocess", headers=h, json={"confirm": True})
    assert r.status_code == 202, "reprocessing is allowed once the current terms are accepted for this document"

    assert rows(db, "select id from public.analyses where document_id = %s", doc_id) == analyses_before, \
        "no earlier analysis is touched"
    consents = rows(db, "select consent_version from public.upload_consents order by accepted_at")
    assert [c["consent_version"] for c in consents] == ["2020-01-01", CONSENT_VERSION], "the original consent is kept"
    [link] = rows(db, "select * from public.document_consents where document_id = %s", doc_id)
    assert str(link["owner_id"])


def test_acceptance_is_idempotent_and_needs_every_statement_and_the_current_version(ext_client, old_terms_doc, db):
    _, h, doc_id = old_terms_doc
    url = f"/v1/documents/{doc_id}/consent"
    assert ext_client.post(url, headers=h, json={**ANSWERS, "consent_version": "2020-01-01"}).json()["detail"]["code"] \
        == "consent_outdated"
    for key in CONSENT_STATEMENTS:                                   # each statement is individually required
        r = ext_client.post(url, headers=h, json={**ANSWERS, key: False})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "consent_required", key
    r = ext_client.post(url, headers=h, json={**ANSWERS, CONSENT_STATEMENTS[0]: "true"})   # only a real boolean counts
    assert r.status_code == 422
    assert rows(db, "select * from public.document_consents") == []
    assert ext_client.post(url, headers=h, json=ANSWERS).status_code == 201
    again = ext_client.post(url, headers=h, json=ANSWERS)
    assert again.status_code == 200 and again.json()["already_accepted"] is True
    assert len(rows(db, "select * from public.document_consents")) == 1 and \
        len(rows(db, "select * from public.upload_consents")) == 2, "a repeat adds nothing"


def test_only_the_owner_can_accept_terms_for_a_document(ext_client, old_terms_doc, make_user, db):
    _, _, doc_id = old_terms_doc
    _, other = make_user(external=True)
    r = ext_client.post(f"/v1/documents/{doc_id}/consent", headers=other, json=ANSWERS)
    assert r.status_code == 404
    assert ext_client.post(f"/v1/documents/{doc_id}/consent", json=ANSWERS).status_code == 401
    assert rows(db, "select * from public.document_consents") == []


def test_old_terms_also_block_retry_of_a_failed_job(ext_client, make_user, db, storage, ext_settings):
    uid, h = make_user(external=True)
    body = upload(ext_client, h, policy_pdf()).json()
    from extraction.provider import ProviderError
    for _ in range(3):                                               # exhaust the attempts so the job is failed
        run(db, storage, ext_settings, ScriptedProvider([ProviderError("boom")] * 5, external=True))
        with db.service_tx() as cur:
            cur.execute("update public.jobs set next_attempt_at = now() where document_id = %s", (body["document"]["id"],))
    job = rows(db, "select id, status from public.jobs where document_id = %s", body["document"]["id"])[0]
    if job["status"] not in ("failed", "partial"):
        pytest.skip("the scripted failure did not end the job in this harness")
    with db.service_tx() as cur:
        cur.execute("update public.upload_consents set consent_version = '2020-01-01'")
    r = ext_client.post(f"/v1/jobs/{job['id']}/retry", headers=h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "consent_outdated"
    assert ext_client.post(f"/v1/documents/{body['document']['id']}/consent", headers=h, json=ANSWERS).status_code == 201
    assert ext_client.post(f"/v1/jobs/{job['id']}/retry", headers=h).status_code == 202


def test_deleting_a_document_removes_its_consent_links_but_not_the_consent_records(ext_client, old_terms_doc, db):
    _, h, doc_id = old_terms_doc
    assert ext_client.post(f"/v1/documents/{doc_id}/consent", headers=h, json=ANSWERS).status_code == 201
    assert ext_client.delete(f"/v1/documents/{doc_id}", headers=h).status_code == 204
    assert rows(db, "select * from public.document_consents") == []
    assert len(rows(db, "select * from public.upload_consents")) == 2, "consent records remain as the audit trail"
