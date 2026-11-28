"""API + storage boundary: auth, invite gate, consent, upload validation, duplicates, cross-user isolation (API and
RLS), signed URLs, deletion, history pagination and persistence across an application restart."""
import time
import uuid
from urllib.parse import urlsplit

import fitz
import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.api import create_app
from backend.app.auth import TokenVerifier
from backend.app.db import Database
from backend.app.storage import LocalStorage

from .conftest import ISSUER_BASE, JWT_SECRET, policy_pdf, token, upload


def _file_get(client, url):
    parts = urlsplit(url)
    return client.get(f"{parts.path}?{parts.query}")


# ------------------------------------------------------------------ authentication / invite gate

def test_health_needs_no_auth(client):
    assert client.get("/health").json() == {"ok": True}


@pytest.mark.parametrize("hdr", [None, "Bearer", "Basic abc", "Bearer not-a-jwt"])
def test_missing_or_malformed_token_is_401(client, hdr):
    r = client.get("/v1/documents", headers={"Authorization": hdr} if hdr else {})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "unauthenticated"


def test_expired_forged_and_non_user_tokens_are_401(client, make_user):
    uid, _ = make_user()
    for t in (token(uid, exp_in=-120), token(uid, secret="wrong-secret-wrong-secret-wrong-secret"),
              token(uid, role="anon")):
        assert client.get("/v1/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_valid_token_but_not_invited_is_403(client, make_user):
    _, h = make_user(approved=False)
    r = client.get("/v1/me", headers=h)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_invited"


def test_me_reports_consent_and_no_external_processing_by_default(client, make_user):
    _, h = make_user(external=True)                  # account approved, but the server switch is off
    me = client.get("/v1/me", headers=h).json()
    assert me["approved"] and me["external_processing"] is False and me["consent"]["text"]


def test_asymmetric_jwks_tokens_are_verified():
    from cryptography.hazmat.primitives.asymmetric import ec
    import jwt as pyjwt
    key = ec.generate_private_key(ec.SECP256R1())

    class Jwks:
        def get_signing_key_from_jwt(self, _t):
            return type("K", (), {"key": key.public_key()})()

    v = TokenVerifier(ISSUER_BASE, jwks_client=Jwks())
    now = int(time.time())
    claims = {"sub": "u1", "aud": "authenticated", "role": "authenticated", "iss": f"{ISSUER_BASE}/auth/v1",
              "exp": now + 60}
    assert v.verify(pyjwt.encode(claims, key, "ES256")).id == "u1"
    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(Exception):
        v.verify(pyjwt.encode(claims, other, "ES256"))
    with pytest.raises(Exception):                  # wrong issuer
        v.verify(pyjwt.encode({**claims, "iss": "http://evil/auth/v1"}, key, "ES256"))


# ------------------------------------------------------------------ upload, consent, validation

def test_upload_stores_pdf_consent_document_and_queued_job(client, make_user, db, storage):
    uid, h = make_user()
    data = policy_pdf()
    r = upload(client, h, data, name="..\\..\\evil/My Policy.pdf")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["duplicate"] is False and body["job"]["status"] == "queued"
    assert body["document"]["filename"] == "My Policy.pdf" and body["document"]["page_count"] == 2
    with db.service_tx() as cur:
        cur.execute("select d.storage_path, c.statements, c.consent_version from public.documents d "
                    "join public.upload_consents c on c.id = d.consent_id where d.id = %s", (body["document"]["id"],))
        row = cur.fetchone()
    assert row["storage_path"] == f"{uid}/{body['document']['id']}.pdf"
    assert all(row["statements"].values())
    assert storage.get(row["storage_path"]) == data


@pytest.mark.parametrize("form,code", [({"synthetic_or_deidentified": "false"}, "consent_required"),
                                       ({"consent_version": "2020-01-01"}, "consent_outdated")])
def test_upload_requires_current_consent(client, make_user, form, code):
    _, h = make_user()
    r = upload(client, h, policy_pdf(), **form)
    assert r.status_code == 422 and r.json()["detail"]["code"] == code


def test_upload_rejects_non_pdf_encrypted_too_many_pages_and_oversize(client, make_user, settings):
    _, h = make_user()
    assert upload(client, h, b"hello, not a pdf").json()["detail"]["code"] == "not_a_pdf"
    assert upload(client, h, b"%PDF-1.7 garbage").json()["detail"]["code"] == "invalid_pdf"
    enc = fitz.open()
    enc.new_page()
    enc_bytes = enc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
    assert upload(client, h, enc_bytes).json()["detail"]["code"] == "encrypted_pdf"
    assert upload(client, h, policy_pdf(*["x"] * (settings.max_pages + 1))).json()["detail"]["code"] == "page_count"
    settings.max_upload_bytes = 1000
    r = upload(client, h, policy_pdf())
    assert r.status_code == 413


def test_duplicate_upload_returns_existing_document_without_second_object(client, make_user, db, settings):
    _, h = make_user()
    data = policy_pdf()
    first = upload(client, h, data).json()
    again = upload(client, h, data)
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert again.json()["document"]["id"] == first["document"]["id"]
    with db.service_tx() as cur:
        cur.execute("select count(*) n from public.documents")
        assert cur.fetchone()["n"] == 1
    from pathlib import Path
    assert len(list(Path(settings.local_storage_dir).rglob("*.pdf"))) == 1


def test_same_file_from_two_users_is_two_private_documents(client, make_user):
    _, ha = make_user()
    _, hb = make_user()
    data = policy_pdf()
    a, b = upload(client, ha, data).json(), upload(client, hb, data).json()
    assert a["document"]["id"] != b["document"]["id"] and not b["duplicate"]


def test_daily_upload_limit(client, make_user, settings):
    settings.max_uploads_per_day = 2
    _, h = make_user()
    codes = [upload(client, h, policy_pdf(salt=str(i))).status_code for i in range(3)]
    assert codes == [201, 201, 429]


# ------------------------------------------------------------------ isolation

def test_cross_user_isolation_everywhere(client, make_user, db):
    _, ha = make_user()
    ub, hb = make_user()
    body = upload(client, ha, policy_pdf()).json()
    doc_id, job_id = body["document"]["id"], body["job"]["id"]
    with db.service_tx() as cur:                     # a failed job + an analysis to probe those endpoints too
        cur.execute("update public.jobs set status = 'failed' where id = %s", (job_id,))
        cur.execute("insert into public.analyses (job_id, document_id, owner_id, outcome, is_final, result) "
                    "select id, document_id, owner_id, 'not_a_policy', true, '{}'::jsonb from public.jobs "
                    "where id = %s returning id", (job_id,))
        analysis_id = cur.fetchone()["id"]
    for method, path in [("get", f"/v1/documents/{doc_id}"), ("get", f"/v1/documents/{doc_id}/file"),
                         ("delete", f"/v1/documents/{doc_id}"), ("get", f"/v1/jobs/{job_id}"),
                         ("post", f"/v1/jobs/{job_id}/retry"), ("get", f"/v1/analyses/{analysis_id}")]:
        r = getattr(client, method)(path, headers=hb)
        assert r.status_code == 404, (method, path, r.status_code)
    assert client.get("/v1/documents", headers=hb).json()["items"] == []
    assert client.get(f"/v1/documents/{doc_id}", headers=ha).status_code == 200    # owner unaffected
    # RLS itself, without any WHERE clause: B sees nothing, even through the database role
    with db.user_tx(ub) as cur:
        for t in ("documents", "jobs", "analyses", "upload_consents"):
            cur.execute(f"select count(*) n from public.{t}")
            assert cur.fetchone()["n"] == 0, t


def test_clients_cannot_write_or_read_worker_tables_through_rls(make_user, db, client):
    uid, h = make_user()
    upload(client, h, policy_pdf())
    for sql in ("update public.profiles set external_processing_allowed = true",
                "update public.jobs set status = 'completed'",
                "insert into public.provider_quota (provider, blocked_until) values ('x', now())",
                "select * from public.extraction_checkpoints",
                "delete from public.documents"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with db.user_tx(uid) as cur:
                cur.execute(sql)


# ------------------------------------------------------------------ signed URLs

def test_signed_url_serves_owner_pdf_and_expires(client, make_user, storage, settings):
    _, h = make_user()
    data = policy_pdf()
    doc_id = upload(client, h, data).json()["document"]["id"]
    link = client.get(f"/v1/documents/{doc_id}/file", headers=h).json()
    assert link["expires_in"] == settings.signed_url_ttl_s
    r = _file_get(client, link["url"])
    assert r.status_code == 200 and r.content == data and r.headers["cache-control"] == "no-store"
    assert _file_get(client, link["url"].replace("sig=", "sig=0")).status_code == 403          # tampered
    settings.signed_url_ttl_s = -1
    expired = client.get(f"/v1/documents/{doc_id}/file", headers=h).json()["url"]
    assert _file_get(client, expired).status_code == 403


def test_local_storage_rejects_path_traversal(storage):
    from backend.app.storage import StorageError
    for p in ("../x.pdf", "a/b.pdf", f"{uuid.uuid4()}/../../etc.pdf"):
        with pytest.raises(StorageError):
            storage.put(p, b"%PDF-")


# ------------------------------------------------------------------ deletion

def test_delete_removes_object_rows_and_checkpoints(client, make_user, db, storage):
    _, h = make_user()
    doc_id = upload(client, h, policy_pdf()).json()["document"]["id"]
    with db.service_tx() as cur:
        cur.execute("select storage_path from public.documents where id = %s", (doc_id,))
        path = cur.fetchone()["storage_path"]
        cur.execute("insert into public.extraction_checkpoints (document_id, key, payload) values (%s, 'k', '{}')",
                    (doc_id,))
    assert client.delete(f"/v1/documents/{doc_id}", headers=h).status_code == 204
    with db.service_tx() as cur:
        for t in ("documents", "jobs", "extraction_checkpoints"):
            cur.execute(f"select count(*) n from public.{t}")
            assert cur.fetchone()["n"] == 0, t
    from backend.app.storage import NotFound
    with pytest.raises(NotFound):
        storage.get(path)
    assert client.get(f"/v1/documents/{doc_id}", headers=h).status_code == 404
    assert client.delete(f"/v1/documents/{doc_id}", headers=h).status_code == 404


def test_failed_object_deletion_is_recorded_and_swept(client, make_user, db, storage, settings, monkeypatch):
    from backend.app.storage import StorageError
    from backend.worker.main import Worker
    _, h = make_user()
    doc_id = upload(client, h, policy_pdf()).json()["document"]["id"]
    real_delete = storage.delete
    monkeypatch.setattr(storage, "delete", lambda p: (_ for _ in ()).throw(StorageError("down")))
    assert client.delete(f"/v1/documents/{doc_id}", headers=h).status_code == 204
    with db.service_tx() as cur:
        cur.execute("select path from public.storage_orphans")
        orphans = [r["path"] for r in cur.fetchall()]
    assert len(orphans) == 1
    monkeypatch.setattr(storage, "delete", real_delete)
    Worker(db, storage, None, settings).sweep_orphans()
    with db.service_tx() as cur:
        cur.execute("select count(*) n from public.storage_orphans")
        assert cur.fetchone()["n"] == 0


# ------------------------------------------------------------------ history and persistence

def test_history_pagination_newest_first(client, make_user):
    _, h = make_user()
    ids = [upload(client, h, policy_pdf(salt=str(i))).json()["document"]["id"] for i in range(5)]
    page1 = client.get("/v1/documents?limit=2", headers=h).json()
    page2 = client.get(f"/v1/documents?limit=2&before={page1['next_cursor']}", headers=h).json()
    page3 = client.get(f"/v1/documents?limit=2&before={page2['next_cursor']}", headers=h).json()
    got = [d["id"] for p in (page1, page2, page3) for d in p["items"]]
    assert got == ids[::-1] and page3["next_cursor"] is None
    assert page1["items"][0]["latest_job"]["status"] == "queued"


def test_history_survives_application_restart_and_new_session(pg_url, make_user, settings, db):
    """Restart = new process: new DB pool, new storage object, new app. Sign-out/in = a new token. Everything lives
    in Postgres + object storage, so history and the PDF are still there."""
    uid, h = make_user()
    data = policy_pdf()
    app1 = TestClient(create_app(settings, db=Database(pg_url), storage=LocalStorage(
        settings.local_storage_dir, settings.file_url_secret, settings.public_base_url),
        verifier=TokenVerifier(ISSUER_BASE, JWT_SECRET)))
    doc_id = upload(app1, h, data).json()["document"]["id"]
    app1.app.state.db.close()
    del app1

    db2 = Database(pg_url)
    app2 = TestClient(create_app(settings, db=db2, storage=LocalStorage(
        settings.local_storage_dir, settings.file_url_secret, settings.public_base_url),
        verifier=TokenVerifier(ISSUER_BASE, JWT_SECRET)))
    new_session = {"Authorization": f"Bearer {token(uid)}"}
    items = app2.get("/v1/documents", headers=new_session).json()["items"]
    assert [d["id"] for d in items] == [doc_id]
    url = app2.get(f"/v1/documents/{doc_id}/file", headers=new_session).json()["url"]
    assert _file_get(app2, url).content == data
    db2.close()
