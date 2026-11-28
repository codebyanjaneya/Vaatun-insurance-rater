"""SupabaseStorage request shapes against a mocked Storage REST API (no network). The live local-stack check is
test_supabase_local.py (opt-in)."""
import json
import uuid

import httpx
import pytest

from backend.app.storage import NotFound, StorageError, SupabaseStorage

PATH = f"{uuid.uuid4()}/{uuid.uuid4()}.pdf"


def store(handler):
    return SupabaseStorage("http://sb.test", "service-key", "policies",
                           client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_put_get_sign_delete_requests():
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, req.headers.get("x-upsert"), req.headers["authorization"]))
        if req.url.path.startswith("/storage/v1/object/sign/"):
            assert json.loads(req.content) == {"expiresIn": 120}
            return httpx.Response(200, json={"signedURL": "/object/sign/policies/x?token=abc"})
        if req.method == "GET":
            return httpx.Response(200, content=b"%PDF-1.7")
        if req.method == "DELETE":
            assert json.loads(req.content) == {"prefixes": [PATH]}
        return httpx.Response(200, json={})

    s = store(handler)
    s.put(PATH, b"%PDF-1.7")
    assert s.get(PATH) == b"%PDF-1.7"
    assert s.signed_url(PATH, 120) == "http://sb.test/storage/v1/object/sign/policies/x?token=abc"
    s.delete(PATH)
    assert [m for m, *_ in seen] == ["POST", "GET", "POST", "DELETE"]
    assert seen[0][1] == f"/storage/v1/object/policies/{PATH}" and seen[0][2] == "false"   # never overwrite
    assert all(a == "Bearer service-key" for *_, a in seen)


def test_errors_are_mapped_without_echoing_bodies():
    s = store(lambda req: httpx.Response(404, json={"error": "not_found"}))
    with pytest.raises(NotFound):
        s.get(PATH)
    s.delete(PATH)                                       # deleting a missing object is fine
    s = store(lambda req: httpx.Response(500, text="secret internal detail"))
    with pytest.raises(StorageError) as e:
        s.put(PATH, b"%PDF")
    assert "secret" not in str(e.value)


def test_paths_are_validated_before_any_request():
    s = store(lambda req: pytest.fail("no request expected"))
    for bad in ("../../etc/passwd", "x.pdf", f"{uuid.uuid4()}/../{uuid.uuid4()}.pdf"):
        with pytest.raises(StorageError):
            s.get(bad)


def test_missing_configuration_is_refused():
    with pytest.raises(StorageError):
        SupabaseStorage("", "", "policies")
