"""PDF object storage boundary. SupabaseStorage: private bucket via the Storage REST API with the service-role key.
LocalStorage: a directory plus HMAC-signed expiring URLs served by the API (local development and tests)."""
from __future__ import annotations

import hashlib
import hmac
import re
import time
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

SAFE_PATH = re.compile(r"^[0-9a-f-]{36}/[0-9a-f-]{36}\.pdf$")     # {owner uuid}/{document uuid}.pdf only


class StorageError(Exception):
    pass


class NotFound(StorageError):
    pass


def _check(path: str) -> str:
    if not SAFE_PATH.fullmatch(path):
        raise StorageError("invalid object path")
    return path


class Storage(Protocol):
    def put(self, path: str, data: bytes) -> None: ...
    def get(self, path: str) -> bytes: ...
    def delete(self, path: str) -> None: ...          # idempotent: deleting a missing object is not an error
    def signed_url(self, path: str, ttl_s: int) -> str: ...


class LocalStorage:
    def __init__(self, root: str | Path, secret: str, base_url: str):
        self.root, self.secret, self.base_url = Path(root), secret.encode(), base_url.rstrip("/")

    def _file(self, path: str) -> Path:
        return self.root / _check(path)

    def put(self, path, data):
        f = self._file(path)
        if f.exists():
            raise StorageError("object already exists")
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(f)                                    # atomic: never a half-written PDF

    def get(self, path):
        f = self._file(path)
        if not f.exists():
            raise NotFound(path)
        return f.read_bytes()

    def delete(self, path):
        self._file(path).unlink(missing_ok=True)

    def _sig(self, path: str, exp: int) -> str:
        return hmac.new(self.secret, f"{path}|{exp}".encode(), hashlib.sha256).hexdigest()

    def signed_url(self, path, ttl_s):
        exp = int(time.time()) + ttl_s
        return f"{self.base_url}/v1/files/{quote(_check(path))}?exp={exp}&sig={self._sig(path, exp)}"

    def verify(self, path: str, exp: int, sig: str) -> bool:
        return exp >= time.time() and hmac.compare_digest(self._sig(_check(path), exp), sig)


class SupabaseStorage:
    def __init__(self, supabase_url: str, service_key: str, bucket: str, client: httpx.Client | None = None):
        if not supabase_url or not service_key:
            raise StorageError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required for Supabase storage")
        self.base, self.bucket = f"{supabase_url}/storage/v1", bucket
        self.http = client or httpx.Client(timeout=60)
        self.headers = {"Authorization": f"Bearer {service_key}", "apikey": service_key}

    def _raise(self, r: httpx.Response, path: str):
        if r.status_code == 404 or (r.status_code == 400 and "not found" in r.text.lower()):
            raise NotFound(path)
        if r.status_code >= 400:
            raise StorageError(f"storage error {r.status_code}")      # body not echoed (may contain paths)

    def put(self, path, data):
        r = self.http.post(f"{self.base}/object/{self.bucket}/{_check(path)}", content=data,
                           headers={**self.headers, "Content-Type": "application/pdf", "x-upsert": "false"})
        self._raise(r, path)

    def get(self, path):
        r = self.http.get(f"{self.base}/object/{self.bucket}/{_check(path)}", headers=self.headers)
        self._raise(r, path)
        return r.content

    def delete(self, path):
        r = self.http.request("DELETE", f"{self.base}/object/{self.bucket}", json={"prefixes": [_check(path)]},
                              headers=self.headers)
        if r.status_code != 404:
            self._raise(r, path)

    def signed_url(self, path, ttl_s):
        r = self.http.post(f"{self.base}/object/sign/{self.bucket}/{_check(path)}", json={"expiresIn": ttl_s},
                           headers=self.headers)
        self._raise(r, path)
        signed = r.json().get("signedURL") or r.json().get("signedUrl")
        if not signed:
            raise StorageError("no signed URL returned")
        return signed if signed.startswith("http") else f"{self.base}{signed}"


def make_storage(settings) -> Storage:
    if settings.storage_backend == "local":
        return LocalStorage(settings.local_storage_dir, settings.file_url_secret, settings.public_base_url)
    return SupabaseStorage(settings.supabase_url, settings.supabase_service_key, settings.storage_bucket)
