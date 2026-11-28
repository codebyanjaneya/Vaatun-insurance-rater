"""OPT-IN integration test against the LOCAL Supabase CLI stack (Docker): real GoTrue tokens, real Storage API and
storage.objects RLS, PostgREST + RLS, invite-only sign-up. Never points at a hosted project.

Run: `npx supabase start` (migrations applied), then SUPABASE_LOCAL_TEST=1 pytest backend/tests/test_supabase_local.py
Keys are read from `supabase status -o env` at runtime and never printed."""
import os
import subprocess
import uuid

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.api import create_app
from backend.app.auth import TokenVerifier
from backend.app.config import Settings
from backend.app.db import Database
from backend.app.storage import NotFound, SupabaseStorage
from backend.worker.main import Worker

from .conftest import BOTH, ScriptedProvider, policy_pdf, upload

pytestmark = pytest.mark.skipif(os.environ.get("SUPABASE_LOCAL_TEST") != "1",
                                reason="local Supabase stack test (set SUPABASE_LOCAL_TEST=1)")


@pytest.fixture(scope="module")
def sb():
    out = subprocess.run("npx -y supabase@2 status -o env", shell=True, capture_output=True, text=True, timeout=180)
    env = {}
    for line in out.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"')
    if "API_URL" not in env or "127.0.0.1" not in env["API_URL"] and "localhost" not in env["API_URL"]:
        pytest.skip("local Supabase stack is not running")
    return env


@pytest.fixture(scope="module")
def admin(sb):
    return httpx.Client(base_url=sb["API_URL"], headers={"apikey": sb["SERVICE_ROLE_KEY"],
                                                         "Authorization": f"Bearer {sb['SERVICE_ROLE_KEY']}"})


def make_user(sb, admin, approved=True):
    email, pw = f"t{uuid.uuid4().hex[:10]}@example.test", uuid.uuid4().hex
    r = admin.post("/auth/v1/admin/users", json={"email": email, "password": pw, "email_confirm": True})
    assert r.status_code in (200, 201), r.status_code
    uid = r.json()["id"]
    with psycopg.connect(sb["DB_URL"], autocommit=True) as c:      # the trigger created the profile
        c.execute("update public.profiles set approved = %s where user_id = %s", (approved, uid))
    tok = httpx.post(f"{sb['API_URL']}/auth/v1/token?grant_type=password", json={"email": email, "password": pw},
                     headers={"apikey": sb["ANON_KEY"]}).json()["access_token"]
    return uid, tok


def verifier(sb):
    v = TokenVerifier(sb["API_URL"])                                # JWKS first (asymmetric signing keys)
    return v


def test_public_signup_is_disabled(sb):
    r = httpx.post(f"{sb['API_URL']}/auth/v1/signup", json={"email": "x@example.test", "password": "pw123456789"},
                   headers={"apikey": sb["ANON_KEY"]})
    assert r.status_code in (400, 403, 422) and "signup" in r.text.lower()


def test_real_tokens_verify(sb, admin):
    uid, tok = make_user(sb, admin)
    try:
        user = verifier(sb).verify(tok)
    except Exception:                                               # legacy HS256 local stacks
        user = TokenVerifier(sb["API_URL"], sb["JWT_SECRET"]).verify(tok)
    assert user.id == uid


def test_storage_bucket_is_private_and_folder_scoped(sb, admin):
    ua, ta = make_user(sb, admin)
    ub, tb = make_user(sb, admin)
    s = SupabaseStorage(sb["API_URL"], sb["SERVICE_ROLE_KEY"], "policies")
    path = f"{ua}/{uuid.uuid4()}.pdf"
    data = policy_pdf()
    s.put(path, data)
    assert s.get(path) == data
    assert httpx.get(s.signed_url(path, 60)).content == data                     # signed URL works
    base = f"{sb['API_URL']}/storage/v1/object"
    assert httpx.get(f"{base}/public/policies/{path}").status_code >= 400         # not public
    own = httpx.get(f"{base}/authenticated/policies/{path}", headers={"Authorization": f"Bearer {ta}",
                                                                       "apikey": sb["ANON_KEY"]})
    other = httpx.get(f"{base}/authenticated/policies/{path}", headers={"Authorization": f"Bearer {tb}",
                                                                         "apikey": sb["ANON_KEY"]})
    assert own.status_code == 200 and other.status_code >= 400                    # storage.objects RLS
    write = httpx.post(f"{base}/policies/{ua}/{uuid.uuid4()}.pdf", content=data,
                       headers={"Authorization": f"Bearer {ta}", "apikey": sb["ANON_KEY"],
                                "Content-Type": "application/pdf"})
    assert write.status_code >= 400                                               # clients cannot upload
    s.delete(path)
    with pytest.raises(NotFound):
        s.get(path)


def test_postgrest_rls_and_full_flow(sb, admin, tmp_path):
    ua, ta = make_user(sb, admin)
    ub, tb = make_user(sb, admin)
    settings = Settings(database_url=sb["DB_URL"], supabase_url=sb["API_URL"],
                        supabase_service_key=sb["SERVICE_ROLE_KEY"], storage_backend="supabase")
    db = Database(sb["DB_URL"])
    storage = SupabaseStorage(sb["API_URL"], sb["SERVICE_ROLE_KEY"], "policies")
    try:
        verifier(sb).verify(ta)
        v = verifier(sb)
    except Exception:
        v = TokenVerifier(sb["API_URL"], sb["JWT_SECRET"])
    client = TestClient(create_app(settings, db=db, storage=storage, verifier=v))
    body = upload(client, {"Authorization": f"Bearer {ta}"}, policy_pdf(salt=uuid.uuid4().hex)).json()
    doc_id = body["document"]["id"]
    Worker(db, storage, ScriptedProvider([BOTH]), settings, "it", {"sleep": lambda s: None}).run_once()
    rest = f"{sb['API_URL']}/rest/v1"
    hdr = lambda t: {"apikey": sb["ANON_KEY"], "Authorization": f"Bearer {t}"}   # noqa: E731
    mine = httpx.get(f"{rest}/documents?id=eq.{doc_id}", headers=hdr(ta)).json()
    theirs = httpx.get(f"{rest}/documents?id=eq.{doc_id}", headers=hdr(tb)).json()
    anon = httpx.get(f"{rest}/documents", headers={"apikey": sb["ANON_KEY"]})
    assert len(mine) == 1 and theirs == [] and (anon.status_code >= 400 or anon.json() == [])
    assert httpx.get(f"{rest}/analyses?document_id=eq.{doc_id}", headers=hdr(ta)).json()[0]["is_final"] is True
    assert httpx.patch(f"{rest}/profiles?user_id=eq.{ua}", json={"external_processing_allowed": True},
                       headers=hdr(ta)).status_code >= 400                       # no client writes
    assert httpx.get(f"{rest}/extraction_checkpoints", headers=hdr(ta)).status_code >= 400
    link = client.get(f"/v1/documents/{doc_id}/file", headers={"Authorization": f"Bearer {ta}"}).json()["url"]
    assert httpx.get(link).content.startswith(b"%PDF")
    assert client.delete(f"/v1/documents/{doc_id}", headers={"Authorization": f"Bearer {ta}"}).status_code == 204
    assert httpx.get(link).status_code >= 400                                     # object gone
    db.close()
