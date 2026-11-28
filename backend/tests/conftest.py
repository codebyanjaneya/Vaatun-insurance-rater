"""Backend test harness. Needs a real Postgres (RLS cannot be faked): BACKEND_TEST_DATABASE_URL, or a throwaway
postgres:16-alpine container started here through Docker. Skipped when neither is available. No network calls,
no Groq: providers are scripted mocks."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import fitz
import jwt
import psycopg
import pytest

from backend.app.api import create_app
from backend.app.auth import TokenVerifier
from backend.app.config import CONSENT_VERSION, Settings
from backend.app.db import Database
from backend.app.storage import LocalStorage
from extraction.provider import StaticProvider

ROOT = Path(__file__).resolve().parents[2]
# every migration except the storage one (plain Postgres has no storage schema; the local-stack test covers it)
MIGRATIONS = sorted(p for p in (ROOT / "supabase" / "migrations").glob("*.sql") if not p.name.endswith("_storage.sql"))
SHIM = Path(__file__).with_name("supabase_shim.sql")
JWT_SECRET = "test-secret-not-a-real-key-0123456789abcdef"
ISSUER_BASE = "http://supabase.test"


def _start_container():
    if not shutil.which("docker"):
        return None, None
    try:
        cid = subprocess.run(["docker", "run", "-d", "--rm", "-e", "POSTGRES_PASSWORD=test", "-p", "127.0.0.1::5432",
                              "postgres:16-alpine"], capture_output=True, text=True, check=True, timeout=120
                             ).stdout.strip()
        port = subprocess.run(["docker", "port", cid, "5432/tcp"], capture_output=True, text=True, check=True
                              ).stdout.strip().splitlines()[0].rsplit(":", 1)[1]
    except (subprocess.SubprocessError, IndexError):
        return None, None
    url = f"postgresql://postgres:test@127.0.0.1:{port}/postgres"
    for _ in range(60):
        try:
            psycopg.connect(url, connect_timeout=2).close()
            time.sleep(1)                         # the image restarts once after init; make sure it is the final one
            psycopg.connect(url, connect_timeout=2).close()
            return cid, url
        except psycopg.OperationalError:
            time.sleep(1)
    subprocess.run(["docker", "stop", cid], capture_output=True)
    return None, None


@pytest.fixture(scope="session")
def pg_url():
    url, cid = os.environ.get("BACKEND_TEST_DATABASE_URL"), None
    if not url:
        cid, url = _start_container()
        if not url:
            pytest.skip("backend tests need Docker or BACKEND_TEST_DATABASE_URL")
    with psycopg.connect(url, autocommit=True) as c:
        if not c.execute("select to_regclass('auth.users')").fetchone()[0]:
            c.execute(SHIM.read_text())
        if not c.execute("select to_regclass('public.jobs')").fetchone()[0]:
            for m in MIGRATIONS:
                c.execute(m.read_text())
    yield url
    if cid:
        subprocess.run(["docker", "stop", cid], capture_output=True)


@pytest.fixture
def db(pg_url):
    with psycopg.connect(pg_url, autocommit=True) as c:      # clean slate: everything hangs off auth.users
        c.execute("truncate auth.users, public.provider_quota, public.storage_orphans cascade")
    d = Database(pg_url, max_size=6)
    yield d
    d.close()


@pytest.fixture
def settings(tmp_path):
    return Settings(database_url="", supabase_url=ISSUER_BASE, supabase_jwt_secret=JWT_SECRET,
                    storage_backend="local", local_storage_dir=str(tmp_path / "objects"),
                    file_url_secret="file-url-test-secret", public_base_url="http://testserver",
                    allow_external_uploads=False, max_uploads_per_day=20)


@pytest.fixture
def storage(settings):
    return LocalStorage(settings.local_storage_dir, settings.file_url_secret, settings.public_base_url)


@pytest.fixture
def client(db, storage, settings):
    from fastapi.testclient import TestClient
    app = create_app(settings, db=db, storage=storage, verifier=TokenVerifier(ISSUER_BASE, JWT_SECRET))
    return TestClient(app)


def token(user_id: str, *, exp_in: int = 600, role: str = "authenticated", secret: str = JWT_SECRET) -> str:
    now = int(time.time())
    return jwt.encode({"sub": user_id, "aud": "authenticated", "role": role, "iss": f"{ISSUER_BASE}/auth/v1",
                       "iat": now, "exp": now + exp_in, "email": f"{user_id[:8]}@example.test"}, secret, "HS256")


@pytest.fixture
def make_user(db):
    def make(approved=True, external=False):
        uid = str(uuid.uuid4())
        with db.service_tx() as cur:
            cur.execute("insert into auth.users (id, email) values (%s, %s)", (uid, f"{uid[:8]}@example.test"))
            cur.execute("update public.profiles set approved = %s, external_processing_allowed = %s "
                        "where user_id = %s", (approved, external, uid))
        return uid, {"Authorization": f"Bearer {token(uid)}"}
    return make


POLICY_TEXT = ["Motor Insurance Policy Schedule\nInsurer: Go Digit General Insurance Ltd\nPolicy Type: Private Car "
               "Stand-alone Third Party\nTP Premium: 3466\nNet Premium: 3466\nNo Claim Bonus (NCB): 0%",
               "Vehicle Details\nMake: MARUTI\nModel: SWIFT\nFuel: Petrol\nCubic Capacity: 1197 cc"]


def policy_pdf(*texts: str, salt: str = "") -> bytes:
    doc = fitz.open()
    for t in texts or POLICY_TEXT:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(40, 40, 560, 800), t + (f"\nRef {salt}" if salt else ""), fontsize=10)
    return doc.tobytes()


def consent(**over):
    return {"consent_version": CONSENT_VERSION, "synthetic_or_deidentified": "true", "authorised_to_upload": "true",
            "storage_and_processing_understood": "true", **over}


def upload(client, headers, data: bytes, name="policy.pdf", **form):
    return client.post("/v1/documents", headers=headers, files={"file": (name, data, "application/pdf")},
                       data=consent(**form))


def model_output(page: int, **fields) -> str:
    """A full-format mock model answer for the given page (values must cite that page)."""
    out = {name: {"values": [{"value": v, "page": page, "label": label, "quote": q}]}
           for name, (v, label, q) in fields.items()}
    return json.dumps({"document_type": "motor_policy", "fields": out, "warnings": []})


PAGE1 = model_output(1, insurer=("Go Digit General Insurance Ltd", "Insurer", "Go Digit General Insurance Ltd"),
                     tp_premium=(3466, "TP Premium", "TP Premium: 3466"))
PAGE2 = model_output(2, make=("MARUTI", "Make", "Make: MARUTI"), cc=(1197, "Cubic Capacity", "1197 cc"))
BOTH = json.dumps({"document_type": "motor_policy", "warnings": [], "fields": {
    **json.loads(PAGE1)["fields"], **json.loads(PAGE2)["fields"]}})


class ScriptedProvider(StaticProvider):
    """StaticProvider with a switchable `external` flag and a call counter (outputs: strings or exceptions)."""
    name = "groq"

    def __init__(self, outputs, external=False, max_images=None):
        super().__init__(outputs, max_images)
        self.external = external
        self.calls = 0

    def complete(self, request, *, timeout_s):
        self.calls += 1
        return super().complete(request, timeout_s=timeout_s)
